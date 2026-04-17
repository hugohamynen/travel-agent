"""Unit tests for `SearchRequest` validation and `build_search_url`.

All offline. URL construction is pure — these tests catch regressions without
hitting the network.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import parse_qs, urlparse

import pytest
from pydantic import ValidationError

from ascraper.schemas import AmenityFilter, SearchRequest
from ascraper.search.url_builder import _PAGE_SIZE, amenity_url_id, build_search_url


def _basic_request(**overrides) -> SearchRequest:
    defaults = dict(
        location="Lisbon",
        checkin=date(2026, 5, 1),
        checkout=date(2026, 5, 8),
        adults=2,
    )
    defaults.update(overrides)
    return SearchRequest(**defaults)


def _parse_query(url: str) -> dict[str, list[str]]:
    return parse_qs(urlparse(url).query, keep_blank_values=True)


# --- SearchRequest validation ---------------------------------------------


class TestSearchRequestValidation:
    def test_minimal_valid_request(self):
        req = _basic_request()
        assert req.location == "Lisbon"
        assert req.adults == 2
        assert req.children == 0
        assert req.amenity_filters == []

    def test_total_guests_excludes_infants_and_pets(self):
        req = _basic_request(adults=2, children=1, infants=1, pets=1)
        assert req.total_guests == 3

    def test_checkout_must_be_after_checkin(self):
        with pytest.raises(ValidationError, match="checkout"):
            _basic_request(checkout=date(2026, 5, 1))  # same day as checkin

        with pytest.raises(ValidationError, match="checkout"):
            _basic_request(checkout=date(2026, 4, 30))  # before checkin

    def test_max_price_must_be_above_min_price(self):
        with pytest.raises(ValidationError, match="max_price"):
            _basic_request(min_price=200, max_price=100)

    def test_max_price_equal_to_min_price_is_allowed(self):
        # Degenerate but valid — "looking for places at exactly $100".
        req = _basic_request(min_price=100, max_price=100)
        assert req.min_price == req.max_price == 100

    def test_adults_must_be_at_least_one(self):
        with pytest.raises(ValidationError):
            _basic_request(adults=0)

    def test_rejects_unknown_field(self):
        with pytest.raises(ValidationError, match="forbidden"):
            SearchRequest(
                location="Lisbon",
                checkin=date(2026, 5, 1),
                checkout=date(2026, 5, 8),
                adults=2,
                nonsense="field",
            )

    def test_request_is_frozen(self):
        req = _basic_request()
        with pytest.raises(ValidationError):
            req.location = "Madrid"  # type: ignore[misc]


# --- URL structure --------------------------------------------------------


class TestBuildSearchUrl:
    def test_basic_shape(self):
        url = build_search_url(_basic_request())
        assert url.startswith("https://www.airbnb.com/s/")
        assert "/homes?" in url

        q = _parse_query(url)
        assert q["checkin"] == ["2026-05-01"]
        assert q["checkout"] == ["2026-05-08"]
        assert q["adults"] == ["2"]

    def test_omits_zero_value_optional_params(self):
        url = build_search_url(_basic_request())
        q = _parse_query(url)
        assert "children" not in q
        assert "infants" not in q
        assert "pets" not in q
        assert "price_min" not in q
        assert "min_bedrooms" not in q

    def test_includes_guests_when_present(self):
        url = build_search_url(_basic_request(children=1, infants=1, pets=1))
        q = _parse_query(url)
        assert q["children"] == ["1"]
        assert q["infants"] == ["1"]
        assert q["pets"] == ["1"]

    def test_price_range(self):
        url = build_search_url(_basic_request(min_price=80, max_price=250))
        q = _parse_query(url)
        assert q["price_min"] == ["80"]
        assert q["price_max"] == ["250"]

    def test_room_minimums(self):
        url = build_search_url(_basic_request(bedrooms_min=2, bathrooms_min=1, beds_min=3))
        q = _parse_query(url)
        assert q["min_bedrooms"] == ["2"]
        assert q["min_bathrooms"] == ["1"]
        assert q["min_beds"] == ["3"]

    def test_amenity_filters_emitted_as_repeated_params(self):
        url = build_search_url(
            _basic_request(
                amenity_filters=[
                    AmenityFilter.WIFI,
                    AmenityFilter.AIR_CONDITIONING,
                    AmenityFilter.POOL,
                ]
            )
        )
        # parse_qs collapses amenities[]=X&amenities[]=Y into one list key.
        q = _parse_query(url)
        assert set(q["amenities[]"]) == {"4", "5", "7"}

    def test_location_with_comma_becomes_double_dash_slug(self):
        url = build_search_url(_basic_request(location="Lisbon, Portugal"))
        # The path segment is percent-encoded, so '--' survives as '--'.
        assert "/s/Lisbon--Portugal/homes" in url

    def test_unicode_location_is_percent_encoded(self):
        url = build_search_url(_basic_request(location="São Paulo"))
        # ã -> %C3%A3, space -> %20
        assert "/s/S%C3%A3o%20Paulo/homes" in url

    def test_pagination_offset(self):
        url = build_search_url(_basic_request(), offset=_PAGE_SIZE)
        q = _parse_query(url)
        assert q["items_offset"] == [str(_PAGE_SIZE)]

    def test_offset_zero_is_omitted(self):
        url = build_search_url(_basic_request(), offset=0)
        q = _parse_query(url)
        assert "items_offset" not in q

    def test_location_is_stripped_of_whitespace(self):
        url = build_search_url(_basic_request(location="  Madrid  "))
        assert "/s/Madrid/homes" in url


# --- Amenity ID mapping ---------------------------------------------------


class TestAmenityUrlIds:
    @pytest.mark.parametrize(
        "amenity,expected_id",
        [
            (AmenityFilter.WIFI, 4),
            (AmenityFilter.AIR_CONDITIONING, 5),
            (AmenityFilter.POOL, 7),
            (AmenityFilter.KITCHEN, 8),
            (AmenityFilter.FREE_PARKING, 9),
            (AmenityFilter.WASHER, 33),
        ],
    )
    def test_known_mappings(self, amenity: AmenityFilter, expected_id: int):
        assert amenity_url_id(amenity) == expected_id

    def test_all_enum_members_have_url_id(self):
        """If someone adds a new AmenityFilter, remind them to map its URL ID."""
        for member in AmenityFilter:
            # Raises if unmapped.
            amenity_url_id(member)
