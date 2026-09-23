# Actions qualification REPORT

- ok: `True`
- required_pass: `['pause_resume', 'speed', 'save', 'set_forbidden', 'stockpile', 'growing_zone', 'blueprint', 'research', 'work_priority', 'draft', 'undraft', 'movement']`
- required_fail: `[]`
- not_testable: `['equipment', 'medical', 'bills']`
- idempotency_ok: `True`
- write_timeout_reconcile_ok: `True`
- bridge_health_ok: `True`
- savedata: `D:\Rim_worldplayer\runtime\rimworld_data`
- failure_class: `none`

## Per-action results

- `pause_resume`: status=`PASS` result=`pause=SUCCESS;resume=SUCCESS` verified=`True` reason=``
- `speed`: status=`PASS` result=`SUCCESS` verified=`True` reason=``
- `save`: status=`PASS` result=`ACCEPTED_PENDING` verified=`True` reason=``
- `set_forbidden`: status=`PASS` result=`SUCCESS` verified=`True` reason=``
- `stockpile`: status=`ALREADY_SATISFIED` result=`ALREADY_SATISFIED` verified=`True` reason=``
- `growing_zone`: status=`ALREADY_SATISFIED` result=`ALREADY_SATISFIED` verified=`True` reason=``
- `blueprint`: status=`PASS` result=`SUCCESS` verified=`True` reason=``
- `research`: status=`PASS` result=`SUCCESS` verified=`True` reason=``
- `work_priority`: status=`PASS` result=`SUCCESS` verified=`True` reason=``
- `draft`: status=`PASS` result=`SUCCESS` verified=`True` reason=``
- `undraft`: status=`PASS` result=`SUCCESS` verified=`True` reason=``
- `movement`: status=`PASS` result=`ACCEPTED_PENDING` verified=`True` reason=``
- `equipment`: status=`NOT_TESTABLE` result=`None` verified=`False` reason=`no_unequipped_pawn_with_weapon`
- `medical`: status=`NOT_TESTABLE` result=`None` verified=`False` reason=`no_bleeding_patient`
- `bills`: status=`NOT_TESTABLE` result=`None` verified=`False` reason=`no_stove`

## Offline fixtures

- `ok`: `True`
- `write_timeout_reconcile_ok`: `True`
- `no_blind_retry_ok`: `True`
- `offline_idempotency_ok`: `True`
- `offline_draft_reconciled`: `SUCCESS`
- `offline_draft_again`: `ALREADY_SATISFIED`
- `offline_stockpile_first`: `ACCEPTED_PENDING`
- `offline_stockpile_second`: `ALREADY_SATISFIED`
- `posts_draft`: `1`
- `posts_stockpile`: `1`
