"""Sponsorship classification from the requisition body.

Matching the word "sponsorship" is useless on its own: it appears in affirmative
and negative clauses in equal measure. Two rules make the difference:

1. Negatives are evaluated first, including citizenship, clearance, and ITAR
   / export-control gates. Those are structurally closed, not a visa-policy
   choice: an F-1/OPT candidate cannot take them.
2. A positive that fires inside the *same sentence* as a negative is discarded.
   "H-1B sponsorship is not available" trips both a negative pattern and the
   H-1B proximity positive, and reporting that as CONFLICTED would bury a plain
   refusal in the maybe pile. CONFLICTED is reserved for postings whose
   affirmative and negative statements live in different sentences, which is the
   case actually worth reading by hand.
"""

from __future__ import annotations

import re
from bisect import bisect_right

from ..models import Evidence, Sponsorship
from ..textutil import snippet_around

_SENTENCE_END = re.compile(r"[.!?\n;]")


def _sentence_index(boundaries: list[int], position: int) -> int:
    return bisect_right(boundaries, position)


def _collect(text: str, patterns: list[re.Pattern[str]], kind: str,
             width: int) -> list[tuple[re.Match[str], Evidence]]:
    found: list[tuple[re.Match[str], Evidence]] = []
    for pattern in patterns:
        match = pattern.search(text)
        if not match:
            continue
        found.append((match, Evidence(
            kind=kind, pattern=pattern.pattern,
            snippet=snippet_around(text, match.start(), match.end(), width),
            start=match.start(), end=match.end())))
    return found


def classify_sponsorship(
    text: str, patterns: dict[str, list[re.Pattern[str]]], evidence_chars: int = 200,
) -> tuple[str, bool, list[Evidence]]:
    """Return (verdict, clearance_gated, evidence)."""
    if not text:
        return str(Sponsorship.SILENT), False, []

    negatives = _collect(text, patterns.get("negative", []), "sponsorship_no",
                         evidence_chars)
    clearance = _collect(text, patterns.get("clearance", []), "clearance",
                         evidence_chars)
    itar = _collect(text, patterns.get("itar", []), "itar", evidence_chars)
    positives = _collect(text, patterns.get("positive", []), "sponsorship_yes",
                         evidence_chars)

    blocking = negatives + clearance + itar
    if blocking and positives:
        boundaries = [m.start() for m in _SENTENCE_END.finditer(text)]
        negative_sentences = {_sentence_index(boundaries, m.start())
                              for m, _ in blocking}
        positives = [(m, e) for m, e in positives
                     if _sentence_index(boundaries, m.start()) not in negative_sentences]

    evidence = [e for _, e in blocking] + [e for _, e in positives]
    clearance_gated = bool(clearance or itar)

    if blocking and positives:
        verdict = Sponsorship.CONFLICTED
    elif blocking:
        verdict = Sponsorship.NO
    elif positives:
        verdict = Sponsorship.YES
    else:
        verdict = Sponsorship.SILENT
    return str(verdict), clearance_gated, evidence
