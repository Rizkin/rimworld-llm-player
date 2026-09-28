"""Part B write probes on a loaded disposable save (not in dialog state).

Existing allowlisted intents only, all through ActionExecutor: set_work_priority, set_research /
stop_research, set_forbidden, set_draft. Each: before readback -> change -> readbacks -> restore ->
restore readbacks. <=2 attempts per step. No new routes.
Usage: write_probe.py --save NAME
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import probe_lib as L  # noqa: E402

SOURCE = "write_probe_qualification"
MAX_ATTEMPTS = 2
READBACK_DELAYS = (1.0, 3.0)


def desk_state() -> dict[str, Any]:
    """Whether desk input could reach RimWorld: window foreground/minimized + system idle time."""
    from idle_probe import idle_seconds
    from rimplayer.stall_incident import find_rimworld_window_meta

    meta = find_rimworld_window_meta()
    return {"utc": C.utc(), "idle_s": round(idle_seconds(), 3), "rw_foreground": meta.is_foreground,
            "rw_iconic": meta.is_iconic}


def _find_keys(obj: Any, needle: str, path: str = "") -> list[tuple[str, Any]]:
    hits: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}" if path else str(k)
            if needle in str(k).lower():
                hits.append((p, v))
            hits.extend(_find_keys(v, needle, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(_find_keys(v, needle, f"{path}[{i}]"))
    return hits


class Probe:
    def __init__(self, s: L.Session) -> None:
        self.s = s

    async def step(self, name: str, *, kind: str, args: dict[str, Any], read, want, target_pawn_ids=None,
                   max_attempts: int = MAX_ATTEMPTS) -> dict[str, Any]:
        """Send kind/args up to max_attempts times; after each, read back until want(value) or delays exhausted."""
        attempts = []
        for attempt in range(1, max_attempts + 1):
            desk_before = desk_state()
            m = await self.s.execute(source=SOURCE, kind=kind, args=args, key=f"{name}-{attempt}",
                                     target_pawn_ids=target_pawn_ids)
            m["desk_before"] = desk_before
            reads = []
            ok = False
            for delay in READBACK_DELAYS:
                await asyncio.sleep(delay)
                value, raw_ok = await read()
                reads.append({"after_s": delay, "value": value, "read_ok": raw_ok, "utc": C.utc()})
                if raw_ok and want(value):
                    ok = True
                    break
            attempts.append({"attempt": attempt, "mutation": m, "readbacks": reads, "effect_seen": ok,
                             "desk_after": desk_state()})
            if ok:
                break
        last = attempts[-1]
        if last["effect_seen"]:
            cls = "VERIFIED_EFFECT"
        elif any(a["mutation"].get("api_error") for a in attempts):
            cls = "GAME_REJECTED"
        elif any(a["mutation"]["result"] == "REJECTED" for a in attempts):
            cls = "LOCAL_REJECTED"
        else:
            cls = "NO_EFFECT"
        L.log("write_step", name=name, classification=cls, attempts=len(attempts))
        return {"name": name, "classification": cls, "attempts": attempts,
                "rejected_any": any(a["mutation"]["result"] == "REJECTED" for a in attempts)}


async def detailed(s: L.Session, pawn_id: int) -> dict[str, Any] | None:
    r = await s.get("/api/v1/colonist/detailed", {"id": pawn_id})
    return r["data"] if isinstance(r["data"], dict) else None


async def work_priority_probe(s: L.Session, p: Probe, pawn_id: int) -> dict[str, Any]:
    d = await detailed(s, pawn_id)
    rows = ((d or {}).get("colonist_work_info") or {}).get("work_priorities") or []
    candidates = [r for r in rows if isinstance(r, dict) and not r.get("is_totally_disabled")]
    pref = [r for r in candidates if r.get("work_type") in {"Art", "Tailoring", "Smithing", "Crafting", "Research",
                                                             "Cleaning", "Hauling"}]
    row = (pref or candidates or [None])[0]
    if row is None:
        return {"classification": "SKIPPED", "reason": "no enabled work type", "rows": rows}
    work = str(row["work_type"])
    original = int(row["priority"])
    new = {0: 3, 1: 2, 2: 3, 3: 2, 4: 3}.get(original, 3)

    async def read() -> tuple[Any, bool]:
        dd = await detailed(s, pawn_id)
        for r in ((dd or {}).get("colonist_work_info") or {}).get("work_priorities") or []:
            if isinstance(r, dict) and r.get("work_type") == work:
                return int(r["priority"]), True
        return None, False

    change = await p.step("work_priority_change", kind="set_work_priority",
                          args={"body": {"id": pawn_id, "work": work, "priority": new}}, read=read,
                          want=lambda v: v == new, target_pawn_ids=[pawn_id])
    restore = await p.step("work_priority_restore", kind="set_work_priority",
                           args={"body": {"id": pawn_id, "work": work, "priority": original}}, read=read,
                           want=lambda v: v == original, target_pawn_ids=[pawn_id])
    return {"probe": "work_priority", "pawn_id": pawn_id, "work_type": work, "original": original, "target": new,
            "readback_route": "GET /api/v1/colonist/detailed?id -> colonist_work_info.work_priorities[work_type].priority",
            "all_rows_before": rows, "change": change, "restore": restore,
            "classification": change["classification"],
            "restore_verified": restore["classification"] == "VERIFIED_EFFECT"}


async def research_probe(s: L.Session, p: Probe) -> dict[str, Any]:
    prog = (await s.get("/api/v1/research/progress"))["data"] or {}
    original = str(prog.get("name") or "none")
    tree = (await s.get("/api/v1/research/tree"))["data"] or {}
    projects = [x for x in tree.get("projects") or [] if isinstance(x, dict)]
    cands = [x for x in projects if not x.get("is_finished") and x.get("can_start_now") and x.get("name") != original]
    cands.sort(key=lambda x: (x.get("research_points") or 0))
    if not cands:
        return {"probe": "research", "classification": "SKIPPED", "reason": "no startable unfinished project",
                "original": original}
    target = str(cands[0]["name"])

    async def read() -> tuple[Any, bool]:
        r = await s.get("/api/v1/research/progress")
        return ((r["data"] or {}).get("name") if isinstance(r["data"], dict) else None), r["ok"]

    change = await p.step("research_change", kind="set_research", args={"query": {"name": target}}, read=read,
                          want=lambda v: v == target)
    if original == "none":
        restore = await p.step("research_restore_stop", kind="stop_research", args={"body": {}}, read=read,
                               want=lambda v: v == "none")
    else:
        restore = await p.step("research_restore_target", kind="set_research", args={"query": {"name": original}},
                               read=read, want=lambda v: v == original)
    return {"probe": "research", "original": original, "target": target,
            "target_row": {k: cands[0].get(k) for k in ("name", "label", "research_points", "can_start_now",
                                                          "prerequisites", "tech_level")},
            "readback_route": "GET /api/v1/research/progress -> name",
            "change": change, "restore": restore, "classification": change["classification"],
            "restore_verified": restore["classification"] == "VERIFIED_EFFECT"}


async def forbid_probe(s: L.Session, p: Probe) -> dict[str, Any]:
    things = (await s.get("/api/v1/map/things", {"map_id": 0}))["data"] or []
    items = [t for t in things if isinstance(t, dict) and "Item" in (t.get("categories") or [])
             and t.get("is_forbidden") is False]
    chunks = [t for t in items if str(t.get("def_name", "")).startswith("Chunk")]
    pick = (chunks or items or [None])[0]
    if pick is None:
        return {"probe": "forbid", "classification": "SKIPPED", "reason": "no unforbidden item"}
    tid = int(pick["thing_id"])

    async def read() -> tuple[Any, bool]:
        r = await s.get("/api/v1/map/things", {"map_id": 0})
        for t in r["data"] or []:
            if isinstance(t, dict) and t.get("thing_id") == tid:
                return t.get("is_forbidden"), True
        return "THING_NOT_FOUND", r["ok"]

    change = await p.step("forbid_change", kind="set_forbidden",
                          args={"body": {"thing_ids": [tid], "map_id": 0, "forbidden": True}}, read=read,
                          want=lambda v: v is True)
    restore = await p.step("forbid_restore", kind="set_forbidden",
                           args={"body": {"thing_ids": [tid], "map_id": 0, "forbidden": False}}, read=read,
                           want=lambda v: v is False)
    return {"probe": "forbid", "thing": {k: pick.get(k) for k in ("thing_id", "def_name", "categories", "position",
                                                                   "stack_count", "is_forbidden")},
            "readback_route": "GET /api/v1/map/things?map_id=0 -> [thing_id].is_forbidden",
            "change": change, "restore": restore, "classification": change["classification"],
            "restore_verified": restore["classification"] == "VERIFIED_EFFECT"}


async def draft_probe(s: L.Session, p: Probe, pawn_id: int) -> dict[str, Any]:
    """No RIMAPI 1.10.0 read route exposes drafted state (Phase 1C read probe: 101 GET routes, no
    'draft' field outside learning concepts). Record the direct-readback gap plus current_job as
    indirect evidence; never claim VERIFIED_EFFECT from the indirect signal alone."""
    routes = [("/api/v1/colonist/detailed", {"id": pawn_id}), ("/api/v2/colonist/detailed", {"id": pawn_id}),
              ("/api/v1/colonists/detailed", {})]

    async def full() -> dict[str, Any]:
        out = {}
        for route, q in routes:
            r = await s.get(route, q)
            out[route] = r["data"]
        return out

    def job_of(snapshot: dict[str, Any]) -> Any:
        d = snapshot.get("/api/v1/colonist/detailed") or {}
        return ((d or {}).get("colonist_work_info") or {}).get("current_job")

    before = await full()

    async def read() -> tuple[Any, bool]:
        snap = await full()
        return {"current_job": job_of(snap), "draft_keys": [h for h in _find_keys(snap, "draft")][:10]}, True

    change = await p.step("draft_on", kind="set_draft", args={"body": {"pawn_id": pawn_id, "is_drafted": True}},
                          read=read, want=lambda v: False, target_pawn_ids=[pawn_id], max_attempts=1)
    await asyncio.sleep(3.0)
    drafted_snap = await full()
    restore = await p.step("draft_off", kind="set_draft", args={"body": {"pawn_id": pawn_id, "is_drafted": False}},
                           read=read, want=lambda v: False, target_pawn_ids=[pawn_id], max_attempts=1)
    await asyncio.sleep(3.0)
    after = await full()

    def cls(step: dict[str, Any]) -> str:
        if step["classification"] in {"GAME_REJECTED", "LOCAL_REJECTED"}:
            return step["classification"]
        return "SUBMITTED_UNVERIFIED"

    change["classification"] = cls(change)
    restore["classification"] = cls(restore)
    C.write_json(L.READBACKS / "write_draft_full_readbacks.json",
                 {"before": before, "while_drafted": drafted_snap, "after_undraft": after})
    return {"probe": "draft", "pawn_id": pawn_id,
            "direct_readback": "NONE (no drafted field in any RIMAPI 1.10.0 GET route)",
            "current_job": {"before": job_of(before), "while_drafted": job_of(drafted_snap),
                            "after_undraft": job_of(after)},
            "draft_keys_seen": {"before": _find_keys(before, "draft")[:10],
                                "while_drafted": _find_keys(drafted_snap, "draft")[:10],
                                "after_undraft": _find_keys(after, "draft")[:10]},
            "change": change, "restore": restore, "classification": change["classification"],
            "restore_verified": False}


async def main(ns: argparse.Namespace) -> int:
    s = L.Session(f"writeprobe-{C.STAMP.name}-{ns.save}")
    p = Probe(s)
    out: dict[str, Any] = {"save": ns.save, "started_utc": C.utc(), "source": SOURCE, "max_attempts": MAX_ATTEMPTS,
                           "probes": {}}
    try:
        L.log("write_probe_start", save=ns.save)
        out["before_snapshot"] = L.summarize(await s.snapshot(f"{ns.save}_write_00_before"))
        colonists = (await s.get("/api/v1/colonists"))["data"] or []
        pawn_id = None
        health = {}
        for c in colonists:
            d = await detailed(s, int(c["id"]))
            med = (d or {}).get("colonist_medical_info") or {}
            health[int(c["id"])] = {"is_downed": med.get("is_downed"), "is_dead": med.get("is_dead")}
            if pawn_id is None and med.get("is_downed") is False and med.get("is_dead") is False:
                pawn_id = int(c["id"])
        out["colonist_health"] = health
        out["pawn_id"] = pawn_id
        out["desk_at_start"] = desk_state()
        if pawn_id is None:
            raise RuntimeError("no healthy colonist for pawn probes")
        for name, coro in (("work_priority", work_priority_probe(s, p, pawn_id)), ("research", research_probe(s, p)),
                           ("forbid", forbid_probe(s, p)), ("draft", draft_probe(s, p, pawn_id))):
            try:
                out["probes"][name] = await coro
            except Exception as exc:  # noqa: BLE001
                import traceback

                out["probes"][name] = {"classification": "HARNESS_ERROR", "error": f"{type(exc).__name__}: {exc}",
                                       "traceback": traceback.format_exc()}
            C.write_json(C.STAMP / "work" / f"WRITE_PROBE_{ns.save}.json", out)
        out["after_snapshot"] = L.summarize(await s.snapshot(f"{ns.save}_write_99_after"))
    finally:
        out["mutations_sent_by_this_script"] = s.mutations
        out["finished_utc"] = C.utc()
        C.write_json(C.STAMP / "work" / f"WRITE_PROBE_{ns.save}.json", out)
        await s.close()
    print(json.dumps({k: {kk: v.get(kk) for kk in ("classification", "restore_verified", "current_job")}
                      for k, v in out["probes"].items()}, default=str))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", required=True)
    raise SystemExit(asyncio.run(main(ap.parse_args())))
