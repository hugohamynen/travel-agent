# accommodation-agent

A personal-use Airbnb accommodation scraper that emits typed JSON for downstream LLM agents.

Install from GitHub:

```bash
pip install git+https://github.com/hugohamynen/accommodation-agent
playwright install chromium
```

Then use the CLI as `accommodation-agent` (or `uv run accommodation-agent` in a uv project).

## Setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/) (install via `brew install uv`).

```bash
uv sync
uv run playwright install chromium
uv run accommodation-agent status
```

## ⚠️ Terms of Service

Scraping Airbnb violates their Terms of Service. This project is intended for **personal, low-volume research only**. Do **not**:

- Redistribute or resell scraped data.
- Scrape at high volumes (roughly more than ~100 listings per day from one IP).
- Scrape logged-in content or host-only pages.
- Publish the data.

The project ships with gentle defaults (5–15 second random delay between requests, 2 parallel pages max) to keep impact minimal.

## Usage

Basic search (writes `runs/YYYY-MM-DD-HH-MM-<slug>.json`):

```bash
uv run accommodation-agent search \
  --location "Lisbon, Portugal" \
  --checkin 2026-06-10 \
  --checkout 2026-06-17 \
  --adults 2 \
  --max-results 20
```

With native amenity filters and soft keyword filters:

```bash
uv run accommodation-agent search \
  --location "Cascais, Portugal" \
  --checkin 2026-07-01 --checkout 2026-07-08 \
  --adults 2 --children 1 \
  --amenities wifi,air_conditioning,pool \
  --soft sea_view,balcony,near_beach \
  --bedrooms-min 2 \
  --max-price 300
```

Fast mode (skip detail pages — less data, 10x faster):

```bash
uv run accommodation-agent search --location X --checkin ... --checkout ... --no-details
```

List existing runs:

```bash
uv run accommodation-agent list-runs
```

## Native amenity filters

These map to Airbnb's UI filter toggles and are applied at the URL level:

`wifi`, `air_conditioning`, `kitchen`, `free_parking`, `pool`, `hot_tub`, `washer`, `dryer`, `heating`, `workspace`, `tv`, `ev_charger`, `gym`, `breakfast`, `beachfront`, `waterfront`, `self_checkin`, `pets_allowed`

## Soft filters (keyword-based, post-scrape)

Built-in: `sea_view`, `mountain_view`, `balcony`, `quiet`, `city_center`, `near_beach`, `parking`, `pet_friendly`, `kid_friendly`, `workspace_good`, `fast_wifi`, `historic`, `modern`, `luxury`, `romantic`

Unknown soft-filter names fall back to literal keyword matching, so e.g. `--soft jacuzzi` will scan for the word "jacuzzi" in titles, descriptions, and amenities.

## Output JSON shape (per run)

```json
{
  "request": { "location": "...", "checkin": "...", ... },
  "listings": [
    {
      "listing_id": "12345678",
      "url": "https://www.airbnb.com/rooms/12345678",
      "title": "...", "description": "...",
      "price_per_night": "150", "total_price": "1050", "currency": "EUR",
      "guest_capacity": 4, "bedrooms": 2, "bathrooms": 1.5,
      "location": { "city": "...", "latitude": 38.7, ... },
      "amenities": ["wifi", "air_conditioning", ...],
      "raw_amenities": ["Wifi", "Central air conditioning", ...],
      "rating": 4.78, "review_count": 87,
      "host": { "name": "...", "is_superhost": true },
      "image_urls": ["https://...", ...],
      "soft_filter_matches": { "sea_view": 3, "balcony": 1 }
    }
  ],
  "scraped_at": "2026-06-15T14:30:00+00:00",
  "duration_ms": 91200
}
```

## Architecture

```
src/ascraper/
  config.py         — env-driven settings
  parsing.py        — shared money/number helpers
  schemas.py        — Pydantic models
  search/           — search URL + results page parser
  listing/          — listing detail parser + soft filters
  fetch/            — Playwright browser
  storage/          — JSON export to runs/
  cli.py            — Typer CLI
```

## Development

```bash
uv run pytest          # all tests (offline)
uv run pytest -m live  # live smoke test (hits Airbnb)
uv run ruff check .    # lint
uv run ruff format .   # auto-format
```

## When Airbnb breaks the scraper

Airbnb regularly changes its page structure. When parsers stop returning data:

1. Run `uv run python tests/fixtures/capture.py <search-url>` to save a fresh fixture.
2. Run `uv run pytest` — failing tests point at the parser that needs updating.
3. Fix the field-lookup path in `json_extractor.py`, `results_scraper.py`, or `detail_scraper.py` — the `find_first` helper walks any tree, so it's usually just a matter of adding a new candidate key name.
