# SEMANTIC_ACTION_COVERAGE

Needle tool offer / select / execute / verify metrics across qualification runs.
Zeros are honest when instrumentation did not record offer/select/verify.

## Totals

- needle_tools_offered: `0`
- needle_tools_selected: `0`
- needle_tools_executed: `97`
- needle_tools_verified: `0`
- planner_decisions: `124`
- needle_real_calls: `124`

## Sources

| run_id | slot | offered | selected | executed | verified | planner_decisions | needle_real_calls | artifact |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `20260922T224448Z` | temperate | 0 | 0 | 21 | 0 | 21 | 21 | `artifacts/qualification/20260922T224448Z/21_qualification/summary.json` |
| `20260922T224448Z` | arid | 0 | 0 | 13 | 0 | 22 | 22 | `artifacts/qualification/20260922T224448Z/21_qualification/summary.json` |
| `20260922T224448Z` | cold | 0 | 0 | 17 | 0 | 22 | 22 | `artifacts/qualification/20260922T224448Z/21_qualification/summary.json` |
| `20260922T224448Z` | resource_constrained | 0 | 0 | 17 | 0 | 18 | 18 | `artifacts/qualification/20260922T224448Z/21_qualification/summary.json` |
| `20260922T224448Z` | random_1 | 0 | 0 | 16 | 0 | 22 | 22 | `artifacts/qualification/20260922T224448Z/21_qualification/summary.json` |
| `20260922T224448Z` | random_2 | 0 | 0 | 13 | 0 | 19 | 19 | `artifacts/qualification/20260922T224448Z/21_qualification/summary.json` |
| `20260922T224448Z` | hierarchy | 0 | 0 | 0 | 0 | 0 | 0 | `artifacts/qualification/20260922T224448Z/20_integrated/summary.json` |

## Notes

Offer/select/verify counters are zero across runs while execute/planner_decisions are non-zero —
instrumentation recorded execution but not catalogue offer/select/verify. Do not invent non-zero offer metrics.
