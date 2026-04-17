"""Search-results scraper. `SearchRequest` -> list[ListingStub].

Public API:
    await scrape_search(request, max_results=N) -> list[ListingStub]
    parse_search_html(html) -> list[ListingStub]  # pure, testable offline

The pure parser is separated so unit tests can run without a browser.
"""

from __future__ import annotations

import base64
import logging
import re
from decimal import Decimal
from typing import Any

from ascraper.fetch.browser import browser_context, polite_delay
from ascraper.fetch.retry import fetch_html_with_retry
from ascraper.parsing import as_decimal, as_float, first_float, parse_money_string
from ascraper.schemas import ListingStub, SearchRequest
from ascraper.search.json_extractor import extract_json_payloads, find_search_results
from ascraper.search.url_builder import build_search_url

logger = logging.getLogger(__name__)

_LISTING_URL_BASE = "https://www.airbnb.com/rooms/"
# Use the most specific selector that implies real data has rendered.
# `itemprop="itemListElement"` used to match skeleton placeholders before
# JSON payloads hydrated, producing empty parses.
_RESULTS_WAIT_SELECTOR = '[data-testid="card-container"]'

async def scrape_search(request: SearchRequest, *, max_results: int = 20) -> list[ListingStub]:
    """Fetch and parse search results, paginating until `max_results` reached."""
    stubs: list[ListingStub] = []
    seen_ids: set[str] = set()
    offset = 0

    async with browser_context() as ctx:
        page = await ctx.new_page()
        try:
            while len(stubs) < max_results:
                url = build_search_url(request, offset=offset)
                logger.info("fetching search page offset=%d", offset)
                html = await fetch_html_with_retry(
                    page, url, wait_for_selector=_RESULTS_WAIT_SELECTOR
                )
                page_stubs = parse_search_html(html)
                # If the selector matched a skeleton, retry once after a short
                # hydration wait before giving up.
                if not page_stubs:
                    import asyncio as _asyncio
                    await _asyncio.sleep(3)
                    html = await page.content()
                    page_stubs = parse_search_html(html)
                if not page_stubs:
                    logger.warning("no results parsed at offset=%d; stopping", offset)
                    break
                fresh = [s for s in page_stubs if s.listing_id not in seen_ids]
                if not fresh:
                    logger.info("pagination returned duplicates; stopping")
                    break
                for s in fresh:
                    seen_ids.add(s.listing_id)
                stubs.extend(fresh)
                offset += len(page_stubs)
                await polite_delay()
        finally:
            await page.close()

    return stubs[:max_results]


# --- Pure parser (testable offline) ---------------------------------------


def parse_search_html(html: str) -> list[ListingStub]:
    """HTML -> [ListingStub]. Returns [] if no JSON/results found."""
    payloads = extract_json_payloads(html)
    raw_results = find_search_results(payloads)
    stubs: list[ListingStub] = []
    for raw in raw_results:
        stub = _stub_from_raw(raw)
        if stub is not None:
            stubs.append(stub)
    return stubs


def _stub_from_raw(raw: dict[str, Any]) -> ListingStub | None:
    # Supports two Airbnb shapes:
    #   Legacy: `{listing: {...}, pricingQuote: {...}}`
    #   Current StaySearchResult: flat with `demandStayListing`, `structuredDisplayPrice`, `contextualPictures`, etc.
    legacy = raw.get("listing") if isinstance(raw.get("listing"), dict) else None
    demand = raw.get("demandStayListing") if isinstance(raw.get("demandStayListing"), dict) else None

    listing_id = _extract_listing_id(raw, legacy, demand)
    if not listing_id:
        return None

    title = _extract_title(raw, legacy)

    price_info = raw.get("pricingQuote") if isinstance(raw.get("pricingQuote"), dict) else raw
    price_per_night, currency = _extract_price(price_info)

    rating, review_count = _extract_rating(legacy or raw)

    lat, lng = _extract_coordinates(raw, legacy, demand)

    pictures = raw.get("contextualPictures") or (legacy or {}).get("contextualPictures") \
        or (legacy or {}).get("pictures") or []
    thumbnails: list[str] = []
    for pic in pictures[:5]:
        if isinstance(pic, dict):
            src = pic.get("picture") or pic.get("url") or pic.get("src")
            if isinstance(src, str) and src:
                thumbnails.append(src)
        elif isinstance(pic, str):
            thumbnails.append(pic)

    badges: list[str] = []
    for b in raw.get("badges") or (legacy or {}).get("formattedBadges") or (legacy or {}).get("badges") or []:
        if isinstance(b, dict):
            text = b.get("text") or b.get("label")
            if text:
                badges.append(str(text))
        elif isinstance(b, str):
            badges.append(b)

    property_type = (
        raw.get("roomTypeCategory")
        or raw.get("propertyType")
        or (legacy or {}).get("roomTypeCategory")
        or (legacy or {}).get("propertyType")
    )

    try:
        return ListingStub(
            listing_id=listing_id,
            url=f"{_LISTING_URL_BASE}{listing_id}",
            title=title,
            price_per_night=price_per_night,
            currency=currency,
            rating=rating,
            review_count=review_count,
            latitude=lat,
            longitude=lng,
            thumbnail_urls=thumbnails,
            property_type=property_type,
            badges=badges,
        )
    except Exception as exc:  # noqa: BLE001 — tolerate malformed entries
        logger.debug("stub creation failed for listing_id=%s: %s", listing_id, exc)
        return None


def _extract_listing_id(
    raw: dict[str, Any], legacy: dict[str, Any] | None, demand: dict[str, Any] | None
) -> str:
    # Prefer explicit numeric propertyId, then legacy `listing.id`, then
    # base64-decoded demandStayListing.id (format: "DemandStayListing:<id>").
    if (pid := raw.get("propertyId")) is not None:
        s = str(pid).strip()
        if s.isdigit():
            return s
    if legacy is not None:
        s = _stringify_id(legacy.get("id"))
        if s:
            return s
    if demand is not None:
        encoded = demand.get("id")
        decoded = _decode_graphql_id(encoded) if isinstance(encoded, str) else None
        if decoded:
            return decoded
    return ""


def _decode_graphql_id(encoded: str) -> str:
    """Decode Airbnb's Relay-style IDs like 'DemandStayListing:29769773'."""
    try:
        decoded = base64.b64decode(encoded).decode("utf-8", errors="ignore")
    except Exception:  # noqa: BLE001 — malformed input is tolerable
        return ""
    if ":" in decoded:
        tail = decoded.rsplit(":", 1)[1].strip()
        if tail.isdigit():
            return tail
    return ""


def _extract_title(raw: dict[str, Any], legacy: dict[str, Any] | None) -> str | None:
    name_local = raw.get("nameLocalized")
    if isinstance(name_local, dict):
        t = name_local.get("localizedStringWithTranslationPreference") or name_local.get("name")
        if isinstance(t, str) and t:
            return t
    for key in ("subtitle", "title", "name", "roomTitle"):
        if isinstance(raw.get(key), str) and raw[key]:
            return raw[key]
    if legacy is not None:
        for key in ("name", "title", "roomTitle"):
            if isinstance(legacy.get(key), str) and legacy[key]:
                return legacy[key]
    return None


def _extract_coordinates(
    raw: dict[str, Any], legacy: dict[str, Any] | None, demand: dict[str, Any] | None
) -> tuple[float | None, float | None]:
    # Current shape: demandStayListing.location.coordinate.{latitude,longitude}
    if demand is not None:
        loc = demand.get("location") if isinstance(demand.get("location"), dict) else None
        coord = loc.get("coordinate") if isinstance(loc, dict) else None
        if isinstance(coord, dict):
            lat = as_float(coord.get("latitude") or coord.get("lat"))
            lng = as_float(coord.get("longitude") or coord.get("lng") or coord.get("lon"))
            if lat is not None or lng is not None:
                return lat, lng
    source = legacy or raw
    coord = source.get("coordinate") or source.get("coordinates") or {}
    if isinstance(coord, dict):
        lat = as_float(coord.get("latitude") or coord.get("lat"))
        lng = as_float(coord.get("longitude") or coord.get("lng") or coord.get("lon"))
        return lat, lng
    return None, None


def _stringify_id(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _extract_price(price_info: dict[str, Any]) -> tuple[Decimal | None, str | None]:
    # Path 1: structuredDisplayPrice / structuredStayDisplayPrice .primaryLine
    structured = (
        price_info.get("structuredDisplayPrice")
        or price_info.get("structuredStayDisplayPrice")
        or {}
    )
    primary_line = structured.get("primaryLine") or {}
    qualifier = primary_line.get("qualifier") or ""
    display_price = primary_line.get("price") or primary_line.get("discountedPrice")

    # When Airbnb shows a total ("$542 for 5 nights"), pull the per-night rate
    # out of explanationData ("5 nights x $142.55"). Only fall back to the
    # total if no nightly description is present.
    nightly_from_desc = _nightly_from_explanation(structured)
    if nightly_from_desc is not None:
        return nightly_from_desc

    if isinstance(display_price, str):
        amount, cur = parse_money_string(display_price)
        if amount is not None:
            # If this was a total, try to normalize to per-night.
            nights = _extract_nights_from_qualifier(qualifier)
            if nights and nights > 0:
                return (amount / nights).quantize(Decimal("1")), cur
            return amount, cur

    # Path 2: rate.amount / rate.currency (numeric)
    rate = price_info.get("rate") or {}
    amt = rate.get("amount") or rate.get("amountFormatted")
    if amt is not None:
        return as_decimal(amt), rate.get("currency") or rate.get("currencyCode")

    # Path 3: flat top-level fields
    if (amt := price_info.get("amount")) is not None:
        return as_decimal(amt), price_info.get("currency")

    return None, None


_NIGHT_RATE_RE = re.compile(r"\d+\s+nights?\s*[x×]\s*(?P<price>[^\s,]+)", re.IGNORECASE)
_NIGHTS_QUALIFIER_RE = re.compile(r"(\d+)\s+nights?", re.IGNORECASE)


def _nightly_from_explanation(structured: dict[str, Any]) -> tuple[Decimal, str | None] | None:
    """Pull per-night rate from "N nights x $X.YZ" lines in explanationData."""
    explanation = structured.get("explanationData") or {}
    groups = explanation.get("priceDetails") or []
    for group in groups:
        for item in (group.get("items") or []) if isinstance(group, dict) else []:
            desc = item.get("description") if isinstance(item, dict) else None
            if not isinstance(desc, str):
                continue
            m = _NIGHT_RATE_RE.search(desc)
            if m:
                amount, cur = parse_money_string(m.group("price"))
                if amount is not None:
                    return amount, cur
    return None


def _extract_nights_from_qualifier(qualifier: str) -> int | None:
    m = _NIGHTS_QUALIFIER_RE.search(qualifier or "")
    return int(m.group(1)) if m else None


def _extract_rating(listing: dict[str, Any]) -> tuple[float | None, int | None]:
    rating = listing.get("avgRating") or listing.get("starRating")
    if isinstance(rating, str):
        rating = first_float(rating)

    review_count = listing.get("reviewsCount") or listing.get("reviewCount")
    if isinstance(review_count, str):
        m = re.search(r"(\d+)", review_count)
        review_count = int(m.group(1)) if m else None

    # Fall back to A11y label: "4.85 out of 5 average rating, 120 reviews"
    if rating is None or review_count is None:
        label = listing.get("avgRatingA11yLabel") or listing.get("avgRatingLocalized")
        if isinstance(label, str):
            if rating is None:
                rating = first_float(label)
            if review_count is None:
                m = re.search(r"(\d[\d,]*)\s+review", label)
                if m:
                    review_count = int(m.group(1).replace(",", ""))

    if rating is not None:
        try:
            rating = float(rating)
            if rating > 5:  # Sanity: some pages use 0-100 scale
                rating = None
        except (TypeError, ValueError):
            rating = None

    return rating, review_count


