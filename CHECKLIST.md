# RimWorld AFK player checklist

How to read the columns:

- **Implemented** = the controller code exists in this repo.
- **Tested** = evidence, not “looks correct.” Values are `offline` (pytest/ruff/mypy), `live` (real RimWorld + RIMAPI), `offline+live`, or `no`.
- **Pending** = still blocking this row. Empty means this row is not waiting on more work.

Last offline suite (P50 Phase 2 integration): validate_kb PASS; ruff PASS; mypy 320 files; pytest **1141 passed** / 1 skipped; dashboard Vitest **22**; npm build PASS. P50-01..04 **OFFLINE_PASS** (live still pending). Combat FROZEN. Gate 9B / soak NOT started.

Previous tip (after COLONY-INTELLIGENCE-01 WAVE 5): ruff PASS; mypy 305 files; pytest **1086 passed** / 1 skipped; dashboard Vitest **20**; npm build PASS. Hierarchy unchanged. Canonical alert pipeline offline PASS (ERROR_LOG §19). Grand Strategy offline PASS (ERROR_LOG §16); live compressed Grand smoke **FAIL** (ERROR_LOG §22). Production Needle 16L (ERROR_LOG §15). COLONY-INTELLIGENCE-01 COMPLETE (ERROR_LOG §25): WAVE 6 live `qualify intelligence` LIVE_PASS, mutations=0. Survival REPAIR-04 (ERROR_LOG §24): runner PASS; combat FROZEN; food/temp/power OPEN. Gate 9B series 3 REGISTERED but **on hold**. Blocking Dialog Manager offline-landed (ERROR_LOG §18), not a live PASS.

Offline repair record opened before behavior changes: run `cab98cb4-f00a-4de1-9927-3a23ce270643`,
timeline `ff623cde-b4a5-4202-85b7-0123bba6efd9`, remains **FAIL**. Recorded defects:
Day-2 shared Grand boundary missed, Grand `APIConnectionError`, Commander timeout,
Commander schema rejection, Needle never called under `AI_MODE=none`, and unbounded
generic `run`. Historical artifacts remain unchanged; live smoke is not rerun here.
That FAIL is historical (ERROR_LOG §22 only) — campaign next step is staged qualification,
not another `smoke hierarchy`.

Offline repair PASS (ERROR_LOG §23): historical hierarchy fix. COLONY-INTELLIGENCE-01
COMPLETE (ERROR_LOG §25): WAVE 0–5 offline; WAVE 6 LIVE_PASS
(`python -m rimplayer qualify intelligence`, report
`artifacts/intelligence/COLONY_INTELLIGENCE_01_REPORT.md`). Staged campaign through
`qualify five-day` E2E_PASS (`artifacts/qualification/20260922T224448Z`, 6/6).
PENDING-14/15 DONE (readiness + series 3 REGISTERED). **Gate 9B on hold** —
survival-pack REPAIR-04 (`artifacts/scenarios/20260923T121015Z/survival-pack/`)
runner PASS 4/4; **combat FROZEN PASS**; food / temperature / power still OPEN.
Next exact step: isolate one open survival subsystem (see `IMPLEMENTATION_STATUS.md`),
not `benchmark --runs 12`.

Do not copy `rimplayer_A` into the normal Ludeon save folder. Use isolated `-savedatafolder`. The bot never writes to `%USERPROFILE%\AppData\LocalLow\Ludeon Studios\RimWorld by Ludeon Studios`.

---

## Gates

| ID | Task | Implemented | Tested | Pending |
| --- | --- | --- | --- | --- |
| 0A | Live endpoint dump, versions, mods, cache, read-only capabilities, no mutation | yes | offline+live | |
| 0.5 | Isolated `runtime/rimworld_data`, disposable colony marker, no user-profile writes | yes | offline+live | |
| 0B | Live write probe (draft, work, growing, blueprint, stockpile, goto, pause, save, tree harvest) | yes | live (partial) | equip / medical / bills `NOT_RUN` (no target); SSE skipped; work-priority used enabled type Firefighter |
| 1 | Three consecutive: cold launch → colony → verified save → restart → load → continue | yes | offline+live | **PASS / CLOSED.** Mechanism 3/3 then `--cycles 1` with `configuration_accepted=true`. Randy, adventure story, seed `backgammon`, tile `99924`, checkpoint-bound to `rimplayer_A.rws`. |
| 2 | One observer-only in-game day (no parser crash, no API flood, no SSE dependency) | yes | offline+live | **PASS.** `--days 1`: ticks 53269→113276 (60007), mutations 0, parser_errors 0, PID 23508 bound, SSE off. |
| 3 | Idempotent replay: no duplicate zones/bills/blueprints, no blind retry, no stale rollback | yes | offline+live | **PASS.** `smoke replay`: 1 stockpile POST then equivalent intent POSTs 0; named zone count 1; rollback pending 1→0. Bills/blueprint live `NOT_RUN` (no work table / not placed). |
| 4 | One-day starts: temperate, arid, cold, resource-constrained | yes | offline+live | **PASS.** Temperate 89802; arid 5407 Desert 19.9°C; cold 11285 Tundra −19.9°C; resource 51792 Desert mountainous. Each new-game start_result SUCCESS, one day, pop 3, no runaway, SSE off. Growing POST only on arid. Devquick unused. |
| 5 | AI off: 3 days temperate / arid / cold | yes | offline+live | **PASS.** AI_MODE=none, SSE off, no planner. Temperate 100781 TemperateForest ticks 181049 pop 3 food LOW 1.08; arid 5407 Desert ticks 181561 pop 1 food STABLE 19.5 (after earlier start-bounce / pop-zero retries); cold 11285 Tundra ticks 180064 pop 1. Saves `rimplayer_gate5_{climate}.rws`. Devquick unused. |
| 6 | Combat: equip, draft, move, ownership, threat clear, undraft, medical | yes | offline+live | **PASS.** `smoke combat` on `rimplayer_gate5_temperate`: draft SUCCESS, goto ACCEPTED_PENDING, undraft SUCCESS, ownership during drill, threat-clear no-hostiles window, medical NO_TARGET, weapons already equipped. No raid spawn. Save `rimplayer_gate6_combat.rws`. |
| 7A | Offline Needle eval + one live low-risk strategic decision | yes | offline+live | **PASS.** `planner-eval needle`: 12/12 schema+legal, tool_correct 1.0, empty 0, p95 0.047ms, no confidence cutoff. Live `smoke planner`: Needle `choose_research_goal` RecurveBow → `set_research` SUCCESS via ActionExecutor only; cloud off; SSE off; pop 3. Save `rimplayer_gate7a_planner.rws`. cactus-needle unused (heuristic runtime). |
| 7B | One valid cloud decision; cloud outage does not stop play | yes | offline+live | **PASS.** `smoke cloud` on `rimplayer_gate7a_planner`. Outage: cloud_unavailable, 0 cloud proposals, deterministic SUCCESS×3 + ACCEPTED_PENDING×2, ticks 348226→348790, pop 3. Decision: OpenRouter `~deepseek/deepseek-flash-latest` via chat completions; legal tools; `choose_research_goal` RecurveBow → `set_research` SUCCESS via ActionExecutor; work-priority DEFERRED×3. SSE off. Save `rimplayer_gate7b_cloud.rws`. |
| 7C | Hybrid routes: none / Needle / escalate / reject / deterministic fallback | yes | offline+live | **PASS.** `smoke hybrid` attached. no_plan: need_planning false, deterministic SUCCESS×3 + ACCEPTED_PENDING×2. Needle: RecurveBow `set_research` SUCCESS, cloud_calls 0. Reject: illegal `draft pawn` → validation_failure, 0 intents, mutations_delta 0. Escalate: needle_unavailable → OpenRouter legal tools; work-priority DEFERRED via ActionExecutor. Fallback: both unavailable, deterministic ALREADY_SATISFIED, ticks 381401→381654, pop 3. SSE off. Save `rimplayer_gate7c_hybrid.rws`. |
| 8 | Fixed-regression suite with expected classifications | yes | offline+live | **PASS.** Catalog 35/35, every `EngineeringFailure` has a scenario. Live `smoke regression` attached day 6: outcome `IN_PROGRESS` (not unclassified), env TEMPERATE+WOOD_SCARCE, full AI outage deterministic SUCCESS×3 + ACCEPTED_PENDING×2, ticks 401160→401855, pop 3, SSE off. Save `rimplayer_gate8_regression.rws`. No 15-day live sweep (that is Gate 9B). |
| 9A | Random-map smoke, no hardcoded assumptions | yes | offline+live | **PASS.** `smoke random` rng_seed 577191964; live `GET /world/grid` then eight unique tiles (not 89802/5407/11285/51792). Same live world_seed, all `start_game` SUCCESS, pop 3, Playing+tile, SSE off. Desert + extreme-hot used relative temp/rain/hilliness ranks (this planet max 22.1°C, no hyper-arid warm hex). Saves `rimplayer_gate9a_{climate}.rws`. Devquick unused. |
| 9B | V1 unattended generalization: **12** pre-registered random starts, ≤15 in-game days each, climate/resource stratified, no rerolls, every attempt counted, controller bugs classified apart from gameplay losses, alerts/actions/state persisted per run. PASS = no unresolved engineering-failure class, survival reported not hidden, ≥1 full 15-day success in every major environment class tested. (Redefined 2026-09-21 from "30 runs"; 30+ is Gate 9C.) | yes (`benchmark --runs 12 --random-tiles`; `--register-only` locks without running) | offline unit PASS; live series 3 **REGISTERED** (not started); series 1+2 aborted; hive day-1 smoke **suite-ok** | **NOT PASS. Series 3 registered but ON HOLD.** Survival-pack REPAIR-04 still has food/temp/power OPEN (combat FROZEN PASS). Do not start series 3 until those close. Lock `artifacts/runs/benchmark_lock.json` rng `1855573211`. Historical readiness `20260922T224448Z` ready_for_gate_9b=true is not a green light while survival gaps remain. |
| 9C | Extended statistical benchmark (optional): 30+ random runs for comparative success rates / AI-mode (`none` / Needle / cloud / hybrid) evaluation | yes (`benchmark --runs 30 --random-tiles`) | not run | Only after 9B PASS and only if the statistics are wanted. |

---

## Controller pieces (Gate 0–1)

| ID | Task | Implemented | Tested | Pending |
| --- | --- | --- | --- | --- |
| C1 | Single writer: only `ActionExecutor` mutates RIMAPI | yes | offline | |
| C2 | Deny-by-default allowlist, `extra=forbid`, integer IDs | yes | offline | |
| C3 | Doctor probes configured → 127.0.0.1 → `[::1]` → localhost without rewriting config | yes | offline+live | Working URL is `http://localhost:8765` |
| C4 | Queue health HEALTHY/SLOW/SUSPECTED_WEDGED/UNREACHABLE; map reload before process restart | yes | offline; live map-reload did not unwedge | |
| C5 | Run in background: POST JSON `true`, cache-safe GET, Prefs.xml fallback | yes | offline+live | |
| C6 | Pause set/read/restore | yes | live | |
| C7 | Save body `{"file_name": "..."}`; filesystem `VERIFIED_SAVE` even if API NRE | yes | offline+live | Query `?name=` is wrong; do not retry it |
| C8 | Load body `{"file_name": "...", "skip_mod_mismatch": true}` | yes | offline+live | |
| C9 | Lifecycle quit via `POST /api/v1/game/quit` | yes | live | |
| C10 | Cold launch / attach; refuse second instance; RUNASADMIN is a hard unattended failure (no UAC fallback) | yes | offline+live | RUNASADMIN cleared; Popen relaunch works |
| C11 | `python -m rimplayer smoke lifecycle --cycles N` fails unless requested==completed==successful | yes | offline+live | `--cycles 3` → 3/3 |
| C12 | GameLoop `last_save_tick` only on verified save | yes | offline | |
| C13 | LifecycleExclusiveMode: pause observer/SSE/planner/watchdog; only lifecycle touches RIMAPI during restart | yes | offline+live | No FAST_ROUTES spam during PROCESS_STOPPING |
| C14 | PID-bound `ObservationProvenance`; post-restart PASS requires new PID, fresh `/version`, fresh map, tick >= checkpoint, tick advances | yes | offline+live | |
| C15 | Observe difficulty, world seed, starting tile | yes | live | Seed/difficulty from the loaded checkpoint `.rws` only (not latest save). Continuity required before vs after restart. |

---

## COLONY-INTELLIGENCE-01 (pre-soak)

| ID | Task | Implemented | Tested | Pending |
| --- | --- | --- | --- | --- |
| CI-01 | Information capability matrix (155 concepts) | yes | offline | |
| CI-02 | World/map/pawn/economy/DLC collectors + models | yes | offline+live | `/faction/relations` 404; caravan path 404 |
| CI-03 | Human capital / construction / defense / calendar | yes | offline+live | schedules remain NEEDS_PROBE |
| CI-04 | Strategic synthesis + Grand/Commander/Needle briefs | yes | offline+live | GameLoop brief wire SCR |
| CI-05 | IntelligenceStore persistence + refresh/deltas | yes | offline+live (qualify store) | GameLoop SCR-J not wired |
| CI-06 | Dashboard intelligence panel truth | yes | offline; live projection PARTIAL | browser UI not exercised |
| CI-07 | Offline fixtures M001–M503 + security + full gate | yes | offline (1086 pytest) | |
| CI-08 | Live read-only `qualify intelligence` (LIV001–LIV011) | yes | **live PASS** (mutations=0; LIV010 PARTIAL) | optional browser LIV010 |
| CI-09 | Gate 9B / 50-day soak / survival-pack from this project | refused | n/a | Never from CI-01 |

Report: `artifacts/intelligence/COLONY_INTELLIGENCE_01_REPORT.md`. Combat FROZEN.

---

## Must not start yet

| ID | Task | Implemented | Tested | Pending |
| --- | --- | --- | --- | --- |
| X1 | Needle / LangGraph as the next milestone | adapter/graph exist | offline+live Gate 7A/7B | Closed by Gate 7A/7B. LangGraph still ends at `list[ActionIntent]`. |
| X2 | Day-0 combat as the next milestone | directors exist | live Gate 6 drill | Closed by Gate 6; no god-mode raid spawn |
| X3 | Mutate the normal Ludeon user profile | refused by design | n/a | Never |

---

## Pending now (do these in order)

COLONY-INTELLIGENCE-01 is **DONE** (pre-soak model layer). Survival-pack qualification
is again the active gate before Gate 9B. Historical compressed smoke FAIL
`cab98cb4-f00a-4de1-9927-3a23ce270643` stays in ERROR_LOG §22 only.
Series 3 remains REGISTERED but **do not start Gate 9B** while food/temp/power are OPEN.

0. **COLONY-INTELLIGENCE-01** — DONE (ERROR_LOG §25). Offline WAVE 0–5; live
   `qualify intelligence` LIVE_PASS (mutations=0). Non-blocking intel follow-ups:
   GameLoop→IntelligenceStore (SCR-J), browser LIV010, Observer WORLD bag (SCR-B).
1. **Survival-pack REPAIR-04** — DONE (one live pack). Artifact
   `artifacts/scenarios/20260923T121015Z/survival-pack/` (summary `REPAIR04_SUMMARY.md`,
   freeze `FROZEN.md`). Runner PASS 4/4. **Combat FROZEN** (w1+w2 draft/stand-down).
   Open: food `FOOD_NO_EFFECT` / `FOOD_ACTION_SPAM_NO_JOB`; temperature
   `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION`; power `POWER_DETECTION_TIMEOUT`.
   Do not auto-rerun the pack; do not edit frozen combat for pack work.
2. **Isolate one open subsystem** — power detection (smallest after WoodFired cut),
   or food productive path (scoped plant observe still NOT_APPLIED), or temperature
   shelter when beds exist. Offline red→green only; one pack only after microchecks.
3. **When food+temp+power PASS (or operator override)** — then Gate 9B series 3:
   `python -m rimplayer benchmark --runs 12 --random-tiles` (resume lock; do not re-register).

Campaign history (already done; not the current tip):

1. **Hybrid default / Q-001** — DONE.
2. **Isolated bridge sync** — DONE.
3–6. Cloud / Needle matrix / live phases / hierarchy — still optional parallel; not Gate 9B blockers today.
7. **Dashboard / faults / DLC / five-day** — DONE (`20260922T224448Z`).
8. **Generate Gate 9B readiness** — DONE (PENDING-14); operationally superseded by survival gaps.
9. **Register Gate 9B series 3** — DONE (PENDING-15); runs not started.
10. **COLONY-INTELLIGENCE-01** — DONE (ERROR_LOG §25).

Optional / parallel notes:

- OpenRouter Commander latency (ERROR_LOG §17) remains incomplete.
- Blocking Dialog Manager offline landed (ERROR_LOG §18); live naming is under `qualify dialogs`.
- Capability evidence in `artifacts/capabilities/certification.json` is OBSERVED, not PASS.
- Series 1/2 stay archived. Devquick forbidden.
- Prior survival packs (immutable): FIX-02 `20260923T104651Z`, BLOCKERS-03 `20260923T111509Z`.

---

## Live facts worth keeping

| Fact | Value |
| --- | --- |
| Isolated save (bot) | `rimplayer_A/B/C.rws` under `D:\Rim_worldplayer\runtime\rimworld_data\Saves\` |
| Isolated ModsConfig | Harmony, Core, Royalty, Ideology, Biotech, Anomaly, RIMAPI, RimPlayerBridge |
| User-profile saves (never used by bot) | `...\Ludeon Studios\RimWorld by Ludeon Studios\Saves\` (`New Arrivals1`, copied `rimplayer_A`) |
| User-profile ModsConfig | Core + 4 DLCs only — no Harmony, no RIMAPI |
| RIMAPI | 1.10.0 at `http://localhost:8765` after isolated colony load |
| Save DTO | `POST /api/v1/game/save` JSON `file_name` |
| Elevation | Popen relaunch works; no UAC |
| Current colony | Randy, Medium / adventure story, world seed `backgammon`. Latest verified save `rimplayer_gate5_targeted.rws` (hive day-1, run `94b9ea25-7085-4baf-ad44-5196e7b88cfa`). Gate 9A last climate save `rimplayer_gate9a_extreme_cold_resource_poor.rws`. Gate 8 `rimplayer_gate8_regression.rws`. Gate 7C/7B/7A/6/5/4/1 saves kept. |
| Zone list | Live `GET /api/v1/map/zones` is 404 without query; `?map_id=0` returns `{zones, areas}` |
| Weather | Live `GET /api/v1/map/weather` is 404 without query; `?map_id=0` returns temperature |
| New game | `POST /api/v1/game/start` needs DifficultyDef `Medium` **and** documented `starting_season` `"2"`. Omitting season: live `Int32.Parse(null)` in `InitGameFromConfiguration`. Display label `Adventure Story` still fails DifficultyDef lookup. Success is Playing + tile, not ACCEPTED_PENDING. `devquick` forbidden. |
| Colonist draft | Live GET `/colonists`, `/colonists/detailed`, v2 detailed omit `is_drafted`. Verifier must not treat missing as False (that skipped undraft). CombatDirector overlays draft from accepted `set_draft` results. Bare GET `/colonist` and `/pawns/details` are 404; query not guessed. |
| Fresh-start supplies | After `POST /game/start` every pod item is `is_forbidden=true` (meals, medicine, weapons, steel, wood). `resources/summary.total_nutrition` still counts them; `meals_count` never counts `MealSurvivalPack`. Unforbid via `POST /things/set-forbidden` `{thing_ids, map_id, forbidden}` (upstream DTO). `GET /map/things?map_id=0` carries `is_forbidden` + `categories`; corpses/chunks are forbidden too and stay so. |
| Manhunters | `creatures/summary.enemies_count` stays 0 during a manhunter pack (factionless animals). Detect via fresh Bite/Scratch hediffs in `colonist_medical_info.hediffs` (`def_name`, `age_ticks`, `bleeding`, `bleed_rate`). `/ui/alerts` shows `Starvation` with `targets` pawn ids. |
| Insectoids | `creatures/summary.insectoids_count` counts insects anywhere on the map (hives): tile 112216 shows 2–7 with `enemies_count 0` and nobody attacked. Never treat it alone as combat (series 2 wipe). Combat evidence = `enemies_count + mechanoids_count`, fresh attack wounds, or a threat alert. |
| Alert labels (live) | `Starvation`, `Exhaustion`, `Medical treatment needed`, `Colonist needs rescue`, `Colonist left unburied`, `Need warm clothes`, `Need colonist beds`, `Hunter lacks suitable weapon`, `N colonists idle`; rows `{label, explanation, priority, targets, cells}`. Manhunter/predator/raid alert labels not yet observed; `alert_kinds.py` matches them by substring as hints only. Persisted in `ledger.alerts` with `normalized_kind`. |
| Events endpoints | `GET /api/v1/incidents?map_id=0` → `{incidents: []}`; `GET /api/v1/incidents/top` is a weighted-def forecast, not events; `GET /api/v1/quests?map_id=0` → `{active_quests, historical_quests}`. Bare `/incidents` and `/quests` are 404. `/incident/chance` is a live 500. Letters/messages have no GET (only `POST /game/send/letter` and `POST /ui/message`). `POST /incident/trigger` stays forbidden (god-mode). |
| Rescue | No `Rescue` job def is allowlisted (live contract unverified). On `Colonist needs rescue` the controller undrafts every colonist not under attack and sets Doctor=1; the game's own rescue AI does the carry. |
