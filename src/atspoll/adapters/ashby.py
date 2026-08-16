"""Ashby public job-board API.

Recency comes from ``publishedAt``. Prefer ``descriptionPlain`` when present so
we do not round-trip through the HTML flattener; fall back to stripping
``descriptionHtml`` on boards that omit the plain-text field.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..models import Posting, Source
from ..people import contacts_from_job
from ..textutil import normalize_text, strip_html
from .base import BaseAdapter, to_utc

API = "https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"


class AshbyAdapter(BaseAdapter):
    source = str(Source.ASHBY)

    def url(self, slug: str) -> str:
        return API.format(slug=slug.strip().strip("/"))

    def parse(self, slug: str, payload: Any) -> list[Posting]:
        jobs = (payload or {}).get("jobs") or [] if isinstance(payload, dict) else []
        postings: list[Posting] = []
        for job in jobs:
            if not isinstance(job, dict):
                continue
            posting = self._one(slug, job)
            if posting is not None:
                postings.append(posting)
        return postings

    def _one(self, slug: str, job: dict) -> Posting | None:
        # Unlisted reqs are direct-link only; they are not on the public board.
        if job.get("isListed") is False:
            return None
        job_id = str(job.get("id") or "").strip()
        title = (job.get("title") or "").strip()
        if not job_id or not title:
            return None

        posted_at, field = self._posted_at(job)
        department = (job.get("department") or job.get("departmentName") or "").strip()
        team = (job.get("team") or job.get("teamName") or "").strip()
        if department and team and team.lower() != department.lower():
            department = f"{department} / {team}"
        else:
            department = department or team or None

        body = _body(job)
        recruiter, hiring_manager = contacts_from_job(text=body)
        return Posting(
            company=slug,
            source=self.source,
            job_id=job_id,
            title=title,
            location=_location(job),
            url=job.get("jobUrl") or job.get("applyUrl")
                or f"https://jobs.ashbyhq.com/{slug}/{job_id}",
            posted_at=posted_at,
            description_text=body,
            department=department,
            posted_at_field=field,
            recruiter=recruiter,
            hiring_manager=hiring_manager,
        )

    @staticmethod
    def _posted_at(job: dict) -> tuple[datetime, str]:
        parsed = to_utc(job.get("publishedAt"))
        if parsed is not None:
            return parsed, "publishedAt"
        return datetime.now(timezone.utc), "missing"


def _location(job: dict) -> str:
    names: list[str] = []
    primary = (job.get("location") or "").strip()
    if primary:
        names.append(primary)
    for extra in job.get("secondaryLocations") or []:
        if isinstance(extra, dict):
            label = (extra.get("location") or "").strip()
        else:
            label = str(extra).strip()
        if label and label not in names:
            names.append(label)
    if job.get("isRemote") or str(job.get("workplaceType") or "").lower() == "remote":
        if not any("remote" in n.lower() for n in names):
            names.append("Remote")
    return ", ".join(names) or "Unspecified"


def _body(job: dict) -> str:
    plain = (job.get("descriptionPlain") or "").strip()
    if plain:
        return normalize_text(plain)
    return strip_html(job.get("descriptionHtml"))
