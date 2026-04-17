"""Tests for soft-filter keyword matching and listing enrichment."""

from __future__ import annotations

from ascraper.listing.soft_filters import (
    apply_soft_filters,
    enrich_listing,
    enrich_listings,
)
from ascraper.schemas import Listing, Location


def _make(
    *,
    title: str = "",
    description: str = "",
    amenities: list[str] | None = None,
    raw_amenities: list[str] | None = None,
    neighborhood: str | None = None,
) -> Listing:
    return Listing(
        listing_id="1",
        url="https://www.airbnb.com/rooms/1",
        title=title,
        description=description,
        amenities=amenities or [],
        raw_amenities=raw_amenities or [],
        location=Location(neighborhood=neighborhood) if neighborhood else Location(),
    )


class TestSeaView:
    def test_title_match(self):
        listing = _make(title="Beachfront villa with sea view")
        scores = apply_soft_filters(listing, ["sea_view"])
        assert scores.get("sea_view", 0) >= 1

    def test_description_match(self):
        listing = _make(description="Incredible ocean view from the master bedroom.")
        scores = apply_soft_filters(listing, ["sea_view"])
        assert scores.get("sea_view", 0) >= 1

    def test_multilingual_portuguese(self):
        listing = _make(description="Vista mar espetacular desde o quarto.")
        scores = apply_soft_filters(listing, ["sea_view"])
        assert scores.get("sea_view", 0) >= 1

    def test_count_accumulates(self):
        listing = _make(
            title="Sea view apartment",
            description="Sea view from every window. The ocean view bedroom is incredible.",
        )
        scores = apply_soft_filters(listing, ["sea_view"])
        assert scores["sea_view"] >= 3

    def test_no_false_positive(self):
        # "seafood" must not trigger "sea view" — word boundaries protect us.
        listing = _make(description="We have great seafood nearby.")
        assert apply_soft_filters(listing, ["sea_view"]) == {}


class TestBalcony:
    def test_english(self):
        listing = _make(title="Apt with private balcony")
        assert apply_soft_filters(listing, ["balcony"]).get("balcony", 0) >= 1

    def test_portuguese(self):
        listing = _make(description="A varanda tem vista para o rio.")
        assert apply_soft_filters(listing, ["balcony"]).get("balcony", 0) >= 1


class TestMultipleFilters:
    def test_independent_scores(self):
        listing = _make(
            title="Villa with sea view and private balcony",
            description="Quiet street close to the beach. Sea view from the balcony.",
        )
        scores = apply_soft_filters(
            listing, ["sea_view", "balcony", "quiet", "near_beach"]
        )
        assert scores["sea_view"] >= 2  # title + description
        assert scores["balcony"] >= 2
        assert scores["quiet"] >= 1
        assert scores["near_beach"] >= 1

    def test_no_match_omitted_from_result(self):
        listing = _make(title="Simple city studio")
        scores = apply_soft_filters(listing, ["sea_view", "balcony"])
        assert scores == {}


class TestUnknownFilter:
    def test_literal_keyword_fallback(self):
        listing = _make(description="This place has a jacuzzi on the roof.")
        scores = apply_soft_filters(listing, ["jacuzzi"])
        assert scores == {"jacuzzi": 1}

    def test_underscore_becomes_space(self):
        listing = _make(description="This is a hot tub heaven.")
        scores = apply_soft_filters(listing, ["hot_tub"])
        assert scores == {"hot_tub": 1}


class TestHaystack:
    def test_searches_raw_amenities(self):
        listing = _make(raw_amenities=["Ocean view bedroom"])
        assert apply_soft_filters(listing, ["sea_view"]).get("sea_view", 0) >= 1

    def test_searches_normalized_amenities(self):
        listing = _make(amenities=["beachfront"])
        assert apply_soft_filters(listing, ["sea_view"]).get("sea_view", 0) >= 1

    def test_searches_neighborhood(self):
        listing = _make(neighborhood="Historic Center")
        assert apply_soft_filters(listing, ["city_center"]).get("city_center", 0) >= 1

    def test_case_insensitive(self):
        listing = _make(title="OCEAN VIEW")
        assert apply_soft_filters(listing, ["sea_view"]).get("sea_view", 0) >= 1

    def test_empty_listing_returns_empty(self):
        assert apply_soft_filters(_make(), ["sea_view"]) == {}


class TestEnrichment:
    def test_enrich_listing_populates_matches(self):
        listing = _make(title="Sea view studio")
        enriched = enrich_listing(listing, ["sea_view"])
        assert enriched.soft_filter_matches == {"sea_view": 1}
        # Original listing is unchanged (immutability by copy).
        assert listing.soft_filter_matches == {}

    def test_enrich_listings_maps_all(self):
        listings = [
            _make(title="Sea view A"),
            _make(title="Mountain view B"),
            _make(title="Plain studio C"),
        ]
        enriched = enrich_listings(listings, ["sea_view", "mountain_view"])
        assert enriched[0].soft_filter_matches == {"sea_view": 1}
        assert enriched[1].soft_filter_matches == {"mountain_view": 1}
        assert enriched[2].soft_filter_matches == {}

    def test_enrich_listings_empty_filters_returns_unchanged_copy(self):
        listings = [_make(title="X"), _make(title="Y")]
        enriched = enrich_listings(listings, [])
        assert enriched == listings
