# SHARED_CHANGE_REQUESTS — POWER (FIX-02 / Track D)

Owned by power track. Coordinator applies shared items once during Track E merge.

## Applied (power agent — this track)

| Area | Change |
| --- | --- |
| `RimPlayerBridge.cs` `TryDirectRegisterTestEndpoints` | Absolute `AddRoute` for `create-power-fixture` / `destroy-power-fixture` (ExtensionRouter alone was dropped after `RefreshRoutes`; health advertised routes but POST 404'd) |
| `RimPlayerBridge.cs` `PowerFixtureEndpoints` | Footprint-aware placement; `Notify_TransmitterSpawned` / `Notify_ConnectorWantsConnect`; VanometricPowerCell preferred source; same-frame `PowerOn` settle |
| `tests/unit/test_scenario_power.py` | D011 normal-profile refuse; D012 fixture transport refuses without scenario mode |
| Live probe | `artifacts/scenarios/_wip/power_fixture_probe.py` + `power_fixture_probe_result.json` (not full survival-pack) |

## Still coordinator (optional / confirm)

1. No production food/combat/temp/driver edits from this track.
2. Bridge DLL already rebuilt in-repo (`mods/RimPlayerBridge/1.5/Assemblies`); game Mods path is a junction to repo — no separate copy needed. Isolated RimWorld must be running the new process (done in Track D).
3. After Track E merge: one survival-pack live run. Expected power functional: `FAIL` / `POWER_RECOVERY_NOT_IMPLEMENTED` (not `BLOCKED` / `POWER_SETUP_FAILED`), runner `PASS` when reset cleans fixture.
4. `driver.py` forbidden-route detector already lists create/destroy-power-fixture (prior repair) — no further shared edit required unless review disagrees.

## Recovery capability (D015)

```text
toggle source via production intent  → NO (allowlisted toggle_building_power unused by intents)
fuel source                          → NO
construct source                     → NO
re-enable consumer                   → NO
POWER semantic tools                 → stubs (routed=False)
reflexes power path                  → none
```

Classification: `POWER_RECOVERY_NOT_IMPLEMENTED`. No production recovery subsystem invented (D016–D017 N/A).
