"""JSON export of SearchRun records to timestamped files.

One run = one JSON file. Filename pattern:

    runs/YYYY-MM-DD-HH-MM-<location-slug>.json

Pydantic v2's `model_dump(mode='json')` handles datetime, Decimal, and Enum
values automatically, so the output is always valid JSON with no custom codec.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path

from ascraper import config
from ascraper.schemas import SearchRun

logger = logging.getLogger(__name__)

_MAX_SLUG_LEN = 40


def export_run(run: SearchRun, output_dir: Path | None = None) -> Path:
    """Serialize `run` to disk. Returns the output path.

    Creates the directory if it doesn't exist.
    """
    out_dir = output_dir if output_dir is not None else config.OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    path = out_dir / _build_filename(run)
    payload = run.model_dump(mode="json")

    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    logger.info("wrote %d listings to %s", len(run.listings), path)
    return path


def _build_filename(run: SearchRun) -> str:
    timestamp = run.scraped_at.strftime("%Y-%m-%d-%H-%M")
    slug = _slugify(run.request.location)[:_MAX_SLUG_LEN] or "unknown"
    return f"{timestamp}-{slug}.json"


def _slugify(s: str) -> str:
    """'São Paulo, Brazil' -> 'sao-paulo-brazil'. ASCII-safe filesystem slug."""
    # Decompose accents (NFKD splits ã into a + combining tilde), then drop non-ASCII.
    normalized = unicodedata.normalize("NFKD", s)
    ascii_str = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^\w\s-]", "", ascii_str).strip().lower()
    return re.sub(r"[\s_-]+", "-", slug)
