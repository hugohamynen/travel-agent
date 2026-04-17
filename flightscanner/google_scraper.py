"""Google Flights scraper using Playwright.

Parallel to scraper.py (which handles Kayak). Same public surface:

    with GoogleFlightsScraper(headless=False) as scraper:
        result: ScanResult = scraper.search(query)

Key differences from Kayak:
- URL uses the `?q=` natural-language parameter (Google redirects to the
  fully-rendered results page).
- Consent interstitial (EU "Before you continue to Google" screen) is
  dismissed automatically when present.
- Extraction relies on aria-label text rather than class names, which are
  hashed and unstable.
"""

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

GOOGLE_FLIGHTS_BASE = "https://www.google.com/travel/flights"
SCREENSHOT_DIR = Path("screenshots")

# Same block markers as Kayak + Google-specific ones
_BLOCK_MARKERS = (
    "our systems have detected unusual traffic",
    "unusual traffic from your computer",
    "verify you are human",
    "verify you're human",
    "i'm not a robot",
    "recaptcha",
    "before you continue",  # actually consent, handled separately
)

_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

_CABIN_LABEL = {
    "economy": "Economy",
    "premium_economy": "Premium economy",
    "business": "Business",
    "first": "First",
}


def build_url(q: SearchQuery) -> str:
    """Construct a Google Flights URL using the natural-language ?q= param.

    Google parses this on the server side and redirects to the fully-rendered
    results page. Simpler and more robust than building the base64 tfs blob.
    """
    parts = [
        "Flights",
        f"to {q.destination}",
        f"from {q.origin}",
        f"on {q.depart.isoformat()}",
    ]
    if q.return_date:
        parts.append(f"through {q.return_date.isoformat()}")
    if q.passengers > 1:
        parts.append(f"for {q.passengers} adults")
    cabin_label = _CABIN_LABEL.get(q.cabin)
    if cabin_label and q.cabin != "economy":
        parts.append(f"in {cabin_label}")
    if q.nonstop:
        parts.append("nonstop")

    query = " ".join(parts)
    # Google expects spaces as + in query strings
    return f"{GOOGLE_FLIGHTS_BASE}?q={query.replace(' ', '+')}&hl=en&curr=USD"


class GoogleFlightsScraper:
    """Context-managed Playwright session for Google Flights searches."""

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

    def __enter__(self) -> "GoogleFlightsScraper":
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
        """Run one Google Flights search and return a ScanResult."""
        if self._context is None:
            raise RuntimeError("GoogleFlightsScraper must be used as a context manager")

        url = build_url(q)
        scraped_at = datetime.utcnow()
        page = self._context.new_page()
        page.set_default_timeout(self.timeout_ms)
        landed_url: Optional[str] = url

        try:
            page.goto(url, wait_until="domcontentloaded")
            _dismiss_consent(page)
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
                    source="google",
                )

            # Google Flights renders result cards that contain a dollar sign price.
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
                    source="google",
                )

            # Let the rest of the result list stream in
            page.wait_for_timeout(6_000)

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
                    source="google",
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
                    source="google",
                )

            return ScanResult(
                query=q,
                offers=tuple(offers),
                scraped_at=scraped_at,
                status="ok",
                search_url=landed_url,
                source="google",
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
                source="google",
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
                source="google",
            )
        finally:
            page.close()

    def _save_screenshot(self, page: Page, q: SearchQuery, label: str) -> None:
        try:
            self.screenshot_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.utcnow().strftime("%Y%m%dT%H%M%S")
            name = f"{ts}_google_{q.origin}-{q.destination}_{label}.png"
            page.screenshot(path=str(self.screenshot_dir / name), full_page=True)
        except Exception:
            pass


def _dismiss_consent(page: Page) -> None:
    """Click through Google's consent/cookie interstitial if present.

    EU users get "Before you continue to Google" with Accept/Reject buttons.
    US users typically skip this. We prefer "Reject all" because it loads
    the results page fastest with no analytics cookies to negotiate.
    """
    candidates = (
        'button:has-text("Reject all")',
        'button:has-text("Reject All")',
        'button:has-text("I agree")',
        'button:has-text("Accept all")',
        '[aria-label="Reject all"]',
        '[aria-label="Accept all"]',
    )
    for selector in candidates:
        try:
            btn = page.locator(selector).first
            if btn.is_visible(timeout=1500):
                btn.click(timeout=3000)
                page.wait_for_timeout(1500)
                return
        except Exception:
            continue


def _looks_blocked(page: Page) -> Optional[str]:
    url = (page.url or "").lower()
    if "/sorry/" in url or "captcha" in url:
        return f"URL indicates block: {url}"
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
    # "before you continue" is consent, not a block — skip it here
    for marker in _BLOCK_MARKERS:
        if marker == "before you continue":
            continue
        if marker in haystack:
            return f"Block marker found: {marker!r}"
    return None


# --- Extraction --------------------------------------------------------------

# JS walks result cards on the Google Flights results page.
# Google mangles class names (hashed), so we anchor on:
#   - <li> elements inside the results list
#   - elements whose innerText contains a $price
# We fall back to any element with an aria-label containing a price if the
# <li> tree doesn't yield anything.
_EXTRACT_JS = """
() => {
    const BOOKING_TEXT = /view deal|select|book(?!mark)|see deal|continue|choose/i;

    function bestLink(node) {
        const anchors = Array.from(node.querySelectorAll('a[href]'))
            .filter(a => {
                const h = a.getAttribute('href') || '';
                return h && h !== '#' && !h.startsWith('javascript:');
            });
        if (anchors.length === 0) return null;
        let chosen = anchors.find(a => BOOKING_TEXT.test((a.innerText || '').trim()));
        if (!chosen) chosen = anchors[anchors.length - 1];
        try {
            return new URL(chosen.getAttribute('href'), window.location.origin).href;
        } catch (e) {
            return chosen.getAttribute('href');
        }
    }

    // Google Flights tends to show "$387" as the total trip cost with an
    // aria-label like "387 US dollars total" or "... round trip total".
    // When an explicit `total` word appears, prefer it; otherwise take the
    // first $-price in the card (which is also usually the total for 2+ pax).
    function extractPrices(text, aria) {
        const haystack = `${aria}\n${text}`;
        const totalAriaMatch = aria.match(/([0-9][0-9,]*)\s*(?:US\s+)?dollars?\s*total/i);
        const totalTextMatch = text.match(/\$\s?([0-9][0-9,]*)\s*total/i);
        const personMatch = haystack.match(/\$?\s?([0-9][0-9,]*)\s*(?:\/\s*person|per\s+person)/i);
        const firstMatch = text.match(/\$\s?([0-9][0-9,]*)/);
        const toNumber = (m) => m ? parseFloat(m[1].replace(/,/g, '')) : null;
        const total = toNumber(totalAriaMatch) ?? toNumber(totalTextMatch);
        const perPerson = toNumber(personMatch);
        const first = toNumber(firstMatch);
        return {
            price: total ?? first,
            pricePerPerson: perPerson,
            priceTotal: total,
        };
    }

    function collect(selector) {
        const nodes = Array.from(document.querySelectorAll(selector));
        const out = [];
        const seen = new Set();
        nodes.forEach(node => {
            const text = (node.innerText || '').trim();
            if (!text) return;
            const ariaLabel = node.getAttribute('aria-label') ||
                (node.querySelector('[aria-label]') || {}).getAttribute?.('aria-label') ||
                '';
            const prices = extractPrices(text, ariaLabel);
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
                aria: ariaLabel,
                href: bestLink(node),
            });
        });
        return out;
    }

    // Try the most specific selector first, then broaden.
    let results = collect('li[role="listitem"]');
    if (results.length === 0) results = collect('ul[role="list"] li');
    if (results.length === 0) results = collect('[role="list"] > *');
    if (results.length === 0) results = collect('div[jscontroller]');
    return results;
}
"""

# Prefer full `HH:MM AM/PM` form; fall back to bare `HH:MM` via alternation.
_TIME_RE = re.compile(
    r"(\d{1,2}:\d{2}\s*(?:am|pm))|(\d{1,2}:\d{2})(?!\s*(?:am|pm))",
    re.IGNORECASE,
)
_DURATION_RE = re.compile(r"\b(\d+)\s*hr\s*(\d+)?\s*min?\b|\b(\d+)\s*h\s*(\d+)?\s*m?\b", re.IGNORECASE)
_STOPS_RE = re.compile(r"\b(nonstop|(\d+)\s*stops?)\b", re.IGNORECASE)
_AIRLINE_HINTS = (
    "Finnair", "Lufthansa", "United", "Delta", "American", "British Airways",
    "KLM", "Air France", "Iberia", "SAS", "Norwegian", "Aegean", "Turkish Airlines",
    "Turkish", "Swiss", "Austrian", "ITA", "Alaska", "JetBlue", "Icelandair", "TAP",
    "Air Canada", "Qatar", "Emirates", "Etihad", "Singapore", "ANA",
    "Japan Airlines", "Cathay", "Virgin", "WestJet", "Norse", "Play",
    "EasyJet", "Ryanair", "Wizz", "Vueling", "Eurowings", "Condor",
)


def _parse_duration_minutes(text: str) -> Optional[int]:
    """Pick the longest hr/min duration out of a block of text."""
    totals: list[int] = []
    for match in _DURATION_RE.finditer(text):
        h1, m1, h2, m2 = match.groups()
        h = h1 or h2
        m = m1 or m2
        if h:
            totals.append(int(h) * 60 + (int(m) if m else 0))
    return max(totals) if totals else None


def _parse_summary(summary: str, aria: str = "") -> dict[str, object]:
    """Extract times, duration, stops, airlines from card text + aria-label."""
    info: dict[str, object] = {}

    # Prefer aria-label for airlines (more structured: "... Flight with Finnair ...")
    # and fall back to the visible text.
    haystack = f"{aria}\n{summary}"

    # findall returns tuples of (with_meridiem, bare); keep whichever matched.
    time_matches = [a or b for (a, b) in _TIME_RE.findall(summary)]
    if len(time_matches) >= 2:
        info["depart_time"] = time_matches[0].strip()
        info["arrive_time"] = time_matches[1].strip()

    duration = _parse_duration_minutes(haystack)
    if duration is not None:
        info["duration_minutes"] = duration

    stops = _STOPS_RE.search(haystack)
    if stops:
        if stops.group(1).lower() == "nonstop":
            info["stops"] = 0
        elif stops.group(2):
            info["stops"] = int(stops.group(2))

    found_airlines: list[str] = []
    for name in _AIRLINE_HINTS:
        pattern = rf"\b{re.escape(name)}\b"
        if re.search(pattern, haystack, re.IGNORECASE) and name not in found_airlines:
            found_airlines.append(name)
    # Dedupe "Turkish" when "Turkish Airlines" already present
    if "Turkish Airlines" in found_airlines and "Turkish" in found_airlines:
        found_airlines.remove("Turkish")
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
        aria = str(item.get("aria", ""))
        parsed = _parse_summary(summary, aria)

        price_per_person = item.get("pricePerPerson")
        price_total = item.get("priceTotal")

        # Dedupe by (price, duration, stops, airlines) — Google's DOM contains
        # the same itinerary in multiple containers with slightly different
        # time formatting ("7:40 AM" vs "7:40"), so time is not reliable here.
        dedup_key = (
            price,
            parsed.get("duration_minutes"),
            parsed.get("stops"),
            parsed.get("airlines"),
        )
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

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
    offers.sort(key=lambda o: o.price)
    return offers[:25]
