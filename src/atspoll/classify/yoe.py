"""Years-of-experience extraction.

A requisition states years in several places and the figures are not
interchangeable, so the bar is read structurally:

* Bullets under a required-qualifications heading are conjunctive. "3+ years of
  professional software development" *and* "1+ years of object oriented design"
  is a three-year bar, not a one-year one, so a required section is scored by
  its highest line.
* Alternatives inside one line are not conjunctive ("a BS and 4 years, or an MS
  and 2 years"), so each line is scored by its lowest figure.
* Preferred and nice-to-have sections never set the bar. A figure a posting
  itself calls optional is not what decides whether it is worth applying to.
* Outside any section the lowest figure wins, because loose prose gives no way
  to tell a bar from a passing mention.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import Any

from ..models import Evidence
from ..textutil import snippet_around

REQUIRED, PREFERRED, PROSE = "required", "preferred", "prose"

# Only a filler word may sit between the figure and the activity it applies to,
# so "for 10 years, we have been building ..." is not read as an experience bar.
_FILLER = re.compile(r"^\s*(?:of|in|with|as an?|doing)\s+")
_BULLETS = "-*\u2022\u25cf\u25aa\u2013"
_MAX_HEADING_CHARS = 60


@dataclass(frozen=True)
class _Hit:
    value: int
    start: int
    end: int
    line: int


def extract_stated_yoe(
    text: str, pattern: re.Pattern[str], settings: dict[str, Any],
    evidence_chars: int = 200,
) -> tuple[int | None, list[Evidence]]:
    if not text:
        return None, []

    hits = _hits(text, pattern, settings)
    if not hits:
        return None, []

    kinds = _line_kinds(text, _phrases(settings, "required_headings"),
                        _phrases(settings, "preferred_headings"))
    required = [h for h in hits if _kind(kinds, h.line) == REQUIRED]
    prose = [h for h in hits if _kind(kinds, h.line) == PROSE]
    if required:
        winner = max(_lowest_per_line(required), key=lambda h: h.value)
    elif prose:
        winner = min(prose, key=lambda h: h.value)
    else:
        return None, []

    # Only the winning clause is worth carrying around; the rest is noise.
    evidence = Evidence(
        kind="yoe", pattern=pattern.pattern,
        snippet=snippet_around(text, winner.start, winner.end, evidence_chars),
        start=winner.start, end=winner.end)
    return winner.value, [evidence]


def _hits(text: str, pattern: re.Pattern[str],
          settings: dict[str, Any]) -> list[_Hit]:
    keywords = _phrases(settings, "context_keywords")
    following = _phrases(settings, "context_after")
    ignore = _phrases(settings, "ignore_nearby")
    proximity = int(settings.get("proximity_chars", 80))
    ceiling = int(settings.get("max_plausible", 20))
    lowered = text.lower()
    starts = _line_starts(text)

    out: list[_Hit] = []
    for match in pattern.finditer(text):
        near = _has_context(lowered, match.start(), match.end(), keywords, proximity)
        if not near and not _followed_by(lowered, match.end(), following):
            continue
        line = _line_of(starts, match.start())
        if _ignored(lowered, match.start(), match.end(), ignore, proximity,
                    _line_bounds(starts, len(text), line)):
            continue
        try:
            value = int(match.group(1))
        except (IndexError, TypeError, ValueError):
            continue
        if value > ceiling:
            continue
        out.append(_Hit(value, match.start(), match.end(), line))
    return out


def _phrases(settings: dict[str, Any], key: str) -> list[str]:
    return [str(p).lower() for p in settings.get(key) or []]


def _window(lowered: str, start: int, end: int, proximity: int) -> str:
    return lowered[max(0, start - proximity):end + proximity]


def _has_context(lowered: str, start: int, end: int, keywords: list[str],
                 proximity: int) -> bool:
    if not keywords:
        return True
    window = _window(lowered, start, end, proximity)
    return any(keyword in window for keyword in keywords)


def _followed_by(lowered: str, end: int, phrases: list[str]) -> bool:
    """A bar stated without the word "experience": "5+ years building X"."""
    if not phrases:
        return False
    tail = _FILLER.sub("", lowered[end:end + 48], count=1).lstrip()
    return any(tail.startswith(phrase) for phrase in phrases)


def _ignored(lowered: str, start: int, end: int, phrases: list[str],
             proximity: int, bounds: tuple[int, int]) -> bool:
    """Disqualifying phrases only count inside the clause holding the figure.

    A bullet ending "... or 4 years of experience in lieu of a degree" must not
    silence the bullet under it, which is where the real bar usually sits.
    """
    if not phrases:
        return False
    lo, hi = bounds
    window = lowered[max(lo, start - proximity):min(hi, end + proximity)]
    return any(phrase in window for phrase in phrases)


def _line_starts(text: str) -> list[int]:
    starts = [0]
    index = text.find("\n")
    while index != -1:
        starts.append(index + 1)
        index = text.find("\n", index + 1)
    return starts


def _line_of(starts: list[int], position: int) -> int:
    return bisect_right(starts, position) - 1


def _line_bounds(starts: list[int], length: int, line: int) -> tuple[int, int]:
    lo = starts[line] if 0 <= line < len(starts) else 0
    hi = starts[line + 1] if line + 1 < len(starts) else length
    return lo, hi


def _line_kinds(text: str, required: list[str],
                preferred: list[str]) -> list[str]:
    """The section each line belongs to, by the last heading seen above it."""
    kinds: list[str] = []
    current = PROSE
    for line in text.split("\n"):
        heading = _heading_kind(line, required, preferred)
        if heading is not None:
            current = heading
        kinds.append(current)
    return kinds


def _heading_kind(line: str, required: list[str],
                  preferred: list[str]) -> str | None:
    head = line.strip().strip("#*_").strip()
    if not head or len(head) > _MAX_HEADING_CHARS or head[0] in _BULLETS:
        return None
    lowered = head.lower()
    # Preferred first: "Preferred Qualifications" also carries a required word.
    if any(lowered.startswith(phrase) for phrase in preferred):
        return PREFERRED
    if any(lowered.startswith(phrase) for phrase in required):
        return REQUIRED
    return None


def _kind(kinds: list[str], line: int) -> str:
    return kinds[line] if 0 <= line < len(kinds) else PROSE


def _lowest_per_line(hits: list[_Hit]) -> list[_Hit]:
    best: dict[int, _Hit] = {}
    for hit in hits:
        current = best.get(hit.line)
        if current is None or hit.value < current.value:
            best[hit.line] = hit
    return list(best.values())
