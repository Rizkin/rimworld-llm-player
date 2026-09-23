# FAILURES

## D-20260923-001
- run: `20260923T033727Z`
- feature: `offline.ruff`
- subsystem: `repo`
- expected: `exit 0`
- actual: `exit 1 (8 issues: I001/E501 in wire/dlc/cloud/tests)`
- classification: `OFFLINE_SUITE`
- artifact: `01_repo/ruff.log`
- files_changed: `src/rimplayer/grand_strategy/wire.py; src/rimplayer/qualification/dlc.py; src/rimplayer/qualification/cloud.py; tests/unit/test_classify.py; tests/unit/test_defect_reaudit.py; tests/unit/test_semantic_tools.py`
- test_added: `n/a (lint)`
- fix: `ruff --fix for I001; wrap long E501 lines in cloud report + semantic_tools assert`
- retest_artifact: `01_repo/ruff.log`
- status: `FIXED`

## D-20260923-002
- run: `20260923T033727Z`
- feature: `offline.mypy`
- subsystem: `repo`
- expected: `exit 0`
- actual: `exit 1 (18 errors / 5 files)`
- classification: `OFFLINE_SUITE`
- artifact: `01_repo/mypy.log`
- files_changed: `src/rimplayer/arbiter.py; src/rimplayer/grand_strategy/wire.py; src/rimplayer/qualification/cloud.py; src/rimplayer/qualification/faults.py; src/rimplayer/qualification/lifecycle.py`
- test_added: `n/a (types)`
- fix: `narrow body/bridge dicts; pass ObjectiveCategory/GrandConstraintCode; annotate dossiers; cast strip_secrets; AiMode.HYBRID; setattr+noqa for needle generate stub; declare failure: str|None once`
- retest_artifact: `01_repo/mypy.log`
- status: `FIXED`

## D-20260923-003
- run: `20260923T033727Z`
- feature: `offline.pytest`
- subsystem: `repo`
- expected: `exit 0`
- actual: `exit 1 (415 passed / 3 failed)`
- classification: `OFFLINE_SUITE`
- artifact: `01_repo/pytest.log`
- files_changed: `src/rimplayer/arbiter.py; tests/unit/test_defect_reaudit.py (sibling); needle presentation (sibling)`
- test_added: `tests/unit/test_defect_reaudit.py::test_c11_failed_draft_does_not_block_safety_undraft`
- fix: `C-11: Priority.P1_LETHAL + breaker_key set_draft:on/off so failed draft does not block safety undraft. Hybrid/planner smoke: Needle path no longer escalates to cloud spy (sibling Needle/tool presentation + coherent tree). Retest 417 passed / 1 skipped / 0 failed.`
- retest_artifact: `01_repo/pytest.log`
- status: `FIXED`
