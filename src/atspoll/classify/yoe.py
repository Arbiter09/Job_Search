"""Years-of-experience extraction.

The lowest figure wins. Postings routinely state a low bar under requirements
("1-2 years") and a higher one under preferred qualifications ("5+ years"), and
the low bar is the one that decides whether it is worth applying.
"""

from __future__ import annotations

import re
from typing import Any

from ..models import Evidence
from ..textutil import snippet_around


def extract_min_yoe(
    text: str, pattern: re.Pattern[str], settings: dict[str, Any],
    evidence_chars: int = 200,
) -> tuple[int | None, list[Evidence]]:
    if not text:
        return None, []

    keywords = [k.lower() for k in settings.get("context_keywords") or []]
    ignore = [p.lower() for p in settings.get("ignore_nearby") or []]
    proximity = int(settings.get("proximity_chars", 80))
    ceiling = int(settings.get("max_plausible", 20))
    lowered = text.lower()

    best: int | None = None
    best_match: re.Match[str] | None = None
    all_evidence: list[Evidence] = []

    for match in pattern.finditer(text):
        if not _has_context(lowered, match.start(), match.end(), keywords, proximity):
            continue
        if _ignored(lowered, match.start(), match.end(), ignore, proximity):
            continue
        try:
            value = int(match.group(1))
        except (IndexError, TypeError, ValueError):
            continue
        if value > ceiling:
            continue
        all_evidence.append(Evidence(
            kind="yoe", pattern=pattern.pattern,
            snippet=snippet_around(text, match.start(), match.end(), evidence_chars),
            start=match.start(), end=match.end()))
        if best is None or value < best:
            best, best_match = value, match

    if best is None:
        return None, []
    # Only the winning clause is worth carrying around; the rest is noise.
    winning = [e for e in all_evidence
               if best_match is not None and e.start == best_match.start()]
    return best, winning


def _window(lowered: str, start: int, end: int, proximity: int) -> str:
    return lowered[max(0, start - proximity):end + proximity]


def _has_context(lowered: str, start: int, end: int, keywords: list[str],
                 proximity: int) -> bool:
    if not keywords:
        return True
    window = _window(lowered, start, end, proximity)
    return any(keyword in window for keyword in keywords)


def _ignored(lowered: str, start: int, end: int, phrases: list[str],
             proximity: int) -> bool:
    if not phrases:
        return False
    window = _window(lowered, start, end, proximity)
    return any(phrase in window for phrase in phrases)
