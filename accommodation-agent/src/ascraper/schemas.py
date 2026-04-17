"""Pydantic schemas for input requests and scraped output.

Phase 1 defines the input side: `AmenityFilter` enum and `SearchRequest`.
Phases 2 and 3 add `ListingStub` and `Listing`.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AmenityFilter(StrEnum):
    """Amenities Airbnb exposes as native URL filters.

    Values are stable canonical names used across the codebase. The mapping to
    Airbnb's internal integer IDs lives in `ascraper.search.url_builder` — that
    mapping is the thing that breaks when Airbnb renumbers filters, so it's
    kept in one place.
    """

    WIFI = "wifi"
    AIR_CONDITIONING = "air_conditioning"
    KITCHEN = "kitchen"
    FREE_PARKING = "free_parking"
    POOL = "pool"
    HOT_TUB = "hot_tub"
    WASHER = "washer"
    DRYER = "dryer"
    HEATING = "heating"
    WORKSPACE = "workspace"
    TV = "tv"
    EV_CHARGER = "ev_charger"
    GYM = "gym"
    BREAKFAST = "breakfast"
    BEACHFRONT = "beachfront"
    WATERFRONT = "waterfront"
    SELF_CHECKIN = "self_checkin"
    PETS_ALLOWED = "pets_allowed"


class SearchRequest(BaseModel):
    """User-facing search query. Validated before any URL or network work.

    Fields kept flat — nesting adds ceremony without value at this scale.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Where
    location: str = Field(..., min_length=1, description="City, region, or neighborhood")

    # When
    checkin: date
    checkout: date

    # Who
    adults: int = Field(ge=1, le=16)
    children: int = Field(default=0, ge=0, le=10)
    infants: int = Field(default=0, ge=0, le=5)
    pets: int = Field(default=0, ge=0, le=5)

    # Price range (per-night, in the site's displayed currency)
    min_price: int | None = Field(default=None, ge=0)
    max_price: int | None = Field(default=None, ge=0)

    # Room minimums
    bedrooms_min: int | None = Field(default=None, ge=0, le=20)
    bathrooms_min: int | None = Field(default=None, ge=0, le=20)
    beds_min: int | None = Field(default=None, ge=0, le=50)

    # Native amenity filters (Airbnb UI-supported)
    amenity_filters: list[AmenityFilter] = Field(default_factory=list)

    # Soft filters applied post-scrape (e.g. "sea_view", "balcony").
    # Resolved in Phase 5 by keyword-matching title + description + amenities.
    soft_filters: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_dates(self) -> SearchRequest:
        if self.checkout <= self.checkin:
            raise ValueError(
                f"checkout ({self.checkout}) must be strictly after checkin ({self.checkin})"
            )
        return self

    @model_validator(mode="after")
    def _validate_price_range(self) -> SearchRequest:
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.max_price < self.min_price
        ):
            raise ValueError(
                f"max_price ({self.max_price}) must be >= min_price ({self.min_price})"
            )
        return self

    @property
    def total_guests(self) -> int:
        """Adults + children. Infants and pets don't count toward Airbnb's guest cap."""
        return self.adults + self.children


# --- Output schemas --------------------------------------------------------


class ListingStub(BaseModel):
    """Slim summary extracted from a search-results page.

    Phase 3 expands each stub into a full `Listing` by scraping the detail page.
    Fields are optional because Airbnb sometimes omits rating/price on new listings.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    listing_id: str = Field(..., min_length=1)
    url: str
    title: str | None = None
    price_per_night: Decimal | None = Field(default=None, ge=0)
    currency: str | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    review_count: int | None = Field(default=None, ge=0)
    latitude: float | None = None
    longitude: float | None = None
    thumbnail_urls: list[str] = Field(default_factory=list)
    property_type: str | None = None
    badges: list[str] = Field(default_factory=list)


class Location(BaseModel):
    model_config = ConfigDict(extra="ignore")

    city: str | None = None
    country: str | None = None
    neighborhood: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    approximate_address: str | None = None


class Host(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    is_superhost: bool = False
    profile_url: str | None = None
    years_hosting: int | None = None
    response_rate: int | None = None


class Listing(BaseModel):
    """Full listing record — the thing the downstream LLM agent reasons over.

    `soft_filter_matches` is filled by Phase 5 post-processing.
    `raw_amenities` preserves Airbnb's original strings for debugging.
    """

    model_config = ConfigDict(extra="ignore")

    # Identity
    listing_id: str = Field(..., min_length=1)
    url: str

    # Content
    title: str | None = None
    description: str | None = None
    property_type: str | None = None

    # Pricing
    price_per_night: Decimal | None = Field(default=None, ge=0)
    total_price: Decimal | None = Field(default=None, ge=0)
    currency: str | None = None

    # Capacity
    guest_capacity: int | None = Field(default=None, ge=0)
    bedrooms: int | None = Field(default=None, ge=0)
    bathrooms: float | None = Field(default=None, ge=0)
    beds: int | None = Field(default=None, ge=0)

    # Location
    location: Location = Field(default_factory=Location)

    # Amenities — normalized vs raw kept separate
    amenities: list[str] = Field(default_factory=list)
    raw_amenities: list[str] = Field(default_factory=list)

    # Quality
    rating: float | None = Field(default=None, ge=0, le=5)
    review_count: int | None = Field(default=None, ge=0)

    # Host
    host: Host = Field(default_factory=Host)

    # Media
    image_urls: list[str] = Field(default_factory=list)

    # Meta
    scraped_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: str = "playwright"

    # Filled by Phase 5 — {filter_name: match_count}
    soft_filter_matches: dict[str, int] = Field(default_factory=dict)


class SearchRun(BaseModel):
    """One full scrape — request + results + meta. This is the JSON-export shape."""

    model_config = ConfigDict(extra="ignore")

    request: SearchRequest
    listings: list[Listing] = Field(default_factory=list)
    scraped_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    duration_ms: int | None = None
    source: str = "playwright"
    ascraper_version: str = "0.1.0"
