"""Utility to refresh test fixtures from live Airbnb pages.

Run manually whenever Airbnb changes their HTML/JSON and tests start failing.
Not collected by pytest (filename doesn't match test_*.py).

Usage:
    uv run python tests/fixtures/capture.py search \\
        --location "Lisbon" --checkin 2026-05-01 --checkout 2026-05-08 \\
        --out tests/fixtures/search_real.html

    uv run python tests/fixtures/capture.py listing \\
        --url https://www.airbnb.com/rooms/12345678 \\
        --checkin 2026-05-01 --checkout 2026-05-08 \\
        --out tests/fixtures/listing_real.html
"""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

import typer

from ascraper.fetch.browser import browser_context
from ascraper.fetch.retry import fetch_html_with_retry
from ascraper.listing.detail_scraper import _append_search_params
from ascraper.logging_setup import setup_logging
from ascraper.schemas import SearchRequest
from ascraper.search.url_builder import build_search_url

app = typer.Typer(help="Capture live Airbnb HTML as test fixtures.", no_args_is_help=True)

_FIXTURE_DIR = Path(__file__).parent


@app.callback()
def _main() -> None:
    """Force multi-command mode."""


@app.command()
def search(
    location: str = typer.Option(..., help="e.g. 'Lisbon'"),
    checkin: str = typer.Option(..., help="YYYY-MM-DD"),
    checkout: str = typer.Option(..., help="YYYY-MM-DD"),
    adults: int = 2,
    out: Path = typer.Option(_FIXTURE_DIR / "search_real.html"),
) -> None:
    """Capture an Airbnb search-results page."""
    setup_logging()
    req = SearchRequest(
        location=location,
        checkin=date.fromisoformat(checkin),
        checkout=date.fromisoformat(checkout),
        adults=adults,
    )
    url = build_search_url(req)
    typer.echo(f"fetching {url}")
    asyncio.run(
        _capture(url, out, wait_for_selector='[data-testid="card-container"]')
    )


@app.command()
def listing(
    url: str = typer.Option(..., help="Full Airbnb listing URL (https://www.airbnb.com/rooms/...)"),
    checkin: str = typer.Option(..., help="YYYY-MM-DD (affects displayed price)"),
    checkout: str = typer.Option(..., help="YYYY-MM-DD"),
    adults: int = 2,
    out: Path = typer.Option(_FIXTURE_DIR / "listing_real.html"),
) -> None:
    """Capture an Airbnb listing detail page."""
    setup_logging()
    req = SearchRequest(
        location="placeholder",  # unused for listing URLs
        checkin=date.fromisoformat(checkin),
        checkout=date.fromisoformat(checkout),
        adults=adults,
    )
    annotated = _append_search_params(url, req)
    typer.echo(f"fetching {annotated}")
    asyncio.run(
        _capture(
            annotated,
            out,
            wait_for_selector='[data-section-id="TITLE_DEFAULT"]',
        )
    )


async def _capture(url: str, out: Path, *, wait_for_selector: str) -> None:
    async with browser_context() as ctx:
        page = await ctx.new_page()
        try:
            html = await fetch_html_with_retry(
                page, url, wait_for_selector=wait_for_selector
            )
        finally:
            await page.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    typer.echo(f"wrote {len(html):,} chars to {out}")


if __name__ == "__main__":
    app()
