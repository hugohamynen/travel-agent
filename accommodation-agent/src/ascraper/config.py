"""Project-wide config. All values env-overridable; sensible defaults baked in.

Read once at import time — change env vars and restart the process to apply.
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# --- Polite scraping -------------------------------------------------------

# Random delay range (ms) between successive requests. Irregular > regular.
REQUEST_DELAY_MIN_MS = int(os.getenv("ASCRAPER_REQUEST_DELAY_MIN_MS", "5000"))
REQUEST_DELAY_MAX_MS = int(os.getenv("ASCRAPER_REQUEST_DELAY_MAX_MS", "15000"))

# Max concurrent browser pages. 2-3 is polite; higher risks blocks.
MAX_CONCURRENT_REQUESTS = int(os.getenv("ASCRAPER_MAX_CONCURRENT", "2"))

# Headless = invisible browser. Flip to false to watch runs while debugging.
HEADLESS = os.getenv("ASCRAPER_HEADLESS", "true").lower() in {"1", "true", "yes"}

# --- Paths -----------------------------------------------------------------

OUTPUT_DIR = PROJECT_ROOT / "runs"
LOG_DIR = PROJECT_ROOT / "logs"
FIXTURES_DIR = PROJECT_ROOT / "tests" / "fixtures"
