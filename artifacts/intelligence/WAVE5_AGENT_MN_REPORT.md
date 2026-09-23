# COLONY-INTELLIGENCE-01 — WAVE 5 / Agent M+N report (§68)

## AGENT
M+N / OFFLINE FIXTURES + SECURITY + FULL GATE

## DOMAINS
- Offline matrix M001–M005 (temperate startup), M101–M107 (human capital), M201–M210 (map), M301–M305 (quest/faction), M401–M405 (construction), M501–M503 (ideology)
- Phase 36 E2E Raw→briefs; §§37–38 Grand/Commander quality; §39 metamorphic A–F
- §56 security (no mutation / deny unknown fields); §57 refresh qualification
- §48 full offline merge gate

## OBSERVABLE fields
| Field | Source | Notes |
| --- | --- | --- |
| Synthetic temperate colony | `fixtures_wave5.py` | 3 pawns, choke map, wood/steel/components bands |
| Quest rewards/requirements | QuestDossier fixtures | Never invented beyond fixture text |
| Ideology food constraint | IdeologyConstraint OBSERVED | M501 only when PARTIAL |
| Construction power/lethal_needs | ColonyState.derived | Freezer / medical crisis |

## DERIVED fields
| Field | Notes |
| --- | --- |
| Quest ATTRACTIVE / NOT_FEASIBLE | `evaluate_quest` colony context (food/caravan/stable) |
| Freezer / fabrication / luxury portfolio | `analyze_construction` prereqs + concurrency + medical crisis |
| Geothermal + choke opportunities | `synthesize` from ResourceDossier / DefenseGeometry |
| Ideology food hard constraint | `_from_dlc` when constraints OBSERVED |

## UNAVAILABLE / UNKNOWN
| Field | Status |
| --- | --- |
| M504–M505 | Not in brief (matrix ends M503); covered by §56 security instead |
| Live recon / WAVE 6 | Not run |
| GameLoop persist wiring | SCR-only (WAVE 4 SCR-J/L) — offline doubles used |
| Combat / ActionExecutor expansions | FROZEN / not touched |

## LIVE_PROBES_REQUIRED
None for WAVE 5. WAVE 6: `python -m rimplayer qualify intelligence` (0 mutations).

## MODELS / ANALYZERS
- Additive: `evaluate_quest` context kwargs; construction freezer/fabrication/luxury/medical; synthesis geothermal/choke/ideology-food
- Fixtures: `tests/unit/intelligence/fixtures_wave5.py`
- Suite: `tests/unit/intelligence/test_wave5_offline_matrix.py` (52 cases)
- Integration fixes: wildlife `FieldProvenance` import; ScenarioDriver `temperature_safe_fixture`; crashlanded position typing; ruff E501/F841

## FILES_CHANGED
- `src/rimplayer/intelligence/analyzers/world.py`
- `src/rimplayer/intelligence/analyzers/construction.py`
- `src/rimplayer/intelligence/analyzers/synthesis.py`
- `src/rimplayer/intelligence/analyzers/calendar.py` (E501)
- `src/rimplayer/intelligence/collectors/wildlife.py`
- `src/rimplayer/intelligence/collectors/economy.py` / `world.py` (E501)
- `src/rimplayer/playbooks/crashlanded.py` (mypy)
- `src/rimplayer/qualification/scenarios/driver.py` (temperature_safe_fixture)
- `src/rimplayer/temperature_safety.py` (F841)
- `tests/unit/intelligence/fixtures_wave5.py` (new)
- `tests/unit/intelligence/test_wave5_offline_matrix.py` (new)
- `artifacts/intelligence/WAVE5_AGENT_MN_REPORT.md` (this file)
- `IMPLEMENTATION_STATUS.md`

## SHARED_CHANGE_REQUESTS
None new for WAVE 5 offline. Prior SCR-J/L GameLoop persist still coordinator-owned for WAVE 6 live.

## TESTS
`tests/unit/intelligence/test_wave5_offline_matrix.py`
- M001–M503 matrix IDs
- Phase 36 E2E + §37/38 quality
- Metamorphic A–F
- Security package scan + deny unknown fields
- Refresh no full-map reread on same fingerprint

## FOCUSED_TEST_RESULT
```
pytest tests/unit/intelligence/test_wave5_offline_matrix.py: 52 passed
```

## FULL OFFLINE GATE (§48)
```
python research/rimworld_kb/scripts/validate_kb.py  → PASS (0 errors)
python -m ruff check .                             → All checks passed
python -m mypy src/rimplayer                       → Success (305 files)
python -m pytest -q                                → 1086 passed, 1 skipped
dashboard npm test                                 → 20 passed
dashboard npm run build                            → PASS
```

## PERFORMANCE
- Offline fixtures only; no plants poll; no HTTP; topology cache reused.
- Full pytest ~57s.

## READY_FOR_MERGE
YES — WAVE 5 offline qualification PASS. Do not start WAVE 6 / Gate 9B / soak from this wave.

## REMAINING_GAPS
- WAVE 6 live read-only `qualify intelligence` + live probe artifacts
- Wire IntelligenceStore persist from GameLoop (SCR)
- PRE50 intelligence readiness gates
- Combat stays FROZEN; no ActionExecutor mutation expansions
