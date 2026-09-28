"""Build Phase 1C contract artifacts from live probe results + pinned identity + ledger evidence.

Reads (never writes) src/rimplayer/authorization.py via import to mark allowlist coverage.
Usage: build_contract.py <stamp_dir>
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

sys.path.insert(0, str(C.REPO / "src"))
from rimplayer.authorization import (  # noqa: E402
    DIAGNOSTIC_GET_ROUTES,
    FORBIDDEN_ROUTES,
    allowed_mutations,
)

GB = "artifacts/gate_b_reliability/20260927_234603"
GB_PREP = "artifacts/gate_b_prep/20260927_233624"
P1A = "artifacts/v2_pause_prefs_qual/20260927_210137"

# ---------------------------------------------------------------- classification
DEV_ADMIN_EXACT: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/camera/screenshot/native"): "writes a file to an arbitrary host path and moves the camera (bundled docs)",
    ("POST", "/api/v1/cache/enable"): "server cache configuration (diagnostic)",
    ("POST", "/api/v1/cache/disable"): "server cache configuration (diagnostic)",
    ("POST", "/api/v1/cache/clear"): "server cache configuration (diagnostic)",
    ("POST", "/api/v1/lords/create"): "creates AI lord jobs (god-mode)",
    ("POST", "/api/v1/item/change/image"): "texture/image override",
    ("POST", "/api/v1/builder/copy"): "map copy (god-mode construction)",
    ("POST", "/api/v1/builder/paste"): "map paste / instant construction (god-mode)",
    ("POST", "/api/v1/incident/trigger"): "incident spawning (god-mode)",
    ("POST", "/api/v1/pawns/interactions/force"): "forced social interaction (god-mode)",
    ("POST", "/api/v1/pawns/relations/add"): "instant permanent relation (god-mode)",
    ("DELETE", "/api/v1/pawns/relations/remove"): "relation removal (god-mode)",
    ("POST", "/api/v1/pawn/spawn"): "pawn spawning (god-mode)",
    ("POST", "/api/v1/mods/configure"): "arbitrary mod configuration",
    ("POST", "/api/v1/game/start/devquick"): "dev quick-start",
    ("POST", "/api/v1/item/spawn"): "item spawning (god-mode)",
    ("POST", "/api/v1/faction/change/goodwill"): "goodwill editing (god-mode)",
    ("POST", "/api/v1/faction/goodwill"): "goodwill editing (god-mode)",
    ("POST", "/api/v1/map/weather/change"): "weather modification (god-mode)",
    ("POST", "/api/v1/map/destroy/corpses"): "arbitrary destroy (god-mode)",
    ("POST", "/api/v1/map/destroy/forbidden"): "arbitrary destroy (god-mode)",
    ("POST", "/api/v1/map/destroy/rect"): "arbitrary destroy (god-mode)",
    ("POST", "/api/v1/map/repair/positions"): "arbitrary repair (god-mode)",
    ("POST", "/api/v1/map/repair/rect"): "arbitrary repair (god-mode)",
    ("POST", "/api/v1/map/droppod"): "drop pod spawning (god-mode)",
    ("GET", "/api/v1/core/docs/export"): "documented side effect: writes a docs file into the RIMAPI mod folder",
}
UNKNOWN_EXACT: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/camera/screenshot"): "POST; description says capture + resize/format; side effects (camera/UI state) not documented; not probed",
    ("POST", "/api/v1/builder/check-zone"): "POST validation route; bundled docs do not state it is side-effect free; not probed (allowlisted as zone_validate)",
    ("GET", "/api/v1/docs/export"): "export semantics ambiguous (possible file write); not probed",
}
RISK_TAGS: dict[str, list[str]] = {
    "/api/v1/camera/change/zoom": ["CAMERA_UI"],
    "/api/v1/camera/change/position": ["CAMERA_UI"],
    "/api/v1/camera/follow/pawn": ["CAMERA_UI"],
    "/api/v1/camera/stream/start": ["HOST_SIDE_EFFECT", "NETWORK_LISTENER"],
    "/api/v1/camera/stream/stop": ["HOST_SIDE_EFFECT"],
    "/api/v1/camera/stream/setup": ["HOST_SIDE_EFFECT", "NETWORK_LISTENER"],
    "/api/v1/ui/message": ["UI_INJECTION"],
    "/api/v1/ui/dialog": ["UI_INJECTION"],
    "/api/v1/ui/announce": ["UI_INJECTION"],
    "/api/v1/game/send/letter": ["UI_INJECTION"],
    "/api/v1/ui/window/close": ["UI_WINDOW"],
    "/api/v1/client/learning/mark-learned": ["TUTOR_STATE"],
    "/api/v1/game/select-area": ["UI_SELECTION"],
    "/api/v1/select": ["UI_SELECTION"],
    "/api/v1/deselect": ["UI_SELECTION"],
    "/api/v1/open-tab": ["UI_SELECTION"],
    "/api/v1/game/speed": ["SESSION_TIME"],
    "/api/v1/game/save": ["SESSION_LIFECYCLE", "HOST_FILE_WRITE"],
    "/api/v1/game/load": ["SESSION_LIFECYCLE"],
    "/api/v1/game/main-menu": ["SESSION_LIFECYCLE"],
    "/api/v1/game/quit": ["SESSION_LIFECYCLE"],
    "/api/v1/game/start": ["SESSION_LIFECYCLE"],
    "/api/v1/game/settings/toggle/run-in-background": ["GAME_SETTINGS"],
    "/api/v1/pawn/edit/status": ["GAMEPLAY", "GOD_MODE_FIELDS_IN_DTO"],
}


def classify(method: str, path: str, category: str) -> tuple[str, str, list[str]]:
    key = (method, path)
    if key in DEV_ADMIN_EXACT:
        return "DEV_ADMIN", DEV_ADMIN_EXACT[key], ["GOD_MODE" if "god-mode" in DEV_ADMIN_EXACT[key] else "ADMIN"]
    if key in UNKNOWN_EXACT:
        return "UNKNOWN", UNKNOWN_EXACT[key], []
    if category == "DevToolsController":
        return "DEV_ADMIN", "DevToolsController route", ["ADMIN"]
    if category == "PawnEditController" and path != "/api/v1/pawn/edit/status":
        return "DEV_ADMIN", "PawnEditController direct pawn editing (god-mode)", ["GOD_MODE"]
    if method == "GET":
        return "READ", "GET on a query/list/detail/image route; bundled docs describe no side effect", []
    tags = RISK_TAGS.get(path, ["GAMEPLAY"])
    return "MUTATION", f"{method} changes game/UI/session state (method + path + bundled docs)", tags


# ---------------------------------------------------------------- capability matrix
def cap(cid: str, question: str, status: str, routes: list[str], evidence: list[str], allowlist: list[str] | str,
        notes: str = "", critical: bool = False, evidence_tag: str = "VERIFIED_PRIMARY") -> dict[str, Any]:
    return {"capability": cid, "question": question, "status": status, "routes": routes, "evidence": evidence,
            "evidence_tag": evidence_tag, "allowlist_coverage": allowlist, "critical_for_gate_b": critical,
            "notes": notes}


def capability_rows(probe: dict[str, Any], launch: dict[str, Any], stop: dict[str, Any]) -> list[dict[str, Any]]:
    sse = probe["sse"]
    polls = sse["state_polls"]
    t_span = polls[-1]["t_rel_s"] - polls[0]["t_rel_s"]
    tick_rate = round((polls[-1]["tick"] - polls[0]["tick"]) / t_span, 1) if t_span else None
    seen = sorted(sse["event_type_counts"])
    fs = probe["final_snapshot"]["game_state"]
    rows = [
        cap("pause_state", "Is the game paused (readback)?", "VERIFIED_LIVE",
            ["GET /api/v1/game/state (is_paused)", "SSE gameState.IsPaused"],
            ["PROBE_LOG.jsonl /api/v1/game/state 200", "SSE_EVENT_TYPES.json gameState sample"], "read-only (observer)",
            "Live fields beyond bundled docs: program_state, current_view, is_settings_open, is_mod_settings_open, map_count."),
        cap("pause_cause", "Why is the game paused (authoritative cause)?", "MISSING", [],
            ["No pause-cause/pause-owner field in /game/state, SSE gameState, /ui/windows or /game/settings (live shapes)",
             f"{P1A}/PAUSE_CAUSE_ASSESSMENT.json: M1 pauseOnLoad, M2 letter auto-pause, M3 force_pause dialog all produce is_paused=true with no owner"],
            "n/a", "Partial deterministic inference only: is_paused + /ui/windows force_pause + pinned Prefs (Never/False/True) + letter/message SSE.",
            critical=True),
        cap("open_windows_stack", "Which windows/dialogs are open?", "READ_ONLY",
            ["GET /api/v1/ui/windows"], ["Live shape: list of {window_type, force_pause} only",
                                          f"{GB}/run_14 INCIDENT.json window_types incl. Dialog_NodeTreeWithFactionInfo"],
            "read-only (observer)", "Type names + force_pause readable; nothing else.", critical=True),
        cap("dialog_title_body_options", "Can dialog title/body/options be read?", "MISSING", [],
            ["/api/v1/ui/windows live shape has no title/text/options fields",
             f"{GB} logs: BLOCKING_DIALOG detected category=UNKNOWN title=\"\"",
             f"{GB}/run_14 00_DETECTED.png: options (Accept/Reject/Postpone) visible only via OS capture"],
            "n/a", "Static DLL strings show DialogOptionDto / WindowDialogRequestDto used for RIMAPI-created dialogs (/ui/dialog) and the SSE dialog_option_selected payload, not for reading native dialogs (STATIC_BINARY, not verified).",
            critical=True),
        cap("dialog_option_choose", "Can a native dialog option be chosen?", "MISSING", [],
            ["No choose/select-option route among the 191 live endpoints (NORMALIZED_ENDPOINTS.json)"],
            "n/a", "Acting on dialogs additionally requires the dialogs-domain thaw ADR (locked).", critical=True),
        cap("close_window", "Can a window be closed by type?", "ROUTE_PRESENT_UNVERIFIED",
            ["POST /api/v1/ui/window/close"],
            ["Allowlisted close_window; 0 ledger rows in Gate B; effect on Dialog_NodeTreeWithFactionInfo (which option, if any, is taken) never tested"],
            ["close_window"], "Closing is not choosing; outcome semantics for NodeTree dialogs undocumented - must not be assumed."),
        cap("letters_readback", "Can letters be read (GET)?", "MISSING", [],
            ["No letters GET among 191 endpoints"], "n/a", "See letter_stream.", critical=True),
        cap("letter_stream", "Are new letters pushed (SSE letter_received)?", "ROUTE_PRESENT_UNVERIFIED",
            ["GET /api/v1/events (SSE)"],
            ["SSE route VERIFIED_LIVE (200 text/event-stream, 300 s)",
             "letter_received not observed live (no letter fired in the window)",
             "Static DLL: AllLettersPatch -> letter_received {letter, targets, ticks} (STATIC_BINARY)"],
            "read-only (observer)", "Not advertised in the SSE 'connected' registeredEvents list; that list is incomplete (colonist_ate/message_received arrived without being listed).",
            critical=True, evidence_tag="FIRST_PASS"),
        cap("message_stream", "Are game messages pushed?", "VERIFIED_LIVE", ["GET /api/v1/events (message_received)"],
            ["SSE_EVENT_TYPES.json message_received sample {message{text,def,historical},targets,ticks}"], "read-only (observer)"),
        cap("threat_event_readback", "Threat/incident/alert state readable?", "VERIFIED_LIVE",
            ["GET /api/v1/incidents?map_id", "GET /api/v1/ui/alerts", "GET /api/v1/map/creatures/summary", "GET /api/v1/lords?map_id", "GET /api/v1/quests?map_id"],
            ["PROBE_LOG.jsonl all 200 with typed shapes"], "read-only (observer)",
            "/api/v1/incidents requires map_id; /incidents/top returned []; /incident/chance 500 NullReference (known)."),
        cap("sse_event_types", "Which SSE event types exist?", "VERIFIED_LIVE", ["GET /api/v1/events"],
            [f"observed live: {seen}", "advertised registeredEvents: connected, gameState, gameUpdate, heartbeat, error"],
            "read-only (observer)", "See SSE_EVENT_TYPES.json for static-only names."),
        cap("game_speed_readback", "Current speed level readable?", "MISSING", [],
            ["No speed field in /game/state or SSE gameState (live shapes)"], "n/a",
            f"Deterministic inference available: tick delta between polls ({tick_rate} ticks/s observed ~= speed 1 at 60 TPS nominal)."),
        cap("set_speed_unpause", "Can the controller set speed / unpause?", "VERIFIED_LIVE",
            ["POST /api/v1/game/speed"],
            [f"{P1A}/E1_AUTOPAUSE.json: set_speed 3 via ActionExecutor cleared a native auto-pause (is_paused readback false) on the pinned DLL",
             f"{P1A}/PAUSE_CAUSE_ASSESSMENT.json M3: set_speed 3 does NOT clear a force_pause dialog (3/3)",
             f"{GB} ledger: set_speed UNCHANGED 170"],
            ["set_speed", "pause"], "Verified for unpause only; level readback impossible (see game_speed_readback)."),
        cap("pause_via_speed", "Can the controller pause?", "ROUTE_PRESENT_UNVERIFIED", ["POST /api/v1/game/speed (speed 0)"],
            [f"{GB} ledger: pause REJECTED_PRECONDITION 116, no verified effect"], ["pause"]),
        cap("screenshot_offscreen", "Non-focus / off-screen screenshot?", "ROUTE_PRESENT_UNVERIFIED",
            ["POST /api/v1/camera/screenshot (UNKNOWN class, not probed)", "POST /api/v1/camera/screenshot/native (DEV_ADMIN: host file write)",
             "POST /api/v1/camera/stream/* (network listener)"],
            ["Not probed (non-GET)", f"{GB}/run_14 00_DETECTED.png: OS window capture works without focus (RIMPLAYER_OBSERVED, outside RIMAPI)"],
            "not allowlisted", "OS read-only capture already used by stall_incident; no RIMAPI screenshot route is authorized."),
        cap("work_priority_readback", "Per-pawn work priorities readable?", "VERIFIED_LIVE",
            ["GET /api/v1/colonist/detailed?id", "GET /api/v1/colonists/detailed"],
            ["colonist_work_info.work_priorities: list of {work_type, priority, is_totally_disabled} (13 items on this save)"],
            "read-only (observer)"),
        cap("work_type_toggle", "Turn a work type on/off?", "ROUTE_PRESENT_UNVERIFIED",
            ["POST /api/v1/colonist/work-priority (priority 0 = off)", "POST /api/v1/colonists/work-priority"],
            [f"{GB} ledger: set_work_priority SUBMITTED_UNVERIFIED 1923 / UNCHANGED 14514 / GAME_REJECTED 94; no READBACK_SPEC"],
            ["set_work_priority (single-pawn route only)"], "Readback now known live (work_priorities) -> promotion path to VERIFIED_EFFECT."),
        cap("ranked_work_priority", "Set ranked priority 1-4?", "ROUTE_PRESENT_UNVERIFIED",
            ["POST /api/v1/colonist/work-priority"], ["same ledger evidence as work_type_toggle"], ["set_work_priority"]),
        cap("manual_priorities_mode", "Read/set manual priorities mode (useWorkPriorities)?", "MISSING", [],
            ["No field in /game/settings, /colonist/detailed or any live shape; no route"], "n/a",
            "Inference only: ranked values >1 in work_priorities readback do not prove the mode is on."),
        cap("bills", "Read/add/update/suspend/delete bills?", "ROUTE_PRESENT_UNVERIFIED",
            ["GET /api/v1/buildings/bills?building_id", "POST /api/v1/buildings/bills/add", "PUT /api/v1/buildings/bill/update",
             "PUT /api/v1/buildings/bill/suspend", "DELETE /api/v1/buildings/bill/remove", "PUT /api/v1/buildings/bill/reorder", "DELETE /api/v1/buildings/bills/remove"],
            ["Bill GETs need building_id; save has 0 work tables so read not exercised (404 param missing)", f"{GB} ledger: no bill rows"],
            ["bill_add", "bill_update", "bill_suspend", "bill_delete"], "reorder and remove-all not allowlisted."),
        cap("research", "Set/stop research; read progress?", "ROUTE_PRESENT_UNVERIFIED",
            ["POST /api/v1/research/target", "POST /api/v1/research/stop", "GET /api/v1/research/progress"],
            [f"{GB} ledger: set_research SUBMITTED_UNVERIFIED 216 / UNCHANGED 533", "GET /research/progress VERIFIED_LIVE (current project 'none' on this save)"],
            ["set_research", "stop_research"], "Readback exists live -> promotion path."),
        cap("unforbid", "Set forbidden/unforbidden?", "ROUTE_PRESENT_UNVERIFIED", ["POST /api/v1/things/set-forbidden"],
            [f"{GB} ledger: set_forbidden SUBMITTED_UNVERIFIED 68", "GET /api/v1/map/things exposes is_forbidden (VERIFIED_LIVE read)"],
            ["set_forbidden"], "No READBACK_SPEC yet; is_forbidden readback available."),
        cap("zones_stockpiles", "Create/update/delete stockpiles, growing zones; read zones?", "ROUTE_PRESENT_UNVERIFIED",
            ["POST /api/v1/map/zone/stockpile", "POST /api/v1/map/zone/stockpile/update", "DELETE /api/v1/map/zone/stockpile/delete",
             "POST /api/v1/map/zone/growing", "GET /api/v1/map/zones?map_id", "GET /api/v1/map/zone/growing?map_id"],
            ["GET /map/zones VERIFIED_LIVE (stockpile_A, Growing zone 1 present)", f"{GB} ledger: no zone mutation rows"],
            ["stockpile_create", "stockpile_update", "stockpile_delete", "growing_zone_create"]),
        cap("draft", "Draft/undraft?", "ROUTE_PRESENT_UNVERIFIED", ["POST /api/v1/pawn/edit/status"],
            [f"{GB} ledger: set_draft SUBMITTED_UNVERIFIED 171 / UNCHANGED 38"], ["set_draft"],
            "DTO also carries kill/resurrect/health fields -> FORBIDDEN_STATUS_FIELDS guard."),
        cap("move", "Move a pawn to a cell?", "VERIFIED_LIVE", ["POST /api/v1/pawn/job (JobDef Goto)"],
            [f"{GB}/run_23 ledger: goto VERIFIED_EFFECT 1 (of 585 goto rows)"], ["goto"]),
        cap("generic_job_order", "Arbitrary job order?", "ROUTE_PRESENT_UNVERIFIED", ["POST /api/v1/pawn/job"],
            [f"{GB} ledger: equip_generic_job SUBMITTED_UNVERIFIED 218 / GAME_REJECTED 197"],
            ["direct_pawn_job/goto/attack/equip_generic_job (JobDef in {Goto, Equip, AttackMelee, AttackStatic, Wait_Combat})"],
            "Only single-target JobDefs; arbitrary JobDefs deliberately not allowlisted."),
        cap("policies", "Read/assign outfit/food/drug/medical policies & schedules?", "READ_ONLY",
            ["GET /api/v1/outfits", "GET /api/v1/time-assignments", "GET /api/v1/colonist/detailed (policies_info, medical_policy_id)", "POST /api/v1/colonist/time-assignment"],
            ["Reads VERIFIED_LIVE", "No outfit/food/drug/medical policy assignment route; time-assignment POST present but not allowlisted"],
            "reads only; time-assignment not allowlisted"),
        cap("beds", "Assign bed ownership / bed rest?", "ROUTE_PRESENT_UNVERIFIED", ["POST /api/v1/pawn/medical/bed-rest"],
            [f"{GB} ledger: bed_rest SUBMITTED_UNVERIFIED 11", "No bed-ownership assignment route"], ["bed_rest"],
            "Bed ownership: MISSING."),
        cap("camera", "Move/zoom/follow camera?", "ROUTE_PRESENT_UNVERIFIED",
            ["POST /api/v1/camera/change/zoom", "POST /api/v1/camera/change/position", "POST /api/v1/camera/follow/pawn"],
            ["Not probed (non-GET)"], "not allowlisted"),
        cap("save", "Save game?", "VERIFIED_LIVE", ["POST /api/v1/game/save"],
            [f"{GB_PREP}/SAVE_BASE.json + verify/VERIFY_LOAD.json: save_game via ActionExecutor, file sha recorded, reload verified"],
            ["save_game"], "Ledger outcome_class SUBMITTED_UNVERIFIED (Gate B 587); effect verified by harness file-sha + reload readback."),
        cap("load", "Load game?", "VERIFIED_LIVE", ["POST /api/v1/game/load"],
            [f"work/LAUNCH_LOAD.json (this phase): load_game via ActionExecutor -> Playing, tick {launch.get('post_load_state', {}).get('game_tick')}, {launch.get('load_to_playable_s')} s",
             f"{GB} run_*/LAUNCH_LOAD.json 60/61"], ["load_game"],
            "Ledger outcome_class is SUBMITTED_UNVERIFIED (no READBACK_SPEC for load_game); effect verified by harness readback (map Playing, save sha pinned)."),
        cap("quit", "Quit game gracefully?", "VERIFIED_LIVE", ["POST /api/v1/game/quit"],
            [f"work/STOP.json (this phase): quit_game via ActionExecutor, exited_gracefully={stop.get('exited_gracefully')}",
             "work/LEDGER_PHASE1C.json: exactly 2 actions (load_game, quit_game)"], ["quit_game"],
            "Ledger outcome_class SUBMITTED_UNVERIFIED; effect verified by harness (process exited without terminate fallback)."),
        cap("colonist_count_readback", "Colonist count readback consistent? (run_49)", "VERIFIED_LIVE",
            ["GET /api/v1/game/state colonist_count", "GET /api/v1/colonists", "GET /api/v1/map/creatures/summary", "SSE gameState.ColonistCount"],
            [f"All four agree = {fs.get('colonist_count')} on this save across 21 polls",
             f"{GB}/run_49/RUN_CLOSEOUT.json: living_colonists=0 on Playing map for 301 s (derived from pawn list, not /game/state)"],
            "read-only (observer)", "run_49 anomaly not reproduced; root cause UNKNOWN (see UNKNOWN_CAPABILITIES.json)."),
        cap("power_toggle", "Toggle building power?", "ROUTE_PRESENT_UNVERIFIED", ["POST /api/v1/map/building/power"],
            ["No Gate B rows; historical pre-pin evidence only (not linked to this DLL hash)"], ["toggle_building_power"]),
        cap("designations", "Designate harvest/hunt/mine/deconstruct?", "ROUTE_PRESENT_UNVERIFIED", ["POST /api/v1/order/designate/area"],
            [f"{GB} ledger: tree_harvest/safe_hunt SUBMITTED_UNVERIFIED 123/274, mostly UNCHANGED"], ["designate_area", "tree_harvest", "safe_hunt"]),
        cap("medical_tend", "Order tending?", "ROUTE_PRESENT_UNVERIFIED", ["POST /api/v1/pawn/medical/tend"],
            [f"{GB} ledger: medical_tend UNCHANGED 41 / GAME_REJECTED 27, no verified effect"], ["medical_tend"]),
        cap("blueprint", "Place blueprints?", "ROUTE_PRESENT_UNVERIFIED", ["POST /api/v1/builder/blueprint"],
            [f"{GB} ledger: no rows"], ["blueprint_place"]),
        cap("naming_dialog", "Answer the faction/settlement naming dialog?", "ROUTE_PRESENT_UNVERIFIED",
            ["POST /api/extensions/rimplayer-bridge/naming/* (RimPlayerBridge, not in RIMAPI's 191)"],
            ["Bridge DLL hash unchanged; not exercised this phase"], ["name_faction", "name_settlement", "name_faction_and_settlement"],
            "Pre-existing bridge extension, outside RIMAPI catalog."),
        cap("ui_injection", "Inject letters/dialogs/messages?", "UNSAFE_DEV_ONLY",
            ["POST /api/v1/game/send/letter", "POST /api/v1/ui/dialog", "POST /api/v1/ui/message", "POST /api/v1/ui/announce"],
            ["Route semantics: creates UI content; never needed by the player"], "not allowlisted",
            "Must stay unallowlisted; not a substitute for reading native dialogs."),
        cap("dev_mode_state", "Is dev mode on in the isolated profile?", "VERIFIED_LIVE", ["GET /api/v1/game/settings"],
            ["development_mode=true (live); EditWindow_Log open after load"], "read-only (observer)",
            "Observation only; Phase 1C did not change settings."),
    ]
    return rows


def main(stamp: Path) -> int:
    work = stamp / "work"
    probe = json.loads((work / "PROBE_RESULTS.json").read_text(encoding="utf-8"))
    ident = json.loads((work / "IDENTITY_PRELAUNCH.json").read_text(encoding="utf-8"))
    launch = json.loads((work / "LAUNCH_LOAD.json").read_text(encoding="utf-8"))
    stop = json.loads((work / "STOP.json").read_text(encoding="utf-8"))
    guard = json.loads((work / "GUARD_AFTER.json").read_text(encoding="utf-8"))["comparison"]
    raw = json.loads((stamp / "RAW_ENDPOINTS.json").read_text(encoding="utf-8"))
    eps = raw["data"]["endpoints"]

    # ---------- identity
    dll15 = ident["rimapi"]["assemblies_sha256"]["1.5/Assemblies/RIMAPI.dll"]
    live_ver = probe["live_identity"]["version"]
    identity = {
        "schema": "RIMPLAYER_V2_1_RIMAPI_BUILD_IDENTITY_V1",
        "utc": C.utc(),
        "rimapi": {k: ident["rimapi"][k] for k in ("about", "manifest_sha256", "assemblies_sha256", "loaded_assembly_for_rimworld_1_5",
                                                    "loaded_assembly_basis", "mod_tree_file_count", "mod_tree_sha256")},
        "rimapi_live_version": live_ver,
        "live_mods_list_order": [m.get("package_id") for m in probe["live_identity"]["mods_list"]],
        "rimworld": ident["rimworld"],
        "companion_mods_present": ident["companion_mods_present"],
        "isolated_modsconfig": ident["isolated_modsconfig"],
        "isolated_prefs": ident["isolated_prefs"],
        "code": ident["code"],
        "gate_b_freeze_comparison": ident["gate_b_freeze_comparison"],
        "live_matches_on_disk": live_ver.get("mod_version") == ident["rimapi"]["about"]["modVersion"]
        and live_ver.get("rim_world_version") == ident["rimworld"]["version_txt"].split()[0],
        "mod_tree_unchanged_after_probe": guard["checks"]["rimapi_mod_tree_unchanged"],
        "endpoint_catalog_matches_gate_b": probe["endpoint_catalog"]["matches_gate_b_response_data"],
    }
    C.write_json(stamp / "RIMAPI_BUILD_IDENTITY.json", identity)
    lines = [f"{sha}  {rel}" for rel, sha in sorted(ident["rimapi"]["assemblies_sha256"].items()) if rel.endswith(".dll")]
    (stamp / "RIMAPI_DLL.sha256").write_text(
        "# RIMAPI 1.10.0 (RedEyeDev.RIMAPI) - RimWorld 1.5.4063 loads 1.5/Assemblies/RIMAPI.dll\n"
        + f"{dll15}  1.5/Assemblies/RIMAPI.dll  (LOADED)\n" + "\n".join(lines) + "\n", encoding="utf-8")

    # ---------- normalized endpoints
    allow = allowed_mutations()
    results = probe["read_probe"]["results"]
    by_route: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for rec in results.values():
        by_route[rec["route"]].append(rec)
    skip = probe["read_probe"]["skip_reasons"]
    norm = []
    for e in eps:
        m, p, cat = e["method"], e["path"], e["category"]
        klass, basis, tags = classify(m, p, cat)
        am = allow.get((m, p))
        probe_info: dict[str, Any]
        if m == "GET" and p in by_route:
            recs = by_route[p]
            probe_info = {"probed": True, "calls": [
                {"query": r["query"], "http_status": r.get("http_status"), "success": r.get("success"),
                 "errors": r.get("errors"), "bytes": r.get("bytes"),
                 "top_level_shape": (list(r["data_shape"].keys()) if isinstance(r.get("data_shape"), dict) else r.get("data_shape"))}
                for r in recs]}
        elif p in ("/api/v1/version", "/api/v1/mods/list"):
            probe_info = {"probed": True, "calls": [{"http_status": 200, "note": "step 1 live identity"}]}
        elif p == "/api/v1/dev/endpoints":
            probe_info = {"probed": True, "calls": [{"http_status": raw["http_status"], "note": "called exactly once (operator-authorized); RAW_ENDPOINTS.json"}]}
        else:
            probe_info = {"probed": False, "reason": skip.get(p) or ("non-GET: no write probes in Phase 1C" if m != "GET" else "not planned")}
        norm.append({
            "method": m, "path": p, "category": cat, "description": e.get("description") or "",
            "is_deprecated": bool(e.get("is_deprecated")), "class": klass, "classification_basis": basis, "risk_tags": tags,
            "allowlisted": am is not None, "allowlist_semantics": sorted(am.semantics) if am else [],
            "allowlist_diagnostic_only": bool(am.diagnostic_only) if am else False,
            "forbidden_by_authorization": (m, p) in FORBIDDEN_ROUTES,
            "diagnostic_get_route": (m, p) in DIAGNOSTIC_GET_ROUTES, "probe": probe_info,
        })
    manual = [{"method": "GET", "path": "/api/v1/events", "category": "MANUAL_ROUTE (not in /dev/endpoints)",
               "description": "Server-Sent Events stream", "class": "READ", "classification_basis":
               "live: 200 text/event-stream; DLL strings 'MANUAL ROUTES' / 'Handling /api/v1/events'", "risk_tags": [],
               "allowlisted": False, "probe": {"probed": True, "calls": [{"http_status": probe["sse"]["http_status"], "window_s": probe["sse"]["window_s"]}]}}]
    counts = collections.Counter(n["class"] for n in norm)
    allow_routes = {f"{m} {p}" for (m, p) in allow}
    catalog_routes = {f"{n['method']} {n['path']}" for n in norm}
    normalized = {
        "schema": "RIMPLAYER_V2_1_NORMALIZED_ENDPOINTS_V1", "utc": C.utc(), "source": "RAW_ENDPOINTS.json (live, this phase)",
        "response_data_sha256": raw["response_data_sha256"], "count": len(norm), "counts_by_class": dict(counts),
        "counts_by_method": dict(collections.Counter(n["method"] for n in norm)),
        "allowlisted_in_catalog": sum(1 for n in norm if n["allowlisted"]),
        "allowlisted_outside_rimapi_catalog": sorted(allow_routes - catalog_routes),
        "forbidden_in_catalog": sum(1 for n in norm if n["forbidden_by_authorization"]),
        "mutation_not_allowlisted": sorted(f"{n['method']} {n['path']}" for n in norm if n["class"] == "MUTATION" and not n["allowlisted"]),
        "dev_admin_allowlisted": sorted(f"{n['method']} {n['path']}" for n in norm if n["class"] == "DEV_ADMIN" and n["allowlisted"]),
        "class_legend": {"READ": "GET query/detail/image, no documented side effect",
                         "MUTATION": "changes game/UI/session state",
                         "DEV_ADMIN": "god-mode, dev tools, server/mod config, or host file side effects",
                         "UNKNOWN": "side effects unclear from method+path+bundled docs; not probed"},
        "endpoints": norm, "manual_routes": manual,
    }
    C.write_json(stamp / "NORMALIZED_ENDPOINTS.json", normalized)

    # ---------- SSE
    sse = probe["sse"]
    static_only = ["letter_received", "dialog_option_selected", "date_changed", "fog_updated", "game_loaded", "game_saved",
                   "game_state", "log_message", "new_game_created"]
    sse_out = {
        "schema": "RIMPLAYER_V2_1_SSE_EVENT_TYPES_V1", "route": "GET /api/v1/events", "http_status": sse["http_status"],
        "content_type": sse["content_type"], "window_s": sse["window_s"], "started_utc": sse["started_utc"],
        "finished_utc": sse["finished_utc"], "n_events": sse["n_events"],
        "observed_live": sse["event_type_counts"],
        "first_sample_by_type": sse["first_sample_by_type"],
        "advertised_registered_events": sse["first_sample_by_type"].get("connected", {}).get("registeredEvents"),
        "static_binary_only_not_observed": static_only,
        "static_binary_note": "Names from RIMAPI.dll strings (daa5163c...); STATIC_BINARY evidence, not verified live. letter_received requires a letter to fire inside a window.",
        "heartbeat_interval_s": round(sse["window_s"] / max(1, sse["event_type_counts"].get("heartbeat", 1)), 2),
        "state_polls": sse["state_polls"],
        "dialog_or_letter_windows_seen": len(sse.get("dialog_windows_payloads") or []),
    }
    C.write_json(stamp / "SSE_EVENT_TYPES.json", sse_out)

    # ---------- capability matrix
    rows = capability_rows(probe, launch, stop)
    C.write_json(stamp / "CAPABILITY_MATRIX.json", {
        "schema": "RIMPLAYER_V2_1_CAPABILITY_MATRIX_V1", "utc": C.utc(), "rimapi_dll_sha256": dll15,
        "status_legend": {
            "VERIFIED_LIVE": "read: route returned the expected shape live in Phase 1C; mutation: prior live ActionExecutor ledger/readback evidence of verified effect on this pinned build",
            "ROUTE_PRESENT_UNVERIFIED": "route exists in live catalog; no verified effect on this build",
            "READ_ONLY": "observable live, but no route to act",
            "MISSING": "no route/field in the live catalog or live shapes",
            "UNKNOWN": "cannot be determined without guessing",
            "UNSAFE_DEV_ONLY": "route exists but is injection/dev/god-mode; must stay unallowlisted"},
        "counts_by_status": dict(collections.Counter(r["status"] for r in rows)),
        "rows": rows})

    # ---------- unknowns
    unknowns = [
        {"id": "U1_letter_received_live", "question": "Does SSE letter_received fire on this build and what is the exact payload?",
         "why_unknown": "No letter fired during the 300 s window; static strings only.", "resolve_by": "longer passive SSE window during natural play (no injection)"},
        {"id": "U2_close_window_nodetree_semantics", "question": "What does POST /ui/window/close do to Dialog_NodeTreeWithFactionInfo (default option? none? side effects)?",
         "why_unknown": "Never exercised; bundled docs describe closing by type only.", "resolve_by": "separately authorized write probe under dialogs-domain thaw ADR"},
        {"id": "U3_camera_screenshot_side_effects", "question": "Is POST /camera/screenshot free of camera/UI side effects and does it work unfocused/minimized?",
         "why_unknown": "Non-GET, not probed.", "resolve_by": "separately authorized write probe"},
        {"id": "U4_check_zone_side_effects", "question": "Is POST /builder/check-zone side-effect free?", "why_unknown": "Not documented; not probed.",
         "resolve_by": "bundled source/docs review or authorized probe"},
        {"id": "U5_docs_export", "question": "Does GET /api/v1/docs/export write files?", "why_unknown": "Ambiguous; not probed.",
         "resolve_by": "bundled docs/source review"},
        {"id": "U6_run49_zero_colonists", "question": "Why did run_49 report living_colonists=0 on a Playing map for 301 s?",
         "why_unknown": "Not reproduced (all four count sources agreed = 2 this phase); run_49 derived count came from the pawn list.",
         "resolve_by": "log both /game/state colonist_count and pawn-list count at load in future runs"},
        {"id": "U7_manual_priorities_mode", "question": "Is manual work-priority mode on in the save?", "why_unknown": "No readable field.",
         "resolve_by": "interface-gap decision (see INTERFACE_GAP_CANDIDATES.json)"},
        {"id": "U8_dialog_option_selected_scope", "question": "Does dialog_option_selected fire for native NodeTree dialogs chosen by the user?",
         "why_unknown": "Static strings only; not observed.", "resolve_by": "passive SSE during a natural dialog"},
        {"id": "U9_development_mode_true", "question": "Why is development_mode=true in the isolated profile, and does it matter?",
         "why_unknown": "Observed live; Prefs pin covers pause/background keys only.", "resolve_by": "operator review of isolated Prefs devMode key (no change made in Phase 1C)"},
    ]
    C.write_json(stamp / "UNKNOWN_CAPABILITIES.json", {"schema": "RIMPLAYER_V2_1_UNKNOWN_CAPABILITIES_V1", "utc": C.utc(), "unknowns": unknowns})

    # ---------- interface gap candidates (5 questions each)
    def gap(cid: str, critical: bool, q1: str, q2: str, q3: str, q4: str, q5: str, verdict: str) -> dict[str, Any]:
        return {"capability": cid, "critical": critical, "q1_other_rimapi_route": q1, "q2_isolated_config": q2,
                "q3_deterministic_inference": q3, "q4_os_readonly_observation": q4, "q5_companion_mod_worthy": q5, "verdict": verdict}

    gaps = [
        gap("dialog_title_body_options", True,
            "NO: /ui/windows exposes window_type + force_pause only; /ui/dialog creates dialogs, does not read them.",
            "NO: no Prefs/config exposes dialog content.",
            "PARTIAL: window_type (e.g. Dialog_NodeTreeWithFactionInfo) + force_pause + preceding message/letter SSE identify the dialog class, not its options.",
            "YES (read-only): OS window capture already records options (run_14 00_DETECTED.png); text extraction would need OCR -> fragile.",
            "YES if the operator wants the controller to answer dialogs: reading Window.* text/options is a few lines in a Harmony-free companion read route.",
            "INTERFACE_GAP"),
        gap("dialog_option_choose", True,
            "NO: no choose route; /ui/window/close closes by type (semantics for NodeTree untested, U2).",
            "NO.", "NO: choosing cannot be inferred.",
            "NO: OS input injection would violate the no-focus/no-input posture.",
            "YES, but only after the dialogs-domain thaw ADR; otherwise keep BLOCKING_DIALOG hold + closeout.",
            "INTERFACE_GAP (locked behind dialogs thaw ADR)"),
        gap("pause_cause", True,
            "NO: no pause-owner field anywhere.",
            "PARTIAL: Prefs pinned (automaticPauseMode=Never, pauseOnLoad=False, runInBackground=True) removes M1/M2 mechanisms.",
            "YES (mostly): with Prefs pinned, is_paused=true + force_pause window => dialog pause; is_paused=true + no force_pause window => unowned (log + resume via set_speed, verified).",
            "Not needed.",
            "NO for now: inference + pinned Prefs covers Gate B observations.",
            "NO_BRIDGE (deterministic inference)"),
        gap("letters_readback", True,
            "PARTIAL: SSE letter_received (static evidence, route verified live, event not yet observed).",
            "NO.", "PARTIAL: message_received + /ui/alerts + /incidents history + creatures summary cover threat detection.",
            "YES: OS capture.",
            "NO unless U1 shows letter_received does not fire.",
            "NO_BRIDGE pending U1 (passive SSE verification)"),
        gap("game_speed_readback", False,
            "NO.", "NO.", "YES: tick delta per wall second across polls (observed ~60 ticks/s at speed 1).",
            "Not needed.", "NO.", "NO_BRIDGE (deterministic inference)"),
        gap("screenshot_offscreen", False,
            "UNKNOWN: POST /camera/screenshot not probed (U3); /native is DEV_ADMIN.",
            "NO.", "n/a",
            "YES: OS PrintWindow-style capture works minimized/unfocused (Gate B incidents).",
            "NO.", "NO_BRIDGE (OS read-only capture)"),
        gap("manual_priorities_mode", False,
            "NO.", "NO: not in Prefs; it is a per-save game setting.",
            "PARTIAL: set ranked priorities and read back work_priorities values; mode itself unreadable.",
            "PARTIAL: Work tab screenshot would need opening the tab (UI mutation).",
            "MAYBE later (tiny read+toggle route) if ranked priorities matter for Phase 2 play quality.",
            "DEFER (not blocking)"),
        gap("bed_ownership", False, "NO: only medical bed-rest.", "NO.", "NO.", "NO.", "LOW priority.", "DEFER (not blocking)"),
        gap("policy_assignment", False, "NO: policies readable only.", "NO.", "n/a", "NO.", "LOW priority.", "DEFER (not blocking)"),
    ]
    C.write_json(stamp / "INTERFACE_GAP_CANDIDATES.json", {"schema": "RIMPLAYER_V2_1_INTERFACE_GAP_CANDIDATES_V1", "utc": C.utc(),
                                                            "default": "NO_BRIDGE", "candidates": gaps})
    report = {
        "schema": "RIMPLAYER_V2_1_INTERFACE_GAP_REPORT_V1", "utc": C.utc(), "phase": "PHASE_1C_RIMAPI_BUILD_CONTRACT",
        "rimapi_dll_sha256": dll15,
        "critical_missing": ["dialog_title_body_options", "dialog_option_choose"],
        "critical_resolved_without_bridge": {"pause_cause": "deterministic inference + pinned Prefs",
                                             "letters_readback": "SSE letter_received route present (verify passively, U1) + message/alert/incident reads"},
        "non_critical_missing": ["game_speed_readback (inferable)", "manual_priorities_mode", "bed_ownership", "policy_assignment"],
        "gate_b_link": "4/60 Gate B terminals were Dialog_NodeTreeWithFactionInfo (runs 14/23/35/36): RIMAPI can detect (type + force_pause) but cannot read options or choose.",
        "recommendation": "NO_BRIDGE by default. The only true interface gap is native dialog content + option choice. Keep the current BLOCKING_DIALOG hold + structured closeout. If the operator wants the controller to resolve dialogs, that needs (1) the dialogs-domain thaw ADR and (2) a separate GO for a minimal read-only companion route for Window title/text/options, with choice as a later, separately authorized step.",
        "companion_mod_started": False,
        "operator_decisions": [
            "Phase 2 (typed commitments + monitoring) on current RIMAPI contract, dialogs stay HOLD/closeout", 
            "OR interface-gap work: dialogs-domain thaw ADR + companion read route for dialog options (separate GO)",
            "Authorize passive-only SSE verification of letter_received / dialog_option_selected (no injection) - optional",
            "Authorize write probes for promotion to VERIFIED_EFFECT (work priority, research, forbidden, draft) - optional"],
    }
    C.write_json(stamp / "INTERFACE_GAP_REPORT.json", report)
    print(json.dumps({"counts_by_class": dict(counts), "allowlisted_in_catalog": normalized["allowlisted_in_catalog"],
                      "allowlisted_outside": normalized["allowlisted_outside_rimapi_catalog"],
                      "mutation_not_allowlisted": len(normalized["mutation_not_allowlisted"]),
                      "dev_admin_allowlisted": normalized["dev_admin_allowlisted"],
                      "cap_status": dict(collections.Counter(r["status"] for r in rows))}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
