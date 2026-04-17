"""Normalize Airbnb's raw amenity strings to canonical `AmenityFilter` tags.

Airbnb lists amenities as varied free-text strings: "Central air conditioning",
"Window AC unit", "A/C", etc. This module maps each raw string to one of our
canonical enum values so the downstream agent can compare listings without
spelling variation noise.

Matching is case-insensitive with word boundaries (so "pool" matches "Pool" and
"Private pool" but does NOT match "carpooling").
"""

from __future__ import annotations

import re

from ascraper.schemas import AmenityFilter

# Keyword phrases that map a raw amenity string to an enum value.
# Multiple keywords per canonical — first to match wins.
AMENITY_NORMALIZATION: dict[AmenityFilter, list[str]] = {
    AmenityFilter.WIFI: ["wifi", "wi-fi", "wireless internet"],
    AmenityFilter.AIR_CONDITIONING: [
        "air conditioning",
        "a/c",
        "central air",
        "ac unit",
        "portable ac",
        "window ac",
        "climatisation",
    ],
    AmenityFilter.KITCHEN: ["kitchen", "kitchenette"],
    AmenityFilter.FREE_PARKING: [
        "free parking on premises",
        "free parking",
        "free street parking",
    ],
    AmenityFilter.POOL: ["pool", "swimming pool", "shared pool", "private pool"],
    AmenityFilter.HOT_TUB: ["hot tub", "jacuzzi", "spa bath"],
    AmenityFilter.WASHER: ["washer", "washing machine"],
    AmenityFilter.DRYER: ["dryer"],
    AmenityFilter.HEATING: ["heating", "heater", "central heat"],
    AmenityFilter.WORKSPACE: ["dedicated workspace", "workspace", "desk"],
    AmenityFilter.TV: ["tv", "television", "hdtv", "smart tv"],
    AmenityFilter.EV_CHARGER: ["ev charger", "electric vehicle charger"],
    AmenityFilter.GYM: ["gym", "fitness center", "fitness room"],
    AmenityFilter.BREAKFAST: ["breakfast"],
    AmenityFilter.BEACHFRONT: ["beachfront", "beach access", "steps from the beach"],
    AmenityFilter.WATERFRONT: ["waterfront", "on the water"],
    AmenityFilter.SELF_CHECKIN: [
        "self check-in",
        "self checkin",
        "lockbox",
        "keypad",
        "smart lock",
    ],
    AmenityFilter.PETS_ALLOWED: ["pets allowed", "pet friendly", "pets welcome"],
}


def normalize_amenities(raw: list[str]) -> list[str]:
    """Return a sorted, deduplicated list of canonical amenity tag strings.

    Non-string inputs are ignored silently. Inputs that don't match any
    canonical tag are dropped (the raw strings remain available on the Listing
    via `raw_amenities`).
    """
    matched: set[AmenityFilter] = set()
    for raw_string in raw:
        if not isinstance(raw_string, str):
            continue
        text = raw_string.lower()
        for canonical, keywords in AMENITY_NORMALIZATION.items():
            if canonical in matched:
                continue
            for kw in keywords:
                if re.search(r"\b" + re.escape(kw) + r"\b", text):
                    matched.add(canonical)
                    break
    return sorted(a.value for a in matched)
