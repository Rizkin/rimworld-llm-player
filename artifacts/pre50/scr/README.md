# P50 Shared Change Requests (SCR)

Drop SCR markdown files here. Naming: `SCR-P50-<NN>-<short-slug>.md`

Integrator (`p50/integration`) applies these to integrator-owned files during Phase 2.

## Template

```markdown
# SCR-P50-NN: Title

- **Author lane:** P50-0X
- **Date:** YYYY-MM-DD
- **Status:** PROPOSED | ACCEPTED | APPLIED | SUPERSEDED

## Contract impact
- [ ] None
- [ ] Listed interfaces in docs/P50_SHARED_CONTRACTS.md: …

## Files to touch (integrator-owned)
- `src/rimplayer/…`

## API / schema diff
- Additive columns / fields / enums: …

## Apply steps
1. …
2. …

## Tests after apply
- `pytest …`
- …

## Rollback
- …

## Dependencies
- Other SCR IDs: …
```

Do not implement SCR body changes in feature worktrees against `loop.py` / `observer.py` / `state.py` / `ledger.py` / `config.py` / `combat.py`.
