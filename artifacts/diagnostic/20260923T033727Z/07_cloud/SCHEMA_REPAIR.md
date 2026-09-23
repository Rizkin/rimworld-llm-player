# Offline malformed-schema repair

- pytest: `tests/unit/test_grand_strategy.py` + `test_hierarchy_repair.py` `-k repair` → **10 passed**
- Cloud phase includes single-retry path when Grand plan fails validation (`request_grand_plan(..., validation_error=...)`)
- Fallback doctrine is never treated as cloud PASS
- Live cloud PASS artifact: `artifacts/qualification/20260923T034809Z/02_cloud/`
