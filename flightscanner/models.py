"""Data models for searches and offers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

VALID_CABINS = {"economy", "premium_economy", "business", "first"}


@dataclass(frozen=True, slots=True)
class SearchQuery:
    origin: str
    destination: str
    depart: date
    return_date: Optional[date] = None
    passengers: int = 1
    cabin: str = "economy"
    nonstop: bool = False

    def __post_init__(self) -> None:
        if len(self.origin) != 3 or not self.origin.isalpha():
            raise ValueError(f"origin must be a 3-letter IATA code, got {self.origin!r}")
        if len(self.destination) != 3 or not self.destination.isalpha():
            raise ValueError(f"destination must be a 3-letter IATA code, got {self.destination!r}")
        if self.passengers < 1 or self.passengers > 9:
            raise ValueError(f"passengers must be between 1 and 9, got {self.passengers}")
        if self.cabin not in VALID_CABINS:
            raise ValueError(f"cabin must be one of {sorted(VALID_CABINS)}, got {self.cabin!r}")
        if self.return_date and self.return_date < self.depart:
            raise ValueError("return_date cannot be before depart")
        # Normalize codes to uppercase via object.__setattr__ since dataclass is frozen
        object.__setattr__(self, "origin", self.origin.upper())
        object.__setattr__(self, "destination", self.destination.upper())

    @property
    def is_roundtrip(self) -> bool:
        return self.return_date is not None


@dataclass(frozen=True, slots=True)
class FlightOffer:
    price: float  # The headline price (what shows on the site, usually the total)
    currency: str = "USD"
    airlines: tuple[str, ...] = field(default_factory=tuple)
    stops: Optional[int] = None
    duration_minutes: Optional[int] = None
    depart_time: Optional[str] = None
    arrive_time: Optional[str] = None
    booking_url: Optional[str] = None
    raw_summary: str = ""
    # Split prices when both are present on the card. `price` mirrors `price_total`
    # when available, but we keep the breakdown so the CLI can show both.
    price_per_person: Optional[float] = None
    price_total: Optional[float] = None


VALID_SOURCES = {"kayak", "google"}


@dataclass(frozen=True, slots=True)
class ScanResult:
    query: SearchQuery
    offers: tuple[FlightOffer, ...]
    scraped_at: datetime
    status: str = "ok"
    error: Optional[str] = None
    search_url: Optional[str] = None  # URL we navigated to (fallback link)
    source: str = "kayak"

    @property
    def cheapest(self) -> Optional[FlightOffer]:
        if not self.offers:
            return None
        return min(self.offers, key=lambda o: o.price)
