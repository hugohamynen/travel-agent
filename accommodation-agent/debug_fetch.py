"""One-off debug: run the scraper pipeline and dump what parse_search_html sees."""
from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

from ascraper.fetch.browser import browser_context
from ascraper.fetch.retry import fetch_html_with_retry
from ascraper.schemas import AmenityFilter, SearchRequest
from ascraper.search.json_extractor import extract_json_payloads, find_search_results
from ascraper.search.results_scraper import parse_search_html
from ascraper.search.url_builder import build_search_url


async def main() -> None:
    req = SearchRequest(
        location="Chania, Greece",
        checkin=date(2026, 6, 26),
        checkout=date(2026, 7, 1),
        adults=2,
        amenity_filters=[AmenityFilter.WIFI, AmenityFilter.AIR_CONDITIONING],
    )
    url = build_search_url(req)
    print(f"URL: {url}")

    async with browser_context() as ctx:
        page = await ctx.new_page()
        html = await fetch_html_with_retry(
            page, url, wait_for_selector='[data-testid="card-container"]', wait_ms=30_000
        )
        Path("/tmp/debug.html").write_text(html, encoding="utf-8")
        print(f"HTML bytes: {len(html)}")

        payloads = extract_json_payloads(html)
        print(f"JSON payloads extracted: {len(payloads)}")

        results = find_search_results(payloads)
        print(f"searchResults found: {len(results)}")

        stubs = parse_search_html(html)
        print(f"parse_search_html stubs: {len(stubs)}")

        # Look at non-picture/non-badges fields to find IDs, prices, coords.
        import json
        sample = results[0]
        slim = {k: v for k, v in sample.items() if k not in ("contextualPictures", "badges", "structuredContent", "paymentMessages", "priceBreakdownMessages")}
        print("\n--- Sample raw[0] slim ---")
        print(json.dumps(slim, indent=2, default=str)[:6000])

        await page.close()


if __name__ == "__main__":
    asyncio.run(main())
