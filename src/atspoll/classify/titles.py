"""Early-career tagging from the title alone.

Exclusions run first, then tiers in order, first match wins. Tagging is
deliberately independent of the sponsorship verdict: an `Associate Software
Engineer` that refuses sponsorship is still tier 1, it is just a tier 1 you
cannot take.
"""

from __future__ import annotations

import re

from ..models import Evidence, Tier
from ..textutil import normalize_title


def _first_match(title: str, patterns: list[re.Pattern[str]]) -> re.Match[str] | None:
    for pattern in patterns:
        match = pattern.search(title)
        if match:
            return match
    return None


def tag_title(
    title: str, patterns: dict[str, list[re.Pattern[str]]]
) -> tuple[str, Evidence | None]:
    """Return (tier, evidence). NOT_EARLY_CAREER covers both an explicit
    exclusion and a title that simply is not an engineering role."""
    normalized = normalize_title(title)

    excluded = (_first_match(normalized, patterns["exclude"])
                or _first_match(normalized, patterns.get("exclude_functions", [])))
    if excluded:
        return str(Tier.NOT_EARLY_CAREER), Evidence(
            kind="title_exclude", pattern=excluded.re.pattern,
            snippet=title, start=excluded.start(), end=excluded.end())

    explicit = _first_match(normalized, patterns["tier_1_explicit"])
    if explicit:
        return str(Tier.TIER_1_EXPLICIT), _tier_evidence(title, explicit)

    # A II or 2 suffix outranks the base title, because tier 4 is defined as a
    # tier 2 title carrying that suffix. Without this, "Member of Technical
    # Staff II" would land in tier 2 alongside the entry-level version.
    stretch_marked = bool(_first_match(normalized, patterns["stretch_markers"]))

    adjacent = _first_match(normalized, patterns["tier_2_adjacent"])
    if adjacent and not stretch_marked:
        return str(Tier.TIER_2_ADJACENT), _tier_evidence(title, adjacent)

    # Tier 3 is a bare role title: it must carry no level marker at all, which is
    # what separates `Software Engineer` from `Software Engineer II`.
    bare = _first_match(normalized, patterns["tier_3_untitled"])
    if bare and not _first_match(normalized, patterns["level_markers"]):
        return str(Tier.TIER_3_UNTITLED), _tier_evidence(title, bare)

    stretch = _first_match(normalized, patterns["tier_4_stretch"])
    if stretch:
        return str(Tier.TIER_4_STRETCH), _tier_evidence(title, stretch)

    return str(Tier.NOT_EARLY_CAREER), None


def _tier_evidence(title: str, match: re.Match[str]) -> Evidence:
    return Evidence(kind="title_tier", pattern=match.re.pattern, snippet=title,
                    start=match.start(), end=match.end())
