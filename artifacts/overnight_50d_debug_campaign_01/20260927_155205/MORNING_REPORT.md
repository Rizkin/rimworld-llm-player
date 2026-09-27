# Morning report — OVERNIGHT-50D-DEBUG-CAMPAIGN-01 / stamp 20260927_155205

## Outcome

The single attempt ran and ended after **461.7s** of wall time, far short of the 9h30 wall.
The controller exited with code 2 (`CONTROLLER_EXIT`). Underneath, it raised `ENGINEERING_SIMULATION_STALLED`
(`GLOBAL_RECOVERY_DEADLINE_EXCEEDED` at `START_WAIT_PLAYABLE`).
There was exactly one stall incident: `stall_243471_97b75a2736`, frozen at tick 243471.
This is not a Gate 9B result, not a soak50 result, and it does not explain Series-4.

| Score | Value |
|---|---|
| #2 ROOT_CAUSE_EVIDENCE | hypothesis |
| #3 DETECTOR_CONTRACT | FAIL |
| #4 AUTONOMOUS_RECOVERY | NOT_PROVEN |
| RECOVERY_RESULT | ENGINEERING_SIMULATION_STALLED |
| VISUAL_EVIDENCE | FAILED |

## Operator setup

- **Launch:** the existing `rimplayer.launcher.Launcher` (`create_session` then `launch`) started RimWorld with
  `-savedatafolder=D:\Rim_worldplayer\runtime\rimworld_data`. The isolated ModsConfig order was verified as exact.
- **Save load:** `rimplayer_B` (sha verified) was loaded through `SaveManager.load` and ActionExecutor `load_game`
  (POST `/api/v1/game/load`, allowlisted). `Observer.wait_until_playable` confirmed the loaded map. The agent made
  no focus, mouse, keyboard, restore or dialog actions.
- **Provenance:** the marker was re-asserted after load so that its mtime is at or after the start of PID 21312.
- **Attestation:** declined (`false`, `""`, `null`).

## Preflight (fail-cheap)

| Step | Name | Result |
|---|---|---|
| 1 | isolated_session_provenance_bound_to_pid | PASS |
| 2 | rimworld_pid_present | PASS |
| 3 | current_save_name_and_sha256 | PASS |
| 4 | rimapi_health_doctor_once | PASS |
| 5 | hwnd_belongs_to_pid | PASS |
| 6 | passive_screenshot_smoke | PASS |
| 7 | code_and_config_fingerprint | PASS |
| 8 | attestation_fields_written | PASS |
| 9 | RUN_START | 2026-09-27T10:26:02.493989+00:00 |

## Stall incident timeline (UTC)

- **10:26:04:** at attach, the controller called focus on the RimWorld window.
- **10:26:49–10:27:35:** the window became iconic (rect -32000) and stayed that way. The cause is not attributed.
- **10:27–10:29:** a first threat went through THREAT_DETECTED, DRAFT, ENGAGE and CLEAR. Ticks kept advancing, so the
  game did not pause.
- **10:30:20:** `combat_phase=PREPARE` and high alerts went from 5 to 6 (tick 243387).
- **10:30:22–23:** combat issued `set_draft` (ticks 243443 and 243471). Tick 243471 is where the game froze, at speed 0
  with `pause_owner=None`.
- **10:30:30.586:** detector T0, which is the first loop observation of the frozen tick.
- **10:31:36.704:** the stall candidate was created, **66.119s** after T0. The bound is 63s.
- **10:31:49, 10:32:14, 10:32:40:** three soft cycles, each classified `paused_unknown`. None of them unpaused the game.
- **10:32:40:** strong restart began with 49.8s of budget left.
  - Stop took about 7s.
  - `START_WAIT_API` took 27.6s.
  - `START_WAIT_PLAYABLE` ran out of time.
- **10:33:23.58:** terminal, **172.996s** after the production T0 (bound 181s).
  Measured from the real last tick advance, the gap is in the range [180.16, 181.548] s.

## Root cause (hypothesis)

RimWorld native auto-pause (isolated Prefs automaticPauseMode=MajorThreat) fired when a new threat appeared (combat_phase=PREPARE, active_high_alerts 5->6 at tick 243387, 10:30:20Z; combat set_draft 10:30:22-23Z). Game then sat at speed=0 with pause_owner=None, no force-pause dialog, only ImmediateWindows. Lifecycle classifies this as paused_unknown and by design never unpauses; it counts 3 soft cycles (~26s each) then strong restart, which cannot fit the remaining ~50s budget.

Why this is not decisive:
- No RimWorld-side evidence of the pause source (Player-prev.log has no pause/letter lines; RIMAPI letter stream was not harvested and the wrapper may not call RIMAPI).
- Frames are 160x28 captures of a minimized window, so the pause UI/letter is not visible.
- Earlier threat at 10:27Z (THREAT_DETECTED->DRAFT->ENGAGE) did not pause the game, so the MajorThreat trigger for the second event is inferred, not observed.

Ruled out or weakened:
- Window minimization alone: window was iconic from ~10:27Z and ticks advanced for ~3 min afterwards (runInBackground=True).
- Process hang: IsHungAppWindow false, RIMAPI answered (version probes ok, GET /map/buildings last route).
- Controller-owned pause: no pause/set_speed(0) action in the freeze window; last pause action was REJECTED at 10:26:18Z and followed by set_speed 3 at 10:27:05Z.

## Detector contract (#3): FAIL

- **Candidate latency:** 66.119s against a bound of 63s. **FAIL.**
- **Same T0** across the detector, forensics and deadline: True.
- **Terminal latency:** 172.996s against a bound of 181s, with deadline slip
  0.0 ms. This part passes.
- progress_detector.timing_fields sets DETECTOR_BOUND_VIOLATED only when monotonic > T0+180s; it does not check the 60s(+3s) candidate bound, so false here does not contradict the 66.1s candidate.

## Visual evidence: FAILED

- Window iconic at rect left/top=-32000 for the whole incident; production machine class WINDOW_NOT_CAPTURABLE.
- Sequence frames: 1 distinct sha256 across 4 frames, 160x28 title-bar-only images; 00_DETECTED.png is 93 bytes.
- Production RESULT.json says STALL_VISUAL_EVIDENCE=OK and VISUAL_SEQUENCE.json confidence WEAK; the independent score overrides both because no frame shows game content.
- Preflight passive capture smoke (2,391,975-byte map frame) PASSED, so the capture path works when the window is not minimized.

## Window and process timeline (wrapper OS telemetry, no RIMAPI)

| UTC | RimWorld PIDs | iconic | rect |
|---|---|---|---|
| 2026-09-27T10:26:03.551345+00:00 | [21312] | False | {'left': 0, 'top': 0, 'right': 2560, 'bottom': 1080} |
| 2026-09-27T10:27:35.779567+00:00 | [21312] | True | {'left': -32000, 'top': -32000, 'right': -31840, 'bottom': -31972} |
| 2026-09-27T10:32:58.167588+00:00 | [68236] | False | {'left': 0, 'top': 0, 'right': 2560, 'bottom': 1080} |

## Evidence-lane notes

- The wrapper made no RIMAPI calls: `rimapi_http` was false on every telemetry and heartbeat record.
- Heartbeats: 11. Controller stderr was empty, and the controller logged to stdout.
- 2 OS-telemetry records took their game fields from an older
  SQLite run. Treat game_tick in the early telemetry as stale. The authoritative ticks are in the SQLite harvest and
  in `COLONY_SNAPSHOTS.jsonl`.
- There was one OpenRouter council call in the run and 2 cloud-planner
  timeout(s). The provider was fenced during the stall.
- The baseline `rimplayer_B` save is unchanged. The controller writes its checkpoints to `rimplayer_A`.

## Deviations

- operator_setup/launch_and_load.py composes the existing Launcher, SaveManager+ActionExecutor load_game and Observer; no new launcher logic, no src/config edits.
- Launcher writes the provenance marker before Popen; marker was re-asserted via existing Launcher.create_session() after load, only while the spawned PID was the sole RimWorld process.
- run_campaign.py copy carries evidence-lane robustness edits beyond the listed checks (psutil-free ctypes process helpers, bytecode excluded from fingerprint, exception-safe heartbeat, SQLite game fields from dashboard_metric_samples). Wall-stop behavior unchanged.
- Controller's own production attach focus call ran at run start (not agent-issued).
- Production strong restart replaced RimWorld PID 21312 with 68236.

## Proposed fixes (not applied; code frozen)

- `ANALYSIS/PROPOSED_FIX_01_rimworld_autopause_owner.json`: Recognize RimWorld native auto-pause instead of treating it as paused_unknown
- `ANALYSIS/PROPOSED_FIX_02_strong_restart_budget.json`: Strong restart path cannot fit inside the 180s global deadline after 3 soft cycles
- `ANALYSIS/PROPOSED_FIX_03_detector_candidate_latency.json`: Stall candidate created at 66.1s (>60s+3s) because detection is polled at loop cadence
- `ANALYSIS/PROPOSED_FIX_04_window_focus_minimize.json`: Attach-time focus_rimworld_window and fullscreen-sized window led to an iconic window
- `ANALYSIS/PROPOSED_FIX_05_controller_crash_and_pawn_job.json`: SimulationStalledError crashes cmd_run (exit 2); pawn/job NullReference while paused
- `ANALYSIS/PROPOSED_FIX_06_wrapper_evidence_lane.json`: Wrapper/evidence-lane fixes for the next campaign stamp (not src/)

## End state

The production strong restart replaced RimWorld PID 21312 with PID 68236. PID 68236 was left running, and neither the
agent nor the wrapper killed any process. No src/ edits and no commits were made.
