"""Command-line interface.

Commands:
    ascraper status              — show config
    ascraper search <args>       — run a full scrape -> JSON
    ascraper list-runs           — list existing run files

The pipeline is: SearchRequest -> results scrape -> (optional) detail scrape
-> soft-filter enrichment -> JSON export under runs/.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)

from ascraper import __version__, config
from ascraper.fetch.browser import CaptchaChallenge
from ascraper.listing.detail_scraper import scrape_listings_batch
from ascraper.listing.soft_filters import enrich_listings
from ascraper.logging_setup import setup_logging
from ascraper.schemas import (
    AmenityFilter,
    Listing,
    ListingStub,
    Location,
    SearchRequest,
    SearchRun,
)
from ascraper.search.results_scraper import scrape_search
from ascraper.storage.export import export_run

console = Console()

app = typer.Typer(
    help="Airbnb scraper — emits JSON runs for downstream LLM agents.",
    no_args_is_help=True,
)


@app.callback()
def _main() -> None:
    """Force multi-command mode even when only one command is registered."""


# --- status ---------------------------------------------------------------


@app.command()
def status() -> None:
    """Show version and effective config."""
    typer.echo(f"ascraper v{__version__}")
    typer.echo(f"  project root : {config.PROJECT_ROOT}")
    typer.echo(f"  runs dir     : {config.OUTPUT_DIR}")
    typer.echo(f"  headless     : {config.HEADLESS}")
    typer.echo(f"  delay (ms)   : {config.REQUEST_DELAY_MIN_MS}-{config.REQUEST_DELAY_MAX_MS}")
    typer.echo(f"  concurrency  : {config.MAX_CONCURRENT_REQUESTS}")


# --- search ---------------------------------------------------------------


@app.command()
def search(
    location: Annotated[
        str, typer.Option(help="City or region. E.g. 'Lisbon, Portugal'")
    ],
    checkin: Annotated[str, typer.Option(help="YYYY-MM-DD")],
    checkout: Annotated[str, typer.Option(help="YYYY-MM-DD")],
    adults: Annotated[int, typer.Option(min=1, max=16)] = 2,
    children: Annotated[int, typer.Option(min=0)] = 0,
    infants: Annotated[int, typer.Option(min=0)] = 0,
    pets: Annotated[int, typer.Option(min=0)] = 0,
    min_price: Annotated[
        int | None, typer.Option(help="Per-night min in native currency")
    ] = None,
    max_price: Annotated[
        int | None, typer.Option(help="Per-night max in native currency")
    ] = None,
    bedrooms_min: Annotated[int | None, typer.Option(help="Minimum bedrooms")] = None,
    amenities: Annotated[
        str,
        typer.Option(help="Comma-separated amenity filters. Run `status` to see valid names."),
    ] = "",
    soft: Annotated[
        str,
        typer.Option(
            "--soft",
            help="Comma-separated soft filters (sea_view, balcony, quiet, near_beach, etc.)",
        ),
    ] = "",
    max_results: Annotated[int, typer.Option(min=1, max=500)] = 20,
    details: Annotated[
        bool,
        typer.Option(
            "--details/--no-details",
            help="Fetch each listing's detail page (richer data, slower)",
        ),
    ] = True,
    output: Annotated[
        Path | None,
        typer.Option(
            help="Override output path. Default: runs/YYYY-MM-DD-HH-MM-<slug>.json"
        ),
    ] = None,
) -> None:
    """Run a full scrape: search -> details -> soft filters -> JSON export."""
    try:
        request = _build_request(
            location=location,
            checkin=checkin,
            checkout=checkout,
            adults=adults,
            children=children,
            infants=infants,
            pets=pets,
            min_price=min_price,
            max_price=max_price,
            bedrooms_min=bedrooms_min,
            amenities=amenities,
            soft=soft,
        )
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]Invalid request:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    setup_logging()
    console.print(
        f"[bold]Scraping Airbnb[/bold] — {request.location} "
        f"({request.checkin} → {request.checkout}, {request.total_guests} guests)"
    )
    if request.amenity_filters:
        console.print(
            f"  amenities: {', '.join(a.value for a in request.amenity_filters)}"
        )
    if request.soft_filters:
        console.print(f"  soft filters: {', '.join(request.soft_filters)}")

    start = time.monotonic()
    try:
        listings = asyncio.run(
            _run_pipeline(request, max_results=max_results, details=details)
        )
    except KeyboardInterrupt as exc:
        console.print("[yellow]Interrupted[/yellow]")
        raise typer.Exit(code=130) from exc
    except CaptchaChallenge as exc:
        console.print(
            f"[red]Bot wall detected:[/red] {exc}\n"
            "Airbnb is challenging your IP. Try again later, or set "
            "ASCRAPER_REQUEST_DELAY_MIN_MS / MAX_MS higher."
        )
        raise typer.Exit(code=2) from exc
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]Scrape failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    duration_ms = int((time.monotonic() - start) * 1000)

    run = SearchRun(
        request=request,
        listings=listings,
        scraped_at=datetime.now(UTC),
        duration_ms=duration_ms,
    )

    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(run.model_dump_json(indent=2), encoding="utf-8")
        out_path = output
    else:
        out_path = export_run(run)

    console.print()
    console.print(
        f"[green]✓[/green] {len(listings)} listings scraped in "
        f"{duration_ms / 1000:.1f}s"
    )
    console.print(f"[green]✓[/green] written to [bold]{out_path}[/bold]")


async def _run_pipeline(
    request: SearchRequest, *, max_results: int, details: bool
) -> list[Listing]:
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("{task.completed}/{task.total}"),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    ) as progress:
        search_task = progress.add_task("Fetching search pages...", total=max_results)
        stubs = await scrape_search(request, max_results=max_results)
        progress.update(search_task, completed=len(stubs), total=len(stubs) or 1)

        if not stubs:
            return []

        if details:
            detail_task = progress.add_task(
                "Fetching listing details...", total=len(stubs)
            )

            def on_progress(done: int, total: int) -> None:
                progress.update(detail_task, completed=done, total=total)

            listings = await scrape_listings_batch(stubs, request, on_progress=on_progress)
        else:
            listings = [_stub_to_minimal_listing(stub) for stub in stubs]

    return enrich_listings(listings, request.soft_filters)


def _stub_to_minimal_listing(stub: ListingStub) -> Listing:
    """Promote a stub to a Listing so downstream tools see one shape."""
    return Listing(
        listing_id=stub.listing_id,
        url=stub.url,
        title=stub.title,
        price_per_night=stub.price_per_night,
        currency=stub.currency,
        rating=stub.rating,
        review_count=stub.review_count,
        location=Location(latitude=stub.latitude, longitude=stub.longitude),
        image_urls=stub.thumbnail_urls,
        property_type=stub.property_type,
    )


def _build_request(
    *,
    location: str,
    checkin: str,
    checkout: str,
    adults: int,
    children: int,
    infants: int,
    pets: int,
    min_price: int | None,
    max_price: int | None,
    bedrooms_min: int | None,
    amenities: str,
    soft: str,
) -> SearchRequest:
    try:
        ci = date.fromisoformat(checkin)
    except ValueError as exc:
        raise ValueError(f"--checkin {checkin!r} is not a valid YYYY-MM-DD date") from exc
    try:
        co = date.fromisoformat(checkout)
    except ValueError as exc:
        raise ValueError(
            f"--checkout {checkout!r} is not a valid YYYY-MM-DD date"
        ) from exc

    amenity_list = _parse_amenity_list(amenities)
    soft_list = [s.strip() for s in soft.split(",") if s.strip()] if soft else []

    return SearchRequest(
        location=location,
        checkin=ci,
        checkout=co,
        adults=adults,
        children=children,
        infants=infants,
        pets=pets,
        min_price=min_price,
        max_price=max_price,
        bedrooms_min=bedrooms_min,
        amenity_filters=amenity_list,
        soft_filters=soft_list,
    )


def _parse_amenity_list(raw: str) -> list[AmenityFilter]:
    if not raw:
        return []
    result: list[AmenityFilter] = []
    for token in raw.split(","):
        t = token.strip().lower()
        if not t:
            continue
        try:
            result.append(AmenityFilter(t))
        except ValueError as exc:
            valid = ", ".join(a.value for a in AmenityFilter)
            raise ValueError(
                f"unknown amenity {token.strip()!r}. Valid options: {valid}"
            ) from exc
    return result


# --- list-runs ------------------------------------------------------------


@app.command("list-runs")
def list_runs() -> None:
    """List existing run files (most recent first)."""
    if not config.OUTPUT_DIR.exists():
        console.print("[yellow]No runs yet[/yellow]")
        return
    runs = sorted(config.OUTPUT_DIR.glob("*.json"), reverse=True)
    if not runs:
        console.print("[yellow]No runs yet[/yellow]")
        return
    for path in runs:
        size_kb = path.stat().st_size / 1024
        console.print(f"  {path.name}  [dim]({size_kb:.1f} KB)[/dim]")
