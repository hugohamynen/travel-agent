# Travel Agent

A personal travel planner built as a Claude Code skill. Combines two local scrapers into one guided workflow that turns a destination and dates into a ranked shortlist of flights and accommodation.

## Components

### `accommodation-agent/`
Airbnb scraper. Searches by location, dates, guest count, and amenities. Applies hard URL-level filters (wifi, AC, kitchen) and a second pass of keyword soft filters (sea\_view, near\_beach, balcony). Scores each listing by price fit, constraint match, rating, and distance from city centre. Emits typed JSON.

```bash
pipx install --force ./accommodation-agent
accommodation-agent search \
  --location "Chania, Greece" \
  --checkin 2026-06-25 --checkout 2026-07-01 \
  --adults 2 --amenities wifi,air_conditioning \
  --soft sea_view,near_beach --max-results 30
```

### `flightscanner/`
Flight scraper backed by Kayak (default) and Google Flights. Searches round-trip fares, stores results in a local SQLite database, and exposes a history query interface. Supports nonstop filter, cabin class, and multi-passenger pricing.

```bash
pipx install --force ./flightscanner
flightscanner search \
  --origin HEL --destination CHQ \
  --depart 2026-06-25 --return-date 2026-07-01 \
  --passengers 2 --cabin economy --nonstop
```

## How they connect

Both tools are orchestrated by a Claude Code skill (`/travel-agent`) that:

1. Asks for origin, destination(s), dates, budget, and preferences in one message
2. Runs both scrapers in parallel across multiple destinations
3. Ranks flights by price, stop count, layover quality, and departure timing
4. Ranks stays by price, sea-view / beach match, rating, and distance from centre
5. Presents a combined shortlist — top 5 flights and top 5 stays per city — with booking deep-links

## Install

```bash
# Prerequisites
brew install pipx
pipx install --force ./accommodation-agent
pipx install --force ./flightscanner
playwright install chromium
```

Both CLIs are headless by default. Set `ASCRAPER_REQUEST_DELAY_MIN_MS` / `MAX_MS` if Airbnb rate-limits.

## License

MIT
