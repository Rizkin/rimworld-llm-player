# P50-01 Intelligence Runtime Report

**Lane:** P50-01 INTELLIGENCE-RUNTIME  
**Updated:** 2026-09-23T18:47:39.682483+00:00  
**Combat:** FROZEN (untouched)  
**Gate 9B / soak / survival-pack:** untouched

## Offline

- Result: `OFFLINE_PASS`
- Artifact: `artifacts/pre50/intelligence_runtime/OFFLINE_SELFCHECK.json`
- Focused tests: see Phase 2 offline gate / `P50_01_OFFLINE_REPORT.md`

## Live (Phase 3 step 1)

| Field | Value |
| --- | --- |
| result | `LIVE_PASS` |
| ok | `True` |
| isolation | BOT_DISPOSABLE_TEST=`True` |
| savedata | `D:\Rim_worldplayer\runtime\rimworld_data` |
| RIMAPI working | `http://localhost:8765` |
| configured | `http://localhost:8765` |
| game_tick | `233000` |
| map_id | `0` |
| population | `3` |
| mutations | **`0`** (must be 0) |
| intelligence_mutations | **`0`** |
| wall_seconds | `35.268` |
| store_path | `artifacts\pre50\intelligence_runtime\intelligence_runtime_live_20260923T184704Z.db` |
| gameloop_path | `IntelligenceRuntime hooks identical to loop.py SCR-P50-01` |
| block_reason | `None` |

### Connectivity probes

- `http://localhost:8765`: ok=True status=200 err=
- `http://127.0.0.1:8765`: ok=False status=None err=All connection attempts failed
- `http://[::1]:8765`: ok=False status=400 err=response was not JSON

### Live checks

| ID | Status | Detail |
| --- | --- | --- |
| RT001 | PASS | Playing map_id=0 tick=233000 pop=3 world_loaded=True |
| RT002 | PASS | startup snapshot=a83d52da-59a0-417f-be59-c3326dc9ab00 rows_written=16 snapshots_table=44 |
| RT003 | PASS | forced COMMANDER_REFRESH snapshot=2dfc6cd0-32fa-4a26-9d60-2084c2396d17 rows=12 |
| RT004 | PASS | forced GRAND_REFRESH snapshot=11e28ff9-9f4f-4774-b91b-7a9c12bba412 rows=12 |
| RT005 | PASS | panel.present=True status=PARTIAL snapshots=44 world=2 synth=4 deltas=0 |
| RT006 | PASS | mutation_requests=0 block_mutations=True intelligence_mutations=0 |

### Hook results

```json
{
  "startup": {
    "refresh_class": "FULL_STARTUP",
    "snapshot_id": "a83d52da-59a0-417f-be59-c3326dc9ab00",
    "rows_written": 16,
    "elapsed_ms": 133.81129992194474,
    "notes": [
      "world_cache hits=0 misses=1"
    ]
  },
  "strategic_poll": {
    "refresh_class": "FAST_DEPENDENCY",
    "snapshot_id": "69d79f1d-f35d-4e3d-8fe2-fd6957ec6db1",
    "rows_written": 10,
    "elapsed_ms": 31.60099999513477
  },
  "commander": {
    "refresh_class": "COMMANDER_REFRESH",
    "snapshot_id": "2dfc6cd0-32fa-4a26-9d60-2084c2396d17",
    "rows_written": 12,
    "elapsed_ms": 26.088899932801723
  },
  "grand": {
    "refresh_class": "GRAND_REFRESH",
    "snapshot_id": "11e28ff9-9f4f-4774-b91b-7a9c12bba412",
    "rows_written": 12,
    "elapsed_ms": 24.8581999912858
  }
}
```

### Row counts

```json
{
  "intelligence_snapshots": 44,
  "world_dossiers": 2,
  "strategic_synthesis": 4,
  "strategic_deltas": 0
}
```

### Freeze evidence

- Machine summary: `artifacts/pre50/intelligence_runtime/LIVE_RUNTIME_QUALIFY.json`
- World probe: `artifacts/pre50/intelligence_runtime/LIVE_WORLD_PROBE.json`
- Hooks: `artifacts/pre50/intelligence_runtime/LIVE_HOOK_RESULTS.json`
- FROZEN key: `p50.P50_01` → `LIVE_PASS`

## Explicit non-goals this step

- No P50-03 microchecks / survival-pack
- No P50-04 browser
- No P50-05 / soak / Gate 9B
- Combat remains FROZEN
