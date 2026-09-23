# Dialogs qualification REPORT

- ok: `True`
- bridge_health_ok: `True`
- naming_e2e_ok: `True`
- unknown_fail_closed_ok: `True`
- pause_ownership_ok: `True`
- multi_window_ok: `True`
- retry_same_name_ok: `True`
- no_llm_naming: `True`
- savedata: `D:\Rim_worldplayer\runtime\rimworld_data`
- failure_class: `none`

## Naming E2E

- window_types_seen: `['Dialog_NamePlayerFactionAndSettlement']`
- assigned_names: `['Faction-001', 'Colony-001']`
- verified_faction: `Faction-001`
- verified_settlement: `Colony-001`
- windows_absent: `True`
- ticks_advanced: `True`
- path: `detect → SPECIAL_HANDLER → Faction-001/Colony-001 → ActionIntent → ActionExecutor → RimPlayerBridge → verify name → close → /ui/windows absent → ticks advance`
- reason: ``

## Offline fixtures

- `unknown_fail_closed_ok`: `True`
- `pause_ownership_ok`: `True`
- `multi_window_ok`: `True`
- `retry_same_name_ok`: `True`
- `no_llm_naming`: `True`
- `ok`: `True`
- `assigned_names`: `['Colony-001']`
- `resolved_externally`: `True`
