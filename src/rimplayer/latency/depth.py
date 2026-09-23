"""Parent process for the Needle 20-layer vs 16-layer benchmark.

Writes cases once, runs one child per weights file, then pairs outputs.
Does not call RIMAPI and does not replace production weights.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings
from rimplayer.latency.depth_cases import build_depth_cases, read_cases, write_cases
from rimplayer.latency.depth_compare import (
    is_potential_regression,
    pair_outputs,
    select_quality_sample,
    summarize_depth,
)
from rimplayer.latency.depth_models import (
    command_help,
    inspect_cact,
    layer_build_argv,
    needle_executable,
    quantization_matches,
    sha256_file,
    slice_cact_to_depth,
)
from rimplayer.latency.depth_report import render_quality, render_regressions, render_report, terminal_summary
from rimplayer.latency.runner import _environment
from rimplayer.planner.needle import OPERATIONAL_MAX_NEW_TOKENS

_KNOWN_20L_SHA256 = "c9d915eca282ed42d1a09b143b592adb4cc6744ffe2d294adf5cfc5548170c38"
_LOW_RAM_MB = 3072.0


def run_needle_depth_benchmark(
    settings: Settings,
    *,
    layers: list[int],
    cases: int,
    warmup: int,
    seed: int,
    dump_quality: bool = True,
    realistic_repeats: int = 1,
) -> int:
    requested = _ordered_layers(layers)
    unknown = [item for item in requested if item not in {20, 16}]
    if unknown:
        print("needle-depth supports layers 20 and 16 only", flush=True)
        return 2
    _warn_ram(settings)
    models_dir = settings.runtime_dir / "models"
    prepared, error = _prepare_weights(models_dir, requested)
    if error:
        print(error, flush=True)
        return 2
    started = datetime.now(UTC)
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    out_dir = (settings.artifacts_dir / "latency" / "needle3_20v16" / stamp).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    dataset = build_depth_cases(cases, seed, realistic_repeats=realistic_repeats)
    cases_path = out_dir / "cases.jsonl"
    write_cases(cases_path, dataset)
    environment = _environment(settings)
    environment["ram_warning"] = _ram_low(environment.get("ram_available_mb"))
    weights_info = {str(layer): _weight_record(path) for layer, path in prepared.items()}
    config = {
        "layers": requested,
        "cases": cases,
        "realistic_repeats": realistic_repeats,
        "canonical_cases": sum(1 for item in dataset if item["category"] == "CANONICAL"),
        "measured_per_model": len(dataset),
        "warmup": warmup,
        "seed": seed,
        "max_new_tokens": OPERATIONAL_MAX_NEW_TOKENS,
        "dump_quality": dump_quality,
        "concurrency": 1,
        "hot_swap": False,
        "production_weights_switched": False,
        "weights_20l_is_production_archive": True,
        "started_utc": started.isoformat(),
        "quantization": _quantization_label(weights_info),
        "build_command_16l": (weights_info.get("16") or {}).get("build_command"),
    }
    _write_json(out_dir / "config.json", config)
    _write_json(out_dir / "environment.json", _round(environment))
    for layer in requested:
        csv_name = f"raw_{layer}L.csv"
        outputs_name = f"outputs_{layer}L.jsonl"
        code = _spawn_worker(
            cases_path=cases_path,
            weights=prepared[layer],
            layers=layer,
            warmup=warmup,
            seed=seed,
            csv_path=out_dir / csv_name,
            outputs_path=out_dir / outputs_name,
            generation=int(settings.needle_generation),
        )
        if code != 0:
            print(f"needle-depth worker failed layers={layer} exit={code}", flush=True)
            return code
    rows_20 = _read_jsonl(out_dir / "outputs_20L.jsonl")
    rows_16 = _read_jsonl(out_dir / "outputs_16L.jsonl")
    paired = pair_outputs(dataset, rows_20, rows_16)
    _write_jsonl(out_dir / "paired_outputs.jsonl", paired)
    summary = summarize_depth(dataset, rows_20, rows_16, paired)
    summary["warmup"] = warmup
    summary["seed"] = seed
    summary["max_new_tokens"] = OPERATIONAL_MAX_NEW_TOKENS
    summary["environment"] = environment
    summary["quantization"] = config["quantization"]
    summary["weights_20l"] = weights_info.get("20")
    summary["weights_16l"] = weights_info.get("16")
    quality_path = out_dir / "QUALITY_COMPARISON.md"
    regression_path = out_dir / "POTENTIAL_16L_REGRESSIONS.md"
    summary["quality_path"] = str(quality_path) if dump_quality else ""
    summary["regression_path"] = str(regression_path) if dump_quality else ""
    _write_json(out_dir / "summary.json", _round(summary))
    (out_dir / "REPORT.md").write_text(render_report(summary), encoding="utf-8")
    if dump_quality:
        sample = select_quality_sample(dataset, paired)
        (quality_path).write_text(render_quality(dataset, paired, sample), encoding="utf-8")
        flagged = [str(row["case_id"]) for row in paired if _flagged(dataset, row)]
        regression_path.write_text(render_regressions(dataset, paired, flagged), encoding="utf-8")
    print(terminal_summary(summary), flush=True)
    print(f"wrote {out_dir}", flush=True)
    return 0


def _prepare_weights(models_dir: Path, layers: list[int]) -> tuple[dict[int, Path], str | None]:
    prepared: dict[int, Path] = {}
    production = models_dir / "needle3.cact"
    if 20 in layers:
        if not production.is_file():
            return {}, f"production 20L weights missing: {production}"
        try:
            inspected = inspect_cact(production)
        except ValueError as exc:
            return {}, str(exc)
        if int(inspected["layers"]) != 20:
            return {}, f"production archive is {inspected['layers']} layers, expected 20: {production}"
        prepared[20] = production
    if 16 in layers:
        target = models_dir / "needle3_16L.cact"
        ready, error = _ensure_16l(models_dir, target, prepared.get(20))
        if error:
            return {}, error
        prepared[16] = ready
    return prepared, None


def _ensure_16l(models_dir: Path, target: Path, production: Path | None) -> tuple[Path, str | None]:
    reference = None
    if production is not None and production.is_file():
        reference = inspect_cact(production)
    if target.is_file():
        try:
            inspected = inspect_cact(target)
        except ValueError as exc:
            return target, str(exc)
        if int(inspected["layers"]) != 16:
            return target, f"{target} is {inspected['layers']} layers, expected 16"
        if reference is not None and not quantization_matches(reference, inspected):
            return target, (
                f"{target} CQ bits {inspected['cq_bits']} do not match production {reference['cq_bits']}. "
                "Refusing a 2-bit vs 4-bit comparison. The file was left in place."
            )
        if not _LAST_16L_BUILD_COMMAND[0]:
            _LAST_16L_BUILD_COMMAND[0] = (
                f"ladder-slice {production} --layers 16 --out {target} "
                "(preserve production CQ bit widths; existing archive reused)"
            )
        return target, None
    if production is None or not production.is_file():
        return target, "production 20L weights missing; cannot build needle3_16L.cact"
    executable = needle_executable()
    help_text = command_help(executable, "build") if executable is not None else ""
    argv = (
        layer_build_argv(executable, models_dir / "needle3.safetensors", 16, target, help_text)
        if executable is not None
        else None
    )
    build_command = ""
    if argv is not None:
        checkpoint = models_dir / "needle3.safetensors"
        if not _safetensors_ok(checkpoint):
            download_help = command_help(executable, "download") if executable is not None else ""
            if "needle3.safetensors" not in download_help or "--out" not in download_help:
                return target, f"needle download --help does not document needle3.safetensors --out:\n{download_help}"
            print(f"downloading needle3.safetensors into {models_dir}", flush=True)
            completed = subprocess.run(
                [str(executable), "download", "needle3.safetensors", "--out", str(models_dir)],
                check=False,
            )
            if completed.returncode != 0 or not _safetensors_ok(checkpoint):
                return target, f"needle download needle3.safetensors failed exit={completed.returncode}"
        print("building 16-layer archive via needle build --bits 2", flush=True)
        print(" ".join(argv), flush=True)
        completed = subprocess.run(argv, check=False)
        if completed.returncode != 0 or not target.is_file():
            return target, f"needle build failed exit={completed.returncode}"
        build_command = " ".join(argv)
    else:
        # Local needle build re-quantises to 4-bit when --bits is absent. Slice the
        # production CQ archive so 20L and 16L share the same bit-width set.
        print("needle build lacks --bits; ladder-slicing production archive to 16L", flush=True)
        try:
            meta = slice_cact_to_depth(production, target, 16)
        except ValueError as exc:
            return target, str(exc)
        build_command = str(meta.get("build_command") or "")
        print(build_command, flush=True)
    if not target.is_file():
        return target, f"16L archive missing after build: {target}"
    inspected = inspect_cact(target)
    if int(inspected["layers"]) != 16:
        return target, f"built archive has {inspected['layers']} layers"
    if reference is not None and not quantization_matches(reference, inspected):
        return target, (
            f"built archive CQ bits {inspected['cq_bits']} do not match production {reference['cq_bits']}"
        )
    _LAST_16L_BUILD_COMMAND[0] = build_command
    return target, None


_LAST_16L_BUILD_COMMAND: list[str] = [""]


def _safetensors_ok(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size <= 8:
        return False
    with path.open("rb") as handle:
        header = handle.read(8)
    if len(header) != 8:
        return False
    length = int.from_bytes(header, "little")
    return 0 < length < path.stat().st_size


def _spawn_worker(
    *,
    cases_path: Path,
    weights: Path,
    layers: int,
    warmup: int,
    seed: int,
    csv_path: Path,
    outputs_path: Path,
    generation: int,
) -> int:
    env = os.environ.copy()
    env["DO_NOT_TRACK"] = "1"
    env["NEEDLE_TELEMETRY"] = "0"
    command = [
        sys.executable,
        "-u",
        "-m",
        "rimplayer.latency.depth_worker",
        "--cases",
        str(cases_path),
        "--weights",
        str(weights),
        "--layers",
        str(layers),
        "--warmup",
        str(warmup),
        "--seed",
        str(seed),
        "--csv",
        str(csv_path),
        "--outputs",
        str(outputs_path),
        "--generation",
        str(generation),
    ]
    completed = subprocess.run(command, env=env, check=False)
    return int(completed.returncode)


def _weight_record(path: Path) -> dict[str, Any]:
    inspected = inspect_cact(path)
    digest = sha256_file(path)
    record = {
        "path": str(path),
        "size": path.stat().st_size,
        "sha256": digest,
        "layers": inspected["layers"],
        "cq_bits": inspected["cq_bits"],
        "cq_bit_counts": inspected["cq_bit_counts"],
        "kv_bits": inspected["kv_bits"],
        "matches_recorded_20l_sha256": digest == _KNOWN_20L_SHA256,
    }
    if int(inspected["layers"]) == 16 and _LAST_16L_BUILD_COMMAND[0]:
        record["build_command"] = _LAST_16L_BUILD_COMMAND[0]
        record["cactus_needle_version"] = _cactus_needle_version()
    return record


def _cactus_needle_version() -> str:
    try:
        from importlib.metadata import version

        return version("cactus-needle")
    except Exception:
        return "unknown"


def _quantization_label(weights_info: dict[str, Any]) -> str:
    record = weights_info.get("20") or weights_info.get("16") or {}
    return f"CQ bit counts {record.get('cq_bit_counts')} (production archive bit set {record.get('cq_bits')})"


def _ordered_layers(layers: list[int]) -> list[int]:
    unique: list[int] = []
    for item in layers:
        if item not in unique:
            unique.append(item)
    preferred: list[int] = [layer for layer in (20, 16) if layer in unique]
    preferred.extend(layer for layer in unique if layer not in preferred)
    return preferred


def _flagged(cases: list[dict[str, Any]], paired: dict[str, Any]) -> bool:
    case = next((item for item in cases if item["case_id"] == paired["case_id"]), None)
    if case is None:
        return False
    return is_potential_regression(case, paired)


def _warn_ram(settings: Settings) -> None:
    environment = _environment(settings)
    if _ram_low(environment.get("ram_available_mb")):
        available = environment.get("ram_available_mb")
        print(f"warning: available RAM {available} MB is under {_LOW_RAM_MB:.0f} MB", flush=True)


def _ram_low(available: object) -> bool:
    if isinstance(available, bool) or not isinstance(available, (int, float)):
        return False
    return float(available) < _LOW_RAM_MB


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return read_cases(path)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    lines = [json.dumps(row, ensure_ascii=False, default=str) for row in rows]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def _round(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {key: _round(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_round(item) for item in value]
    return value
