# Travel Agent

A personal travel planner that lives inside [Claude Code](https://claude.ai/code). You describe a trip — destination, dates, budget, and what you care about — and it searches flights and Airbnb at the same time, ranks the results, and hands you a shortlist with booking links.

You do the talking. Claude does the searching.

---

## What it does

- **Searches flights** across Kayak and Google Flights for your dates and route
- **Searches Airbnb** for stays that match your must-haves (sea view, AC, wifi, near the beach, etc.)
- **Ranks everything** by price, quality (ratings + reviews), and how well it matches what you asked for
- **Returns a shortlist** — top 5 flights and top 5 places to stay — with direct links to book
- Works for **multiple destinations at once** (e.g. "find me options in both Chania and Santorini")

It does **not** book anything. It finds and ranks — you click and decide.

---

## What’s in this repo

```
travel-agent/
├── accommodation-agent/   The Airbnb scraper
├── flightscanner/         The flight scraper
└── skill/
    └── SKILL.md           The instructions Claude reads when you type /travel-agent
```

---

## Setup

You’ll need a Mac with [Claude Code](https://claude.ai/code) installed. The setup takes about 5 minutes.

### Step 1 — Install Homebrew (if you don’t have it)

Homebrew is a tool that makes installing software on a Mac much easier. Open **Terminal** (search for it with Cmd+Space) and paste:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Follow the prompts. If it asks for your Mac password, type it — you won’t see the characters, that’s normal.

### Step 2 — Install pipx

`pipx` is a tool for installing Python programs cleanly, without them interfering with each other.

```bash
brew install pipx
pipx ensurepath
```

After this, **close Terminal and reopen it** so the changes take effect.

### Step 3 — Install the two scrapers

Paste these two commands one at a time:

```bash
pipx install --force "git+https://github.com/hugohamynen/travel-agent.git#egg=accommodation-agent&subdirectory=accommodation-agent"
```

```bash
pipx install --force "git+https://github.com/hugohamynen/travel-agent.git#egg=flightscanner&subdirectory=flightscanner"
```

### Step 4 — Install the browser driver

The scrapers control a hidden browser window to search the sites. This command installs the browser:

```bash
playwright install chromium
```

### Step 5 — Add the skill to Claude Code

Download the skill file and place it where Claude Code looks for skills:

```bash
mkdir -p ~/.claude/skills/travel-agent
curl -o ~/.claude/skills/travel-agent/SKILL.md \
  https://raw.githubusercontent.com/hugohamynen/travel-agent/main/skill/SKILL.md
```

That’s it. You’re set up.

---

## How to use it

Open Claude Code and type:

```
/travel-agent
```

Claude will ask you a few questions — where you want to go, when, how many people, your budget, and what matters to you (sea view? direct flights? close to the beach?). Answer in plain language. You don’t need to fill in every field.

Then it runs the searches — this takes 2–4 minutes — and comes back with a ranked list.

### Example

> `/travel-agent find me a long weekend in Lisbon from Helsinki, late June, 2 people, budget €1200 total, direct flights preferred, apartment near the centre`

Or just:

> `/travel-agent I want to go somewhere warm in July`

Claude will ask follow-up questions for anything it needs.

---

## Tips

**Budget**: Be realistic about what €X buys per night in peak season. The agent will tell you plainly if the budget doesn’t match what’s available — and still show you the cheapest options so you can decide whether to stretch.

**Sea view in summer**: Popular asks (sea view + beach + under €80/night in July) are often unavailable. The agent will show you the closest matches and flag what it couldn’t find.

**Multiple cities**: You can ask it to compare several destinations at once — “Santorini vs Chania vs Kos” — and it will search all three in parallel and rank across them.

**It doesn’t book**: Every result comes with a link to Airbnb or the flight booking page. You always make the final click.

**Prices change**: Results are a snapshot from the moment of the search. Prices on travel sites update frequently — always verify before paying.

---

## Updating

To get the latest version of the scrapers:

```bash
pipx install --force "git+https://github.com/hugohamynen/travel-agent.git#egg=accommodation-agent&subdirectory=accommodation-agent"
pipx install --force "git+https://github.com/hugohamynen/travel-agent.git#egg=flightscanner&subdirectory=flightscanner"
```

To get the latest skill file:

```bash
curl -o ~/.claude/skills/travel-agent/SKILL.md \
  https://raw.githubusercontent.com/hugohamynen/travel-agent/main/skill/SKILL.md
```

---

## Troubleshooting

**“command not found: accommodation-agent”** — Step 3 didn’t complete. Re-run the `pipx install` command and check for errors.

**“command not found: playwright”** — Re-run Step 4.

**The search comes back empty** — The site may have blocked the scraper temporarily. Wait a few minutes and try again.

**Prices look wrong (too low or missing)** — The scraper matched a stub price. Click through to verify on the actual site before booking.

---

*Built for personal use. Not affiliated with Airbnb, Kayak, or Google Flights.*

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
