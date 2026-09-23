current_gate: COLONY_INTELLIGENCE_01
status: WAVE6_LIVE_PASS_COMPLETE

last_successful_command: COLONY-INTELLIGENCE-01 WAVE 6 live read-only qualify (2026-09-23) — `python -m rimplayer qualify intelligence` LIVE_PASS; mutations=0; LIV001–LIV009+LIV011 PASS; LIV010 PARTIAL (SQLite→panel only); working RIMAPI http://localhost:8765 (127.0.0.1 unreachable); BOT_DISPOSABLE_TEST; tick 233000 pop 3; artifacts/intelligence/COLONY_INTELLIGENCE_01_REPORT.md. WAVE 5 offline still PASS (1086 pytest). Gate 9B / soak / survival-pack NOT started. Combat FROZEN.
last_failed_command: python -u -m rimplayer run --grand-strategy-days 2 --strategic-epoch-days 1
failure_reason: FAIL run cab98cb4-f00a-4de1-9927-3a23ce270643 (ERROR_LOG §22). Day 0 Grand APIConnectionError installed BASELINE_GRAND_DOCTRINE DEGRADED. Day 2 grand boundary at tick 127196 was skipped (exact modulo, poll jumped over it). Commander day 1 timed out and day 2 failed StrategicEpochPlan validation. Needle loaded REAL_LOCAL_AI_16L and wrote 0 planner decisions because AI_MODE=none and the nested needle brief is a no-op. Controller stopped after the miss. No ai_demo_2day.json from this run. Gate 9B not started. Historical only — not the campaign next step.
offline_repair_record: Opened before behavior changes for run cab98cb4-f00a-4de1-9927-3a23ce270643, timeline ff623cde-b4a5-4202-85b7-0123bba6efd9. Historical result remains FAIL: Day-2 shared Grand boundary missed; Grand APIConnectionError; Commander timeout; Commander schema rejection; Needle never called because AI_MODE=none; generic run was unbounded. Live smoke not rerun; Gate 9B not started. Historical FAIL stays in ERROR_LOG only — not the campaign next step. Q-001 (AI_MODE=none) fixed=true with retest artifacts/qualification/20260922T163413Z.

rimworld_version: 1.5.4063
rimapi_version: 1.10.0

isolated_savedatafolder: D:\Rim_worldplayer\runtime\rimworld_data
current_test_session: BOT_DISPOSABLE_TEST
verified_save: D:\Rim_worldplayer\runtime\rimworld_data\Saves\rimplayer_gate5_targeted.rws

selected_fallbacks:
  equipment: null
  growing: check-zone occupied on temperate/cold/resource farm rects; arid growing POST 1
  pause: verified_safe
  tree_harvest: null
  work_priority: live WorkTypeDef names intersected with pawn-enabled types; some first-cycle refusals when detailed work flags were not yet loaded
  startup: localhost_not_127_0_0_1
  run_in_background: rimapi_setter_cache_flushed
  save_load: json_body_file_name
  relaunch: popen_no_uac
  config_tile: GET /api/v1/world/player/settlements tile_id
  config_difficulty_seed: checkpoint-bound isolated .rws (never latest-save glob)
  observer_day_poll: GET /maps until home exists; /game/state only after that, backed off during MapInitializing
  zone_list: GET /api/v1/map/zones?map_id=0 (bare /map/zones is live 404)
  weather: GET /api/v1/map/weather?map_id=0 (bare /map/weather is live 404)
  gate4_start: difficulty_name Medium plus documented starting_season 2; state sequence NotInitialized→MapInitializing→Playing; tile verified
  growing_zone: terrain-decoded growable cells + POST /builder/check-zone rectangle; do not assume full rect accept
  climate_select: arid = low rain and temp>=15C; cold = temp<=-5C; resource = mountainous/hot/warm-dry, not a second tundra
  gate9a_tiles: pick_random_tiles from live GET /world/grid; no production seed/tile ids; desert/hot relative fill when this planet has no rain<200+temp>=20 and no temp>=40 (live max 22.1C)
  colonist_draft: live colonist GETs omit is_drafted; CombatDirector overlays accepted set_draft results; verifier does not coerce missing to False
  start_game_bounce: fail-fast if Playing on wrong tile without MapInitializing; one bounded retry with new idempotency keys
  map_plants: do not poll full GET /map/plants (20k+ rows stall the sim)
  needle_runtime: cactus-needle 3.0.4, production weights runtime/models/needle3_16L.cact (16 layers, mixed 2/4-bit CQ). Status label REAL_LOCAL_AI_16L. Fallback labels REAL_LOCAL_AI_20L_FALLBACK (needle3.cact) and HEURISTIC_FALLBACK. Compact NeedleContextBuilder context budget 2000 chars, max_new_tokens 128, tool index runtime/models/rimworld_needle_tools.idx. No in-process 16L→20L hot-swap. RimWorld LoRA DEFERRED (future milestone only).
  grand_strategy: day 0 with no doctrine installs BASELINE_GRAND_DOCTRINE from personality and survival; a later OpenRouter failure keeps the previous doctrine and sets GRAND_STRATEGY_DEGRADED; one schema retry then fallback; the pause is always released. Model openai/gpt-5.6-sol-pro. Cadence **10 days** (historical was 120). Commander/Strategist **2 days** (historical was 20). Needle **6h / 15_000 ticks** async, no pause. Live compressed smoke FAIL (ERROR_LOG §22, run cab98cb4-f00a-4de1-9927-3a23ce270643): day 0 baseline DEGRADED after APIConnectionError; day 2 exact grand tick skipped; Needle 16L loaded with 0 calls under AI_MODE=none. Live 3-day acceptance was not run.
  cloud_outage: CloudPlanner(None) / missing key -> cloud_unavailable; GameLoop still runs deterministic intents; 20s provider timeout
  cloud_provider: OpenAI-compatible OpenRouter at OPENAI_BASE_URL=https://openrouter.ai/api/v1; LLM_API_MODE=chat_completions; model id is literally ~deepseek/deepseek-flash-latest
  cloud_reasoning: live GET /api/v1/models for this slug default_enabled=true default_effort=high supported_efforts=max/high/low; high/low blew or nearly blew 20s; extra_body reasoning.effort=none accepted live with 0 reasoning tokens
  cloud_tls: httpx verify=ssl.create_default_context() (OS store); certifi-only failed live with self-signed cert in chain
  hybrid_escalate: needle_unavailable (explicit escalate) beats empty_tool_selection; graph.plan keeps needle_proposal on cloud route
  hybrid_cloud_labour: live OpenRouter labour-emphasis maps to set_work_priority and is DEFERRED; legal cloud decision still counts as escalate if ActionExecutor was attempted
  gate8_outcomes: day>=15 pop>=3 food>=1 HEALTHY_COLONY_PASS; day>=15 pop>=1 SURVIVAL_PASS; pop 0 classified by last threat (combat/medical/starvation/temperature) else COLONY_WIPE; day<15 operational IN_PROGRESS; ended runs never unlabeled
  gate8_live_env: attached day-6 colony classified TEMPERATE+WOOD_SCARCE from live weather/wood, not biome label
  gate9b_wipe_cause: a wipe zeroes hostiles/bleeding/food, so classify from the last observation taken while colonists were alive (row last_alive), not post-death state
  gate9b_no_reroll: in_flight marker written before each attempt; an attempt interrupted before it reports is counted OTHER_CLASSIFIED on resume, never rerolled
  gate9b_recovery: if RimWorld is gone between attempts, cold start once and count a restart; if recovery fails, stop with rimworld_unrecoverable instead of spending locked attempts on a dead game

known_missing_capabilities:
  live_endpoint_dump: PASS 191 endpoints from GET /api/v1/dev/endpoints
  live_docs_export: GET /api/v1/docs/export -> 404; live HTML docs are unrendered templates
  live_write_probe: PASS except equip/medical/bills NOT_RUN (no target)
  pause_api_safe: PASS
  run_in_background: PASS after cache clear; getter true
  save_load: PASS with POST /api/v1/game/save body {"file_name": "..."}
  quit_game: PASS POST /api/v1/game/quit empty body
  process_relaunch: PASS PID-bound cycles, no UAC
  lifecycle_mechanism: PASS
  target_game_configuration: PASS Randy + adventure story + seed backgammon
  observer_day: PASS
  idempotent_replay: PASS stockpile create-once
  game_start: PASS four climates with Medium + starting_season 2
  temperate_day0: PASS tile 89802 ticks 1784->62266
  arid_day0: PASS tile 5407 Desert 19.9C ticks 644->62234 growing 1
  cold_day0: PASS tile 11285 Tundra -19.9C ticks 2006->62904 growing 0
  resource_day0: PASS tile 51792 Desert mountainous ticks 795->61333 growing 0
  gate5_temperate: PASS tile 100781 TemperateForest ticks 181049 pop 3 food LOW 1.08
  gate5_arid: PASS tile 5407 Desert ticks 181561 pop 1 food STABLE 19.5
  gate5_cold: PASS tile 11285 Tundra ticks 180064 pop 1
  gate6_combat: PASS loaded rimplayer_gate5_temperate; draft SUCCESS; goto ACCEPTED_PENDING; undraft SUCCESS
  gate7a_needle_eval: PASS 12 snapshots schema/legal 1.0 tool_correct 1.0 empty 0 p95 0.047ms
  gate7a_live: PASS choose_research_goal RecurveBow -> set_research SUCCESS; cloud off; 1 mutation
  gate7b_outage: PASS live cloud_unavailable; deterministic SUCCESS/ACCEPTED_PENDING; ticks advanced; pop 3
  gate7b_cloud_decision: PASS OpenRouter ~deepseek/deepseek-flash-latest; choose_research_goal RecurveBow -> set_research SUCCESS
  gate7c_hybrid: PASS five routes live; run_id 31fe0081-a805-4d4a-ab67-9d13f82cbecd
  gate8_regression: PASS catalog 35/35; live IN_PROGRESS unclassified=false; AI outage ticks 401160->401855 pop 3; run_id 10f02ba4-0c38-4219-974a-c3caa4adf72e
  gate9a_random: PASS rng_seed 577191964; 8 unique starts SUCCESS pop 3 SSE off; desert+extreme_hot relative; run_id 1a52bd3c-1a45-45ef-98b2-186387cd737c

needle_status: Production is Needle 3 generation REAL_LOCAL_AI_16L via CactusNeedleRuntime.complete() with compact <2K context and max_new_tokens 128. Heuristic remains the load-failure fallback. 20L archive kept as reference/fallback. Gate 7A offline eval still uses the heuristic historically. No hardcoded min_confidence cutoff. RimWorld LoRA DEFERRED. Semantic vocabulary expansion (2026-09-22): registry ~93 SemanticToolSpec entries with domain/precondition/policy retrieval to 4–8 candidates per call; Food+Labour+Meta fully routed to ActionIntent; other domains registered as stubs; hold_current_plan always offered; raise_food_buffer split into expand_crops / increase_meal_production / start_hunting / etc.
cloud_status: GATE_7B_PASS. OpenAIProvider via cloud_planner_for; OpenRouter chat completions; model ~deepseek/deepseek-flash-latest; reasoning effort none; 20s timeout. openai package 2.30.0.
planner_mode: Gate 8 live used AI_MODE=none; catalog covers needle/cloud outage classifications without calling providers

strategy_hierarchy: Intended chain is User → Grand Strategist (openai/gpt-5.6-sol-pro, default **10d** doctrine) → Strategist/Commander (deepseek/deepseek-flash-latest, **2d**) → Needle (REAL_LOCAL_AI_16L, **6h** async) → Reflexes → ActionExecutor → RimWorld. Historical cadence 120d/20d is retired for production defaults. GrandStrategyManager is in GameLoop (doctrine only; no ActionIntent / no RIMAPI). Shared pause uses PauseOwner.GRAND_STRATEGY_REVIEW. StrategicEpochManager still runs Commander epochs. Needle uses NeedleContextBuilder (<2K) then CactusNeedleRuntime.complete(); stale stamps discard STALE_NEEDLE_RESULT; P0/P1 reflexes never wait for Needle. Offline 16L optimization PASS is artifacts/needle/optimization/20260922T112613Z (NORMAL_RIMWORLD median 739.3 ms / P95 1051.4 ms vs prior 20L NORMAL 1913.2 / 4053.7). Live compressed smoke FAIL (ERROR_LOG §22). Gate 9B series 3 REGISTERED (runs not started).

gate9b_definition: redefined 2026-09-21. 9B = 12 preregistered random starts, <=15 in-game days each, climate/resource stratified, no rerolls, every attempt counted, controller bugs classified apart from gameplay losses, alerts/actions/state persisted per run. PASS = no unresolved engineering-failure class, survival reported not hidden, >=1 full 15-day success per major environment class tested. 9C (optional) = 30+ runs for statistics / AI-mode comparison. Workflow: targeted smoke (smoke day0 --tile <id> --days 1..3) -> 4-6 random 5-day qualification -> 12x15-day 9B -> optional 9C.

survival_patch_1:
  scope: alerts as first-class deterministic state; ERROR_LOG C-1 C-2 C-3 C-4 C-14 C-5 C-6 fixed, C-7 C-13 partial, C-8 fixed; regression fixtures; no benchmark series started.
  alerts: rimplayer/alert_kinds.py AlertKind + classify_label (substring, first match); alerts.py lethal_needs_targets / alerts_of_kind / AlertTracker.planner_view; ledger.alerts adds map_id normalized_kind active first_seen_wall_time last_seen_wall_time raw_payload_json (ALTER TABLE migration for older DBs); PlannerObservation.active_alerts + recent_alert_transitions.
  hostile_signal: hostiles_from_creatures = enemies_count + mechanoids_count; DerivedMetrics adds hostile_count insectoid_count threat_alerts under_attack lethal_needs_pawns; hostile_presence = hostile_count>0 or under_attack or threat_alerts>0.
  combat: undraft in THREAT_CLEAR/RECOVERY/NO_THREAT; fighters exclude lethal-needs alert targets unless under_attack; MAX_DRAFT_WITHOUT_CONTACT_TICKS 2500 -> THREAT_CLEAR + STANDDOWN_COOLDOWN_TICKS 5000 (fresh wounds override); wave counter in keys draft:{pid}:on|off:w{wave}, rally:{pid}:w{wave}; rally cell frozen per wave; downed pawns dropped from _known_drafted.
  reflexes: stand_down_intents P1 set_draft(false) claim_ownership=False for drafted STARVATION/EXHAUSTION/MEDICAL_REQUIRED/RESCUE_REQUIRED targets when not under_attack; RESCUE releases every drafted colonist.
  arbiter: idempotency entries carry tick, TTL 60000; ownership granted_tick, TTL 2500; claim_ownership=False releases pawn from owners at or below the intent priority; release_pawn/owner_of/forget_prefix.
  medical: paused only while under_attack; patients from hediff bleed / downed / alert targets; doctor by Medicine skill with able-pawn fallback; P3 undraft doctor+patient first; RESCUE adds Doctor=1 + bed_rest; no Rescue job (not allowlisted, contract unverified).
  observer: merge_pawn_rows keeps detailed skills/hediffs/needs under fast rows in poll_fast and poll_strategic; invalidate clears both caches.
  loop: reflexes/medical receive combat.is_drafted; planner snapshot + re-poll before stale(); combat_smoke drill no longer calls CombatDirector.plan before hostiles are seen.
  cli: smoke day0 --tile <id> replays one grid tile with autopilot; artifact artifacts/rimapi_live/targeted_<tile>.json.
  offline: ruff PASS; mypy PASS 65 files; pytest 205 passed (2026-09-21 23:35). Patch-1 fixtures: tests/unit/test_survival_standdown.py + test_alerts.py.
  live_smoke: historical 3-day smoke ok=false, run b8acf2df-dee4-41e6-8bc6-2f48d70fa13c (ERROR_LOG §8.4). C-1 was already proven there. Superseded for suite-ok by hive_followup.live_pass. The targeted_112216.json artifact now holds the passing day-1 report.
  live_facts: creatures/summary insectoids_count 7 with enemies_count 0 on tile 112216 (hive, nobody attacked) -> no set_draft posted. Live alert labels: Starvation, Low food, Need meal source, Hunter lacks suitable weapon, Need defenses, Need colonist beds, N colonists idle, Low medicine. GET /api/v1/incidents?map_id=0 -> {incidents: []}; GET /api/v1/incidents/top -> weighted incident defs (read-only forecast, not events); GET /api/v1/quests?map_id=0 -> {active_quests, historical_quests}; bare /incidents and /quests are 404 (map_id required); /incident/chance is a live 500 NRE. Letters/messages have no GET route in the 1.10.0 dump (only POST send/letter, POST ui/message). v2 colonists detailed carries pawn.hunger and detailes.sleep as 0..1 floats.

hive_followup:
  scope: shelter overlap (C-13 beds + frozen anchor), vanished "Thing N not found" dropped, stuck_forbidden after 2 confirmations 3000 ticks apart, in-flight unforbid inside that window not counted, disabled-work and vanished-thing refusals do not open the per-kind breaker, food reflex skips work types already in playbook.unavailable. Series 3 not started.
  live_pass: 2026-09-21 smoke day0 --tile 112216 --days 1, world backgammon, ok=true, run 94b9ea25-7085-4baf-ad44-5196e7b88cfa, start_tick 1606, end_tick 62377, pop 3->3, starving 0, food_days ~3.71 STABLE, forbidden_supplies_remaining 0, accessible_food_stacks 12, blueprint posts 1, stockpile 1, set-forbidden 4, one REJECTED (Thing 46180 not found, dropped), combat NO_THREAT, insectoids_on_map 8, hostile_count 0, draft posts 0. Save rimplayer_gate5_targeted.rws. "Need colonist beds" stays active because the beds are blueprints. Draft/stand-down/re-draft still unproven (no threat on this tile). Earlier same-evening day-1 attempts on this tile exited 2 while an in-flight unforbid or a missing supplies_accessible step kept ok false; those are historical.
  capability_catalogue: python -m rimplayer capabilities discover wrote artifacts/capabilities/action_catalog.json, observation_catalog.json, certification.json and CAPABILITY_MATRIX.md from the 191-endpoint dump. READ 105, PLAYER_ACTION 32, ADMIN_FORBIDDEN 33, UNKNOWN 21. The matrix stub stays NOT_TESTABLE. capabilities certify refuses without --safe-only and does not POST. The 2026-09-22 certify --safe-only file is the evidence record (ERROR_LOG §10): 9 OBSERVED, the rest NOT_TESTABLE, none PASS.

product_milestone: 2 unattended hybrid-AI days, watched from the command center, with a certified action vocabulary and a strategy-card library. COLONY-INTELLIGENCE-01 COMPLETE (ERROR_LOG §25) — read-only world/map/pawn/economy synthesis before Grand/Commander; live qualify PASS. Gate 9B series 3 remains REGISTERED (lock + tiles; runs not started) but is **on hold** until survival-pack functional gaps close (food / temperature / power). Combat survival-pack path is FROZEN PASS. Do not start Gate 9B from REPAIR-04 or from intelligence alone.

dashboard_phase: A-C plus operations-deck UI redesign offline PASS; COLONY-INTELLIGENCE-01 WAVE 4 added Strategy intelligence panels + GET /api/dashboard/intelligence (honest UNKNOWN/NO_DATA; Vitest 20 after WAVE 5). python -m rimplayer dashboard binds 127.0.0.1:8787, reads SQLite (+ optional intelligence.db) and serves dashboard/dist. Pages: /, /strategy, /colonists, /timeline, /dialogs, /system, /runs, /run/:id. Optional /alerts page not built. Live browser LIV010 not exercised (WAVE 6 projection PARTIAL). Home layout unchanged (colony/objectives/alerts, AI ownership/timeline/plan/action feed, concerns column). Dialog card remains spectator only. Gate 9B is not PASS. Live compressed smoke is FAIL (ERROR_LOG §22). Live dialog handling is not PASS.

run_prepare: python -m rimplayer run refuses unless isolated session_provenance=BOT_DISPOSABLE_TEST. It calls ensure_playing_colony: attach when living_colonists > 0, otherwise load rimplayer_A for the world grid if the menu is up, pick the temperate tile, Lifecycle.start_new_colony, set speed 3. Then GameLoop. max_days counts forward from the first observation. Artifact artifacts/rimapi_live/ai_demo_2day.json. The attached hybrid run finished (ERROR_LOG §10.6): day 10→12, pop 3→1, food_days 0.

strategy_hierarchy: Same chain as above. Grand doctrine constrains Commander; Commander briefs Needle. Live 1-day Commander/Needle epoch PASS is ERROR_LOG §12. Offline Needle 20L latency baseline is ERROR_LOG §13 (3-day attach was STOPPED, not a PASS). Paired 20v16 A/B was user-aborted / blocked (ERROR_LOG §14). Production 16L optimization PASS is ERROR_LOG §15. Grand offline landing is ERROR_LOG §16. OpenRouter latency incomplete (ERROR_LOG §17). Operations-deck UI redesign offline PASS (UI_REDESIGN_NOTES.md). /grand-strategy scorecard page is not built. Optional /alerts page not built (AlertStack + SeverityRail on home). Blocking Dialog Manager offline landing is ERROR_LOG §18 (not a live PASS; /dialogs is spectator only). Docs-sync snapshot ERROR_LOG §20. Compressed all-layer smoke FAIL is ERROR_LOG §22.

next_exact_step: COLONY-INTELLIGENCE-01 WAVE 6 COMPLETE. Resume survival-pack stream: isolate ONE open subsystem (prefer power detection, or food plant observe, or temperature shelter). Combat stays FROZEN — do not edit combat.py / combat-waves for pack work. Do NOT auto-rerun survival-pack; do NOT start Gate 9B until food+temp+power functional PASS (or an explicit operator decision to proceed with known gaps). Optional intel follow-ups (non-blocking): GameLoop IntelligenceStore wiring, live browser LIV010, matrix row updates from faction samples. Historical smoke FAIL cab98cb4 remains ERROR_LOG only. Series 3 lock stays REGISTERED unused.

colony_intelligence_01:
  status: COMPLETE — WAVE 0–5 offline PASS; WAVE 6 live read-only LIVE_PASS (mutations=0).
  command: python -m rimplayer qualify intelligence
  report: artifacts/intelligence/COLONY_INTELLIGENCE_01_REPORT.md
  wave6_report: artifacts/intelligence/WAVE6_AGENT_N_REPORT.md
  live_probe: artifacts/intelligence/LIVE_CAPABILITY_PROBE.json
  rimapi_working_url: http://localhost:8765
  rimapi_127_unreachable: true
  session: BOT_DISPOSABLE_TEST
  liv: LIV001–LIV009 PASS; LIV010 PARTIAL; LIV011 PASS (0 mutations)
  gate9b: false
  soak: false
  combat_frozen: true

survival_pack_repair04:
  status: Track E complete — one live pack only (no second rerun). Combat FROZEN.
  artifact: artifacts/scenarios/20260923T121015Z/survival-pack/
  summary: artifacts/scenarios/20260923T121015Z/survival-pack/REPAIR04_SUMMARY.md
  freeze: artifacts/scenarios/20260923T121015Z/survival-pack/FROZEN.md
  offline_gate: ruff PASS; mypy PASS 206 files; pytest 598 passed (>589); bridge Release rebuild + isolated restart.
  microchecks: M001–M005 PASS (M003 live WoodFired outage).
  runner: PASS 4/4 resets clean; Gate 9B false; normal profile false; BOT_DISPOSABLE_TEST only.
  functional: combat PASS FROZEN; food FAIL FOOD_NO_EFFECT (FOOD_ACTION_SPAM_NO_JOB); temperature FAIL TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION; power FAIL POWER_DETECTION_TIMEOUT (setup ok WoodFired; not POWER_SETUP_FAILED).
  remaining: food + temperature + power (combat frozen). No second pack. No fifth broad repair cycle — isolate one subsystem.

survival_pack_blockers03:
  status: Track E complete — one live pack; superseded by REPAIR-04 for latest live evidence.
  artifact: artifacts/scenarios/20260923T111509Z/survival-pack/
  summary: artifacts/scenarios/20260923T111509Z/survival-pack/BLOCKERS03_SUMMARY.md
  runner: PASS 4/4; combat REGRESSION (w2 stand-down); food FOOD_NO_EFFECT (response fixed); temp TEMP_NO_RESPONSE; power POWER_SETUP_FAILED (Vanometric not flickable).

survival_pack_fix02:
  status: Track E complete — one live pack only (no second rerun). Historical vs later packs.
  artifact: artifacts/scenarios/20260923T104651Z/survival-pack/
  summary: artifacts/scenarios/20260923T104651Z/survival-pack/FIX02_SUMMARY.md
  offline_gate: ruff PASS; mypy PASS 206 files; pytest 578 passed.
  runner: PASS 4/4 resets clean; Gate 9B false; normal profile false; BOT_DISPOSABLE_TEST only.
  functional: combat PASS (w1/w2); food FOOD_NO_RESPONSE; temperature TEMP_NO_EFFECT; power POWER_NO_SOURCE_ON_MAP.

ui_redesign_2026_09_22:
  status: offline PASS (read-only ops deck). Futuristic command center at http://127.0.0.1:8787.
  pages: /, /strategy, /colonists, /timeline, /dialogs, /system, /runs, /run/:id
  rebuild: npm run build in dashboard/; python -m rimplayer dashboard
  tests: Vitest 7 (deck.test.tsx); dashboard pytest 11. Dialog card is spectator NOT Blocking Dialog Manager.
  notes: UI_REDESIGN_NOTES.md. Phase F live browser watch and /grand-strategy scorecard page not done.

gate9b_fix:
  dto: ForbiddenToggleRequest now {thing_ids, map_id, forbidden}; source upstream Models/Common/ThingDto.cs SetForbiddenRequestDto and tests/bruno_api_collection/Things/Set Forbidden.yml (IlyaChichkov/RIMAPI master). Live docs GET /api/v1/docs and /core/docs/export are unrendered templates with no schema.
  observer: STRATEGIC_ROUTES adds GET /api/v1/map/things?map_id=0 (live ~1.3k rows, mostly StoneChunks) into state.things. GET /map/things/radius?map_id&x&z&radius returned [] live at the pod site; not used.
  playbook: CrashlandedDay0._supplies_intents emits set_forbidden(forbidden=false) for forbidden things whose categories are not Corpses*/Chunks*/StoneChunks*, batches of 64, idempotency day0:unforbid:<sha1[:12]>:n{attempt}, priority P4. A vanished "Thing N not found" id is dropped. A thing still forbidden after 2 confirmations 3000 ticks apart is stuck_forbidden and does not fail the day. An unforbid SUCCESS inside that window is in-flight and is not counted as remaining. supplies_accessible completes when things are loaded and remaining forbidden ids are 0.
  derived: forbidden_food_stacks/accessible_food_stacks from state.things (categories Food*); nutrition forced to 0 when every food stack is forbidden; starving_colonists from live alert label "Starvation" targets forces food_band CRITICAL; fresh_wounds counts Bite/Scratch/Gunshot/Stab/Cut/Crush/Bruise hediffs with age_ticks<=2500 under colonist_medical_info.hediffs and sets hostile_presence; _has_bleed reads live hediff bleeding/bleed_rate.
  classify: DiagnosticSignals.last_starving; _wipe_failure returns STARVATION before COMBAT_FAILURE when colonists were starving.
  day0_report: rows carry forbidden_supplies_remaining, forbidden_food_stacks, accessible_food_stacks, starving; ok accepts supplies_accessible completed, or things loaded with forbidden remaining 0. forbidden_supplies_remaining must be 0.
  live_fact: after the fix GET /map/things showed 12 MealSurvivalPack + medicine + weapons + Steel all is_forbidden=false ~90 s after start_game and alerts had no Starvation. food_summary.meals_count stays 0 with unforbidden MealSurvivalPack, so meals_count does not count survival meals.

gate9b_root_cause_historical_series1:
  live_fact: on a fresh POST /api/v1/game/start colony, GET /api/v1/map/things?map_id=0 shows every starting supply is_forbidden=true (10 stacks MealSurvivalPack, MedicineIndustrial 25+5, MeleeWeapon_Knife, Gun_BoltActionRifle). GET /api/v1/ui/alerts showed "Starvation" for all 3 colonists plus "3 colonists idle" and "Hunter lacks suitable weapon" at ~day 1.7; GET /api/v1/colonists/detailed hunger=0.0 for all 3.
  controller_defect: at series 1, playbooks/crashlanded.py step supplies_accessible only did self.completed.add(...); no set_forbidden intent was emitted although POST /api/v1/things/set-forbidden was already allowlisted. Fixed in gate9b_fix; the hive day-1 smoke posted set-forbidden 4 times and finished with forbidden_supplies_remaining 0.
  observer_defect: edible_nutrition comes from resources/summary total_nutrition (16.64) which counts forbidden meals while meals_count=0, so food_days read STABLE ~19.8 during starvation; hostiles come from creatures/summary enemies_count which stayed 0 during a Manhunter pack (letter in rimplayer_gate9b_03.rws; corpses carry Bite/Scratch, 3 Malnutrition hediffs). Neither the Starvation alert nor fresh Bite/Scratch hediffs feed classification.
  consequence: series 1 attempts 0, 1, and 3 were COLONY_WIPE (starvation then manhunter), misreported as food STABLE / NO_THREAT. Attempt 4 was stopped by the operator. Series 1 is archived (rng 1555710522, 4 counted) and is not resumed. The rng 1147062267 cited in older notes is not in the archived lock.

implementation_notes:
  Gates 0A, 0.5, and 1–9A have live PASS evidence. Gate 0B is live for the probes that had a target (equip / medical / bills NOT_RUN).
  Gate 9B is not PASS. Definition unchanged: 12 pre-registered runs of at most 15 days (gate9b_definition). Gate 9C is the optional 30+ statistical set.
  Series 3 REGISTERED under artifacts/runs/series3/SERIES.json + active lock artifacts/runs/benchmark_lock.json (rng 1855573211, world backgammon, n=12, days=15, ai_mode=none, runs_started=false). Historical readiness READY_FOR_GATE_9B=true at 20260922T224448Z is **superseded operationally** by open survival-pack functional gaps (food/temp/power); do not start series 3 until those close or an operator explicitly overrides. First tiles: 0 temperate 101923; 1 tropical 100456; 2 arid 93226; 3 desert 17730.
  Series 1 archived under artifacts/runs/series1_aborted (rng 1555710522, 4 counted, stopped 18:40, archived 18:47). Cause: starting supplies is_forbidden=true. Counted rows: 0 temperate 55433 COLONY_WIPE day 1; 1 tropical 18104 COLONY_WIPE day 7; 2 arid 15744 RIMWORLD_CRASH (external shutdown 14:47); 3 desert 22131 COLONY_WIPE day 6.
  Series 2 archived under artifacts/runs/series2_aborted (rng 386978557, 1 counted). Temperate tile 112216 ended day 5, last_alive pop 1, combat ENGAGE, aggregated COLONY_WIPE after an external shutdown (ERROR_LOG C-21).
  Early unforbid check, still valid as history: smoke day0 --days 1 tile 100781, ok=true, set-forbidden 1, forbidden_supplies_remaining 0, accessible_food_stacks 12, starving 0, pop 3->3, save rimplayer_gate4_temperate. food_days LOW 1.08 because total_nutrition does not include MealSurvivalPack (E-3, not fixed).
  Latest live evidence is hive_followup.live_pass. Latest offline evidence is last_successful_command.

alert_pipeline_2026_09_22:
  package: src/rimplayer/alerts/ (models, normalizer, severity, routing, tracker, summaries)
  extended: existing ledger.alerts columns + alert_events table (no alerts_v2); alert_kinds.py re-exports
  consumers: Reflex (canonical kinds), NeedleContextBuilder (filtered compact ALERT lines, <=2K), EpochDossier summaries, Grand dossier alert_history, regime enrich_signals_from_alerts, BDM UI_BLOCKER rows, dashboard AlertPanel + GET /api/dashboard/alerts*
  report: python -m rimplayer report <run> prints alert_stats
  offline: ruff/mypy/pytest PASS (321 passed, 1 skipped). RimWorld not started. No live RIMAPI.
  gaps: BDM still owns dialog resolution (live pending); optional /alerts page not added (operations deck AlertStack + SeverityRail extended); Gate 9B later

kb_integration_01:
  status: OFFLINE_PASS_SHADOW_DEFAULT — substrate complete; Phase 3 docs/eval pack only partially filled (RAG-02 subsumed full offline gate).
  tracking: docs/KNOWLEDGE_BASE_STATUS.md
  corpus: research/rimworld_kb — 303 retrieval cards, 190 sources, kb_version 1.0.1-extract-integration, target 1.5.4063
  fingerprint: 2e8e762e8d39c43275c86384f86f36a1b37516ed179eaf8ee0d77845244bebbf
  package: src/rimplayer/knowledge/ — loader, compiler, deterministic KnowledgeRetriever, context/sanitizer, KnowledgeService, Grand/Commander/Needle adapters
  modes: KB_MODE=shadow default; per-layer kb_grand/commander/needle enabled; SHADOW retrieve+ledger no prompt inject; ACTIVE injects knowledge_reference
  ledger: knowledge_retrievals table additive
  cli: python -m rimplayer kb status|validate|compile|query|smoke
  reflex: no KB dependency at reflex execution
  live: LIVE_SHADOW=NOT_STARTED; LIVE_ACTIVE=NOT_STARTED; LIVE_KB_SMOKE=PENDING
  gaps: dedicated KB retrieval_eval.json / KB_INTEGRATION_01_REPORT.md not authored as standalone Phase 3 pack; retrieval_id not on ActionIntent; OTHER-class cards exist; 1.6/MODDED fixture-only
  artifacts: artifacts/kb_integration/phase0_snapshot.json, perf.json

rag_integration_02:
  status: OFFLINE_PASS — lexical SHADOW overlay; semantic DISABLED; Needle OFF
  tracking: docs/RAG_INTEGRATION_STATUS.md
  report: artifacts/rag_integration/RAG_INTEGRATION_02_REPORT.md
  compiled_docs: 303 under runtime/knowledge/rag/
  semantic_decision: SEMANTIC_RAG_NOT_JUSTIFIED (hard Recall gain −10.55 pp; ONNX model missing; hybrid worse than lexical)
  needle_decision: NOT_ENOUGH_EVIDENCE → rag_needle=OFF
  layer_modes: Grand=SHADOW; Commander=SHADOW; Needle=OFF; Reflex=DISABLED_BY_DESIGN
  fusion: weighted default; vector status DISABLED_NOT_JUSTIFIED / MISSING_MODEL
  telemetry: rag_retrievals ledger; RAG_* failures including FINGERPRINT_MISMATCH and DEADLINE_EXCEEDED
  cli: python -m rimplayer rag status|compile|query|eval|smoke
  gate_2026_09_23: validate_kb PASS; rag compile/eval/smoke PASS; ruff PASS; mypy 242; pytest 849 passed / 1 skipped
  do_not: auto-ACTIVE; live RimWorld smoke; survival-pack; Gate 9B from this work
  next_for_rag: optional real ONNX MiniLM cache + re-eval before reconsidering semantic; Needle AB with real planner before SHADOW
