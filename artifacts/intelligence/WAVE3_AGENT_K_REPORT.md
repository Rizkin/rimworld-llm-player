# COLONY-INTELLIGENCE-01 — WAVE 3 / Agent K report (§68)

## AGENT
K / STRATEGIC SYNTHESIS + RAG QUERIES + PLANNER BRIEFS

## DOMAINS
- StrategicSynthesis (J001–J008 content ownership in intel; K synthesis consumer)
- Lexical RAG query surfaces (K001–K007)
- GrandStartupBrief / CommanderBrief / NeedleCompactBrief (K101–K303)

## OBSERVABLE fields
| Field | Source | Notes |
| --- | --- | --- |
| Economy food/medicine/power/bottlenecks | WAVE 1 EconomyDossier | Threat/weakness/bottleneck evidence |
| Capability SPF / missing / conflicts | WAVE 2 HumanCapitalDossier | SPF items + recruitment opportunities |
| Map candidates / resource bands | WAVE 1 LocalMap / Resource | Strengths/opportunities; candidate_ids only |
| Defense hostiles / progression / fire | WAVE 2 DefenseDossier | Threats; Combat FROZEN note in brief |
| Wildlife predator / dangerous hunt | WAVE 1 WildlifeDossier | Threats when evidenced |
| Construction MUST / impossible | WAVE 2 ConstructionMasterPlan | Opportunities + dependencies |
| World factions/quests status | WAVE 1 WorldDossier | HOSTILE threats; ATTRACTIVE quests; UNKNOWN constraints |
| DLC availability / posture | WAVE 1 DlcSurfaces | NOT_EXPOSED → hard constraint; never invent memes |
| Calendar deadlines | WAVE 2 StrategicCalendar | Threat/opportunity by severity/horizon |

## DERIVED fields
| Field | Notes |
| --- | --- |
| StrategicItem (8 kinds) | Evidence + provenance + severity + affected systems |
| StrategicQuestion[] | Evidence-gap only; drives RAG topics |
| GrandStartupBrief sections | GAME…KB_REFERENCES; hard char budget; baseline fallback |
| CommanderObjective ~48h | why/priority/prereqs/resources/role/success/abort; candidate/project IDs |
| NeedleCompactBrief | objective/delta/blocker/actions/outcomes/caps/near-term |
| RagQuery (Grand/Commander) | From synthesis via KnowledgeQueryContext + RagQueryBuilder |
| Needle RAG | Always OFF (`None`) |

## UNAVAILABLE / UNKNOWN
| Field | Status |
| --- | --- |
| Ideology/Royalty/Biotech/Anomaly detail | NOT_EXPOSED — constraints + questions only |
| Faction goodwill / travel costs | UNKNOWN when status NEEDS_PROBE |
| Ore / geothermal when UNKNOWN | Questions; no invented DefNames |
| Shared loop/grand/planner wiring | SCR only |
| Semantic RAG | OFF by policy |
| Dashboard UI | WAVE 4 / Agent L |

## LIVE_PROBES_REQUIRED
None for Agent K offline. WAVE 6 may assert briefs persist + 0 mutations.
World faction/quest probes remain Agent B / WAVE 6 ownership.

## MODELS / ANALYZERS
- Models: `StrategicItem`, `StrategicQuestion`, `StrategicSynthesis`, `SynthesisItemKind`,
  `IntelligenceBundle`, `BriefSection`, `GrandStartupBrief`, `CommanderBrief`,
  `CommanderObjective`, `NeedleCompactBrief`
- Analyzer: `synthesize(bundle)`
- Briefs: `context.build_*_brief` / `build_all_briefs`
- RAG: `rag_queries.grand_rag_query` / `commander_rag_query` / `needle_rag_query→None`
- No ActionExecutor / Transport / Ledger / RIMAPI mutation imports

## FILES_CHANGED
- `src/rimplayer/intelligence/models/synthesis.py` (new)
- `src/rimplayer/intelligence/models/briefs.py` (new)
- `src/rimplayer/intelligence/models/bundle.py` (new)
- `src/rimplayer/intelligence/analyzers/synthesis.py` (new)
- `src/rimplayer/intelligence/context.py` (new)
- `src/rimplayer/intelligence/rag_queries.py` (new)
- `src/rimplayer/intelligence/diagnostics.py` (additive INTEL_* codes)
- `src/rimplayer/intelligence/models/__init__.py` (additive WAVE 3 exports)
- `src/rimplayer/intelligence/analyzers/__init__.py` (additive `synthesize`)
- `tests/unit/test_intelligence_synthesis_briefs.py` (new)
- `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave3_agent_k.md`
- `artifacts/intelligence/WAVE3_AGENT_K_REPORT.md` (this file)

## SHARED_CHANGE_REQUESTS
See `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave3_agent_k.md` (SCR-INTEL-K-001…006).

## TESTS
`tests/unit/test_intelligence_synthesis_briefs.py`
- no mutation imports in K modules
- evidence-backed SWOT + SPF + ideology NOT_EXPOSED constraint
- Grand sections + budget + baseline fallback + truncation
- Commander semantic objectives with candidate/project IDs
- Needle compact (no dossier/hediff dumps)
- Grand/Commander RagQuery; Needle OFF
- models package WAVE 3 exports

## FOCUSED_TEST_RESULT
```
9 passed
ruff check (Agent K modules): All checks passed
mypy (Agent K modules): Success: no issues found in 6 source files
```
Full `pytest -q` / WAVE 4–6 / Gate 9B not run (per scope).

## PERFORMANCE
- Synthesis: O(dossier sizes); no terrain/HTTP
- Briefs: string render + whole-section drop for Grand budget
- RAG: query build only — no retrieve in this package

## READY_FOR_MERGE
YES — intelligence-local. Coordinator applies SCR for loop/Grand/Commander/Needle wiring.
Keep `models/__init__.py` / `analyzers/__init__.py` additive coalesce on merge.

## REMAINING_GAPS
- Wire synthesis → store → Grand/Commander/Needle (SCR-K-002)
- Optional `RagQueryBuilder.from_intelligence_synthesis` (SCR-K-003)
- Dashboard SWOT surface (WAVE 4)
- Offline M501–end-to-end fixtures (WAVE 5)
- Live qualify intelligence (WAVE 6)
- Do not start Gate 9B / soak / survival-pack; Combat stays FROZEN
