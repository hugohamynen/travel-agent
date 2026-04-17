"""Tests for `normalize_amenities` — raw Airbnb strings -> canonical tags."""

from __future__ import annotations

import pytest

from ascraper.listing.amenity_parser import normalize_amenities


class TestWifiVariations:
    @pytest.mark.parametrize(
        "raw",
        ["Wifi", "WiFi", "Fast Wi-Fi", "Pocket wifi", "Wireless internet"],
    )
    def test_matches_wifi(self, raw: str):
        assert "wifi" in normalize_amenities([raw])


class TestAirConditioning:
    @pytest.mark.parametrize(
        "raw",
        [
            "Air conditioning",
            "Central air conditioning",
            "Window AC unit",
            "Portable AC",
            "A/C",
        ],
    )
    def test_matches_ac(self, raw: str):
        assert "air_conditioning" in normalize_amenities([raw])


class TestPool:
    @pytest.mark.parametrize(
        "raw", ["Pool", "Private pool", "Shared pool", "Swimming pool"]
    )
    def test_matches_pool(self, raw: str):
        assert "pool" in normalize_amenities([raw])

    def test_does_not_match_carpool(self):
        # Word boundaries must prevent false positives.
        result = normalize_amenities(["Carpooling available"])
        assert "pool" not in result


class TestNormalization:
    def test_deduplicates_multiple_variants(self):
        result = normalize_amenities(["Wifi", "Wi-Fi", "Wireless internet"])
        assert result == ["wifi"]

    def test_returns_sorted(self):
        result = normalize_amenities(["Pool", "Wifi", "Kitchen"])
        assert result == sorted(result)

    def test_ignores_non_string_inputs(self):
        result = normalize_amenities(["Wifi", 123, None, {"title": "Pool"}])  # type: ignore[list-item]
        assert result == ["wifi"]

    def test_empty_input(self):
        assert normalize_amenities([]) == []

    def test_no_match_returns_empty(self):
        assert normalize_amenities(["Rabid Dog Defense System"]) == []

    def test_mixed_matches(self):
        result = normalize_amenities(
            [
                "Wifi",
                "Central air conditioning",
                "Private pool",
                "Self check-in with lockbox",
                "Pet-friendly — pets welcome",
                "Random unknown amenity",
            ]
        )
        assert set(result) == {
            "wifi",
            "air_conditioning",
            "pool",
            "self_checkin",
            "pets_allowed",
        }

    def test_case_insensitive(self):
        assert "wifi" in normalize_amenities(["WIFI"])
        assert "wifi" in normalize_amenities(["wifi"])
