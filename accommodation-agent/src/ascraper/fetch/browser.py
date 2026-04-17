"""Playwright browser context + page helpers with stealth and CAPTCHA detection.

Public API:
    browser_context()              — async ctx-mgr yielding a stealth-patched context
    fetch_html(page, url, ...)     — navigate + return HTML, raises CaptchaChallenge
    polite_delay()                 — sleep a random interval per config
    looks_like_captcha(html)       — bot-wall heuristic

Stealth patches hide navigator.webdriver, randomize canvas fingerprint, and fix
webGL vendor strings — dramatically reduces bot detection without making the
scraper bulletproof. Cloudflare can still flag us; CaptchaChallenge surfaces that.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from playwright.async_api import BrowserContext, Page, async_playwright
from playwright_stealth import Stealth

from ascraper import config

logger = logging.getLogger(__name__)

_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)

# Substrings that strongly suggest a bot-wall / CAPTCHA response. Any single
# hit triggers CaptchaChallenge. We err on the side of stopping rather than
# returning empty data silently.
_CAPTCHA_MARKERS: tuple[str, ...] = (
    "just a moment",
    "checking your browser",
    "please verify you are human",
    "cf-browser-verification",
    "cf-challenge-running",
    "enable javascript and cookies to continue",
    "please enable cookies",
    "attention required",
    "cloudflare ray id",
    "px-captcha",
)


class CaptchaChallenge(Exception):
    """Raised when a fetched page looks like a bot-wall or human-check.

    Retrying from the same IP within seconds rarely helps — callers should
    stop, log loudly, and either wait a long time or switch IPs.
    """


def looks_like_captcha(html: str) -> bool:
    """Cheap substring check against known bot-wall markers."""
    if not html:
        return False
    lower = html.lower()
    return any(marker in lower for marker in _CAPTCHA_MARKERS)


@asynccontextmanager
async def browser_context() -> AsyncIterator[BrowserContext]:
    """Launch Chromium with sensible defaults. One context per scrape run."""
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=config.HEADLESS,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
            ],
        )
        context = await browser.new_context(
            user_agent=_DEFAULT_USER_AGENT,
            viewport={"width": 1440, "height": 900},
            locale="en-US",
            timezone_id="America/New_York",
            java_script_enabled=True,
        )
        await _apply_stealth(context)
        try:
            yield context
        finally:
            await context.close()
            await browser.close()


async def _apply_stealth(context: BrowserContext) -> None:
    """Apply bot-detection evasion. Best-effort — logs and continues on failure."""
    try:
        await Stealth().apply_stealth_async(context)
    except Exception as exc:  # noqa: BLE001 — stealth is optional hardening
        logger.warning("stealth failed to apply (%s); continuing without", exc)


async def fetch_html(
    page: Page,
    url: str,
    *,
    wait_for_selector: str | None = None,
    wait_ms: int = 20_000,
    navigation_timeout_ms: int = 60_000,
) -> str:
    """Navigate to URL and return rendered HTML.

    If `wait_for_selector` is given, wait up to `wait_ms` for it to appear
    before returning. A missing selector is not fatal — we still return what
    the page rendered, and the parser decides what's salvageable.
    """
    await page.goto(url, wait_until="domcontentloaded", timeout=navigation_timeout_ms)
    if wait_for_selector:
        # Selector not appearing isn't fatal — parser will handle whatever loaded.
        with suppress(Exception):
            await page.wait_for_selector(wait_for_selector, timeout=wait_ms)
    html = await page.content()
    if looks_like_captcha(html):
        raise CaptchaChallenge(f"bot wall / CAPTCHA detected for {url}")
    return html


async def polite_delay() -> None:
    """Sleep a random ms in `config.REQUEST_DELAY_MIN_MS`–`MAX_MS`."""
    low, high = config.REQUEST_DELAY_MIN_MS, config.REQUEST_DELAY_MAX_MS
    ms = low if high <= low else random.randint(low, high)
    await asyncio.sleep(ms / 1000)
