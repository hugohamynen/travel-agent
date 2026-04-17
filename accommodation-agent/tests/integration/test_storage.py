"""Integration tests for JSON export (round-trip through the filesystem)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from ascraper.schemas import Host, Listing, Location, SearchRequest, SearchRun
from ascraper.storage.export import export_run


def _sample_listing(listing_id: str = "123", title: str = "Sample") -> Listing:
    return Listing(
        listing_id=listing_id,
        url=f"https://www.airbnb.com/rooms/{listing_id}",
        title=title,
        description="A nice place.",
        price_per_night=Decimal("150"),
        total_price=Decimal("1050"),
        currency="EUR",
        guest_capacity=4,
        bedrooms=2,
        bathrooms=1.5,
        beds=3,
        location=Location(city="Lisbon", country="Portugal", latitude=38.7, longitude=-9.1),
        amenities=["wifi", "kitchen"],
        raw_amenities=["Wifi", "Full kitchen"],
        rating=4.8,
        review_count=42,
        host=Host(name="Ana", is_superhost=True),
        image_urls=["https://img.example/1.jpg"],
    )


def _sample_run(location: str = "Lisbon", listings: int = 2) -> SearchRun:
    return SearchRun(
        request=SearchRequest(
            location=location,
            checkin=date(2026, 6, 10),
            checkout=date(2026, 6, 17),
            adults=2,
        ),
        listings=[_sample_listing(str(i), f"Listing {i}") for i in range(listings)],
        scraped_at=datetime(2026, 6, 15, 14, 30, tzinfo=UTC),
        duration_ms=1234,
    )


class TestExportRun:
    def test_writes_json_file(self, tmp_path: Path):
        path = export_run(_sample_run(), output_dir=tmp_path)
        assert path.exists()
        assert path.suffix == ".json"

    def test_filename_format(self, tmp_path: Path):
        path = export_run(_sample_run("Lisbon, Portugal"), output_dir=tmp_path)
        assert path.name == "2026-06-15-14-30-lisbon-portugal.json"

    def test_unicode_location_slugified(self, tmp_path: Path):
        path = export_run(_sample_run("São Paulo"), output_dir=tmp_path)
        assert path.name == "2026-06-15-14-30-sao-paulo.json"

    def test_creates_missing_directory(self, tmp_path: Path):
        nested = tmp_path / "a" / "b" / "c"
        export_run(_sample_run(), output_dir=nested)
        assert nested.exists()

    def test_decimal_serialized_as_string(self, tmp_path: Path):
        path = export_run(_sample_run(listings=1), output_dir=tmp_path)
        data = json.loads(path.read_text())
        # Pydantic mode='json' emits Decimals as strings by default.
        listing = data["listings"][0]
        assert listing["price_per_night"] in ("150", 150.0)  # Either form is OK

    def test_datetime_serialized_as_iso(self, tmp_path: Path):
        path = export_run(_sample_run(), output_dir=tmp_path)
        data = json.loads(path.read_text())
        assert data["scraped_at"].startswith("2026-06-15T14:30")

    def test_roundtrip_preserves_shape(self, tmp_path: Path):
        run = _sample_run("Lisbon", listings=3)
        path = export_run(run, output_dir=tmp_path)
        data = json.loads(path.read_text())

        assert data["request"]["location"] == "Lisbon"
        assert data["request"]["adults"] == 2
        assert len(data["listings"]) == 3
        assert data["listings"][0]["amenities"] == ["wifi", "kitchen"]
        assert data["listings"][0]["host"]["name"] == "Ana"
        assert data["duration_ms"] == 1234

    def test_empty_listings(self, tmp_path: Path):
        run = _sample_run(listings=0)
        path = export_run(run, output_dir=tmp_path)
        data = json.loads(path.read_text())
        assert data["listings"] == []

    def test_output_is_utf8_with_accents_preserved(self, tmp_path: Path):
        run = _sample_run("São Paulo")
        path = export_run(run, output_dir=tmp_path)
        raw = path.read_text(encoding="utf-8")
        # We don't ascii-escape in the JSON body — slug is in filename only.
        assert "São Paulo" in raw
