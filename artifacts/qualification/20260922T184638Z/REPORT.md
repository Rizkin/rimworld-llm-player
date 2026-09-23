# Qualification REPORT

## EXECUTIVE SUMMARY

Combat NOT_TESTABLE. wave1=False stand_down=False wave2=False failure_class=NOT_TESTABLE reason=hostiles_seen_but_no_draft_within_bound. NOT_TESTABLE means no second natural threat within the bound — not a fake PASS.

- run_id: `20260922T184638Z`
- created_at: `2026-09-22T18:46:38.704723+00:00`
- READY_FOR_GATE_9B: `false`
- stopped: `False`
- stop_reason: `none`

## GATES

- `offline`: `OFFLINE_PASS`
- `environment`: `NOT_RUN`
- `cloud`: `LIVE_EXERCISED`
- `lifecycle`: `LIVE_EXERCISED`
- `dialogs`: `E2E_PASS`
- `actions`: `E2E_PASS`
- `combat`: `NOT_TESTABLE`
- `hierarchy`: `NOT_RUN`
- `dashboard`: `NOT_RUN`
- `faults`: `NOT_RUN`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Live phase:combat`: result=`NOT_TESTABLE` offline=`OFFLINE_PASS` e2e=`NOT_TESTABLE` limitation=`hostiles_seen_but_no_draft_within_bound`

## FAILURES FOUND

- `Q-001` `Live phase:combat`: NOT_TESTABLE

## NEXT

Wait for a natural threat / use a save with hostiles, then `python -m rimplayer qualify combat`.
