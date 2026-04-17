"""Shared parsing utilities used by search and listing parsers.

Monetary strings, numeric coercion, and JSON tree helpers live here so both
scraper modules (and any future consumer) can share one implementation.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

# Two-char symbols first so 'R$' beats '$'.
_CURRENCY_SYMBOL_MAP: dict[str, str] = {
    "R$": "BRL",
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "₹": "INR",
    "₩": "KRW",
    "₽": "RUB",
}

_KNOWN_ISO_CODES = frozenset(
    {
        "USD", "EUR", "GBP", "JPY", "INR", "KRW", "BRL",
        "CAD", "AUD", "CHF", "CNY", "RUB", "MXN", "SEK",
        "NOK", "DKK", "PLN", "TRY", "ZAR", "SGD", "HKD",
        "NZD", "THB", "IDR", "PHP", "MYR", "CZK", "HUF",
        "ILS", "AED", "SAR",
    }
)


def parse_money_string(s: Any) -> tuple[Decimal | None, str | None]:
    """Best-effort parse of '$150' / '€1,234.56' / 'USD 99' / 'R$ 500'.

    Returns (amount, iso_currency_code). Either may be None.
    """
    if not isinstance(s, str):
        return None, None
    text = s.strip()
    currency: str | None = None
    for sym in sorted(_CURRENCY_SYMBOL_MAP, key=len, reverse=True):
        if sym in text:
            currency = _CURRENCY_SYMBOL_MAP[sym]
            text = text.replace(sym, "")
            break
    if currency is None:
        code_match = re.match(r"\s*([A-Z]{3})\b", text)
        if code_match:
            currency = code_match.group(1)
            text = text[code_match.end() :]

    digits = re.sub(r"[^\d.,]", "", text)
    normalized = _normalize_money_digits(digits)
    if not normalized:
        return None, currency
    try:
        return Decimal(normalized), currency
    except InvalidOperation:
        return None, currency


def _normalize_money_digits(digits: str) -> str:
    """Normalize '1,234.56' / '1.234,56' / '1,234' / '10,50' to Decimal form.

    Rules:
    - Both '.' and ',' present: rightmost is the decimal separator.
    - Only ',' and 1-2 trailing digits: comma is the decimal separator.
    - Only ',' and 3 trailing digits: comma is a thousands separator.
    - Otherwise: digits returned unchanged (US '.' decimal convention).
    """
    has_comma = "," in digits
    has_dot = "." in digits
    if has_comma and has_dot:
        if digits.rfind(",") > digits.rfind("."):
            return digits.replace(".", "").replace(",", ".")
        return digits.replace(",", "")
    if has_comma:
        last_comma = digits.rfind(",")
        after = digits[last_comma + 1 :]
        if digits.count(",") == 1 and 0 < len(after) <= 2 and after.isdigit():
            return digits.replace(",", ".")
        return digits.replace(",", "")
    return digits


def first_float(s: Any) -> float | None:
    """Extract the first floating-point number from a string."""
    if not isinstance(s, str):
        return None
    m = re.search(r"\d+(?:[.,]\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group().replace(",", "."))
    except ValueError:
        return None


def first_int(s: Any) -> int | None:
    """Extract the first integer from a string."""
    if not isinstance(s, str):
        return None
    m = re.search(r"\d+", s)
    return int(m.group()) if m else None


def as_float(v: Any) -> float | None:
    """Coerce anything reasonable to float, falling back to first_float for messy strings."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int | float):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v)
        except ValueError:
            return first_float(v)
    return None


def as_int(v: Any) -> int | None:
    """Coerce anything reasonable to int, tolerating '2' / '2.0' / '3 beds'."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        try:
            return int(v)
        except ValueError:
            pass
        try:
            return int(float(v))
        except ValueError:
            return first_int(v)
    return None


def as_decimal(v: Any) -> Decimal | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, Decimal):
        return v
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


def known_currency(code: Any) -> str | None:
    """Return `code` if it's a recognised ISO 4217 code, else None."""
    if isinstance(code, str) and code.upper() in _KNOWN_ISO_CODES:
        return code.upper()
    return None
