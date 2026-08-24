"""Normalized records shared by every adapter and every consumer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum


class Source(StrEnum):
    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    ASHBY = "ashby"
    WORKDAY = "workday"
    AMAZON = "amazon"
    NETFLIX = "netflix"
    GITHUB = "github"


class Tier(StrEnum):
    TIER_1_EXPLICIT = "TIER_1_EXPLICIT"
    TIER_2_ADJACENT = "TIER_2_ADJACENT"
    TIER_3_UNTITLED = "TIER_3_UNTITLED"
    TIER_4_STRETCH = "TIER_4_STRETCH"
    NOT_EARLY_CAREER = "NOT_EARLY_CAREER"
    UNCLASSIFIED = "UNCLASSIFIED"


# Display / sort order. Lower sorts first.
TIER_RANK: dict[str, int] = {
    Tier.TIER_1_EXPLICIT: 0,
    Tier.TIER_2_ADJACENT: 1,
    Tier.TIER_3_UNTITLED: 2,
    Tier.TIER_4_STRETCH: 3,
    Tier.UNCLASSIFIED: 4,
    Tier.NOT_EARLY_CAREER: 5,
}


class Sponsorship(StrEnum):
    YES = "YES"
    SILENT = "SILENT"
    CONFLICTED = "CONFLICTED"
    NO = "NO"


SPONSORSHIP_RANK: dict[str, int] = {
    Sponsorship.YES: 0,
    Sponsorship.SILENT: 1,
    Sponsorship.CONFLICTED: 2,
    Sponsorship.NO: 3,
}


class Region(StrEnum):
    US = "US"
    UNKNOWN = "UNKNOWN"
    NON_US = "NON_US"


class GradWindow(StrEnum):
    INSIDE = "INSIDE"
    NONE_STATED = "NONE_STATED"
    OUTSIDE = "OUTSIDE"


GRAD_RANK: dict[str, int] = {
    GradWindow.INSIDE: 0,
    GradWindow.NONE_STATED: 1,
    GradWindow.OUTSIDE: 2,
}


class AppStatus(StrEnum):
    NOT_APPLIED = "not_applied"
    APPLIED = "applied"
    SCREENING = "screening"
    REJECTED = "rejected"
    OFFER = "offer"


@dataclass(slots=True)
class Evidence:
    """A single pattern hit plus the surrounding text a human needs to judge it.

    The tool's whole premise is primary-source verification, so no verdict is
    ever stored without the clause that produced it.
    """

    kind: str  # sponsorship_no | sponsorship_yes | clearance | itar | yoe | grad | title
    pattern: str
    snippet: str
    start: int = -1
    end: int = -1

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "pattern": self.pattern,
            "snippet": self.snippet,
            "start": self.start,
            "end": self.end,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Evidence:
        return cls(
            kind=d.get("kind", ""),
            pattern=d.get("pattern", ""),
            snippet=d.get("snippet", ""),
            start=d.get("start", -1),
            end=d.get("end", -1),
        )


@dataclass(slots=True)
class Posting:
    company: str
    source: str
    job_id: str
    title: str
    location: str
    url: str
    posted_at: datetime
    description_text: str
    early_career_tag: str = Tier.UNCLASSIFIED
    sponsorship_verdict: str = Sponsorship.SILENT
    grad_window: str = GradWindow.NONE_STATED
    stated_yoe: int | None = None
    yoe_conflict: bool = False  # T1/T2 with a 3+ bar: kept, sorted low
    matched_evidence: list[Evidence] = field(default_factory=list)

    # Secondary signals, kept out of the headline record but useful in triage.
    company_name: str | None = None  # display name; `company` stays the stable slug
    clearance_gated: bool = False  # True for clearance, citizenship, and ITAR gates
    region: str = Region.UNKNOWN
    grad_window_text: str | None = None
    department: str | None = None
    posted_at_field: str | None = None  # which upstream field posted_at came from
    recruiter: str | None = None
    hiring_manager: str | None = None

    @property
    def key(self) -> str:
        return f"{self.source}:{self.company}:{self.job_id}"

    @property
    def age_days(self) -> float:
        delta = datetime.now(timezone.utc) - self.posted_at
        return delta.total_seconds() / 86400.0

    def evidence_of(self, *kinds: str) -> list[Evidence]:
        return [e for e in self.matched_evidence if e.kind in kinds]


@dataclass(slots=True)
class FetchOutcome:
    """Per-(source, slug) result, so a bad slug degrades instead of crashing."""

    source: str
    slug: str
    postings: list[Posting] = field(default_factory=list)
    unresolved: bool = False
    error: str | None = None
    from_cache: bool = False
    # Rows the source returned before any filtering. Zero means the board
    # answered 200 with nothing on it, which a moved or renamed slug does
    # indistinguishably from a real board with no openings. None means the
    # adapter could not tell.
    raw_count: int | None = None
