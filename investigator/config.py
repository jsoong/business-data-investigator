"""Every setting and limit. Nothing else in the app sets one."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
DOCS = ROOT / "docs"
EXPECTED = ROOT / "expected"
SYSTEM_PROMPT = ROOT / "prompts" / "system.md"

DATABASES = {
    "seed": ROOT / "data" / "seed" / "seed.sqlite",
    "extended": ROOT / "data" / "extended.sqlite",
}
DEFAULT_DATA = "seed"

# The model
API_KEY_NAME = "ANTHROPIC_API_KEY"
MODEL_ID = os.environ.get("MODEL_ID") or "claude-sonnet-5-6"
EFFORT = "medium"
MAX_TOKENS = 16_000
API_TIMEOUT_SECONDS = 180  # the SDK's default is 10 minutes, and it tries three times

# One question
QUERY_ATTEMPTS = 6
MODEL_CALLS = 9  # six queries, two refused extras and the report
EXTRA_REPORT_CHANCES = 1  # not counted in MODEL_CALLS
EXPLANATION_ITEMS = 4
LIVE_CHECK_CALLS = 3

# One query
QUERY_SECONDS = 1
STEPS_PER_TIME_CHECK = 10  # SQLite's own small steps. At 1,000, a slow LIKE ran for over a minute
SQL_BYTES = 16 * 1024
VALUE_BYTES = 64 * 1024
RESULT_ROWS = 100
RESULT_BYTES = 32 * 1024

# Repeated runs
EVAL_REPEATS = 3
EVAL_AT_ONCE = 3

# The page
HOST = "127.0.0.1"
PORT = 8000
