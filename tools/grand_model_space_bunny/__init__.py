"""GRAND-MODEL-SPACE-BUNNY-01 offline OpenRouter benchmark (NOT_PRODUCT).

RETIRED: do not activate Space Bunny on any production or harness path.
Frozen evidence: artifacts/grand_model_space_bunny_01/20260924T152718Z
"""

from __future__ import annotations

NOT_PRODUCT = True
RETIRED = True
TASK_ID = "GRAND-MODEL-SPACE-BUNNY-01"
# Historical blocked-experiment slug only — never select for Grand / OpenRouter.
HISTORICAL_BLOCKED_MODEL = "stealth/space-bunny-alpha"
DISCOVERED_BASELINE = "openai/gpt-5.6-sol-pro"
# Production Grand default; retired harness must not override this.
TARGET_MODEL = DISCOVERED_BASELINE
GLOBAL_OPENROUTER_MODEL = "qwen/qwen3.7-flash"
DATASET_SHA256 = "9ec2d2158b64d294bfe5c0be8a9c75547c978e043d937a39543e3047fb8b9d8b"
EXPECTED_CASES = 300
CONCURRENCY = 2
CONCURRENCY_CAP = 4
