"""Recruiter and hiring-manager names, when a public board actually publishes them.

Greenhouse companies sometimes attach a Recruiter or Hiring Manager custom
field to the job-board payload (a user object, or a "Name - title" string).
Lever and Ashby public APIs do not. Requisition prose almost never names a
person — "your recruiter" / "Hiring Manager Screen" is the usual phrasing —
so body extraction is narrow on purpose.

When the board is silent, the UI opens LinkedIn / Google queries scoped to
that company, role, and city. Those are browser searches, not scrapers.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlencode

RECRUITER_FIELDS = frozenset({
    "recruiter",
    "recruiter name",
    "assigned recruiter",
    "primary recruiter",
    "talent partner",
    "ta partner",
    "talent acquisition partner",
})
HIRING_MANAGER_FIELDS = frozenset({
    "hiring manager",
    "hiring manager name",
    "hiring manager with job title",
})

# "Recruiter: Jane Doe" / "The recruiter for this role is Jane Doe".
# Negative lookahead keeps "Hiring Manager Screen" and "inform your recruiter".
_NAME = r"([A-Z][a-z]+(?:[-'][A-Z][a-z]+)?(?:\s+[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?){1,2})"
_NOT_STAGE = r"(?!\s+(?:screen|interview|know|knows|will|to|and|or|for)\b)"
_BODY_RECRUITER = re.compile(
    rf"(?:[Tt]he\s+)?(?:[Aa]ssigned\s+)?[Rr]ecruiter(?:\s+for this (?:role|position))?\s*"
    rf"(?:is|:)\s+{_NAME}{_NOT_STAGE}",
)
_BODY_HM = re.compile(
    rf"(?:[Tt]he\s+)?[Hh]iring [Mm]anager(?:\s+for this (?:role|position))?\s*"
    rf"(?:is|:)\s+{_NAME}{_NOT_STAGE}",
)
_DUP_PAREN = re.compile(
    r"^([A-Z][a-zA-Z.'-]+(?:\s+[A-Z][a-zA-Z.'-]+)+)\s+\(\1\)(?:\s*[-–].*)?$"
)
_PAREN_NAME = re.compile(
    r"\(([A-Z][a-zA-Z.'-]+(?:\s+[A-Z][a-zA-Z.'-]+)+)\)"
)
_DASH_NAME = re.compile(
    r"^([A-Z][a-zA-Z.'-]+(?:\s+[A-Z][a-zA-Z.'-]+){1,3})(?:\s+\([^)]*\))?\s+[-–]\s+"
)
_PLACE_SKIP = re.compile(
    r"^(remote|hybrid|unspecified|united states|usa|u\.s\.a?|us|anywhere|"
    r"multiple locations|various|n/?a)$",
    re.I,
)
_DEPT_SKIP = re.compile(r"recruit|talent acquisition|\bhr\b|\bpeople\b", re.I)
_SWE_TITLE = re.compile(r"\b(software|engineer|developer|swe)\b", re.I)
_TITLE_NOISE = re.compile(
    r"\b(sr|senior|jr|junior|staff|principal|lead|i{1,3}|iv|new[- ]?grad|"
    r"university[- ]?grad|entry[- ]?level|associate|intern|co-?op|"
    r"software|engineer|engineering|developer|swe|full[- ]?stack)\b",
    re.I,
)
_EARLY_TIERS = frozenset({"TIER_1_EXPLICIT", "TIER_2_ADJACENT"})
_EARLY_GOOGLE = (
    '("university recruiter" OR "campus recruiter" OR "early career recruiter"'
    ' OR "technical recruiter" OR "talent partner")'
)
_GENERAL_GOOGLE = '("technical recruiter" OR "talent partner" OR recruiter)'


def contacts_from_job(metadata: Any = None, text: str | None = None,
                      ) -> tuple[str | None, str | None]:
    """Return (recruiter, hiring_manager). Metadata wins over body text."""
    rec, hm = contacts_from_metadata(metadata)
    if rec and hm:
        return rec, hm
    body_rec, body_hm = contacts_from_text(text)
    return rec or body_rec, hm or body_hm


def contacts_from_metadata(metadata: Any) -> tuple[str | None, str | None]:
    recruiter = hiring_manager = None
    if not isinstance(metadata, list):
        return None, None
    for item in metadata:
        if not isinstance(item, dict):
            continue
        role = _field_role(item.get("name") or "")
        if not role:
            continue
        label = format_person(item.get("value"))
        if not label:
            continue
        if role == "recruiter" and recruiter is None:
            recruiter = label
        elif role == "hiring_manager" and hiring_manager is None:
            hiring_manager = label
    return recruiter, hiring_manager


def contacts_from_text(text: str | None) -> tuple[str | None, str | None]:
    if not text:
        return None, None
    rec = _BODY_RECRUITER.search(text)
    hm = _BODY_HM.search(text)
    return (rec.group(1) if rec else None, hm.group(1) if hm else None)


def people_search_urls(
    *,
    company: str | None,
    title: str | None = None,
    location: str | None = None,
    department: str | None = None,
    early_career_tag: str | None = None,
) -> dict[str, str]:
    """LinkedIn people search and a Google `site:linkedin.com/in` query.

    Scoped to this posting's company, city, function, and specialty — not a
    generic "{company} recruiter" hunt. Opens in the browser; not scraped.
    """
    company = (company or "").strip()
    city = _search_place(location)
    function = _search_function(department, title)
    specialty = _title_specialty(title)
    early = early_career_tag in _EARLY_TIERS
    keywords = " ".join(part for part in (
        company,
        city,
        function,
        specialty,
        '"early career"' if early else None,
    ) if part)
    google_terms = " ".join(part for part in (
        "site:linkedin.com/in",
        f'"{company}"' if company else None,
        _EARLY_GOOGLE if early else _GENERAL_GOOGLE,
        f'"{city}"' if city else None,
        function,
        f'"{specialty}"' if specialty else None,
    ) if part)
    return {
        "linkedin": "https://www.linkedin.com/search/results/people/?"
                    + urlencode({
                        "keywords": keywords,
                        "titleFreeText": "Recruiter",
                        "origin": "FACETED_SEARCH",
                    }),
        "google": "https://www.google.com/search?" + urlencode({"q": google_terms}),
    }


def format_person(value: Any) -> str | None:
    if value in (None, "", [], {}) or isinstance(value, (bool, int, float)):
        return None
    if isinstance(value, dict):
        name = (value.get("name") or value.get("full_name") or "").strip()
        email = (value.get("email") or "").strip()
        if name and email:
            return f"{name} ({email})"
        return name or email or None
    if isinstance(value, list):
        parts = [format_person(v) for v in value]
        joined = ", ".join(p for p in parts if p)
        return joined or None
    return _clean_label(str(value).strip())


def _field_role(name: str) -> str | None:
    key = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    key = key.replace("_", " ").lower().strip()
    if key in RECRUITER_FIELDS:
        return "recruiter"
    if key in HIRING_MANAGER_FIELDS:
        return "hiring_manager"
    return None


def _clean_label(text: str) -> str | None:
    if not text:
        return None
    dup = _DUP_PAREN.match(text)
    if dup:
        return dup.group(1)
    paren = _PAREN_NAME.search(text)
    if paren and not text.startswith(paren.group(1)):
        return paren.group(1)
    dash = _DASH_NAME.match(text)
    if dash:
        return dash.group(1)
    return text


def _search_place(location: str | None) -> str | None:
    if not location:
        return None
    first = location.split(",")[0].strip()
    if not first or _PLACE_SKIP.match(first):
        return None
    return first


def _search_function(department: str | None, title: str | None) -> str | None:
    dept = (department or "").strip()
    if dept and not _DEPT_SKIP.search(dept):
        label = dept.split(",")[0].split(" - ")[0].strip()
        return label[:40] or None
    if title and _SWE_TITLE.search(title):
        return "Engineering"
    return None


def _title_specialty(title: str | None) -> str | None:
    if not title:
        return None
    parts = [p.strip() for p in re.split(r"[,/|–—]", title) if p.strip()]
    if len(parts) > 1:
        tail = _TITLE_NOISE.sub(" ", parts[-1])
        tail = re.sub(r"\s+", " ", tail).strip(" -")
        if len(tail) >= 3:
            return tail
    cleaned = _TITLE_NOISE.sub(" ", title)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -,")
    if cleaned and len(cleaned.split()) <= 3 and len(cleaned) >= 3:
        return cleaned
    return None
