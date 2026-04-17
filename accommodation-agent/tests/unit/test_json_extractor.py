"""Tests for `json_extractor` — embedded JSON discovery and recursive key lookup."""

from __future__ import annotations

from ascraper.search.json_extractor import (
    extract_json_payloads,
    find_first,
    find_search_results,
)


class TestExtractJsonPayloads:
    def test_extracts_valid_payload(self, search_html_minimal: str):
        payloads = extract_json_payloads(search_html_minimal)
        assert len(payloads) == 1
        assert "niobeMinimalClientData" in payloads[0]

    def test_ignores_empty_html(self):
        assert extract_json_payloads("<html></html>") == []

    def test_skips_non_json_script(self):
        html = '<script id="x" type="application/json">not json</script>'
        assert extract_json_payloads(html) == []

    def test_handles_multiple_script_tags(self):
        html = (
            '<script id="a" type="application/json">{"a": 1}</script>'
            '<script id="b" type="application/json">{"b": 2}</script>'
        )
        payloads = extract_json_payloads(html)
        assert payloads == [{"a": 1}, {"b": 2}]

    def test_ignores_non_app_json_script_without_id(self):
        # Only <script id="..."> tags are scanned; inline analytics scripts ignored.
        html = '<script>var x = {"a": 1};</script>'
        assert extract_json_payloads(html) == []

    def test_still_finds_script_on_cloudflare_wall(self, search_html_empty: str):
        payloads = extract_json_payloads(search_html_empty)
        assert len(payloads) == 1
        assert payloads[0].get("cfChallenge") is True


class TestFindFirst:
    def test_finds_top_level_key(self):
        assert find_first({"a": 1}, "a") == 1

    def test_finds_nested_key(self):
        assert find_first({"x": {"y": {"z": 42}}}, "z") == 42

    def test_finds_through_lists(self):
        assert find_first([{"a": 1}, {"b": 2}], "b") == 2

    def test_respects_expected_type(self):
        data = {"target": "string", "wrapper": {"target": [1, 2, 3]}}
        # First hit is the string; skipped because we require list
        assert find_first(data, "target", expected_type=list) == [1, 2, 3]

    def test_returns_none_when_missing(self):
        assert find_first({"a": 1}, "nope") is None

    def test_returns_none_when_depth_exceeded(self):
        deep: dict = {"target": 1}
        for _ in range(100):
            deep = {"wrapper": deep}
        # Default max_depth=30 — won't reach
        assert find_first(deep, "target") is None


class TestFindSearchResults:
    def test_locates_results_array(self, search_html_minimal: str):
        payloads = extract_json_payloads(search_html_minimal)
        results = find_search_results(payloads)
        assert len(results) == 3
        assert results[0]["listing"]["id"] == "12345678"

    def test_returns_empty_on_cloudflare_wall(self, search_html_empty: str):
        payloads = extract_json_payloads(search_html_empty)
        assert find_search_results(payloads) == []
