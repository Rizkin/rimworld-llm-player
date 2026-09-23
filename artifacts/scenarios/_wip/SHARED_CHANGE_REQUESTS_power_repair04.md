# SHARED_CHANGE_REQUESTS — POWER (FINAL-SURVIVAL-REPAIR-04 / Track C)

Owned by power track. Coordinator applies shared items once during Track E merge.
Immutable artifact: `artifacts/scenarios/20260923T111509Z/survival-pack/power/` (do not rewrite).

## ROOT_CAUSE

Fixture create preferred `VanometricPowerCell`. Selection returned that id as the disable target. `POST /map/building/power` failed: `Building 66997 has no flickable power component` → `POWER_SETUP_FAILED`.

## Applied (power agent — this track)

| Area | Change |
| --- | --- |
| `RimPlayerBridge.cs` `PowerFixtureEndpoints.Create` | Prefer `WoodFiredGenerator` → `ChemfuelPoweredGenerator` → `VanometricPowerCell` last; payload adds `source_flickable` / `outage_injection_target` |
| `power_helpers.py` | Separate `POWER_SOURCE` vs `OUTAGE_INJECTION_TARGET`; `is_flickable_outage_target`; pick/select never flips Vanometric; non-flickable fixture alone → `POWER_SETUP_FAILED` |
| `power_flow.py` | Pass `source_flickable` into select; catalogue `POWER_SETUP_FAILED` when fixture not flickable; baseline records outage-target role |
| `power_contract.py` | Document WoodFired preferred + never Vanometric for outage |
| `tests/unit/test_scenario_power.py` | 06b wood fixture; 06b2 Vanometric reject; 06e no disable of Vanometric; contract preferred_source_def |

## NATURAL_SOURCE / OUTAGE_TARGET / FIXTURE_FALLBACK

| Role | Rule |
| --- | --- |
| NATURAL_SOURCE (flickable) | May be OUTAGE_INJECTION_TARGET via `pick_controlled_power_source` |
| OUTAGE_TARGET | Must be flickable (`WoodFired` / chemfuel / geo / solar / wind). Never Vanometric |
| FIXTURE_FALLBACK | When map has no flickable source: spawn WoodFired + StandingLamp, then cut WoodFired |

## Still coordinator

1. Rebuild RimPlayerBridge Release DLL and one isolated RimWorld restart (source changed; Assemblies not rebuilt here).
2. No food / combat / temperature / medical / production-recovery edits from this track.
3. After A/B/C/D merge + M001–M005: one survival-pack live run.
4. Expected power functional after real outage: `FAIL` / `POWER_RECOVERY_NOT_IMPLEMENTED` (not `POWER_SETUP_FAILED`). Runner `PASS` when reset cleans fixture.
5. Do **not** invent a production power-recovery subsystem.
6. ActionExecutor must keep `create-power-fixture` / `destroy-power-fixture` on `FORBIDDEN_ROUTES` (already true; unit-covered).

## Recovery capability (unchanged)

```text
toggle source via production intent  → NO
fuel / construct / re-enable         → NO
POWER_RECOVERY_NOT_IMPLEMENTED       → catalogue + suite continue
```
