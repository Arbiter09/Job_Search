"""Public GitHub new-grad lists (SimplifyJobs JSON).

Google, Apple, and Tesla do not expose an unauthenticated jobs JSON API. Community
repos already publish those apply links as JSON on GitHub. We fetch that file —
the same raw.githubusercontent.com GET anyone can make in a browser — and keep
Apple / Google / Tesla software-shaped rows. We do not scrape careers.google.com,
jobs.apple.com, or tesla.com.

These rows have no requisition body, so sponsorship stays SILENT until you open
the apply URL. Recency is the list's ``date_posted``, not first publication on
the employer site.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from ..http import Fetcher, FetchError, NotFound
from ..models import FetchOutcome, Posting, Source
from .base import BaseAdapter, to_utc
from .software import is_software_title

log = logging.getLogger("atspoll.adapter")

LISTS = {
    "simplify": (
        "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/"
        "dev/.github/scripts/listings.json"
    ),
}

# Exact company_name values on the Simplify list (not "Alphabet", not "Apple Inc").
TARGET_COMPANIES = frozenset({"apple", "google", "tesla"})

NOTE = (
    "Listed on SimplifyJobs/New-Grad-Positions. Open the apply URL and read the "
    "requisition for visa language; this row has no primary-source description."
)


class GitHubAdapter(BaseAdapter):
    source = str(Source.GITHUB)

    def url(self, slug: str) -> str:
        return LISTS.get((slug or "").strip().lower(), "")

    def parse(self, slug: str, payload: Any) -> list[Posting]:
        jobs = payload if isinstance(payload, list) else []
        postings: list[Posting] = []
        seen: set[str] = set()
        for job in jobs:
            if not isinstance(job, dict):
                continue
            posting = self._one(job)
            if posting is None or posting.job_id in seen:
                continue
            seen.add(posting.job_id)
            postings.append(posting)
        return postings

    async def collect(self, slug: str, fetcher: Fetcher) -> FetchOutcome:
        url = self.url(slug)
        if not url:
            log.info("slug unresolved", extra={"source": self.source, "slug": slug})
            return FetchOutcome(source=self.source, slug=slug, unresolved=True,
                                error="unknown github list")
        try:
            payload, from_cache = await fetcher.get_json(url)
        except NotFound:
            log.info("slug unresolved", extra={"source": self.source, "slug": slug})
            return FetchOutcome(source=self.source, slug=slug, unresolved=True,
                                error="404")
        except FetchError as exc:
            log.warning("fetch failed", extra={"source": self.source, "slug": slug,
                                               "error": str(exc)})
            return FetchOutcome(source=self.source, slug=slug, error=str(exc))
        try:
            postings = self.parse(slug, payload)
        except Exception as exc:
            log.exception("parse failed", extra={"source": self.source, "slug": slug})
            return FetchOutcome(source=self.source, slug=slug, error=f"parse: {exc}")
        log.info("fetched", extra={"source": self.source, "slug": slug,
                                   "postings": len(postings), "cached": from_cache})
        return FetchOutcome(source=self.source, slug=slug, postings=postings,
                            from_cache=from_cache, raw_count=self.raw_count(payload))

    def _one(self, job: dict) -> Posting | None:
        if job.get("active") is False or job.get("is_visible") is False:
            return None
        company_name = (job.get("company_name") or "").strip()
        if company_name.lower() not in TARGET_COMPANIES:
            return None
        title = (job.get("title") or "").strip()
        if not title or not is_software_title(title):
            return None
        apply_url = (job.get("url") or "").strip()
        job_id = str(job.get("id") or "").strip() or apply_url
        if not job_id or not apply_url:
            return None
        posted_at, field = _posted_at(job)
        locations = job.get("locations") or []
        location = ", ".join(str(x).strip() for x in locations if str(x).strip())
        return Posting(
            company=company_name.lower(),
            source=self.source,
            job_id=job_id,
            title=title,
            location=location or "Unspecified",
            url=apply_url,
            posted_at=posted_at,
            description_text=NOTE,
            company_name=company_name,
            department=(job.get("category") or "").strip() or None,
            posted_at_field=field,
        )


def _posted_at(job: dict) -> tuple[datetime, str]:
    parsed = to_utc(job.get("date_posted"))
    if parsed is not None:
        return parsed, "date_posted"
    parsed = to_utc(job.get("date_updated"))
    if parsed is not None:
        return parsed, "date_updated"
    return datetime.now(timezone.utc), "missing"
