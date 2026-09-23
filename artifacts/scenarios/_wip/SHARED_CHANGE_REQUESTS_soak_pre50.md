# SHARED_CHANGE_REQUESTS — soak harness PRE50 (Track I)

Track I built `src/rimplayer/qualification/soak/` and wired
`qualification/commands.py` (`phase=soak`, default **offline self-check only**).
Live 50-day execution and `soak50_lock` registration stay coordinator-gated.

Do **not** edit shared files from this track. Apply the following once.

## 1. `src/rimplayer/cli.py` — qualify soak surface (I001)

In `build_parser()`, qualify `phase` choices: add `"soak"` (near `five-day` / `report`).

Add arguments:

```python
qualify.add_argument(
    "--days",
    type=int,
    default=None,
    help="soak target elapsed days (default 50 → 3_000_000 ticks); soak phase only",
)
qualify.add_argument(
    "--live",
    action="store_true",
    help="soak only: attempt live run (requires PRE50_READY + soak50_lock); default is offline harness self-check",
)
```

In `main()` qualify dispatch, pass through:

```python
return cmd_qualify(
    settings,
    ns.phase,
    resume=bool(getattr(ns, "resume", False)),
    repair=bool(getattr(ns, "repair", False)),
    configured_ai_mode=configured_ai_mode,
    scenario_name=getattr(ns, "scenario_name", None),
    days=getattr(ns, "days", None),
    live=bool(getattr(ns, "live", False)),
)
```

Conceptual command after merge:

`python -m rimplayer qualify soak --days 50` → offline harness self-check (Track I ready).

`python -m rimplayer qualify soak --days 50 --live` → only after PRE50_READY + lock (coordinator).

## 2. `tests/unit/test_cli.py`

Extend `test_cli_surface` once soak is in choices:

```python
parser.parse_args(["qualify", "soak"])
parser.parse_args(["qualify", "soak", "--days", "50"])
parser.parse_args(["qualify", "soak", "--days", "50", "--live"])
```

## 3. `src/rimplayer/loop.py` — optional (not required for Track I)

Harness can stop via existing `GameLoop.request_stop()` when elapsed ticks
`>= target_ticks`. Optional later: accept `max_elapsed_ticks` alongside `max_days`
so the loop itself exits on elapsed-tick arithmetic without a side monitor.

No loop change required to mark Track I READY.

## Not requested / must not do

- Do **not** write `artifacts/soak50/soak50_lock.json` until `PRE50_READY=true`.
- Do **not** run the 50-day soak from this shared patch.
- Do **not** add scenario injection into production soak path.
- Do **not** auto-restart the controller on a CLEAN_50D_PASS path.
- Combat / vector RAG / Gate 9B / normal Ludeon profile remain frozen.

## Already landed (Track I owned)

- `src/rimplayer/qualification/soak/` (elapsed, lock, artifacts, watchdogs, dashboard_proc, runner, classify, metrics)
- `qualification/commands.py`: `_cmd_qualify_soak` / `cmd_qualify(..., days=, live=)`
- `tests/unit/test_soak_harness.py`
- Default soak invocation is offline-only and never registers the lock
