"""Pull embedded JSON payloads out of an Airbnb HTML page.

Airbnb ships listing data as JSON inside `<script>` tags. The exact script ID
and nested path have changed across redesigns, so this module does a
defensive best-effort:

  1. Regex-scan the HTML for every `<script id="..." type="application/json">`.
  2. Try to JSON-parse each. Skip non-JSON.
  3. Offer recursive search helpers to locate known keys (`searchResults`,
     listing IDs, etc.) anywhere in the tree.

Designed so that when Airbnb renames a script tag or deepens a path, this file
is the one-place patch.
"""

from __future__ import annotations

import json
import re
from typing import Any

_SCRIPT_WITH_ID_RE = re.compile(
    r'<script\b[^>]*\bid="(?P<id>[^"]+)"[^>]*>(?P<content>.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)

# Script IDs Airbnb has used in various redesigns. Not exhaustive — kept for docs.
KNOWN_SCRIPT_IDS = (
    "data-deferred-state-0",
    "data-deferred-state",
    "__NEXT_DATA__",
    "data-state",
)


def extract_json_payloads(html: str) -> list[dict[str, Any]]:
    """Return every dict-shaped JSON payload found in `<script id="...">` tags."""
    payloads: list[dict[str, Any]] = []
    for match in _SCRIPT_WITH_ID_RE.finditer(html):
        content = match.group("content").strip()
        if not content or content[0] not in "{[":
            continue
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            payloads.append(data)
        elif isinstance(data, list):
            payloads.extend(item for item in data if isinstance(item, dict))
    return payloads


def find_first(
    obj: Any,
    target_key: str,
    *,
    expected_type: type | tuple[type, ...] | None = None,
    max_depth: int = 30,
) -> Any:
    """DFS for the first occurrence of `target_key` in `obj`.

    Optionally require the value to match `expected_type` (e.g. list, dict).
    Returns None if not found within `max_depth` levels.
    """
    if max_depth <= 0:
        return None
    if isinstance(obj, dict):
        if target_key in obj:
            value = obj[target_key]
            if expected_type is None or isinstance(value, expected_type):
                return value
        for v in obj.values():
            result = find_first(v, target_key, expected_type=expected_type, max_depth=max_depth - 1)
            if result is not None:
                return result
    elif isinstance(obj, list):
        for item in obj:
            result = find_first(
                item, target_key, expected_type=expected_type, max_depth=max_depth - 1
            )
            if result is not None:
                return result
    return None


def find_search_results(payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Locate the search-results list across any of the given payloads."""
    for payload in payloads:
        result = find_first(payload, "searchResults", expected_type=list)
        if result and all(isinstance(r, dict) for r in result):
            return result
    return []
