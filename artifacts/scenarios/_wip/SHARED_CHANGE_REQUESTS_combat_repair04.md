# SHARED_CHANGE_REQUESTS — combat REPAIR-04 (Track D)

**Status:** combat fix applied in-track; reset verification needs coordinator

## Track D finding (offline)

| Field | PASS `20260923T104651Z` | FAIL `20260923T111509Z` |
|---|---|---|
| wave1 draft / stand-down | true / true | true / true |
| wave2 draft | true | true |
| wave2 stand-down | true | **false** (`recovery_bound_hit`) |
| wave2 recovery wall / ticks | ~7.4s / 448 | **~43.6s / 12121** (bound) |
| First divergent production signal | undraft `set_draft` @ +56/+143 after clear | **`goto` rally @ +3710/+4220**; no combat undraft; later reflexes/medical undraft |
| `reset.combat_phase_after` | `THREAT_CLEAR` | **`RALLY`** with `ok: true` |

**FIRST_DIVERGENCE:** wave2 `WAITING_FOR_RECOVERY` — combat re-enters `RALLY`/`ENGAGE` (emit `goto`) instead of calm undraft.

**COMBAT_BUG_OR_RESET_BUG:** `COMBAT_BUG` (sticky wound latch). Reset contamination is secondary.

**ROOT_CAUSE:** After `note_hostiles_cleared`, `_suppress_sticky_threat` still allowed **rising** `fresh_wounds` with `hostile_count==0` to re-open threat. Manhunter `enemies_count` stays 0; wound-count jitter walked `THREAT_CLEAR` → `THREAT_DETECTED` → … → `RALLY` (goto), skipping undraft. `colony_is_calm` then failed on active phase until recovery bound.

**In-track FIX (done):** `combat.py` `threat()` — while sticky and `hostile_count <= 0`, ignore under_attack/wounds. Tests: `test_22_*`, wave2 rising-wound path in `test_18_*`.

No timeout extension. No food/temp/power edits.

---

## Coordinator: reset verification (`driver.py`)

`cleanup_or_reset` currently:

```python
and (
    state.combat_phase in CALM_PHASES
    or state.game_tick <= baseline_tick + 5000
)
```

FAIL reset: `combat_phase_after=RALLY`, tick delta ~1972 ≤ 5000 → **`ok: true`**.

`ColonyState.combat_phase` is only written by `CombatDirector.plan()`; reload does not clear it. The tick escape hatch masks stale `RALLY` and breaks M005 (“reset clears every field D found causal”).

### Requested shared fix

1. Remove `or state.game_tick <= baseline_tick + 5000` from reset `ok` (require calm phase), **or** after load set `observer.state.combat_phase = CombatPhase.NO_THREAT` (and document that in-process director is per-scenario anyway).
2. Prefer both: clear stale `combat_phase` on reload **and** require calm / no hostiles / undrafted for `ok`.
3. Do **not** widen `WAITING_FOR_RECOVERY` bounds.

Combat track does not edit `driver.py` / `survival_pack.py` / `loop.py` / `executor.py`.
