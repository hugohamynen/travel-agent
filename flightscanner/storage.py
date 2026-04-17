"""SQLite storage for searches and scraped offers."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator

from .models import FlightOffer, ScanResult, SearchQuery

DEFAULT_DB_PATH = Path("data/flights.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS searches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    depart_date TEXT NOT NULL,
    return_date TEXT,
    passengers INTEGER NOT NULL DEFAULT 1,
    cabin TEXT NOT NULL DEFAULT 'economy',
    nonstop INTEGER NOT NULL DEFAULT 0,
    scraped_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ok',
    error TEXT,
    search_url TEXT,
    source TEXT NOT NULL DEFAULT 'kayak'
);

CREATE INDEX IF NOT EXISTS idx_searches_route_date
    ON searches(origin, destination, depart_date);

CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    search_id INTEGER NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
    price REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    airlines TEXT,
    stops INTEGER,
    duration_minutes INTEGER,
    depart_time TEXT,
    arrive_time TEXT,
    booking_url TEXT,
    raw_summary TEXT,
    price_per_person REAL,
    price_total REAL
);

CREATE INDEX IF NOT EXISTS idx_offers_search ON offers(search_id);
CREATE INDEX IF NOT EXISTS idx_offers_price ON offers(price);
"""


def init_db(path: Path = DEFAULT_DB_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.executescript(_SCHEMA)
        _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    """Apply additive schema migrations for older DBs."""
    cur = conn.execute("PRAGMA table_info(searches)")
    cols = {row[1] for row in cur.fetchall()}
    if "search_url" not in cols:
        conn.execute("ALTER TABLE searches ADD COLUMN search_url TEXT")
    if "source" not in cols:
        conn.execute(
            "ALTER TABLE searches ADD COLUMN source TEXT NOT NULL DEFAULT 'kayak'"
        )

    cur = conn.execute("PRAGMA table_info(offers)")
    offer_cols = {row[1] for row in cur.fetchall()}
    if "price_per_person" not in offer_cols:
        conn.execute("ALTER TABLE offers ADD COLUMN price_per_person REAL")
    if "price_total" not in offer_cols:
        conn.execute("ALTER TABLE offers ADD COLUMN price_total REAL")


@contextmanager
def connect(path: Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    init_db(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def save_scan(conn: sqlite3.Connection, result: ScanResult) -> int:
    q = result.query
    cur = conn.execute(
        """
        INSERT INTO searches
            (origin, destination, depart_date, return_date, passengers,
             cabin, nonstop, scraped_at, status, error, search_url, source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            q.origin,
            q.destination,
            q.depart.isoformat(),
            q.return_date.isoformat() if q.return_date else None,
            q.passengers,
            q.cabin,
            int(q.nonstop),
            result.scraped_at.isoformat(timespec="seconds"),
            result.status,
            result.error,
            result.search_url,
            result.source,
        ),
    )
    search_id = cur.lastrowid
    if search_id is None:
        raise RuntimeError("Failed to insert search row")
    _insert_offers(conn, search_id, result.offers)
    return search_id


def _insert_offers(
    conn: sqlite3.Connection, search_id: int, offers: Iterable[FlightOffer]
) -> None:
    rows = [
        (
            search_id,
            o.price,
            o.currency,
            ", ".join(o.airlines) if o.airlines else None,
            o.stops,
            o.duration_minutes,
            o.depart_time,
            o.arrive_time,
            o.booking_url,
            o.raw_summary,
            o.price_per_person,
            o.price_total,
        )
        for o in offers
    ]
    if not rows:
        return
    conn.executemany(
        """
        INSERT INTO offers
            (search_id, price, currency, airlines, stops, duration_minutes,
             depart_time, arrive_time, booking_url, raw_summary,
             price_per_person, price_total)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def recent_searches(
    conn: sqlite3.Connection, origin: str, destination: str, limit: int = 10
) -> list[sqlite3.Row]:
    cur = conn.execute(
        """
        SELECT s.*, MIN(o.price) AS cheapest_price
        FROM searches s
        LEFT JOIN offers o ON o.search_id = s.id
        WHERE s.origin = ? AND s.destination = ?
        GROUP BY s.id
        ORDER BY s.scraped_at DESC
        LIMIT ?
        """,
        (origin.upper(), destination.upper(), limit),
    )
    return cur.fetchall()
