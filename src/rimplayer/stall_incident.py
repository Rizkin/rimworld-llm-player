"""RimWorld-window stall black-box capture. No input automation."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.launcher import USER_LUDEON_CONFIG, rimworld_pid, rimworld_pids
from rimplayer.logging import get_logger

log = get_logger(__name__)

STAGE_FILES: dict[str, str] = {
    "detected": "00_DETECTED.png",
    "after_soft_1": "01_AFTER_SOFT_1.png",
    "after_soft_2": "02_AFTER_SOFT_2.png",
    "after_soft_3": "03_AFTER_SOFT_3.png",
    "after_strong": "04_AFTER_STRONG.png",
}

# Absolute offsets from sequence_start (NOT cumulative 0+2+5+10).
FORENSIC_OFFSETS_S: tuple[int, ...] = (0, 2, 5, 10)
FORENSIC_STAGE_FILES: dict[int, str] = {
    0: "seq_t0.png",
    2: "seq_t2.png",
    5: "seq_t5.png",
    10: "seq_t10.png",
}
# Skip starting a frame when remaining global budget is thinner than this.
FORENSIC_MIN_FRAME_BUDGET_S = 0.35
FORENSIC_SNAPSHOT_TIMEOUT_S = 2.0
VISUAL_CLASS_PENDING = "PENDING_IMAGE_ANALYSIS"
MACHINE_CLASSES = frozenset(
    {
        "API_GAME_OVER_SIGNAL",
        "ZERO_LIVING_COLONISTS",
        "RIMAPI_FORCE_PAUSE_WINDOW",
        "API_PLAYING_NO_FORCE_PAUSE",
        "WINDOW_NOT_CAPTURABLE",
        "UNKNOWN_MACHINE_STATE",
    }
)

VISIBLE_STATES = frozenset(
    {
        "POPUP_VISIBLE",
        "MAP_VISIBLE_NO_POPUP",
        "LOADING_OR_SAVING",
        "GAME_OVER",
        "WINDOW_NOT_RESPONDING",
        "CAPTURE_FAILED",
        "UNKNOWN",
    }
)

DIALOG_SOURCES = frozenset(
    {"BRIDGE", "RIMAPI", "WINDOW_INSPECTION", "NONE", "UNKNOWN"}
)


@dataclass
class WindowMeta:
    pid: int | None = None
    hwnd: int | None = None
    title: str | None = None
    rect: dict[str, int] | None = None
    is_rimworld: bool = False
    reject_reason: str | None = None
    is_iconic: bool | None = None
    is_foreground: bool | None = None


@dataclass
class CaptureResult:
    ok: bool
    path: Path | None
    meta: WindowMeta
    error: str | None = None
    capture_method: str = "FAILED"  # PrintWindow | BitBlt | FAILED
    capture_started_monotonic: float | None = None
    capture_finished_monotonic: float | None = None
    png_sha256: str | None = None
    png_width: int | None = None
    png_height: int | None = None
    png_bytes: int | None = None


@dataclass
class StallIncidentBundle:
    """One stall episode under stall_incidents/<incident_id>/."""

    incident_id: str
    root: Path
    run_id: str | None
    tick_before: int
    first_seen_utc: str
    incident: dict[str, Any] = field(default_factory=dict)
    stages_captured: list[str] = field(default_factory=list)
    visual_failed: bool = False
    capture_fn: Callable[[Path], CaptureResult] | None = None

    @property
    def dir(self) -> Path:
        return self.root / self.incident_id


def _now_utc() -> str:
    return datetime.now(UTC).isoformat()


def find_rimworld_window_meta() -> WindowMeta:
    """Locate the RimWorld HWND only. Never accept Cursor/browser/desktop."""
    if os.name != "nt":
        return WindowMeta(reject_reason="not_windows")
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return WindowMeta(reject_reason="ctypes_unavailable")

    user32 = ctypes.windll.user32
    preferred = set(rimworld_pids())
    if not preferred:
        pid = rimworld_pid()
        if pid is not None:
            preferred.add(pid)
    candidates: list[WindowMeta] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)  # type: ignore[untyped-decorator]
    def _enum(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value or ""
        lower = title.lower()
        # Hard reject non-RimWorld UI surfaces.
        if any(token in lower for token in ("cursor", "chrome", "firefox", "edge", "msedge")):
            return True
        if "rimworld" not in lower:
            return True
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        meta = WindowMeta(
            pid=int(pid.value),
            hwnd=int(hwnd),
            title=title,
            rect={
                "left": int(rect.left),
                "top": int(rect.top),
                "right": int(rect.right),
                "bottom": int(rect.bottom),
            },
            is_rimworld=True,
        )
        candidates.append(meta)
        return True

    user32.EnumWindows(_enum, 0)
    if not candidates:
        return WindowMeta(reject_reason="rimworld_window_not_found")
    chosen = candidates[0]
    if preferred:
        for item in candidates:
            if item.pid in preferred:
                chosen = item
                break
    return _enrich_hwnd_state(chosen)


def _enrich_hwnd_state(meta: WindowMeta) -> WindowMeta:
    """Fill IsIconic / foreground without focus/restore. Never SendInput."""
    if meta.hwnd is None or os.name != "nt":
        return meta
    try:
        import ctypes
    except ImportError:
        return meta
    user32 = ctypes.windll.user32
    hwnd = int(meta.hwnd)
    try:
        meta.is_iconic = bool(user32.IsIconic(hwnd))
    except Exception:  # noqa: BLE001
        meta.is_iconic = None
    try:
        meta.is_foreground = int(user32.GetForegroundWindow()) == hwnd
    except Exception:  # noqa: BLE001
        meta.is_foreground = None
    return meta


def inspect_rimworld_window_state() -> dict[str, Any]:
    """Read-only HWND / IsIconic / foreground. No restore, no input."""
    meta = find_rimworld_window_meta()
    offscreen = False
    if meta.rect is not None:
        offscreen = int(meta.rect.get("left", 0)) <= -30000
    return {
        "pid": meta.pid,
        "hwnd": meta.hwnd,
        "title": meta.title,
        "rect": meta.rect,
        "is_rimworld": meta.is_rimworld,
        "reject_reason": meta.reject_reason,
        "window_iconic": meta.is_iconic,
        "window_foreground": meta.is_foreground,
        "window_offscreen": offscreen,
        "run_in_background": (
            True
            if meta.is_iconic is True or offscreen
            else (False if meta.is_iconic is False and not offscreen else "UNKNOWN")
        ),
    }


def _file_image_meta(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    width: int | None = None
    height: int | None = None
    if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n":
        width = int.from_bytes(raw[16:20], "big")
        height = int.from_bytes(raw[20:24], "big")
    return {
        "png_sha256": hashlib.sha256(raw).hexdigest(),
        "png_width": width,
        "png_height": height,
        "png_bytes": len(raw),
    }


def capture_rimworld_window(
    path: Path,
    *,
    monotonic_clock: Callable[[], float] | None = None,
) -> CaptureResult:
    """Capture the RimWorld window bitmap into ``path``. No mouse/keyboard."""
    clock = monotonic_clock or time.monotonic
    started = clock()
    meta = find_rimworld_window_meta()
    if not meta.is_rimworld or meta.hwnd is None or meta.rect is None:
        return CaptureResult(
            ok=False,
            path=None,
            meta=meta,
            error=meta.reject_reason or "not_rimworld",
            capture_method="FAILED",
            capture_started_monotonic=started,
            capture_finished_monotonic=clock(),
        )
    left = meta.rect["left"]
    top = meta.rect["top"]
    right = meta.rect["right"]
    bottom = meta.rect["bottom"]
    width = right - left
    height = bottom - top
    if width <= 0 or height <= 0:
        return CaptureResult(
            ok=False,
            path=None,
            meta=meta,
            error="invalid_rect",
            capture_method="FAILED",
            capture_started_monotonic=started,
            capture_finished_monotonic=clock(),
        )

    if os.name != "nt":
        return CaptureResult(
            ok=False,
            path=None,
            meta=meta,
            error="not_windows",
            capture_method="FAILED",
            capture_started_monotonic=started,
            capture_finished_monotonic=clock(),
        )

    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return CaptureResult(
            ok=False,
            path=None,
            meta=meta,
            error="ctypes_unavailable",
            capture_method="FAILED",
            capture_started_monotonic=started,
            capture_finished_monotonic=clock(),
        )

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    hwnd = int(meta.hwnd)
    hdc_win = user32.GetWindowDC(hwnd)
    if not hdc_win:
        return CaptureResult(
            ok=False,
            path=None,
            meta=meta,
            error="GetWindowDC_failed",
            capture_method="FAILED",
            capture_started_monotonic=started,
            capture_finished_monotonic=clock(),
        )
    hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_win, width, height)
    prev = gdi32.SelectObject(hdc_mem, hbmp)
    # PW_RENDERFULLCONTENT = 2 when available; fall back to BitBlt of window DC.
    printed = False
    capture_method = "FAILED"
    try:
        printed = bool(user32.PrintWindow(hwnd, hdc_mem, 2))
    except Exception:  # noqa: BLE001
        printed = False
    if printed:
        capture_method = "PrintWindow"
    else:
        blt_ok = bool(gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_win, 0, 0, 0x00CC0020))
        capture_method = "BitBlt" if blt_ok else "FAILED"

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height  # top-down
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 24
    bmi.bmiHeader.biCompression = 0
    row_stride = ((width * 3 + 3) // 4) * 4
    buf_size = row_stride * height
    buf = (ctypes.c_char * buf_size)()
    got = gdi32.GetDIBits(hdc_mem, hbmp, 0, height, buf, ctypes.byref(bmi), 0)
    gdi32.SelectObject(hdc_mem, prev)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(hwnd, hdc_win)
    if not got or capture_method == "FAILED":
        return CaptureResult(
            ok=False,
            path=None,
            meta=meta,
            error="GetDIBits_failed" if not got else "blit_failed",
            capture_method="FAILED",
            capture_started_monotonic=started,
            capture_finished_monotonic=clock(),
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image
    except ImportError:
        # Write a minimal BMP without Pillow so offline tests can still assert path.
        _write_bmp24(path, width, height, bytes(buf), row_stride)
        img_meta = _file_image_meta(path)
        finished = clock()
        return CaptureResult(
            ok=True,
            path=path,
            meta=meta,
            capture_method=capture_method,
            capture_started_monotonic=started,
            capture_finished_monotonic=finished,
            png_sha256=img_meta["png_sha256"],
            png_width=img_meta["png_width"] or width,
            png_height=img_meta["png_height"] or height,
            png_bytes=img_meta["png_bytes"],
        )

    img = Image.frombuffer("RGB", (width, height), bytes(buf), "raw", "BGR", row_stride, 1)
    img.save(path, format="PNG")
    img_meta = _file_image_meta(path)
    finished = clock()
    return CaptureResult(
        ok=True,
        path=path,
        meta=meta,
        capture_method=capture_method,
        capture_started_monotonic=started,
        capture_finished_monotonic=finished,
        png_sha256=img_meta["png_sha256"],
        png_width=img_meta["png_width"],
        png_height=img_meta["png_height"],
        png_bytes=img_meta["png_bytes"],
    )


def _write_bmp24(path: Path, width: int, height: int, pixels: bytes, stride: int) -> None:
    import struct

    pixel_size = stride * height
    header_size = 14 + 40
    with path.open("wb") as fh:
        fh.write(b"BM")
        fh.write(struct.pack("<IHHI", header_size + pixel_size, 0, 0, header_size))
        fh.write(
            struct.pack(
                "<IIIHHIIIIII",
                40,
                width,
                height,
                1,
                24,
                0,
                pixel_size,
                0,
                0,
                0,
                0,
            )
        )
        # BMP is bottom-up; reverse rows.
        for y in range(height - 1, -1, -1):
            fh.write(pixels[y * stride : (y + 1) * stride])


def classify_visible_state(
    *,
    capture_ok: bool,
    windows: list[dict[str, Any]] | None,
    program_state: str | None,
) -> str:
    if not capture_ok:
        return "CAPTURE_FAILED"
    prog = (program_state or "").lower()
    if "load" in prog or "save" in prog or "mapinitializing" in prog:
        return "LOADING_OR_SAVING"
    if "entry" in prog or "gameover" in prog:
        return "GAME_OVER"
    rows = windows or []
    force = any(isinstance(w, dict) and w.get("force_pause") for w in rows)
    if force or any(
        isinstance(w, dict) and str(w.get("type") or w.get("window_type") or "").lower()
        not in {"", "maintabwindow", "inspectpane"}
        for w in rows
    ):
        # Cheap signal only — not OCR. Prefer POPUP when force_pause present.
        if force:
            return "POPUP_VISIBLE"
    if rows is not None:
        return "MAP_VISIBLE_NO_POPUP" if not force else "POPUP_VISIBLE"
    return "UNKNOWN"


def dialog_source_from_windows(windows: list[dict[str, Any]] | None) -> str:
    if windows is None:
        return "UNKNOWN"
    if windows:
        return "RIMAPI"
    return "NONE"


def window_type_summary(windows: list[dict[str, Any]] | None) -> list[str]:
    rows: list[str] = []
    for item in windows or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("type") or item.get("window_type") or "")
        if label:
            rows.append(label)
    return rows


def classify_machine_state(
    *,
    capture_ok: bool,
    capture_method: str | None,
    window_iconic: bool | None,
    window_offscreen: bool | None,
    png_width: int | None,
    png_height: int | None,
    png_bytes: int | None,
    program_state: str | None,
    living_colonists: int | None,
    windows: list[dict[str, Any]] | None,
) -> tuple[str, str]:
    """API/HWND machine_class + VISUAL_CONFIDENCE. Never mints VISIBLE_*."""
    dims_weak = False
    if png_width is not None and png_height is not None:
        dims_weak = png_width < 100 or png_height < 100
    # File size is secondary after IsIconic / off-screen.
    tiny_file = png_bytes is not None and png_bytes < 8_000
    weak = (
        (not capture_ok)
        or (capture_method == "FAILED")
        or (window_iconic is True)
        or (window_offscreen is True)
        or dims_weak
        or tiny_file
    )
    confidence = "WEAK" if weak else "OK"
    if weak and (
        not capture_ok
        or capture_method == "FAILED"
        or window_iconic is True
        or window_offscreen is True
    ):
        return "WINDOW_NOT_CAPTURABLE", confidence

    prog = (program_state or "").lower()
    if "entry" in prog or "gameover" in prog:
        return "API_GAME_OVER_SIGNAL", confidence
    if living_colonists is not None and living_colonists == 0:
        return "ZERO_LIVING_COLONISTS", confidence
    rows = windows or []
    force = any(isinstance(w, dict) and w.get("force_pause") for w in rows)
    if force:
        return "RIMAPI_FORCE_PAUSE_WINDOW", confidence
    if "playing" in prog and not force and (living_colonists is None or living_colonists > 0):
        return "API_PLAYING_NO_FORCE_PAUSE", confidence
    return "UNKNOWN_MACHINE_STATE", confidence


def resolve_unity_player_logs() -> dict[str, Path | None]:
    """Unity volatile logs live under Ludeon LocalLow — not isolated Saves."""
    base = USER_LUDEON_CONFIG
    player = base / "Player.log"
    prev = base / "Player-prev.log"
    return {
        "Player.log": player if player.is_file() else None,
        "Player-prev.log": prev if prev.is_file() else None,
    }


def _tail_text(path: Path | None, *, max_bytes: int = 12_000) -> str:
    if path is None or not path.is_file():
        return f"<missing:{path}>\n" if path is not None else "<missing>\n"
    try:
        data = path.read_bytes()
        if len(data) > max_bytes:
            data = data[-max_bytes:]
        return data.decode("utf-8", errors="replace")
    except OSError as exc:
        return f"<read_error:{exc}>\n"


def write_stall_log_tail(
    dest: Path,
    *,
    controller_log: Path | None = None,
) -> dict[str, Any]:
    """Read-only Player.log / Player-prev.log + short controller slice. Soft-fail."""
    unity = resolve_unity_player_logs()
    ctrl = controller_log or Path("runtime/logs/rimplayer.log")
    chunks = [
        "=== Player.log (Unity volatile; soft-fail if missing) ===\n",
        _tail_text(unity["Player.log"]),
        "\n=== Player-prev.log ===\n",
        _tail_text(unity["Player-prev.log"]),
        "\n=== controller rimplayer.log ===\n",
        _tail_text(ctrl if ctrl.is_file() else None),
    ]
    dest.write_text("".join(chunks), encoding="utf-8")
    return {
        "player_log_found": unity["Player.log"] is not None,
        "player_prev_found": unity["Player-prev.log"] is not None,
        "controller_log_found": ctrl.is_file(),
        "player_log_path": str(unity["Player.log"]) if unity["Player.log"] else None,
        "player_prev_path": str(unity["Player-prev.log"]) if unity["Player-prev.log"] else None,
    }


async def capture_forensic_sequence(
    out_dir: Path,
    *,
    progress_origin_monotonic: float,
    global_deadline_monotonic: float,
    monotonic_clock: Callable[[], float],
    snapshot_fn: Callable[[], Awaitable[dict[str, Any]]],
    capture_fn: Callable[[Path], CaptureResult] | None = None,
    sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    offsets: tuple[int, ...] = FORENSIC_OFFSETS_S,
    snapshot_timeout_s: float = FORENSIC_SNAPSHOT_TIMEOUT_S,
) -> dict[str, Any]:
    """Deadline-bounded absolute-offset frame sequence. Never resets/extends T0.

    Offsets are absolute from sequence_start (T+0/+2/+5/+10), not cumulative sleeps.
    T+10 aliases as pre_recovery. Truncates with FORENSIC_SEQUENCE_TRUNCATED_DEADLINE
    when remaining budget cannot cover the next offset/frame.
    """
    # progress_origin_monotonic is accepted for shared-T0 contract; never rebound here.
    origin = progress_origin_monotonic
    grab = capture_fn or capture_rimworld_window
    sleeper = sleep_fn or asyncio.sleep
    out_dir.mkdir(parents=True, exist_ok=True)
    sequence_start = monotonic_clock()
    truncated = False
    frames: list[dict[str, Any]] = []

    for offset in offsets:
        now = monotonic_clock()
        remaining = global_deadline_monotonic - now
        target = sequence_start + float(offset)
        if remaining < FORENSIC_MIN_FRAME_BUDGET_S or now >= global_deadline_monotonic:
            truncated = True
            break
        if target >= global_deadline_monotonic:
            truncated = True
            break
        # Wait until absolute offset without overrunning deadline.
        while monotonic_clock() < target:
            now = monotonic_clock()
            if now >= global_deadline_monotonic:
                truncated = True
                break
            wait = min(0.05, target - now, global_deadline_monotonic - now)
            if wait <= 0:
                break
            await sleeper(wait)
        if truncated:
            break
        if monotonic_clock() >= global_deadline_monotonic:
            truncated = True
            break

        filename = FORENSIC_STAGE_FILES.get(int(offset), f"seq_t{offset}.png")
        png_path = out_dir / filename
        capture_started = monotonic_clock()
        capture = grab(png_path)
        capture_finished = monotonic_clock()
        if capture.capture_started_monotonic is not None:
            capture_started = capture.capture_started_monotonic
        if capture.capture_finished_monotonic is not None:
            capture_finished = capture.capture_finished_monotonic

        snapshot_started = monotonic_clock()
        snap_budget = min(
            snapshot_timeout_s,
            max(0.05, global_deadline_monotonic - snapshot_started),
        )
        snapshot: dict[str, Any] = {}
        snapshot_error: str | None = None
        try:
            snapshot = await asyncio.wait_for(snapshot_fn(), timeout=snap_budget)
        except TimeoutError:
            snapshot_error = f"snapshot_timeout_{snap_budget:.2f}s"
        except Exception as exc:  # noqa: BLE001
            snapshot_error = f"{type(exc).__name__}:{exc}"
        snapshot_finished = monotonic_clock()
        if snapshot_error:
            snapshot = {"snapshot_error": snapshot_error}

        skew_ms = abs(capture_finished - snapshot_finished) * 1000.0
        # Prefer capture-vs-snapshot midpoints when both present.
        if capture_started is not None and snapshot_started is not None:
            cap_mid = (capture_started + capture_finished) / 2.0
            snap_mid = (snapshot_started + snapshot_finished) / 2.0
            skew_ms = abs(cap_mid - snap_mid) * 1000.0

        img_meta: dict[str, Any] = {
            "png_sha256": capture.png_sha256,
            "png_width": capture.png_width,
            "png_height": capture.png_height,
            "png_bytes": capture.png_bytes,
        }
        if capture.ok and capture.path is not None and capture.png_sha256 is None:
            img_meta = _file_image_meta(capture.path)

        hwnd_state = {
            "window_iconic": capture.meta.is_iconic,
            "window_foreground": capture.meta.is_foreground,
            "window_offscreen": (
                int(capture.meta.rect.get("left", 0)) <= -30000
                if capture.meta.rect is not None
                else None
            ),
            "hwnd": capture.meta.hwnd,
            "rect": capture.meta.rect,
        }
        living = snapshot.get("living_colonists")
        living_i = int(living) if isinstance(living, int) else None
        windows = snapshot.get("windows")
        win_list = windows if isinstance(windows, list) else None
        machine_class, confidence = classify_machine_state(
            capture_ok=capture.ok,
            capture_method=capture.capture_method,
            window_iconic=hwnd_state["window_iconic"]
            if isinstance(hwnd_state["window_iconic"], bool)
            else None,
            window_offscreen=hwnd_state["window_offscreen"]
            if isinstance(hwnd_state["window_offscreen"], bool)
            else None,
            png_width=img_meta.get("png_width")
            if isinstance(img_meta.get("png_width"), int)
            else None,
            png_height=img_meta.get("png_height")
            if isinstance(img_meta.get("png_height"), int)
            else None,
            png_bytes=img_meta.get("png_bytes")
            if isinstance(img_meta.get("png_bytes"), int)
            else None,
            program_state=str(snapshot.get("program_state") or "") or None,
            living_colonists=living_i,
            windows=win_list,
        )
        assert machine_class in MACHINE_CLASSES
        assert "VISIBLE_" not in machine_class

        frame: dict[str, Any] = {
            "offset_s": offset,
            "filename": filename,
            "alias": "pre_recovery" if int(offset) == 10 else None,
            "capture_ok": capture.ok,
            "capture_error": capture.error,
            "capture_method": capture.capture_method,
            "capture_started_monotonic": capture_started,
            "capture_finished_monotonic": capture_finished,
            "snapshot_started_monotonic": snapshot_started,
            "snapshot_finished_monotonic": snapshot_finished,
            "capture_snapshot_skew_ms": skew_ms,
            "VISUAL_CONFIDENCE": confidence,
            "machine_class": machine_class,
            "visual_class": VISUAL_CLASS_PENDING,
            "IMAGE_ANALYSIS_PERFORMED": False,
            "snapshot_error": snapshot_error,
            "program_state": snapshot.get("program_state"),
            "living_colonists": living_i,
            "pause_owner": snapshot.get("pause_owner"),
            "window_types": window_type_summary(win_list),
            **hwnd_state,
            **img_meta,
        }
        sidecar_path = out_dir / f"{filename}.json"
        sidecar_path.write_text(
            json.dumps(frame, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        frames.append(frame)
        if monotonic_clock() >= global_deadline_monotonic:
            # Finished this frame but no budget left for further offsets.
            if offset != offsets[-1]:
                truncated = True
            break

    sequence: dict[str, Any] = {
        "progress_origin_monotonic": origin,
        "sequence_start_monotonic": sequence_start,
        "global_deadline_monotonic": global_deadline_monotonic,
        "offsets_requested_s": list(offsets),
        "FORENSIC_SEQUENCE_TRUNCATED_DEADLINE": truncated,
        "IMAGE_ANALYSIS_PERFORMED": False,
        "visual_class": VISUAL_CLASS_PENDING,
        "pre_recovery_frame": "seq_t10.png",
        "frames": frames,
        "machine_class": frames[-1]["machine_class"] if frames else "UNKNOWN_MACHINE_STATE",
        "VISUAL_CONFIDENCE": frames[-1]["VISUAL_CONFIDENCE"] if frames else "WEAK",
    }
    (out_dir / "VISUAL_SEQUENCE.json").write_text(
        json.dumps(sequence, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return sequence


class StallIncidentRecorder:
    """Create and append stall_incidents bundles around existing bounded recovery."""

    def __init__(
        self,
        root: Path,
        *,
        capture_fn: Callable[[Path], CaptureResult] | None = None,
    ) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.capture_fn = capture_fn or capture_rimworld_window
        self.active: StallIncidentBundle | None = None
        self.last_visual_failed: bool = False
        self.last_incident_dir: Path | None = None

    def begin(
        self,
        *,
        run_id: str | None,
        tick_before: int,
        pause: bool | None,
        speed: int | None,
        lifecycle_state: str | None,
        transport_health: dict[str, Any] | None,
        last_action_id: str | None,
        last_verified_action_id: str | None,
        latest_council_cycle: str | None,
        latest_needle_decision: str | None,
        latest_reflex_id: str | None,
        windows: list[dict[str, Any]] | None,
        program_state: str | None,
        dialog_source: str | None = None,
        detector_timing: dict[str, Any] | None = None,
        run_in_background: bool | str | None = None,
        window_iconic: bool | None = None,
        window_foreground: bool | None = None,
        living_colonists: int | None = None,
        pause_owner: str | None = None,
        window_types: list[str] | None = None,
    ) -> StallIncidentBundle:
        if self.active is not None and self.active.tick_before == tick_before:
            return self.active
        incident_id = f"stall_{tick_before}_{uuid.uuid4().hex[:10]}"
        bundle = StallIncidentBundle(
            incident_id=incident_id,
            root=self.root,
            run_id=run_id,
            tick_before=tick_before,
            first_seen_utc=_now_utc(),
            capture_fn=self.capture_fn,
        )
        bundle.dir.mkdir(parents=True, exist_ok=True)
        capture = self.capture_fn(bundle.dir / STAGE_FILES["detected"])
        if not capture.ok:
            self.last_visual_failed = True
            bundle.visual_failed = True
        else:
            bundle.stages_captured.append("detected")
        src = dialog_source or dialog_source_from_windows(windows)
        if src not in DIALOG_SOURCES:
            src = "UNKNOWN"
        visible = classify_visible_state(
            capture_ok=capture.ok,
            windows=windows,
            program_state=program_state,
        )
        if visible not in VISIBLE_STATES:
            visible = "UNKNOWN"
        meta = capture.meta
        iconic = window_iconic
        if iconic is None:
            iconic = meta.is_iconic
        if iconic is None and meta.rect is not None:
            # Secondary: minimized windows sit near (-32000, -32000).
            iconic = int(meta.rect.get("left", 0)) <= -30000
        foreground = (
            window_foreground if window_foreground is not None else meta.is_foreground
        )
        bg = run_in_background
        if bg is None:
            if iconic is True:
                bg = True
            elif iconic is False and foreground is True:
                bg = False
            else:
                bg = "UNKNOWN"
        incident: dict[str, Any] = {
            "incident_id": incident_id,
            "run_id": run_id,
            "tick_before": tick_before,
            "first_seen_utc": bundle.first_seen_utc,
            "pause": pause,
            "speed": speed,
            "lifecycle_state": lifecycle_state,
            "transport_health": transport_health or {},
            "rimworld_pid": meta.pid,
            "hwnd": meta.hwnd,
            "window_title": meta.title,
            "window_rect": meta.rect,
            "last_action_id": last_action_id,
            "last_verified_action_id": last_verified_action_id,
            "latest_council_cycle": latest_council_cycle,
            "latest_needle_decision": latest_needle_decision,
            "latest_reflex_id": latest_reflex_id,
            "dialog_source": src,
            "visible_state": visible,
            "capture_error": capture.error,
            "capture_method": capture.capture_method,
            "stage_files": dict(STAGE_FILES),
            "run_in_background": bg,
            "window_iconic": iconic,
            "window_foreground": foreground,
            "living_colonists": living_colonists,
            "pause_owner": pause_owner,
            "window_types": list(window_types or window_type_summary(windows)),
        }
        if detector_timing:
            for key, value in detector_timing.items():
                if value is not None or key.startswith("DETECTOR"):
                    incident[key] = value
        bundle.incident = incident
        (bundle.dir / "INCIDENT.json").write_text(
            json.dumps(incident, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self.active = bundle
        self.last_incident_dir = bundle.dir
        log.info(
            "stall_incident_begin id=%s tick=%s visible=%s capture_ok=%s",
            incident_id,
            tick_before,
            visible,
            capture.ok,
        )
        return bundle

    def capture_stage(self, stage: str) -> CaptureResult | None:
        bundle = self.active
        if bundle is None:
            return None
        filename = STAGE_FILES.get(stage)
        if filename is None:
            return None
        capture = (bundle.capture_fn or self.capture_fn)(bundle.dir / filename)
        if capture.ok:
            bundle.stages_captured.append(stage)
        else:
            bundle.visual_failed = True
            self.last_visual_failed = True
        return capture

    def capture_soft(self, soft_no_progress: int) -> None:
        # soft_no_progress is 1..3 after increment.
        key = {1: "after_soft_1", 2: "after_soft_2", 3: "after_soft_3"}.get(soft_no_progress)
        if key:
            self.capture_stage(key)

    def finish(
        self,
        *,
        tick_after: int,
        recovered: bool,
        reason: str | None = None,
        last_progress_to_resolution_ms: float | None = None,
        detector_bound_violated: bool | None = None,
        extra_incident: dict[str, Any] | None = None,
    ) -> Path | None:
        bundle = self.active
        if bundle is None:
            return None
        if last_progress_to_resolution_ms is not None:
            bundle.incident["last_progress_to_resolution_ms"] = last_progress_to_resolution_ms
        if detector_bound_violated is not None:
            bundle.incident["DETECTOR_BOUND_VIOLATED"] = detector_bound_violated
        if extra_incident:
            for key, value in extra_incident.items():
                if value is not None:
                    bundle.incident[key] = value
            (bundle.dir / "INCIDENT.json").write_text(
                json.dumps(bundle.incident, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        elif detector_bound_violated is not None:
            (bundle.dir / "INCIDENT.json").write_text(
                json.dumps(bundle.incident, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        result = {
            "incident_id": bundle.incident_id,
            "tick_before": bundle.tick_before,
            "tick_after": tick_after,
            "recovered": recovered,
            "verified_progress": tick_after > bundle.tick_before,
            "reason": reason,
            "stages_captured": list(bundle.stages_captured),
            "STALL_VISUAL_EVIDENCE": (
                "FAILED" if bundle.visual_failed else "OK"
            ),
            "finished_utc": _now_utc(),
            "visible_state": bundle.incident.get("visible_state"),
            "last_progress_to_resolution_ms": last_progress_to_resolution_ms,
            "DETECTOR_BOUND_VIOLATED": detector_bound_violated,
        }
        if extra_incident:
            for key in (
                "subreason",
                "deadline_stage",
                "deadline_slip_ms",
                "DEADLINE_MUTATION_OUTCOME",
            ):
                if key in extra_incident:
                    result[key] = extra_incident[key]
        (bundle.dir / "RESULT.json").write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self.last_incident_dir = bundle.dir
        if bundle.visual_failed:
            self.last_visual_failed = True
        self.active = None
        return bundle.dir
