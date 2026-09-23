# SHARED_REQUESTS_APPLIED — PRE50 Track J coordinator merge

| Request | Status | Notes |
| --- | --- | --- |
| state.py `compute_derived` live power margin | APPLIED | `margin_from_power_payload`; `DerivedMetrics.power_margin: float \| None` |
| observer scoped plants | NOT_APPLIED | No documented RIMAPI plant limit/filter; unbounded `/map/plants` stalls (same as REPAIR-04). Food live uses hunt path. |
| cli `dashboard-check` | APPLIED | `python -m rimplayer dashboard-check` |
| cli qualify soak `--days`/`--live` | APPLIED | Default offline-only; do not register soak50_lock |
| cli smoke hierarchy RAG + `_evaluate` | APPLIED | smoke_rag_settings + shared evaluate |
| loop dialog_speed_resume_allowed | APPLIED | H029 single-sourced |
| loop metrics extra (rag/ai_mode) | APPLIED | Optional keys only; no second sampler |
| BillAddQuery `building_id` | APPLIED | Meal tools stay hidden until P005 EFFECT_VERIFIED |
| DashboardState.rag modes | APPLIED | From latest rag_retrievals; Needle missing → OFF |
| section-8 seed dialog + Commander SHADOW RAG | APPLIED | `_seed_rich` |
| config `rag_vector_enabled=False` | APPLIED | + `.env.example` |
| survival-open scenario | APPLIED | food/temp/power; combat frozen |
| Bridge rebuild + isolated restart | PENDING | Temperature shelter fixture source changed |

Combat / Gate 9B / normal Ludeon profile: untouched.
