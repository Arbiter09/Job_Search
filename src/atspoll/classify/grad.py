"""Graduation-window parsing.

New grad requisitions frequently restrict to a cohort. A posting outside your
window is sorted down rather than dropped, because employers do flex on this and
a false negative here costs an application you would have wanted to send.
"""

from __future__ import annotations

import re
from typing import Any

from ..models import Evidence, GradWindow
from ..textutil import snippet_around

YearMonth = tuple[int, int]

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
# US academic conventions. Spring must cover May, which is when most cohorts land.
SEASONS = {
    "winter": (1, 3), "spring": (3, 6), "summer": (6, 8),
    "fall": (9, 12), "autumn": (9, 12),
}

_SEASON_ALT = "|".join(SEASONS)
_MONTH_ALT = "|".join(MONTHS)

TOKEN = re.compile(
    rf"(?P<season>{_SEASON_ALT})(?:\s*(?:/|or|&|and)\s*(?P<season2>{_SEASON_ALT}))?"
    rf"\s+(?:of\s+)?(?P<syear>20\d{{2}})"
    rf"|(?P<month>{_MONTH_ALT})[a-z]*\.?\s+(?:of\s+)?(?P<myear>20\d{{2}})"
    r"|(?P<y1>20\d{2})\s*(?:-|/)\s*(?P<y2>20\d{2})"
    r"|(?P<bare>20\d{2})",
    re.IGNORECASE,
)

_JOINER = re.compile(r"\s*(?:-|to|through|thru|until|till|and|or|,)\s*",
                     re.IGNORECASE)
_UPPER_BOUND = re.compile(r"(?:by|before|no later than|prior to|not later than)\s*$",
                          re.IGNORECASE)
_LOWER_BOUND = re.compile(r"(?:after|from|on or after|starting|as of)\s*$",
                          re.IGNORECASE)
# "Recent graduates (including Summer 2026)" names an example, not a boundary.
# Reading it as a restriction would exclude an April graduate from a posting that
# was never restricted, so an illustrative date is treated as no date at all.
_ILLUSTRATIVE = re.compile(r"(?:including|includes|such as|e\.g\.|for example|"
                           r"i\.e\.|like)[\s(]*$", re.IGNORECASE)

_OPEN_PAST: YearMonth = (1900, 1)
_OPEN_FUTURE: YearMonth = (2100, 12)


def _token_range(match: re.Match[str]) -> tuple[YearMonth, YearMonth] | None:
    if match.group("season"):
        year = int(match.group("syear"))
        start = SEASONS[match.group("season").lower()][0]
        end_season = match.group("season2") or match.group("season")
        end = SEASONS[end_season.lower()][1]
        return (year, start), (year, end)
    if match.group("month"):
        year = int(match.group("myear"))
        month = MONTHS[match.group("month").lower()[:3]]
        return (year, month), (year, month)
    if match.group("y1"):
        return (int(match.group("y1")), 1), (int(match.group("y2")), 12)
    if match.group("bare"):
        year = int(match.group("bare"))
        return (year, 1), (year, 12)
    return None


def classify_grad_window(
    text: str, grad: YearMonth | None, settings: dict[str, Any],
    evidence_chars: int = 200,
) -> tuple[str, str | None, list[Evidence]]:
    """Return (window, matched_text, evidence)."""
    if not text or not grad:
        return str(GradWindow.NONE_STATED), None, []

    keywords = [k.lower() for k in settings.get("context_keywords") or []]
    proximity = int(settings.get("proximity_chars", 120))
    lowered = text.lower()

    candidates = [m for m in TOKEN.finditer(text)
                  if _in_context(lowered, m, keywords, proximity)
                  and not _ILLUSTRATIVE.search(text[max(0, m.start() - 30):m.start()])]
    if not candidates:
        return str(GradWindow.NONE_STATED), None, []

    windows: list[tuple[YearMonth, YearMonth, re.Match[str], re.Match[str]]] = []
    index = 0
    while index < len(candidates):
        match = candidates[index]
        bounds = _token_range(match)
        if bounds is None:
            index += 1
            continue
        start, end = bounds
        last = match

        # "December 2026 through Summer 2027" is one window, not two.
        if index + 1 < len(candidates):
            following = candidates[index + 1]
            gap = text[match.end():following.start()]
            next_bounds = _token_range(following)
            if next_bounds and len(gap) <= 24 and _JOINER.fullmatch(gap):
                end = next_bounds[1]
                last = following
                index += 1

        prefix = text[max(0, match.start() - 30):match.start()]
        if _UPPER_BOUND.search(prefix):
            start = _OPEN_PAST
        elif _LOWER_BOUND.search(prefix):
            end = _OPEN_FUTURE

        windows.append((start, end, match, last))
        index += 1

    inside = [w for w in windows if w[0] <= grad <= w[1]]
    chosen = inside[0] if inside else windows[0]
    start_match, end_match = chosen[2], chosen[3]
    matched_text = text[start_match.start():end_match.end()]
    evidence = [Evidence(
        kind="grad", pattern=matched_text,
        snippet=snippet_around(text, start_match.start(), end_match.end(),
                               evidence_chars),
        start=start_match.start(), end=end_match.end())]

    window = GradWindow.INSIDE if inside else GradWindow.OUTSIDE
    return str(window), matched_text, evidence


def _in_context(lowered: str, match: re.Match[str], keywords: list[str],
                proximity: int) -> bool:
    if not keywords:
        return False
    # A bare year is weak evidence on its own, so it needs the cohort wording
    # much closer than a month or season does.
    reach = 60 if match.group("bare") else proximity
    window = lowered[max(0, match.start() - reach):match.end() + reach]
    return any(keyword in window for keyword in keywords)
