"""Build Airbnb search URLs from validated `SearchRequest` objects.

Pure function — no I/O, fully unit-testable. The amenity ID mapping lives here
because it's the thing that drifts most often; keeping it in one place means
future Airbnb changes are a single-file patch.
"""

from __future__ import annotations

from urllib.parse import quote, urlencode

from ascraper.schemas import AmenityFilter, SearchRequest

# Airbnb's internal integer IDs for amenity filters, as they appear in
# `?amenities[]=N` URL params. Captured from live search URLs; verify with a
# fixture if results ever look wrong.
_AMENITY_URL_IDS: dict[AmenityFilter, int] = {
    AmenityFilter.WIFI: 4,
    AmenityFilter.AIR_CONDITIONING: 5,
    AmenityFilter.KITCHEN: 8,
    AmenityFilter.FREE_PARKING: 9,
    AmenityFilter.POOL: 7,
    AmenityFilter.HOT_TUB: 25,
    AmenityFilter.WASHER: 33,
    AmenityFilter.DRYER: 34,
    AmenityFilter.HEATING: 30,
    AmenityFilter.WORKSPACE: 47,
    AmenityFilter.TV: 58,
    AmenityFilter.EV_CHARGER: 97,
    AmenityFilter.GYM: 15,
    AmenityFilter.BREAKFAST: 16,
    AmenityFilter.BEACHFRONT: 53,
    AmenityFilter.WATERFRONT: 77,
    AmenityFilter.SELF_CHECKIN: 46,
    AmenityFilter.PETS_ALLOWED: 12,
}

_BASE = "https://www.airbnb.com/s"
_PAGE_SIZE = 18  # Airbnb's default search page size (observed, not documented)


def amenity_url_id(amenity: AmenityFilter) -> int:
    """Return the Airbnb URL integer for an amenity, raising if unknown."""
    try:
        return _AMENITY_URL_IDS[amenity]
    except KeyError as exc:  # pragma: no cover - guarded by enum
        raise ValueError(f"No URL ID mapped for {amenity!r}") from exc


def build_search_url(request: SearchRequest, *, offset: int = 0) -> str:
    """Render a `SearchRequest` into a canonical Airbnb search URL.

    Args:
        request: Validated search parameters.
        offset: Pagination offset in number-of-results (Airbnb paginates in
            steps of `_PAGE_SIZE`). 0 = first page.

    Returns:
        Fully qualified URL string with percent-encoded query params.
    """
    location_slug = _encode_location(request.location)
    path = f"/{location_slug}/homes"

    params: list[tuple[str, str]] = [
        ("checkin", request.checkin.isoformat()),
        ("checkout", request.checkout.isoformat()),
        ("adults", str(request.adults)),
    ]

    if request.children:
        params.append(("children", str(request.children)))
    if request.infants:
        params.append(("infants", str(request.infants)))
    if request.pets:
        params.append(("pets", str(request.pets)))

    if request.min_price is not None:
        params.append(("price_min", str(request.min_price)))
    if request.max_price is not None:
        params.append(("price_max", str(request.max_price)))

    if request.bedrooms_min is not None:
        params.append(("min_bedrooms", str(request.bedrooms_min)))
    if request.bathrooms_min is not None:
        params.append(("min_bathrooms", str(request.bathrooms_min)))
    if request.beds_min is not None:
        params.append(("min_beds", str(request.beds_min)))

    for amenity in request.amenity_filters:
        params.append(("amenities[]", str(amenity_url_id(amenity))))

    if offset:
        params.append(("items_offset", str(offset)))

    query = urlencode(params, quote_via=quote)
    return f"{_BASE}{path}?{query}"


def _encode_location(location: str) -> str:
    """Airbnb slugs use ' -- ' to join segments ('Lisbon--Portugal').

    We normalize common separators (', ') into '--' first, then percent-encode.
    """
    normalized = location.strip().replace(", ", "--")
    return quote(normalized, safe="")
