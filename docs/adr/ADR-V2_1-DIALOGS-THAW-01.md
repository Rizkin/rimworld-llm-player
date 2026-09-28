# ADR-V2_1-DIALOGS-THAW-01 — Scoped dialogs thaw: close `Dialog_NodeTreeWithFactionInfo`

| Field | Value |
| --- | --- |
| Status | ACCEPTED (operator-authorized, 2026-09-28) — scoped thaw, probe + allowlist entry only |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR), ADR-V2.1-007 (outcome truth) |
| Locked domain | `dialogs` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13) |
| Blocker | `B-DIALOG-TERMINAL` (Gate B 4/60 trials ended `UNHANDLED_DIALOG`) |
| Baseline | `main` @ `da77933` |

## 1. Context

Gate B (`artifacts/gate_b_reliability/20260927_234603/`) ended 4 of 60 trials (runs 14/23/35/36, ticks
411999/432999/573999/406999) on a native `Dialog_NodeTreeWithFactionInfo` that force-paused the game
(`is_paused=true`, speed 0, `pause_owner=None`). The run_36 OS capture (`00_DETECTED.png`) shows the
**Transport pod crash** quest offer ("An inventor named Fischer is crashing in a transport pod nearby",
paralytic abasia) with options *Accept* / *Reject* / *Jump to location* / *Postpone* (greyed).

Phase 1C (`artifacts/rimapi_build_contract/20260928_161738/`) pinned RIMAPI 1.10.0 and found:

- `GET /api/v1/ui/windows` returns only `{window_type, force_pause}` per window (`READ_ONLY`).
- Dialog title/body/options and option choice are `MISSING` (true interface gap).
- `POST /api/v1/ui/window/close` is present and already allowlisted as the generic `close_window`
  semantic (used for naming / startup popups), but its effect on NodeTree dialogs is
  `ROUTE_PRESENT_UNVERIFIED`.

## 2. Verified route contract (not guessed)

Source precedence: live endpoint catalog (Phase 1C `NORMALIZED_ENDPOINTS.json`, one live
`GET /api/v1/dev/endpoints`, data sha `9f527ab1…` = Gate B dump) and the bundled RIMAPI 1.10.0 docs
`D:\Games\RimWorld\Mods\RIMAPI\docs\_api_macroses\controllers\UIController.yml`.

- Method / route: `POST /api/v1/ui/window/close`.
- Body: `{"window_types": [<type name>], "force_pause_only": <bool>}`.
- Matching: by **type name**, case-insensitive **substring** (`"Log"` matches `EditWindow_Log`). There is
  no integer window id; the route cannot target one window instance.
- Default when `window_types` is omitted/empty and `force_pause_only=true`: closes **every**
  force-pause window.
- Response (docs): `data = {closed_count, closed_windows[]}`.
- Semantics for NodeTree dialogs (which option, if any, RimWorld applies on close) are **undocumented**.
  Closing is not choosing; any quest/faction effect must be measured, never assumed.

## 3. Decision

Thaw the `dialogs` domain for exactly one window type and one action:

| Item | Scope |
| --- | --- |
| Window type | `Dialog_NodeTreeWithFactionInfo` only (exact full type name) |
| Action | close via `POST /api/v1/ui/window/close` only; no option choice, no text read, no other route |
| New semantic | `close_faction_info_dialog` (separate from generic `close_window`) |
| DTO | `FactionInfoDialogCloseRequest` (`extra="forbid"`, strict): `window_types` = exactly `["Dialog_NodeTreeWithFactionInfo"]`, `force_pause_only` = `true` only |
| Permitted sources | `lifecycle` (future production owner) and `dialog_qualification` (probe now) |
| Precondition | executor readback of `/api/v1/ui/windows` must show the type open, otherwise nothing is posted (`ALREADY_SATISFIED` / `UNCHANGED`) |
| Readback | `ui.windows[Dialog_NodeTreeWithFactionInfo] absent`; `VERIFIED_EFFECT` only when present before and absent after |

**Exclusivity guard.** Because RIMAPI matches by substring and closes all force-pause windows by default,
the generic `close_window` semantic is narrowed so it can no longer reach this dialog: it must name at
least one window type, and no named type may be a (case-insensitive) substring of
`Dialog_NodeTreeWithFactionInfo`. All current `close_window` emitters (lifecycle startup confirm,
blocking-dialog manager naming/close, `dialogs.dismiss_blocking`) already pass explicit
naming/log window types, so their behavior is unchanged.

**This ADR authorizes the qualification probe and the allowlist entry only.** It does **not** wire the
close into the production control plane: the lifecycle `BLOCKING_DIALOG` hold path, the blocking-dialog
manager and the GameLoop keep their current fail-closed behavior (hold → one `UNHANDLED_DIALOG`
closeout). Production wiring requires a **separate operator GO** after live results are reviewed.

## 4. Ownership (ADR-006 fields)

### Current owner

- Detection / classification: `blocking_dialog` package + lifecycle `BLOCKING_DIALOG` hold path
  (Phase 1B). `Dialog_NodeTreeWithFactionInfo` is classified `UNKNOWN` → escalate, block planning,
  hold, terminal `UNHANDLED_DIALOG`. No component closes it today.

### Proposed responsibility

- **Now:** the qualification probe (`source="dialog_qualification"`) may emit at most 2
  `close_faction_info_dialog` intents per disposable save, through `ActionExecutor`, only while
  `/ui/windows` shows the type.
- **Future (not authorized by this ADR):** the lifecycle `BLOCKING_DIALOG` path
  (`source="lifecycle"`) would emit one close per incident instead of holding to terminal.

### Arbitration priority

- `P0_LIFECYCLE`, `ActionClass.IMMEDIATE`. Runs only while the game is force-paused by the dialog,
  so it cannot contend with Reflex / Needle / Council map intents (map-progression intents are already
  deferred under an unowned pause). Single writer remains `ActionExecutor`; `authorize()` enforces the
  source restriction and DTO.

### Override semantics

- No planner, Council, Needle, Commander, Grand, cloud model, Reflex or playbook may emit or override
  this semantic. It is **not** in the Needle semantic registry, the Needle catalogue, cloud tool
  schemas, Council/Grand models or the capability router; a unit test pins that.
- Operator override: none needed — the default remains hold + closeout.
- If a close attempt does not verify (window still present), the caller stops after the bounded
  attempt budget (probe: 2) and falls back to the existing hold/closeout; no loop.

### Rollback

- Remove `close_faction_info_dialog` from `authorization.py` (semantic, request-model override, source
  set), `FactionInfoDialogCloseRequest` from `models.py`, the verifier readback and the
  `READBACK_SPECS` entry. The generic `close_window` exclusivity guard may stay (it only forbids
  reaching this dialog). No ledger migration: rows are ordinary `actions` rows with
  `semantic='close_faction_info_dialog'`.
- Trigger rollback if a close produces an unmeasured side effect (goodwill, quest acceptance/failure,
  pawn join/kill) or a new blocking dialog in the probe.

### Tests

- `tests/unit/test_dialogs_thaw_close.py`:
  - exact type accepted; other window types, substrings, extra list entries and
    `force_pause_only=false` rejected;
  - unknown fields rejected (`extra="forbid"`);
  - non-lifecycle / non-qualification sources rejected (and missing source rejected);
  - generic `close_window` cannot reach the dialog (omitted/empty types, exact, substring);
  - existing naming/log `close_window` bodies still authorized;
  - semantic absent from Needle registry/catalogue, planner tool index, Council/Grand/cloud sources;
  - executor: no POST when `/ui/windows` lacks the type; `VERIFIED_EFFECT` when it disappears;
    `NO_EFFECT` when it stays.
- Live (this task): disposable-save probe per operator brief; outcome recorded in
  `artifacts/dialog_thaw_probe/<stamp>/DIALOG_CLOSE_RESULT.json`.

### Re-lock condition

The domain returns to fully `LOCKED` (and this semantic is rolled back) when any of:

1. the live probe shows a side effect other than the window closing (goodwill/faction/quest/pawn
   change attributable to the close) or a new blocking dialog;
2. the operator declines production wiring after reviewing live results;
3. RIMAPI build identity changes from the pinned 1.10.0 DLL (sha `daa5163c…7304`);
4. any code outside the permitted sources emits the semantic.

If the operator later approves production wiring, a follow-up ADR (or an amendment to this one) must
define the lifecycle integration, live re-qualification and the new re-lock condition.

## 5. Consequences

- `dialogs` stays `CHANGE_POLICY=LOCKED` for every other dialog type and every other action.
- `B-DIALOG-TERMINAL` remains open until production wiring is separately authorized and live-proven.
- Needle / cloud surfaces are unchanged.
