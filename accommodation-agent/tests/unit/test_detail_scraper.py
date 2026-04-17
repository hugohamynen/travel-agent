"""Tests for `parse_listing_html` and helpers. No network."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from ascraper.listing.detail_scraper import (
    _append_search_params,
    _extract_listing_id,
    parse_listing_html,
)
from ascraper.schemas import SearchRequest

_CANONICAL_URL = "https://www.airbnb.com/rooms/98765432"


def _basic_request() -> SearchRequest:
    return SearchRequest(
        location="Cascais",
        checkin=date(2026, 6, 10),
        checkout=date(2026, 6, 17),
        adults=2,
    )


class TestParseListingHtml:
    def test_listing_id_extracted(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert listing.listing_id == "98765432"
        assert listing.url == _CANONICAL_URL

    def test_title_and_description(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert listing.title == "Beachfront villa with pool in Cascais"
        assert listing.description is not None
        assert "sea views" in listing.description

    def test_property_type(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert listing.property_type == "entire_home"

    def test_capacity_counts(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert listing.guest_capacity == 6
        assert listing.bedrooms == 3
        assert listing.beds == 4
        assert listing.bathrooms == 2.5

    def test_rating_and_review_count(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert listing.rating == pytest.approx(4.78)
        assert listing.review_count == 87

    def test_prices(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert listing.price_per_night == Decimal("245")
        assert listing.total_price == Decimal("1715")
        assert listing.currency == "EUR"

    def test_raw_amenities_preserved(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert "Sea view" in listing.raw_amenities
        assert "Balcony" in listing.raw_amenities

    def test_amenities_normalized(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert "wifi" in listing.amenities
        assert "air_conditioning" in listing.amenities
        assert "pool" in listing.amenities
        assert "free_parking" in listing.amenities
        assert "self_checkin" in listing.amenities

    def test_host_info(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert listing.host.name == "Maria"
        assert listing.host.is_superhost is True
        assert listing.host.profile_url == "https://www.airbnb.com/users/show/1234567"
        assert listing.host.years_hosting == 7
        assert listing.host.response_rate == 100

    def test_location(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert listing.location.city == "Cascais"
        assert listing.location.country == "Portugal"
        assert listing.location.neighborhood == "Estoril"
        assert listing.location.latitude == pytest.approx(38.6907)
        assert listing.location.longitude == pytest.approx(-9.4178)
        assert listing.location.approximate_address == "Rua da Praia, Cascais"

    def test_images(self, listing_html_sample: str):
        listing = parse_listing_html(listing_html_sample, url=_CANONICAL_URL)
        assert listing.image_urls == [
            "https://a0.muscache.com/im/large/1.jpg",
            "https://a0.muscache.com/im/large/2.jpg",
            "https://a0.muscache.com/im/large/3.jpg",
        ]

    def test_cloudflare_wall_raises_when_id_missing(self, search_html_empty: str):
        # Can still infer id from URL, so it shouldn't raise — it should return a mostly-empty Listing.
        listing = parse_listing_html(search_html_empty, url="https://www.airbnb.com/rooms/42")
        assert listing.listing_id == "42"
        assert listing.title is None

    def test_raises_when_id_cannot_be_inferred(self):
        with pytest.raises(ValueError, match="listing_id"):
            parse_listing_html("<html></html>", url="https://www.airbnb.com/help")


class TestExtractListingId:
    @pytest.mark.parametrize(
        "url,expected",
        [
            ("https://www.airbnb.com/rooms/12345", "12345"),
            ("https://www.airbnb.com/rooms/plus/87654321", "87654321"),
            ("https://www.airbnb.com/rooms/999?check_in=2026-01-01", "999"),
            ("https://www.airbnb.com/help", None),
            ("https://www.airbnb.com/rooms/", None),
        ],
    )
    def test_extracts_id(self, url: str, expected: str | None):
        assert _extract_listing_id(url) == expected


class TestAppendSearchParams:
    def test_adds_dates_and_guests(self):
        req = _basic_request()
        url = _append_search_params("https://www.airbnb.com/rooms/123", req)
        assert "check_in=2026-06-10" in url
        assert "check_out=2026-06-17" in url
        assert "adults=2" in url

    def test_includes_children_when_nonzero(self):
        req = _basic_request().model_copy(update={"children": 1, "pets": 1})
        url = _append_search_params("https://www.airbnb.com/rooms/123", req)
        assert "children=1" in url
        assert "pets=1" in url

    def test_preserves_existing_query_params(self):
        url = _append_search_params(
            "https://www.airbnb.com/rooms/123?source_impression_id=abc", _basic_request()
        )
        assert "source_impression_id=abc" in url
        assert "check_in=2026-06-10" in url

    def test_overrides_existing_date_params(self):
        url = _append_search_params(
            "https://www.airbnb.com/rooms/123?check_in=1999-01-01", _basic_request()
        )
        assert "check_in=1999-01-01" not in url
        assert "check_in=2026-06-10" in url
