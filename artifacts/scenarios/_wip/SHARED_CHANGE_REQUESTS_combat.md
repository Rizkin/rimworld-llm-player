# SHARED_CHANGE_REQUESTS — combat-waves (SCENARIO-06)

Scenario module owns only `combat*.py` / `combat_waves*.py` + unit tests.
Coordinator must apply the following before live survival-pack.

## 1. `ScenarioDriver.run_combat_waves` (driver.py)

Add thin wrapper (same pattern as `run_fire` / `run_medical`):

```python
async def run_combat_waves(self) -> dict[str, Any]:
    from rimplayer.qualification.scenarios.combat_waves_flow import (
        run_combat_waves_on_driver,
    )
    return await run_combat_waves_on_driver(self)
```

Optional: `COMBAT_WAVES_BASELINE_SAVE = "rimplayer_scenario_combat_waves_baseline"`
(already defined in `combat_waves_flow.py`).

`_write_artifacts` / REPORT.md: branch for `scenario == "combat-waves"`
(wave1/wave2 draft + stand-down + `keys_disjoint` + `harness_drafted`).

## 2. CLI (`commands.py`)

- `qualify scenario combat-waves` → `run_combat_waves_scenario`
- Include in `qualify scenario survival-pack` serial order:
  food → **combat-waves** → temperature → power
- Console `[n/4]` line for combat slot

## 3. Bridge: `POST /api/extensions/rimplayer-test/clear-manhunters`

**Why:** `clear-raid` skips `Faction == null` / not `HostileTo(player)`
(`ClearRaidEndpoints` in `RimPlayerBridge.cs`). Manhunter animals are typically
factionless → clear-raid cannot clean them.

**Proposed behavior:**

- Destroy non-player pawns in mental state `Manhunter` / `ManhunterPermanent`
- Body (`ClearManhuntersRequest` in `combat_waves_dto.py`):
  - `map_id: int` (0 = current)
  - `pawn_thing_ids: list[str]` optional
  - `pawn_ids: list[int]` optional
  - Empty id lists → clear **all** manhunter-state pawns on map (qualification-only)
- Never touch player colonists
- Log tag: `TEST_SCENARIO_CLEANUP`
- Register on health capabilities list
- **Never** ActionExecutor / production allowlist

## 4. Transport (`transport.py`)

Add typed method (no generic `request()` exposure beyond existing pattern):

```python
async def clear_manhunters(self, request: ClearManhuntersRequest) -> TransportResult:
    ...
```

Import DTO from `combat_waves_dto` (or promote into `dto.py`).

Until this exists, flow returns `BLOCKED_CLEANUP_CAPABILITY` and suite continues
after successful reset.

## 5. Authorization (`authorization.py`)

Add explicit forbid (defense in depth; deny-by-default already blocks):

```python
("POST", "/api/extensions/rimplayer-test/clear-manhunters"),
```

Mirror injure/fire/extinguish-fire pattern.

## 6. `_production_tick` manhunter awareness (driver.py) — optional harden

Alert token list currently: `raid|attack|hostile|enemy`.
Add `manhunter` / `insanity` so `alerts_threat` flips for AnimalInsanity letters
without waiting for bite wounds.

Also: if `SCENARIO_SOURCE` + `set_draft` + `is_drafted is True` → set
`controller["harness_drafted"] = True` (today only harness undraft is tracked).

## 7. DTO promotion (optional)

Promote `ClearManhuntersRequest` from `combat_waves_dto.py` into
`qualification/scenarios/dto.py` for consistency with ClearRaid/Fire/Injure.

## 8. Survival-pack suite artifacts

Under `artifacts/scenarios/<ts>/survival-pack/combat/`:
baseline, setup, phase timeline, controller response, cleanup, reset,
failures, REPORT.md. Defect catalogue entries for functional fails
(P0–P3); `RESET_FAIL` stops suite.

---

### Not requested (must stay forbidden)

- Harness drafting colonists
- ActionExecutor incident trigger / clear-manhunters
- God-mode health/needs edits for combat setup
- Live RimWorld from this offline module agent
