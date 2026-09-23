# SHARED_CHANGE_REQUESTS — temperature PRE50 Track C (C001–C030)

Immutable artifact (do not rewrite):
`artifacts/scenarios/20260923T121015Z/survival-pack/temperature/`
Honest class preserved: `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` (not `TEMP_NO_RESPONSE`).

Owned offline path is complete for blocked + safe-fixture Goto selection. Live C028/C029 deferred to coordinator.

## Applied by this track (not coordinator-blocking)

| Area | Change |
| --- | --- |
| `temperature_safety.py` | Same/worse °C reject; explicit `reachable=false` reject; closest-safe deterministic rank; bed in known-hot room rejected |
| `temperature_helpers.py` | Effect needs movement toward safe cell; `shelter_fixture_ids_from_payload` |
| `temperature_dto.py` / `temperature_contract.py` | `create/destroy-temperature-shelter-fixture` DTOs + contract subcases |
| `temperature_flow.py` | Optional `ScenarioDriver.temperature_safe_fixture=True` creates shelter before heat (default **off**) |
| `dto.py` | Re-export shelter fixture DTOs |
| `transport.py` | `create_temperature_shelter_fixture` / `destroy_temperature_shelter_fixture` + probe flag |
| `authorization.py` | FORBIDDEN_ROUTES for both shelter fixture routes |
| `driver.py` | Forbidden-route-via-executor detection includes shelter fixture paths |
| `RimPlayerBridge.cs` | Register + implement shelter fixture create/destroy; health capability tokens |
| `tests/unit/test_scenario_temperature.py` | C005–C027 focused RED/GREEN |

Combat FROZEN — `combat.py` untouched. No survival-pack / soak / Gate 9B run.

## Coordinator must still do

1. **Rebuild** RimPlayerBridge Release DLL and one isolated RimWorld restart (source changed; Assemblies not rebuilt here).
2. **Live C028** (P003): default heat path, no safe fixture → detect → `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION`, zero fake Goto.
3. **Live C029** (P004): `temperature_safe_fixture=True` (or equivalent flag) → create shelter → heat → Goto accept → movement/safer exposure → effect PASS.
4. Freeze Temperature only after both live cases PASS (`FROZEN.json`).
5. Do **not** invent Goto XY from `cells_count` alone. Do **not** loosen HEAT/COLD thresholds.
6. Shared production modules (`state.py`, `observer.py`, `loop.py`, `executor.py`, `ledger.py`, `config.py`, `cli.py`, `reflexes.py`) — **no further edits requested** from this track.

## Enable safe-fixture live case

```python
driver.temperature_safe_fixture = True  # before run_temperature()
```

Default survival-pack / temperature scenario keeps `False` so blocked classification stays honest.

## Not requested

- Hysteresis beyond near-cell skip (C026 — no live oscillation evidence yet)
- Pack / soak / Gate 9B
- Combat thaw
