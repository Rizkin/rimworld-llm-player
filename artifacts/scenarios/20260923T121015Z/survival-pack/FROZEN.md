# FROZEN subsystems — REPAIR-04

After `artifacts/scenarios/20260923T121015Z/survival-pack/` (runner PASS):

| Subsystem | Freeze | Evidence |
| --- | --- | --- |
| **combat** / combat-waves | **FROZEN** | Functional PASS: wave1 draft+stand-down, wave2 redraft+stand-down |
| food | not frozen | `FOOD_NO_EFFECT` / `FOOD_ACTION_SPAM_NO_JOB` |
| temperature | not frozen | `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` |
| power | not frozen | `POWER_DETECTION_TIMEOUT` (setup ok; detect miss) |

Do not edit `src/rimplayer/combat.py` or combat-waves scenario code for further pack work unless unfrozen by an explicit operator decision.
No automatic second survival-pack.
