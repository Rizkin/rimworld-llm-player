# Silent-success mutation investigation

Stamp `20260928_175443` · baseline `15ff801` · read-only (no RimWorld launch, no RIMAPI calls, no LLM calls, no src/tests/config changes).
RIMAPI 1.10.0 on RimWorld 1.5.4063 (`RIMAPI.dll` sha256 `daa5163c…`).

## Bottom line

The write-probe "NO_EFFECT" results are mostly **expected game semantics plus controller misreads**, not broken requests:

- **Ranked work priority is inert on this save.** `PlaySettings.useWorkPriorities` is false (the Gate B base save has no such element; the scribe default is false). In simple mode, `Pawn_WorkSettings.GetPriority` returns 3 for any stored value above 0, and work givers are ordered by `GetPriority`. RimPlayer's pawn 670 has stored ranks 1/2/4 in the save, yet every RIMAPI row reads 3.
- **The work-type toggle works.** RIMAPI omits rows whose priority is 0 or less, so an absent row *is* 0. The probe saw exactly that, and the harness called it "ambiguous".
- **The forbid probe hit an invalid target.** Chunks have no `CompForbiddable`, so `SetForbidden` returns silently (RIMAPI passes `warnOnFail:false` and still answers Ok). Production unforbids real forbiddable items (starting leather, weapons) and is effective.
- **Draft works but can never be verified.** No RIMAPI 1.10.0 DTO exposes drafted state (interface gap).

**Production impact is large.** In Gate B, `set_work_priority` made up 16,596 of 30,149 intents (55%). All 1,918 delivered writes with a known pawn were behaviourally inert: 0 enables, 0 disables. Together with 156 repeated `set_research` posts, **2,074 of 3,072 delivered gameplay mutations (67.5%) changed nothing**. All of them were logged as SUCCESS / SUBMITTED_UNVERIFIED.

## Evidence base

| Source | Use |
| --- | --- |
| `EVIDENCE/il_*.txt` | IL of the RIMAPI handlers and game methods (forbid, work settings, draft, research, scribe defaults, JSON settings, cache routes) |
| `EVIDENCE/DTO_SHAPE_SCAN.json` | Every allowlisted mutation DTO compared with the RIMAPI wire names |
| `EVIDENCE/SAVE_SETTINGS_SCAN.json` | Base save: `useWorkPriorities` absent; stored priorities per pawn; `drafted` absent |
| `EVIDENCE/LEDGER_SCAN.json` | All 61 Gate B ledgers aggregated, with a per-run replay from the base save |
| `EVIDENCE/FORBID_SAVE_SCAN.json` | Unforbid targets resolved in the base save |
| `EVIDENCE/DELIVERED_REPEAT_SCAN.json`, `WORK_PRIORITY_DETAIL.json` | Repeat payloads; invalid work names; unknown pawns |

Key link: `gateb_frozen_base.rws` and `dialogprobe_W.rws` have the same sha256 (`af6a572e…`). The write-probe baseline readback is therefore the exact Gate B starting state.

## Per-mutation root cause

| Mutation | Request shape | Game semantics | Readback | Root cause | Evidence | Live probe |
| --- | --- | --- | --- | --- | --- | --- |
| Work priority, ranked (1/2/4 onto an enabled type) | MATCH | Stored, but `GetPriority` returns 3 while `useWorkPriorities` is false (the case on this save) | Correct but lossy: shows the effective value, never the stored rank | GAME_SEMANTICS_EXPECTED | VERIFIED_BINARY + VERIFIED_SAVE | No |
| Work type toggle (0 ↔ positive) | MATCH | Takes effect; disabled (incapable) types rejected loudly | RIMAPI omits rows at 0; harness/verifier misread absence | READBACK_BUG (controller side) | VERIFIED_BINARY + VERIFIED_LIVE_PRIOR | No |
| Forbid / unforbid | MATCH | No-op on things without `CompForbiddable` (chunks); RIMAPI still returns Ok | Correct (`IsForbidden` reads the comp); verifier ignores it | GAME_SEMANTICS_EXPECTED (+ RIMAPI silent Ok) | VERIFIED_BINARY + VERIFIED_XML + VERIFIED_SAVE | Yes (LP-01) |
| Draft / undraft | MATCH | Takes effect whenever the value changes | Missing: no drafted field in any DTO | RIMAPI_BUG (interface gap) | VERIFIED_BINARY + VERIFIED_SAVE | Optional (LP-04, combat LOCKED) |
| Research target | MATCH | Invalid targets fail loudly; otherwise plain assignment | Available, not used by the verifier | GAME_SEMANTICS_EXPECTED (repeats are idempotent) | VERIFIED_BINARY + VERIFIED_SAVE | No |
| `stockpile_update` filters | MISMATCH, silently dropped (`allowed_item_*` vs `add_item_*`/`remove_item_*`) | Filter change never applied | n/a | REQUEST_SHAPE_BUG (latent, 0 Gate B uses) | VERIFIED_BINARY | No |
| `growing_zone_create` name | MISMATCH, `name` silently dropped | Zone gets a default label; verifier accepts any growing zone | Possible false ALREADY_SATISFIED | REQUEST_SHAPE_BUG (latent, 0 Gate B uses, 16 Phase 0.5 uses) | VERIFIED_BINARY | No |
| `bill_update` / `bill_suspend` / `bill_delete` | MISMATCH: we send `load_id`, RIMAPI reads `building_id` + `bill_id` from the query | Predicted loud failure | n/a | REQUEST_SHAPE_BUG (latent) | VERIFIED_BINARY; failure text INFERENCE_TO_TEST | Yes (LP-03) |
| `equip_generic_job` | Extra `map_id` query param, unread | Benign | n/a | NONE | VERIFIED_BINARY | No |

Systemic issues:

- **RIMAPI's JSON settings hide field-name bugs.** `MissingMemberHandling=Ignore` plus a snake_case resolver means any misnamed field is dropped with a 2xx response. This is the root of every silent request-shape bug above.
- **Our verifier records inert writes as success.** `_immediate_satisfied` turns any 2xx into SUCCESS for work priority, forbid and research. `READBACK_SPECS` never verifies them. Gate B produced exactly **1** `VERIFIED_EFFECT` in 30,149 intents.
- **RIMAPI cache is off, so not a cause.** Colonist list routes are cached for 1800 ticks when `EnableCaching` is on. It defaults to off and the isolated profile has it off. It becomes a risk if caching is ever enabled.

## Production reliance (Gate B, 61 runs)

| Semantic | Intents | Delivered | Replay verdict | Sources |
| --- | --- | --- | --- | --- |
| `set_work_priority` | 16,596 (55%) | 1,923 | **1,918 inert, 0 effective**, 5 unknown pawn (colonist joined mid-run) | Reflex 15,651 · day-0 playbook 780 · Needle 141 · medical 24 |
| `set_research` | 749 | 216 | 60 effective (first post per run), 156 identical repeats inert | Needle 749 (all RecurveBow) |
| `set_draft` | 211 | 171 | 171 value-changing, 0 same-value (no readback exists) | combat 171 · medical 26 · Reflex 14 |
| `set_forbidden` | 72 | 68 (431 thing ids) | Effective: 420 of 430 first submissions hit items forbidden in the save; 10 unknown | day-0 60 · production 12 |

More detail:

- **Where the 16,596 work-priority intents go.** 14,514 are `UNCHANGED`, meaning the arbiter's 60,000-tick idempotency key blocked them; this is not a game-state check. 159 were rejected. That includes 62 Needle intents with invented work names (`full_work`, `low_value_work`, `Hold medicine reserve`, `food`…) and reflex posts to work types the pawn cannot do (Cooking 36, Growing 10).
- **Why the food reflex never stops.** `food_priority_works_for_pawn` skips a work only when its readback equals 1. In simple mode every present row reads 3, so the guard never fires, and the reflex re-emits for as long as food pressure lasts.
- **The loop watchdog never sees these writes.** `ACTION_NO_EFFECT_LOOP` fired 13 times, only on `goto` and `medical_tend`. The watchdog needs `had_effect=False`, and unverified writes never report that.
- **Phase 0.5 shows the same pattern.** In the Series-4 corpus, `set_work_priority` was 15,070 of 20,644 attributed actions (73%), 95% of them from reflexes.

**No-op share:** 2,074 known-inert delivered mutations out of 3,072 gameplay deliveries (67.5%), or 54.8% of all 3,782 deliveries including save/load/quit. By source: Reflex 1,105, day-0 playbook 780, Needle 173, medical 16.

**Product behaviours that currently have no effect:**

- Fire reflex (Firefighter=1): 540 inert.
- Food reflex chain (Hunting/Growing=1): 565 inert. Domain **food LOCKED**.
- Day-0 work policy: 780 of 780 inert. It targets only rows that are already enabled, so it never enables anything.
- Medical Doctor/Patient priority: 16 inert.
- Needle work families: 17 inert, 62 rejected. Domain **hierarchy LOCKED**.
- Temperature work intents: rank writes would be inert. Domain **temperature LOCKED**; none delivered in Gate B.

**Behaviours that do work:**

- Day-0 unforbid.
- Hunting-weapon unforbid (**actions_equip LOCKED**).
- Draft and undraft (**combat LOCKED**; unverifiable).
- First research target per run.

## Ranked fixes (proposals only; each needs a GO)

1. **SS-FIX-01: binary work-priority precheck in the verifier.** A positive value onto a present row, or 0 onto an absent row, returns ALREADY_SATISFIED without a POST. This removes 1,918 inert POSTs without editing any locked module. It does change outcome labels for locked emitters (food, temperature, hierarchy). Cost S.
2. **SS-FIX-02: truthful readbacks.** Work toggles verified by row presence, forbid by `is_forbidden`, research by the current project; no more 2xx-means-SUCCESS. Needs LP-01. Cost M.
3. **SS-FIX-03: WorkTypeDef enum and priority 0–4** on `WorkPriorityRequest` (deny-by-default). Cost XS.
4. **SS-FIX-04: food guard checks "row present" instead of "== 1".** **food LOCKED**, needs a thaw. Cost XS.
5. **SS-FIX-05: forbid only forbiddable things.** The hunting-equip path is **actions_equip LOCKED**; the day-0 path is not. Needs LP-01. Cost S.
6. **SS-FIX-06: fix `stockpile_update` field names and growing-zone name/verification** (latent). Cost S.
7. **SS-FIX-07: preflight asserting `enableCaching=False`.** Cost XS.
8. **SS-FIX-08: day-0 policy enables capable-but-disabled types** instead of ranking. Needs LP-02. Cost M.
9. **SS-FIX-09: bill routes send `building_id`/`bill_id` in the query** (latent, loud today). Needs LP-03. Cost S.
10. **SS-FIX-10: record the interface gaps** (drafted readback; `useWorkPriorities` read and write). Docs only. Cost XS.

## Live probes needed

- **LP-01 (medium):** forbid, then unforbid, one `Leather_Pig` stack and read `is_forbidden` after each. 2 POSTs.
- **LP-02 (medium):** find a readback that exposes work types a pawn cannot do. 0 POSTs.
- **LP-03 (low):** confirm the bill-route failure mode today and success with the corrected parameters. 2 POSTs.
- **LP-04 (low, combat LOCKED):** check whether the current job can serve as a proxy for drafted state.
- **Not needed:** ranked-priority masking (proven by binary plus save) and the work toggle (prior live readback already shows it).

## Inferences still open (INFERENCE_TO_TEST)

- Game-initiated undrafts between draft posts (the replay assumes none).
- The 10 unforbid first-submissions on items not forbidden at save time were forbidden when sent.
- Reflex rejections for Cooking/Growing are RIMAPI's `WorkTypeIsDisabled` branch; the ledger stores no message.
- Bill routes fail loudly with the current body.
- Stored ranks become live if manual priorities are ever enabled.
