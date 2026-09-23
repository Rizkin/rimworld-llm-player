# SHARED_CHANGE_REQUESTS — temperature blockers-03 (Track B)

Owned temperature path is offline-complete for classifier + safe-cell read.
Coordinator must land the items below before Goto can succeed live.

## 1. `observer.py` — unwrap `/api/v1/map/rooms` data

Live RIMAPI returns:

```json
{ "rooms": [ { "id", "role_label", "temperature", "cells_count", ... } ] }
```

Current poll path:

```python
rooms = raw.get("/api/v1/map/rooms") or []
self.state.rooms = rooms if isinstance(rooms, list) else []
```

When `data` is a dict, rooms are discarded (`[]`). Unwrap:

```python
payload = raw.get("/api/v1/map/rooms")
if isinstance(payload, dict):
    payload = payload.get("rooms")
self.state.rooms = [row for row in (payload or []) if isinstance(row, dict)]
```

Without this, `find_temperature_safe_cell` never sees live rooms (beds alone still work when present).

## 2. `authorization.py` — allow semantic `seek_temperature_safety`

`POST /api/v1/pawn/job` currently allows:

```text
direct_pawn_job, equip_generic_job, goto, attack
```

Temperature safety emits `semantic=seek_temperature_safety` (kind=goto, PawnJobRequest body).
`mutation_for_semantic` returns None → `CAPABILITY_MISSING`; even with method/route set,
`authorize` rejects the semantic.

Add `seek_temperature_safety` to that mutation's `semantics` set. Do not change combat's `goto`.

## 3. Optional: `state.compute_derived` shelter count

`shelter = sum(1 for room in state.rooms if room.get("is_outdoors") is False)` never
counts live rooms (no `is_outdoors`). Prefer `cells_count > 0 and not is_doorway` when
present. Not required for Track B Goto emit.

## Not requested

- No survival-pack / live RimWorld from this track.
- No bridge rebuild.
- Do not edit combat / food / power / medical for temperature.
