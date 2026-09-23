# SHARED_CHANGE_REQUESTS — POWER (PRE50-READINESS / Track A)

Owned by power track. Coordinator applies shared items once during merge.
Immutable artifact: `artifacts/scenarios/20260923T121015Z/survival-pack/power/` (do not rewrite).

## ROOT_CAUSE

Live `GET /api/v1/map/power/info` returns `current_power`, `total_consumption`,
`produce_power_buildings`, etc. `compute_derived` only reads `margin`/`net`, which
are absent, so `derived.power_margin` defaults to `0.0` even on a powered WoodFired
fixture. Harness `power_outage_detected` compared 0→0 after the controlled cut →
`POWER_DETECTION_TIMEOUT`. WoodFired cut itself succeeded (setup ok).

First disappearing layer: **parse / `compute_derived`** (raw payload still had the
outage signal; derived/harness margin did not).

## Applied (power agent — this track; non-shared)

| Area | Change |
| --- | --- |
| `src/rimplayer/power.py` | Live margin = `current_power − total_consumption`; UNKNOWN when missing; fuel flickable re-enable candidates |
| `power_helpers.py` | Prefer live keys over derived; snapshot stores generation; detect generation collapse |
| `production.py` | `_power_recovery_intents` → `toggle_building_power` powerOn=true (no test routes) |
| `power_contract.py` | `power_recovery_implemented() → True` |
| `power_flow.py` | Classify after response+effect; WAITING_FOR_RECOVERY effect check |
| `verification.py` | `toggle_building_power` immediate / already-satisfied |
| `tests/unit/test_scenario_power.py` | RED live-payload detection; recovery intent; no spam |

## Coordinator must apply (shared files)

### 1. `src/rimplayer/state.py` `compute_derived` — A008 / A009

Replace:

```python
power_margin = float(state.power.get("margin") or state.power.get("net") or 0)
```

With live-key mapping (same semantics as `rimplayer.power.margin_from_power_payload`):

```python
from rimplayer.power import margin_from_power_payload

raw_margin = margin_from_power_payload(
    state.power if isinstance(state.power, dict) else {}
)
# Prefer Optional[float] if DerivedMetrics can accept it; until then use a
# sentinel only when UNKNOWN must not look healthy:
power_margin = float(raw_margin) if raw_margin is not None else float("nan")
# OR keep float and document UNKNOWN separately — do NOT default missing to 0.0.
```

Ideal: `DerivedMetrics.power_margin: float | None = None` and treat None as UNKNOWN
in planners/alerts. Minimal: compute from live keys so powered fixture ≠ 0.

### 2. Optional `observer.py` — A016 / A017

If strategic/fast merge can overwrite a fresh outage with a stale pre-cut
`power/info`, invalidate or refuse older ticks for `/api/v1/map/power/info`.
Only needed if live evidence shows stale overwrite after A008 lands.

### 3. Do **not** edit for this track

- `loop.py`, `executor.py`, `ledger.py`, `config.py`, `cli.py`, `reflexes.py`
- Combat files (FROZEN)
- Gate 9B / normal Ludeon profile

## Recovery capability (this track)

```text
toggle source via production intent  → YES (toggle_building_power powerOn=true)
fuel / construct / re-enable stubs   → NO (stubs remain routed=False)
admin/qualification routes           → NEVER for recovery
POWER_RECOVERY_NOT_IMPLEMENTED       → no longer expected when detection works
```

## Live A031

Deferred to coordinator (short probe without full survival-pack). Offline focused
tests cover detection + recovery intent authorization.

## Expected after shared merge + live microcheck

- Detection: outage observed from live keys / margin drop
- Response: production `toggle_building_power`
- Effect: generation restored / margin non-negative (not HTTP alone)
- Functional: PASS (or isolated FAIL if effect bound misses — not DETECTION_TIMEOUT)
