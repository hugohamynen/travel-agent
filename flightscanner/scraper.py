"""Kayak flight scraper using Playwright."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from playwright.sync_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    TimeoutError as PWTimeout,
    sync_playwright,
)

from .models import FlightOffer, ScanResult, SearchQuery

KAYAK_BASE = "https://www.kayak.com/flights"
SCREENSHOT_DIR = Path("screenshots")

# Cabin → URL segment Kayak expects (None means omit)
_CABIN_SEGMENT = {
    "economy": None,
    "premium_economy": "premium",
    "business": "business",
    "first": "first",
}

# Things that strongly suggest we got blocked or challenged
_BLOCK_MARKERS = (
    "are you a robot",
    "verify you are human",
    "verify you're human",
    "unusual traffic",
    "access denied",
    "hcaptcha",
    "px-captcha",
    "perimeterx",
    "please complete the security check",
)

# Realistic desktop Chrome on macOS
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def build_url(q: SearchQuery) -> str:
    """Construct a Kayak search URL from a SearchQuery."""
    parts = [f"{q.origin}-{q.destination}", q.depart.isoformat()]
    if q.return_date:
        parts.append(q.return_date.isoformat())

    if q.passengers > 1:
        parts.append(f"{q.passengers}adults")
    cabin_seg = _CABIN_SEGMENT.get(q.cabin)
    if cabin_seg:
        parts.append(cabin_seg)
    if q.nonstop:
        parts.append("nonstop")

    return f"{KAYAK_BASE}/{'/'.join(parts)}?sort=price_a"


class KayakScraper:
    """Context-managed Playwright session for one or more Kayak searches."""

    def __init__(
        self,
        headless: bool = False,
        timeout_ms: int = 90_000,
        screenshot_dir: Path = SCREENSHOT_DIR,
    ) -> None:
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.screenshot_dir = screenshot_dir
        self._pw: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None

    def __enter__(self) -> "KayakScraper":
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            headless=self.headless,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
            ],
        )
        self._context = self._browser.new_context(
            user_agent=_USER_AGENT,
            viewport={"width": 1366, "height": 900},
            locale="en-US",
            timezone_id="America/Los_Angeles",
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
        )
        # Patch navigator.webdriver so the page doesn't see automation
        self._context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        return self

    def __exit__(self, *exc_info: object) -> None:
        for closer in (self._context, self._browser):
            try:
                if closer is not None:
                    closer.close()
            except Exception:
                pass
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:
                pass

    def search(self, q: SearchQuery) -> ScanResult:
        """Run one Kayak search and return a ScanResult."""
        if self._context is None:
            raise RuntimeError("KayakScraper must be used as a context manager")

        url = build_url(q)
        scraped_at = datetime.utcnow()
        page = self._context.new_page()
        page.set_default_timeout(self.timeout_ms)
        landed_url: Optional[str] = url  # may be replaced by post-navigation URL

        try:
            page.goto(url, wait_until="domcontentloaded")
            landed_url = page.url or url

            block_reason = _looks_blocked(page)
            if block_reason:
                self._save_screenshot(page, q, "blocked")
                return ScanResult(
                    query=q,
                    offers=(),
                    scraped_at=scraped_at,
                    status="blocked",
                    error=f"Block detected: {block_reason}",
                    search_url=landed_url,
                )

            # Wait for the first $price to appear
            try:
                page.wait_for_selector("text=/\\$\\d+/", timeout=self.timeout_ms)
            except PWTimeout:
                self._save_screenshot(page, q, "no_results")
                return ScanResult(
                    query=q,
                    offers=(),
                    scraped_at=scraped_at,
                    status="no_results",
                    error="Timed out waiting for any price to render.",
                    search_url=landed_url,
                )

            # Let more results stream in (Kayak loads results progressively)
            page.wait_for_timeout(10_000)

            # Re-check for block (sometimes a CAPTCHA appears after partial load)
            block_reason = _looks_blocked(page)
            if block_reason:
                self._save_screenshot(page, q, "blocked")
                return ScanResult(
                    query=q,
                    offers=(),
                    scraped_at=scraped_at,
                    status="blocked",
                    error=f"Block detected mid-load: {block_reason}",
                    search_url=landed_url,
                )

            offers = _extract_offers(page, fallback_url=landed_url)
            if not offers:
                self._save_screenshot(page, q, "empty_extraction")
                return ScanResult(
                    query=q,
                    offers=(),
                    scraped_at=scraped_at,
                    status="empty",
                    error="Page loaded but no offers could be extracted (selector drift?).",
                    search_url=landed_url,
                )

            return ScanResult(
                query=q,
                offers=tuple(offers),
                scraped_at=scraped_at,
                status="ok",
                search_url=landed_url,
            )

        except PWTimeout as exc:
            self._save_screenshot(page, q, "timeout")
            return ScanResult(
                query=q,
                offers=(),
                scraped_at=scraped_at,
                status="timeout",
                error=str(exc),
                search_url=landed_url,
            )
        except Exception as exc:
            self._save_screenshot(page, q, "error")
            return ScanResult(
                query=q,
                offers=(),
                scraped_at=scraped_at,
                status="error",
                error=f"{type(exc).__name__}: {exc}",
                search_url=landed_url,
            )
        finally:
            page.close()

    def _save_screenshot(self, page: Page, q: SearchQuery, label: str) -> None:
        try:
            self.screenshot_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.utcnow().strftime("%Y%m%dT%H%M%S")
            name = f"{ts}_{q.origin}-{q.destination}_{label}.png"
            page.screenshot(path=str(self.screenshot_dir / name), full_page=True)
        except Exception:
            pass  # screenshots are best-effort


def _looks_blocked(page: Page) -> Optional[str]:
    """Return a human-readable reason if the page looks like a block, else None."""
    url = (page.url or "").lower()
    if "captcha" in url:
        return f"URL contains 'captcha': {url}"
    try:
        title = (page.title() or "").lower()
    except Exception:
        title = ""
    body = ""
    try:
        body = (page.locator("body").inner_text(timeout=5000) or "").lower()
    except Exception:
        pass
    haystack = f"{title}\n{body}"
    for marker in _BLOCK_MARKERS:
        if marker in haystack:
            return f"Block marker found: {marker!r}"
    return None


# --- Extraction --------------------------------------------------------------

# A self-contained JS routine that walks the DOM and returns candidate offer blobs.
_EXTRACT_JS = """
() => {
    const BOOKING_TEXT = /view deal|select|book(?!mark)|see deal|continue|choose/i;
    const BOOKING_HREF = /\\/book|\\/in\\/click|\\/r\\/|\\/redir|providerCode|booking|deeplink/i;

    function bestLink(node) {
        const anchors = Array.from(node.querySelectorAll('a[href]'))
            .filter(a => {
                const h = a.getAttribute('href') || '';
                return h && h !== '#' && !h.startsWith('javascript:');
            });
        if (anchors.length === 0) return null;

        // 1. Prefer anchors whose visible text reads like a booking CTA
        let chosen = anchors.find(a => BOOKING_TEXT.test((a.innerText || '').trim()));
        // 2. Otherwise prefer hrefs that look like booking redirects
        if (!chosen) chosen = anchors.find(a => BOOKING_HREF.test(a.getAttribute('href') || ''));
        // 3. Otherwise the last anchor (CTAs usually come last in card markup)
        if (!chosen) chosen = anchors[anchors.length - 1];

        try {
            return new URL(chosen.getAttribute('href'), window.location.origin).href;
        } catch (e) {
            return chosen.getAttribute('href');
        }
    }

    // Extract both total (what the user pays) and per-person prices when both
    // appear in the card. Kayak typically renders:
    //   "$194 / person"
    //   "$387 total"
    // We want `price` to match what's displayed on the site header (the total),
    // not the per-person subtotal that was being picked up before.
    function extractPrices(text) {
        const totalMatch = text.match(/\$\s?([0-9][0-9,]*)\s*total/i);
        const personMatch = text.match(/\$\s?([0-9][0-9,]*)\s*\/\s*person/i);
        const firstMatch = text.match(/\$\s?([0-9][0-9,]*)/);
        const toNumber = (m) => m ? parseFloat(m[1].replace(/,/g, '')) : null;
        const total = toNumber(totalMatch);
        const perPerson = toNumber(personMatch);
        const first = toNumber(firstMatch);
        // Prefer `total` as the headline price; fall back to the first $ match.
        return {
            price: total ?? first,
            pricePerPerson: perPerson,
            priceTotal: total,
        };
    }

    const out = [];
    const seen = new Set();
    const nodes = document.querySelectorAll('[class*="result"], [class*="Result"]');
    nodes.forEach(node => {
        const text = (node.innerText || '').trim();
        if (!text) return;
        const prices = extractPrices(text);
        if (prices.price == null) return;
        if (text.length > 2000) return;
        if (text.length < 30) return;
        const key = text.slice(0, 200);
        if (seen.has(key)) return;
        seen.add(key);

        out.push({
            price: prices.price,
            pricePerPerson: prices.pricePerPerson,
            priceTotal: prices.priceTotal,
            summary: text.slice(0, 800),
            href: bestLink(node),
        });
    });
    return out;
}
"""

_TIME_RE = re.compile(r"\b(\d{1,2}:\d{2}\s*(?:am|pm)?)\b", re.IGNORECASE)
_DURATION_RE = re.compile(r"\b(\d+)\s*h\s*(\d+)?\s*m?\b", re.IGNORECASE)
_STOPS_RE = re.compile(r"\b(nonstop|direct|(\d+)\s*stops?)\b", re.IGNORECASE)
# Common airline keywords — extend as needed
_AIRLINE_HINTS = (
    "Finnair", "Lufthansa", "United", "Delta", "American", "British Airways",
    "KLM", "Air France", "Iberia", "SAS", "Norwegian", "Aegean", "Turkish",
    "Swiss", "Austrian", "ITA", "Alaska", "JetBlue", "Icelandair", "TAP",
    "Air Canada", "Qatar", "Emirates", "Etihad", "Singapore", "ANA",
    "Japan Airlines", "Cathay", "Virgin", "WestJet", "Norse", "Play",
    "EasyJet", "Ryanair", "Wizz", "Vueling", "Eurowings", "Condor",
)


def _parse_summary(summary: str) -> dict[str, object]:
    """Pull airlines, stops, duration, depart/arrive times out of a card's text."""
    info: dict[str, object] = {}

    times = _TIME_RE.findall(summary)
    if len(times) >= 2:
        info["depart_time"] = times[0]
        info["arrive_time"] = times[1]

    # Take the LONGEST duration in the summary — short ones are usually layovers
    durations = _DURATION_RE.findall(summary)
    if durations:
        totals = [int(h) * 60 + (int(m) if m else 0) for h, m in durations]
        info["duration_minutes"] = max(totals)

    stops = _STOPS_RE.search(summary)
    if stops:
        if stops.group(1).lower() in ("nonstop", "direct"):
            info["stops"] = 0
        elif stops.group(2):
            info["stops"] = int(stops.group(2))

    # Word-boundary match so short names like "ANA"/"TAP"/"KLM" don't false-positive
    found_airlines: list[str] = []
    for name in _AIRLINE_HINTS:
        pattern = rf"\b{re.escape(name)}\b"
        if re.search(pattern, summary, re.IGNORECASE) and name not in found_airlines:
            found_airlines.append(name)
    if found_airlines:
        info["airlines"] = tuple(found_airlines)

    return info


def _extract_offers(page: Page, fallback_url: Optional[str] = None) -> list[FlightOffer]:
    raw = page.evaluate(_EXTRACT_JS) or []
    offers: list[FlightOffer] = []
    seen_keys: set[tuple] = set()
    for item in raw:
        try:
            price = float(item["price"])
        except (KeyError, TypeError, ValueError):
            continue
        summary = str(item.get("summary", ""))
        parsed = _parse_summary(summary)

        price_per_person = item.get("pricePerPerson")
        price_total = item.get("priceTotal")

        # Dedupe by (price, depart_time, arrive_time, duration) — Kayak shows
        # the same itinerary multiple times via "best/cheapest/quickest" rankings.
        dedup_key = (
            price,
            parsed.get("depart_time"),
            parsed.get("arrive_time"),
            parsed.get("duration_minutes"),
        )
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        # Per-card link if we found one, else fall back to the search results URL
        booking_url = item.get("href") or fallback_url

        offers.append(
            FlightOffer(
                price=price,
                currency="USD",
                airlines=parsed.get("airlines", ()),  # type: ignore[arg-type]
                stops=parsed.get("stops"),  # type: ignore[arg-type]
                duration_minutes=parsed.get("duration_minutes"),  # type: ignore[arg-type]
                depart_time=parsed.get("depart_time"),  # type: ignore[arg-type]
                arrive_time=parsed.get("arrive_time"),  # type: ignore[arg-type]
                booking_url=booking_url,
                raw_summary=summary,
                price_per_person=float(price_per_person) if price_per_person is not None else None,
                price_total=float(price_total) if price_total is not None else None,
            )
        )
    # Sort cheapest first and cap at top 25 to keep storage tidy
    offers.sort(key=lambda o: o.price)
    return offers[:25]
