"""Tests for bot-wall detection heuristics in `browser.py`.

The Playwright bits aren't unit-tested — they're exercised by Phase 8's live
smoke test.
"""

from __future__ import annotations

import pytest

from ascraper.fetch.browser import CaptchaChallenge, looks_like_captcha


class TestLooksLikeCaptcha:
    @pytest.mark.parametrize(
        "html",
        [
            "<html><title>Just a moment...</title></html>",
            "<div>Please verify you are human</div>",
            "<div class='cf-browser-verification'>...</div>",
            "<p>Enable JavaScript and cookies to continue</p>",
            "Attention Required | Cloudflare",
            "Cloudflare Ray ID: 12345",
            "<html>Checking your browser before accessing...</html>",
        ],
    )
    def test_detects_common_bot_walls(self, html: str):
        assert looks_like_captcha(html)

    @pytest.mark.parametrize(
        "html",
        [
            "",
            "<html><body>Real listing</body></html>",
            "<html><title>Airbnb — Lisbon</title><body>Welcome</body></html>",
        ],
    )
    def test_does_not_flag_normal_pages(self, html: str):
        assert not looks_like_captcha(html)

    def test_case_insensitive(self):
        assert looks_like_captcha("JUST A MOMENT...")
        assert looks_like_captcha("Just A Moment")


class TestCaptchaChallenge:
    def test_is_exception(self):
        with pytest.raises(CaptchaChallenge):
            raise CaptchaChallenge("blocked")
