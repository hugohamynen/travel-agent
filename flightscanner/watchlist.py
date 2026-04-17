"""Load flight watchlist YAML into SearchQuery objects."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from .models import SearchQuery


def _coerce_date(value: Any, field: str) -> date:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError(f"{field} must be YYYY-MM-DD, got {value!r}") from exc
    raise ValueError(f"{field} must be a date string YYYY-MM-DD, got {type(value).__name__}")


def _entry_to_query(entry: dict[str, Any], idx: int) -> SearchQuery:
    try:
        origin = entry["origin"]
        destination = entry["destination"]
        depart = _coerce_date(entry["depart"], "depart")
    except KeyError as exc:
        raise ValueError(f"watchlist entry #{idx + 1} missing required field: {exc.args[0]}") from exc

    return_date_raw = entry.get("return_date")
    return_date = _coerce_date(return_date_raw, "return_date") if return_date_raw else None

    return SearchQuery(
        origin=origin,
        destination=destination,
        depart=depart,
        return_date=return_date,
        passengers=int(entry.get("passengers", 1)),
        cabin=str(entry.get("cabin", "economy")),
        nonstop=bool(entry.get("nonstop", False)),
    )


def load_watchlist(path: Path) -> list[SearchQuery]:
    if not path.exists():
        raise FileNotFoundError(f"Watchlist not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}

    flights = raw.get("flights")
    if not isinstance(flights, list) or not flights:
        raise ValueError(f"{path}: top-level `flights:` must be a non-empty list")

    return [_entry_to_query(entry, i) for i, entry in enumerate(flights)]
