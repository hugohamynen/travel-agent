"""Listing-detail scraper. `ListingStub` -> `Listing`.

Public API:
    await scrape_listing(url, request, *, context=None) -> Listing
    await scrape_listings_batch(stubs, request, *, on_progress=None) -> list[Listing]
    parse_listing_html(html, url=url) -> Listing   # pure, testable offline

The parse function is deliberately forgiving — Airbnb's JSON shape drifts, so
each field is looked up via `find_first` with multiple candidate key names.
Missing fields default to None rather than raising.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, urlencode, urlparse

from ascraper import config
from ascraper.fetch.browser import browser_context, polite_delay
from ascraper.fetch.retry import fetch_html_with_retry
from ascraper.listing.amenity_parser import normalize_amenities
from ascraper.parsing import as_float, as_int, known_currency, parse_money_string
from ascraper.schemas import Host, Listing, ListingStub, Location, SearchRequest
from ascraper.search.json_extractor import extract_json_payloads, find_first

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext

logger = logging.getLogger(__name__)

_DETAIL_WAIT_SELECTOR = (
    '[data-section-id="OVERVIEW_DEFAULT"], '
    '[data-section-id="TITLE_DEFAULT"], '
    '[data-testid="listing-detail"]'
)

_LISTING_ID_FROM_URL_RE = re.compile(r"/rooms/(?:plus/)?(\d+)")


# --- Public async API -----------------------------------------------------


async def scrape_listing(
    url: str,
    request: SearchRequest,
    *,
    context: BrowserContext | None = None,
) -> Listing:
    """Load a listing URL (date/guest-annotated) and return a Listing.

    If a context is given, the caller owns the browser lifecycle (used by batch).
    """
    fetch_url = _append_search_params(url, request)
    if context is not None:
        return await _fetch_and_parse(context, fetch_url, canonical_url=url)
    async with browser_context() as ctx:
        return await _fetch_and_parse(ctx, fetch_url, canonical_url=url)


async def scrape_listings_batch(
    stubs: list[ListingStub],
    request: SearchRequest,
    *,
    on_progress: Callable[[int, int], None] | None = None,
) -> list[Listing]:
    """Scrape detail pages concurrently, bounded by MAX_CONCURRENT_REQUESTS.

    Airbnb's detail page JSON doesn't always expose the nightly price in a
    scrapable shape (some listings lazy-render pricing after user interaction).
    When that happens we backfill `price_per_night` from the stub we got on the
    search-results page so the output still has a price the user can see.
    `total_price` is synthesized from `nightly × nights` when Airbnb didn't
    surface an explicit total.
    """
    sem = asyncio.Semaphore(config.MAX_CONCURRENT_REQUESTS)
    total = len(stubs)
    listings: list[Listing] = []
    nights = max((request.checkout - request.checkin).days, 0)

    async with browser_context() as ctx:

        async def _one(stub: ListingStub) -> Listing | None:
            async with sem:
                try:
                    listing = await scrape_listing(stub.url, request, context=ctx)
                    await polite_delay()
                    return _backfill_prices(listing, stub, nights)
                except Exception as exc:  # noqa: BLE001 — one failure doesn't kill the batch
                    logger.error("detail scrape failed for %s: %s", stub.url, exc)
                    return None

        tasks = [asyncio.create_task(_one(s)) for s in stubs]
        for done, coro in enumerate(asyncio.as_completed(tasks), start=1):
            result = await coro
            if on_progress is not None:
                on_progress(done, total)
            if result is not None:
                listings.append(result)

    return listings


def _backfill_prices(listing: Listing, stub: ListingStub, nights: int) -> Listing:
    """Fill missing price fields from the search stub when the detail scrape missed them."""
    updates: dict[str, Any] = {}
    nightly = listing.price_per_night
    if nightly is None and stub.price_per_night is not None:
        nightly = stub.price_per_night
        updates["price_per_night"] = nightly

    if listing.total_price is None and nightly is not None and nights > 0:
        updates["total_price"] = nightly * nights

    if listing.currency is None:
        currency = stub.currency
        if currency:
            updates["currency"] = currency

    if not updates:
        return listing
    return listing.model_copy(update=updates)


async def _fetch_and_parse(
    ctx: BrowserContext, fetch_url: str, *, canonical_url: str
) -> Listing:
    page = await ctx.new_page()
    try:
        html = await fetch_html_with_retry(
            page, fetch_url, wait_for_selector=_DETAIL_WAIT_SELECTOR
        )
    finally:
        await page.close()
    return parse_listing_html(html, url=canonical_url)


# --- Pure parser ----------------------------------------------------------


def parse_listing_html(html: str, *, url: str) -> Listing:
    """HTML + canonical URL -> Listing. Raises `ValueError` if no ID can be inferred."""
    payloads = extract_json_payloads(html)
    listing_id = _extract_listing_id(url) or _listing_id_from_payloads(payloads)
    if not listing_id:
        raise ValueError(f"could not infer listing_id from url={url} or embedded JSON")
    return _build_listing(payloads, url=url, listing_id=listing_id)


def _extract_listing_id(url: str) -> str | None:
    m = _LISTING_ID_FROM_URL_RE.search(url)
    return m.group(1) if m else None


def _listing_id_from_payloads(payloads: list[dict[str, Any]]) -> str | None:
    for p in payloads:
        candidate = find_first(p, "listingId") or find_first(p, "id")
        if candidate is not None and str(candidate).strip().isdigit():
            return str(candidate)
    return None


def _build_listing(
    payloads: list[dict[str, Any]], *, url: str, listing_id: str
) -> Listing:
    def first_of(
        *keys: str, expected_type: type | tuple[type, ...] | None = None
    ) -> Any:
        for p in payloads:
            for key in keys:
                hit = find_first(p, key, expected_type=expected_type)
                if hit is not None:
                    return hit
        return None

    # Airbnb's embedded JSON includes many unrelated `title` fields (A/B test
    # treatments, section headers, etc.) that can match before the listing's
    # real title. Prefer listing-specific keys first, then validate the winner
    # so we don't ship "treatment" / "control" / empty-ish strings as titles.
    title = _first_valid_title(
        payloads,
        ("sharingTitle", "roomTitle", "listingTitle", "localizedListingName", "name", "title"),
    )
    description = first_of(
        "description", "summary", "sectionedDescription", expected_type=str
    )
    property_type = first_of(
        "roomTypeCategory", "propertyType", "spaceType", expected_type=str
    )

    guest_capacity = as_int(first_of("personCapacity", "guestCount", "maxGuests"))
    bedrooms = as_int(first_of("bedroomCount", "bedrooms", "bedroomLabel"))
    bathrooms = as_float(first_of("bathroomCount", "bathrooms", "bathroomLabel"))
    beds = as_int(first_of("bedCount", "beds", "bedLabel"))

    rating = as_float(first_of("starRating", "avgRating", "reviewRating"))
    if rating is not None and (rating < 0 or rating > 5):
        rating = None
    review_count = as_int(first_of("reviewsCount", "reviewCount", "visibleReviewCount"))

    raw_amenities = _extract_raw_amenities(payloads)
    amenities = normalize_amenities(raw_amenities)

    price_per_night, total_price, currency = _extract_detail_prices(payloads)

    host = _extract_host(payloads)
    location = _extract_location(payloads)
    image_urls = _extract_images(payloads)

    return Listing(
        listing_id=listing_id,
        url=url,
        title=title,
        description=description,
        property_type=property_type,
        price_per_night=price_per_night,
        total_price=total_price,
        currency=currency,
        guest_capacity=guest_capacity,
        bedrooms=bedrooms,
        bathrooms=bathrooms,
        beds=beds,
        location=location,
        amenities=amenities,
        raw_amenities=raw_amenities,
        rating=rating,
        review_count=review_count,
        host=host,
        image_urls=image_urls,
    )


def _extract_raw_amenities(payloads: list[dict[str, Any]]) -> list[str]:
    for p in payloads:
        found = find_first(p, "amenities", expected_type=list)
        if not found:
            continue
        raw: list[str] = []
        for item in found:
            if isinstance(item, str):
                raw.append(item)
            elif isinstance(item, dict):
                title = item.get("title") or item.get("name") or item.get("label")
                if isinstance(title, str):
                    raw.append(title)
        if raw:
            return raw
    return []


_BAD_TITLE_TOKENS = {
    "treatment", "control", "variant", "default",
    "title", "name", "null", "none", "undefined",
}


def _first_valid_title(payloads: list[dict[str, Any]], keys: tuple[str, ...]) -> str | None:
    """Walk payloads and return the first plausible listing title.

    A plausible title is a string longer than 8 characters that isn't one of
    the sentinel A/B-test tokens Airbnb embeds in experiment config.
    """
    for key in keys:
        for p in payloads:
            # `find_first` returns the first hit for the key. We iterate
            # candidates per key so a better-named field trumps a noisier one.
            hit = find_first(p, key, expected_type=str)
            if _looks_like_title(hit):
                return hit.strip()
    return None


def _looks_like_title(s: Any) -> bool:
    if not isinstance(s, str):
        return False
    stripped = s.strip()
    if len(stripped) < 9:
        return False
    lower = stripped.lower()
    if lower in _BAD_TITLE_TOKENS:
        return False
    # Single-word lowercase slugs are almost always metadata, not titles.
    if " " not in stripped and stripped == lower:
        return False
    return True


def _extract_detail_prices(
    payloads: list[dict[str, Any]],
) -> tuple[Any, Any, str | None]:
    price_per_night: Any = None
    total_price: Any = None
    currency: str | None = None

    for p in payloads:
        primary = find_first(p, "primaryLine", expected_type=dict)
        if primary and isinstance(primary.get("price"), str):
            amount, cur = parse_money_string(primary["price"])
            if amount is not None:
                price_per_night = amount
                currency = currency or cur
                break

    for p in payloads:
        total = find_first(p, "total", expected_type=str)
        if total:
            amount, cur = parse_money_string(total)
            if amount is not None:
                total_price = amount
                currency = currency or cur
                break

    for p in payloads:
        cur = find_first(p, "currency", expected_type=str)
        if (known := known_currency(cur)):
            currency = known
            break

    return price_per_night, total_price, currency


def _extract_host(payloads: list[dict[str, Any]]) -> Host:
    def find(key: str, expected_type: type | None = None) -> Any:
        for p in payloads:
            v = find_first(p, key, expected_type=expected_type)
            if v is not None:
                return v
        return None

    raw_name = find("hostName") or find("hostFirstName") or find("displayName")
    name = raw_name if isinstance(raw_name, str) else None

    is_super = find("isSuperhost")
    if is_super is None:
        is_super = find("superhost")

    profile_url = find("hostProfileUrl") or find("profileUrl")
    if not isinstance(profile_url, str):
        profile_url = None

    return Host(
        name=name,
        is_superhost=bool(is_super) if is_super is not None else False,
        profile_url=profile_url,
        years_hosting=as_int(find("yearsHosting") or find("hostingYears")),
        response_rate=as_int(find("responseRate")),
    )


def _extract_location(payloads: list[dict[str, Any]]) -> Location:
    def find(key: str, expected_type: type | None = None) -> Any:
        for p in payloads:
            v = find_first(p, key, expected_type=expected_type)
            if v is not None:
                return v
        return None

    coord = find("coordinate", expected_type=dict) or find("coordinates", expected_type=dict) or {}
    lat = as_float(coord.get("latitude") or coord.get("lat"))
    lng = as_float(coord.get("longitude") or coord.get("lng") or coord.get("lon"))

    return Location(
        city=find("city", expected_type=str),
        country=find("country", expected_type=str),
        neighborhood=find("neighborhood", expected_type=str)
        or find("neighbourhood", expected_type=str),
        latitude=lat,
        longitude=lng,
        approximate_address=find("address", expected_type=str)
        or find("publicAddress", expected_type=str),
    )


def _extract_images(payloads: list[dict[str, Any]]) -> list[str]:
    for p in payloads:
        pics = (
            find_first(p, "pictures", expected_type=list)
            or find_first(p, "photos", expected_type=list)
            or find_first(p, "contextualPictures", expected_type=list)
        )
        if not pics:
            continue
        urls: list[str] = []
        for pic in pics:
            if isinstance(pic, dict):
                src = pic.get("picture") or pic.get("url") or pic.get("src") or pic.get("large")
                if isinstance(src, str) and src:
                    urls.append(src)
            elif isinstance(pic, str) and pic:
                urls.append(pic)
        if urls:
            return urls[:10]
    return []


def _append_search_params(url: str, request: SearchRequest) -> str:
    """Annotate a listing URL with checkin/checkout/guests for accurate pricing."""
    parsed = urlparse(url)
    existing = dict(parse_qsl(parsed.query))
    additions = {
        "check_in": request.checkin.isoformat(),
        "check_out": request.checkout.isoformat(),
        "adults": str(request.adults),
    }
    if request.children:
        additions["children"] = str(request.children)
    if request.infants:
        additions["infants"] = str(request.infants)
    if request.pets:
        additions["pets"] = str(request.pets)
    merged = {**existing, **additions}
    return parsed._replace(query=urlencode(merged)).geturl()
