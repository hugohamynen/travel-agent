"""Command-line interface for flightscanner."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from typing_extensions import Annotated

from .google_scraper import GoogleFlightsScraper
from .models import VALID_CABINS, VALID_SOURCES, ScanResult, SearchQuery
from .scraper import KayakScraper
from .storage import DEFAULT_DB_PATH, connect, recent_searches, save_scan
from .watchlist import load_watchlist

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Scrape Kayak and Google Flights for flight prices on demand.",
)
console = Console()


def _make_scraper(source: str, headless: bool):
    """Return the context-manager scraper object for the given source."""
    if source == "kayak":
        return KayakScraper(headless=headless)
    if source == "google":
        return GoogleFlightsScraper(headless=headless)
    raise typer.BadParameter(
        f"--source must be one of {sorted(VALID_SOURCES)} or 'both' for scan, got {source!r}"
    )


def _parse_date(value: str, field: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise typer.BadParameter(f"{field} must be YYYY-MM-DD, got {value!r}") from exc


def _format_duration(minutes: Optional[int]) -> str:
    if minutes is None:
        return "—"
    return f"{minutes // 60}h {minutes % 60:02d}m"


def _format_stops(stops: Optional[int]) -> str:
    if stops is None:
        return "—"
    if stops == 0:
        return "nonstop"
    return f"{stops} stop{'s' if stops > 1 else ''}"


def _link_cell(url: Optional[str], label: str = "Open ↗") -> str:
    if not url:
        return "—"
    return f"[link={url}]{label}[/link]"


def _format_price(offer) -> str:
    """Render the headline price + per-person breakdown when available."""
    total = offer.price_total if offer.price_total is not None else offer.price
    pp = offer.price_per_person
    if total is None:
        return "—"
    head = f"${total:,.0f}"
    if pp is not None and pp != total:
        head += f" total ([dim]${pp:,.0f}/pax[/dim])"
    return head


def _print_result(result: ScanResult) -> None:
    q = result.query
    header = (
        f"[bold]{q.origin} → {q.destination}[/bold]  "
        f"{q.depart.isoformat()}"
        + (f" → {q.return_date.isoformat()}" if q.return_date else " (one-way)")
        + f"  · {q.passengers} pax · {q.cabin}"
        + (" · nonstop" if q.nonstop else "")
        + f"  [dim]({result.source})[/dim]"
    )
    console.print(header)
    if result.search_url:
        console.print(f"  [dim]search:[/dim] {result.search_url}")

    if result.status != "ok":
        console.print(f"  [red]✗ {result.status}[/red]: {result.error or 'no detail'}")
        return

    if not result.offers:
        console.print("  [yellow]no offers extracted[/yellow]")
        return

    cheapest = result.cheapest
    assert cheapest is not None
    cheapest_link = (
        f"  →  [link={cheapest.booking_url}]book ↗[/link]"
        if cheapest.booking_url
        else ""
    )
    console.print(
        f"  [green]✓ cheapest:[/green] {_format_price(cheapest)}  "
        f"({', '.join(cheapest.airlines) or 'unknown airline'}, "
        f"{_format_stops(cheapest.stops)}, {_format_duration(cheapest.duration_minutes)})"
        f"{cheapest_link}"
    )

    table = Table(show_header=True, header_style="bold")
    table.add_column("Total", justify="right")
    table.add_column("Per pax", justify="right")
    table.add_column("Airline(s)")
    table.add_column("Stops")
    table.add_column("Duration")
    table.add_column("Depart")
    table.add_column("Arrive")
    table.add_column("Link")
    for o in result.offers[:10]:
        total = o.price_total if o.price_total is not None else o.price
        per_person = (
            o.price_per_person
            if o.price_per_person is not None
            else (total / max(1, result.query.passengers) if total is not None else None)
        )
        table.add_row(
            f"${total:,.0f}" if total is not None else "—",
            f"${per_person:,.0f}" if per_person is not None else "—",
            ", ".join(o.airlines) or "—",
            _format_stops(o.stops),
            _format_duration(o.duration_minutes),
            o.depart_time or "—",
            o.arrive_time or "—",
            _link_cell(o.booking_url),
        )
    console.print(table)
    console.print(f"  [dim]{len(result.offers)} offers stored.[/dim]\n")


def _persist(result: ScanResult, db_path: Path) -> None:
    with connect(db_path) as conn:
        save_scan(conn, result)


@app.command()
def search(
    origin: Annotated[str, typer.Option("--origin", "-o", help="Origin IATA code, e.g. SFO")],
    destination: Annotated[str, typer.Option("--destination", "-d", help="Destination IATA code, e.g. HEL")],
    depart: Annotated[str, typer.Option("--depart", help="Outbound date YYYY-MM-DD")],
    return_date: Annotated[Optional[str], typer.Option("--return-date", "-r", help="Return date YYYY-MM-DD (omit for one-way)")] = None,
    passengers: Annotated[int, typer.Option("--passengers", "-p", help="Number of adult passengers (1-9)")] = 1,
    cabin: Annotated[str, typer.Option("--cabin", "-c", help=f"One of: {', '.join(sorted(VALID_CABINS))}")] = "economy",
    nonstop: Annotated[bool, typer.Option("--nonstop", help="Only nonstop flights")] = False,
    source: Annotated[str, typer.Option("--source", "-s", help=f"Scraper to use: {', '.join(sorted(VALID_SOURCES))}")] = "kayak",
    headless: Annotated[bool, typer.Option("--headless/--headed", help="Hide browser window")] = False,
    db_path: Annotated[Path, typer.Option("--db", help="SQLite path")] = DEFAULT_DB_PATH,
) -> None:
    """Run a single ad-hoc flight search."""
    if source not in VALID_SOURCES:
        raise typer.BadParameter(
            f"--source must be one of {sorted(VALID_SOURCES)}, got {source!r}"
        )
    query = SearchQuery(
        origin=origin,
        destination=destination,
        depart=_parse_date(depart, "--depart"),
        return_date=_parse_date(return_date, "--return-date") if return_date else None,
        passengers=passengers,
        cabin=cabin,
        nonstop=nonstop,
    )
    site_label = "Google Flights" if source == "google" else "Kayak"
    console.print(
        f"[dim]Scraping {site_label} ({'headless' if headless else 'headed'})...[/dim]"
    )
    with _make_scraper(source, headless) as scraper:
        result = scraper.search(query)
    _persist(result, db_path)
    _print_result(result)


@app.command()
def scan(
    watchlist: Annotated[Path, typer.Option("--watchlist", "-w", help="YAML watchlist path")] = Path("watchlist.yaml"),
    source: Annotated[str, typer.Option("--source", "-s", help="kayak | google | both")] = "kayak",
    headless: Annotated[bool, typer.Option("--headless/--headed", help="Hide browser window")] = False,
    db_path: Annotated[Path, typer.Option("--db", help="SQLite path")] = DEFAULT_DB_PATH,
) -> None:
    """Run every search defined in watchlist.yaml against the chosen source(s)."""
    sources = ["kayak", "google"] if source == "both" else [source]
    for s in sources:
        if s not in VALID_SOURCES:
            raise typer.BadParameter(
                f"--source must be kayak, google, or both — got {source!r}"
            )

    queries = load_watchlist(watchlist)
    console.print(
        f"[dim]Loaded {len(queries)} flights from {watchlist}. "
        f"Sources: {', '.join(sources)} "
        f"({'headless' if headless else 'headed'})[/dim]\n"
    )
    for s in sources:
        with _make_scraper(s, headless) as scraper:
            for q in queries:
                result = scraper.search(q)
                _persist(result, db_path)
                _print_result(result)


@app.command()
def history(
    origin: Annotated[str, typer.Option("--origin", "-o")],
    destination: Annotated[str, typer.Option("--destination", "-d")],
    limit: Annotated[int, typer.Option("--limit", "-n")] = 20,
    db_path: Annotated[Path, typer.Option("--db", help="SQLite path")] = DEFAULT_DB_PATH,
) -> None:
    """Show recent scrape results for a route."""
    with connect(db_path) as conn:
        rows = recent_searches(conn, origin, destination, limit)
    if not rows:
        console.print(f"No scans recorded for {origin.upper()} → {destination.upper()}.")
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("Scraped at (UTC)")
    table.add_column("Source")
    table.add_column("Depart")
    table.add_column("Return")
    table.add_column("Pax")
    table.add_column("Cabin")
    table.add_column("Status")
    table.add_column("Cheapest", justify="right")
    for r in rows:
        cheapest = (
            f"${r['cheapest_price']:,.0f}" if r["cheapest_price"] is not None else "—"
        )
        # `source` column may be absent on very old rows; fall back to "kayak"
        source_val = r["source"] if "source" in r.keys() else "kayak"
        table.add_row(
            r["scraped_at"],
            source_val or "kayak",
            r["depart_date"],
            r["return_date"] or "—",
            str(r["passengers"]),
            r["cabin"],
            r["status"],
            cheapest,
        )
    console.print(table)


if __name__ == "__main__":
    app()
