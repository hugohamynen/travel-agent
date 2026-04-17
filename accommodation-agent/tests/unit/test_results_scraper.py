"""Tests for the pure `parse_search_html` parser. No network."""

from __future__ import annotations

from decimal import Decimal

import pytest

from ascraper.parsing import parse_money_string
from ascraper.search.results_scraper import parse_search_html


class TestParseSearchHtml:
    def test_parses_three_listings_from_minimal_fixture(self, search_html_minimal: str):
        stubs = parse_search_html(search_html_minimal)
        assert len(stubs) == 3

    def test_listing_ids_extracted(self, search_html_minimal: str):
        stubs = parse_search_html(search_html_minimal)
        ids = {s.listing_id for s in stubs}
        assert ids == {"12345678", "87654321", "11111111"}

    def test_urls_constructed_from_ids(self, search_html_minimal: str):
        stubs = parse_search_html(search_html_minimal)
        for s in stubs:
            assert s.url == f"https://www.airbnb.com/rooms/{s.listing_id}"

    def test_usd_price_parsed(self, search_html_minimal: str):
        stubs = parse_search_html(search_html_minimal)
        villa = next(s for s in stubs if s.listing_id == "12345678")
        assert villa.price_per_night == Decimal("150")
        assert villa.currency == "USD"

    def test_eur_price_parsed(self, search_html_minimal: str):
        stubs = parse_search_html(search_html_minimal)
        apt = next(s for s in stubs if s.listing_id == "87654321")
        assert apt.price_per_night == Decimal("210")
        assert apt.currency == "EUR"

    def test_price_missing_yields_none(self, search_html_minimal: str):
        stubs = parse_search_html(search_html_minimal)
        studio = next(s for s in stubs if s.listing_id == "11111111")
        assert studio.price_per_night is None
        assert studio.currency is None

    def test_rating_and_review_count_from_a11y_label(self, search_html_minimal: str):
        stubs = parse_search_html(search_html_minimal)
        villa = next(s for s in stubs if s.listing_id == "12345678")
        assert villa.rating == 4.85
        assert villa.review_count == 120

    def test_coordinates(self, search_html_minimal: str):
        stubs = parse_search_html(search_html_minimal)
        villa = next(s for s in stubs if s.listing_id == "12345678")
        assert villa.latitude == 38.7223
        assert villa.longitude == -9.1393

    def test_thumbnails_extracted(self, search_html_minimal: str):
        stubs = parse_search_html(search_html_minimal)
        villa = next(s for s in stubs if s.listing_id == "12345678")
        assert villa.thumbnail_urls == [
            "https://a0.muscache.com/pic1.jpg",
            "https://a0.muscache.com/pic2.jpg",
        ]

    def test_badges_extracted(self, search_html_minimal: str):
        stubs = parse_search_html(search_html_minimal)
        villa = next(s for s in stubs if s.listing_id == "12345678")
        assert "Superhost" in villa.badges

    def test_cloudflare_wall_returns_empty(self, search_html_empty: str):
        assert parse_search_html(search_html_empty) == []

    def test_malformed_html_returns_empty(self):
        assert parse_search_html("<html>no json here</html>") == []


class TestParseMoneyString:
    @pytest.mark.parametrize(
        "raw,expected_amount,expected_currency",
        [
            ("$150", Decimal("150"), "USD"),
            ("€210", Decimal("210"), "EUR"),
            ("£99", Decimal("99"), "GBP"),
            ("R$ 500", Decimal("500"), "BRL"),
            ("USD 1,234", Decimal("1234"), "USD"),
            ("1.234,56", Decimal("1234.56"), None),  # European formatting
            ("€1,234.56", Decimal("1234.56"), "EUR"),
            ("", None, None),
            ("free", None, None),
        ],
    )
    def test_parses_common_forms(
        self, raw: str, expected_amount: Decimal | None, expected_currency: str | None
    ):
        amount, currency = parse_money_string(raw)
        assert amount == expected_amount
        assert currency == expected_currency
