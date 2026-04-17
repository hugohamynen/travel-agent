"""Post-scrape keyword filters for traits Airbnb doesn't expose natively.

Examples: "sea view", "balcony", "quiet street". These are detected by
case-insensitive, word-boundary matching against the listing's title,
description, amenities list, and location fields.

Counts are surfaced (not booleans) so the downstream agent can weight matches
vs. mere mentions. A listing whose title says "sea view apartment" and whose
description mentions "views of the sea" four more times is a better bet than
one that just contains the phrase once in a review snippet.

Unknown filter names are matched against their literal keyword (underscores
turned to spaces), so you can probe for arbitrary terms on the fly.
"""

from __future__ import annotations

import re

from ascraper.schemas import Listing

SOFT_FILTER_KEYWORDS: dict[str, list[str]] = {
    "sea_view": [
        "sea view",
        "ocean view",
        "sea-facing",
        "ocean-facing",
        "seaside view",
        "views of the sea",
        "views of the ocean",
        "overlooking the sea",
        "overlooking the ocean",
        "beachfront",
        "vista mar",
        "vista oceano",
        "vue mer",
        "vista al mar",
    ],
    "mountain_view": [
        "mountain view",
        "mountain views",
        "vista a la montaña",
        "vista montanha",
        "vue sur la montagne",
    ],
    "balcony": [
        "balcony",
        "balcón",
        "varanda",
        "terrasse",
        "terraza",
        "private terrace",
        "private balcony",
    ],
    "quiet": [
        "quiet",
        "peaceful",
        "tranquil",
        "silencioso",
        "tranquilo",
        "calm neighborhood",
        "calm neighbourhood",
    ],
    "city_center": [
        "city center",
        "city centre",
        "downtown",
        "centro",
        "heart of the city",
        "historic center",
        "historic centre",
        "centre ville",
    ],
    "near_beach": [
        "near the beach",
        "close to the beach",
        "steps from the beach",
        "walking distance to the beach",
        "minutes from the beach",
        "cerca de la playa",
        "perto da praia",
        "beachfront",
    ],
    "parking": [
        "parking",
        "garage",
        "aparcamiento",
        "estacionamento",
    ],
    "pet_friendly": [
        "pet friendly",
        "pet-friendly",
        "pets welcome",
        "pets allowed",
        "dog friendly",
    ],
    "kid_friendly": [
        "family friendly",
        "family-friendly",
        "kid friendly",
        "kids welcome",
        "suitable for children",
    ],
    "workspace_good": [
        "dedicated workspace",
        "home office",
        "monitor",
        "ergonomic chair",
        "great for remote work",
        "remote work",
    ],
    "fast_wifi": [
        "fast wifi",
        "high-speed wifi",
        "high speed wifi",
        "gigabit",
        "fiber internet",
        "fibre internet",
    ],
    "historic": [
        "historic",
        "centuries old",
        "19th century",
        "18th century",
        "17th century",
    ],
    "modern": [
        "modern",
        "newly renovated",
        "recently renovated",
        "contemporary",
        "minimalist",
    ],
    "luxury": [
        "luxury",
        "luxurious",
        "premium",
        "exclusive",
        "high-end",
    ],
    "romantic": [
        "romantic",
        "honeymoon",
        "couples retreat",
    ],
}


def apply_soft_filters(listing: Listing, filters: list[str]) -> dict[str, int]:
    """Return `{filter_name: match_count}` for every filter that scored > 0.

    Unknown filter names fall back to their literal text (underscores -> spaces).
    """
    haystack = _build_haystack(listing)
    if not haystack:
        return {}
    scores: dict[str, int] = {}
    for name in filters:
        keywords = SOFT_FILTER_KEYWORDS.get(name) or [name.replace("_", " ")]
        count = 0
        for kw in keywords:
            pattern = r"\b" + re.escape(kw.lower()) + r"\b"
            count += len(re.findall(pattern, haystack))
        if count > 0:
            scores[name] = count
    return scores


def enrich_listing(listing: Listing, filters: list[str]) -> Listing:
    """Return a copy of `listing` with `soft_filter_matches` populated."""
    scores = apply_soft_filters(listing, filters)
    return listing.model_copy(update={"soft_filter_matches": scores})


def enrich_listings(listings: list[Listing], filters: list[str]) -> list[Listing]:
    """Enrich every listing in `listings`. Returns a new list."""
    if not filters:
        return list(listings)
    return [enrich_listing(listing, filters) for listing in listings]


def _build_haystack(listing: Listing) -> str:
    """Join all matchable textual fields into a lowercase string."""
    parts: list[str] = []
    if listing.title:
        parts.append(listing.title)
    if listing.description:
        parts.append(listing.description)
    parts.extend(listing.raw_amenities)
    parts.extend(listing.amenities)
    if listing.location.neighborhood:
        parts.append(listing.location.neighborhood)
    if listing.location.city:
        parts.append(listing.location.city)
    if listing.location.approximate_address:
        parts.append(listing.location.approximate_address)
    return " ".join(parts).lower()
