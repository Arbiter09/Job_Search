"""US vs non-US location classification.

A posting with any US office or Remote-US stays in, including mixed lists
(Europe, Canada, New York). A posting that only names a foreign country or
city is dropped. Unspecified and bare "Remote" resolve to UNKNOWN and are
kept — many US employers omit the country.
"""

from __future__ import annotations

import re
import unicodedata

from ..models import Region


def classify_region(
    location: str | None, patterns: dict[str, list[re.Pattern[str]]],
) -> str:
    text = _fold(location or "").strip()
    if not text or text.lower() in {"unspecified", "n/a", "na", "none"}:
        return str(Region.UNKNOWN)

    # Any US seat keeps the posting. Prague-only is non-US; NY + London is US.
    if _any_match(text, patterns.get("us", [])):
        return str(Region.US)
    if _any_match(text, patterns.get("non_us", [])):
        return str(Region.NON_US)
    return str(Region.UNKNOWN)


def _fold(text: str) -> str:
    """Strip diacritics so Kraków / Malmö / São Paulo match ASCII patterns."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _any_match(text: str, patterns: list[re.Pattern[str]]) -> bool:
    return any(p.search(text) for p in patterns)
