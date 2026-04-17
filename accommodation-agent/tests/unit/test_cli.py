"""Unit tests for CLI argument parsing and helper functions.

The full `search` command hits the network and is covered by the Phase 8 live
smoke test (gated behind `--run-live`).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from typer.testing import CliRunner

from ascraper.cli import (
    _build_request,
    _parse_amenity_list,
    _stub_to_minimal_listing,
    app,
)
from ascraper.schemas import AmenityFilter, ListingStub

runner = CliRunner()


class TestHelp:
    def test_help_runs(self):
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "search" in result.stdout
        assert "status" in result.stdout

    def test_status_runs(self):
        result = runner.invoke(app, ["status"])
        assert result.exit_code == 0
        assert "ascraper v" in result.stdout

    def test_search_help(self):
        result = runner.invoke(app, ["search", "--help"])
        assert result.exit_code == 0
        assert "--location" in result.stdout
        assert "--checkin" in result.stdout


class TestParseAmenityList:
    def test_empty(self):
        assert _parse_amenity_list("") == []

    def test_single(self):
        assert _parse_amenity_list("wifi") == [AmenityFilter.WIFI]

    def test_multiple_with_whitespace(self):
        assert _parse_amenity_list(" wifi, air_conditioning ,pool ") == [
            AmenityFilter.WIFI,
            AmenityFilter.AIR_CONDITIONING,
            AmenityFilter.POOL,
        ]

    def test_case_insensitive(self):
        assert _parse_amenity_list("WIFI") == [AmenityFilter.WIFI]

    def test_unknown_raises(self):
        with pytest.raises(ValueError, match="unknown amenity"):
            _parse_amenity_list("teleporter")

    def test_ignores_blank_tokens(self):
        assert _parse_amenity_list("wifi,,pool") == [AmenityFilter.WIFI, AmenityFilter.POOL]


class TestBuildRequest:
    def _kwargs(self, **overrides):
        defaults = dict(
            location="Lisbon",
            checkin="2026-05-01",
            checkout="2026-05-08",
            adults=2,
            children=0,
            infants=0,
            pets=0,
            min_price=None,
            max_price=None,
            bedrooms_min=None,
            amenities="",
            soft="",
        )
        defaults.update(overrides)
        return defaults

    def test_minimal(self):
        req = _build_request(**self._kwargs())
        assert req.location == "Lisbon"
        assert req.checkin == date(2026, 5, 1)
        assert req.amenity_filters == []
        assert req.soft_filters == []

    def test_parses_soft_filters(self):
        req = _build_request(**self._kwargs(soft="sea_view, balcony"))
        assert req.soft_filters == ["sea_view", "balcony"]

    def test_parses_amenities(self):
        req = _build_request(**self._kwargs(amenities="wifi,pool"))
        assert AmenityFilter.WIFI in req.amenity_filters
        assert AmenityFilter.POOL in req.amenity_filters

    def test_bad_checkin_raises(self):
        with pytest.raises(ValueError, match="checkin"):
            _build_request(**self._kwargs(checkin="not-a-date"))

    def test_bad_checkout_raises(self):
        with pytest.raises(ValueError, match="checkout"):
            _build_request(**self._kwargs(checkout="garbage"))

    def test_price_range_pass_through(self):
        req = _build_request(**self._kwargs(min_price=100, max_price=300))
        assert req.min_price == 100
        assert req.max_price == 300


class TestStubToMinimalListing:
    def test_core_fields_copied(self):
        stub = ListingStub(
            listing_id="123",
            url="https://www.airbnb.com/rooms/123",
            title="Cozy place",
            price_per_night=Decimal("100"),
            currency="USD",
            rating=4.5,
            review_count=20,
            latitude=1.2,
            longitude=3.4,
            thumbnail_urls=["https://x.jpg", "https://y.jpg"],
            property_type="apartment",
        )
        listing = _stub_to_minimal_listing(stub)
        assert listing.listing_id == "123"
        assert listing.title == "Cozy place"
        assert listing.price_per_night == Decimal("100")
        assert listing.currency == "USD"
        assert listing.rating == 4.5
        assert listing.review_count == 20
        assert listing.location.latitude == 1.2
        assert listing.location.longitude == 3.4
        assert listing.image_urls == ["https://x.jpg", "https://y.jpg"]
        assert listing.property_type == "apartment"
