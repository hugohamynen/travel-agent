"""Live smoke test — hits real Airbnb. Opt-in only.

Run with:
    uv run pytest -m live

Default runs skip these (pyproject.toml adds `-m 'not live'` to addopts).
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from ascraper.schemas import SearchRequest
from ascraper.search.results_scraper import scrape_search


@pytest.mark.live
async def test_live_search_returns_results() -> None:
    """Hit real Airbnb with a far-future Lisbon search. Expect >=1 listing."""
    today = date.today()
    checkin = today + timedelta(days=180)
    checkout = checkin + timedelta(days=5)

    req = SearchRequest(
        location="Lisbon",
        checkin=checkin,
        checkout=checkout,
        adults=2,
    )

    stubs = await scrape_search(req, max_results=5)

    assert len(stubs) >= 1, f"expected at least 1 listing, got {len(stubs)}"
    first = stubs[0]
    assert first.listing_id, "first listing missing an id"
    assert first.url.startswith("https://www.airbnb.com/rooms/")
    # At least one of these should be set on a typical Airbnb listing.
    assert any((first.title, first.price_per_night, first.rating)), (
        "first listing has no title, price, or rating — parser likely broken"
    )
