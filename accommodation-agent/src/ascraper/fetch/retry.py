"""Retry wrapper for `fetch_html` using tenacity exponential backoff.

Transient network issues and navigation timeouts are retried up to 3 times
with exponential backoff (2s, 4s, 8s, ...). `CaptchaChallenge` is NOT retried:
hitting the same bot wall from the same IP a second later rarely helps.
"""

from __future__ import annotations

import logging

from playwright.async_api import Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ascraper.fetch.browser import fetch_html

logger = logging.getLogger(__name__)

_retry_policy = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=2, min=2, max=30),
    retry=retry_if_exception_type((PlaywrightTimeoutError, ConnectionError)),
    before_sleep=before_sleep_log(logger, logging.WARNING),
)


@_retry_policy
async def fetch_html_with_retry(
    page: Page,
    url: str,
    *,
    wait_for_selector: str | None = None,
    wait_ms: int = 20_000,
    navigation_timeout_ms: int = 60_000,
) -> str:
    """`fetch_html` with exponential backoff on timeouts / connection errors."""
    return await fetch_html(
        page,
        url,
        wait_for_selector=wait_for_selector,
        wait_ms=wait_ms,
        navigation_timeout_ms=navigation_timeout_ms,
    )
