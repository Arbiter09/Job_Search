"""Greenhouse job board API.

Companies increasingly link to a ``job-boards.greenhouse.io`` front end, but the
public API host stays ``boards-api.greenhouse.io``. Slugs are interchangeable
between the two, so either style of board URL yields the same slug.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..models import Posting, Source
from ..people import contacts_from_job
from ..textutil import strip_html
from .base import BaseAdapter, to_utc

API = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"


class GreenhouseAdapter(BaseAdapter):
    source = str(Source.GREENHOUSE)

    def url(self, slug: str) -> str:
        return API.format(slug=slug.strip().strip("/"))

    def parse(self, slug: str, payload: Any) -> list[Posting]:
        jobs = (payload or {}).get("jobs") or []
        postings: list[Posting] = []
        for job in jobs:
            posting = self._one(slug, job)
            if posting is not None:
                postings.append(posting)
        return postings

    def _one(self, slug: str, job: dict) -> Posting | None:
        job_id = str(job.get("id") or job.get("internal_job_id") or "").strip()
        title = (job.get("title") or "").strip()
        if not job_id or not title:
            return None

        posted_at, field = self._posted_at(job)
        location = ((job.get("location") or {}).get("name") or "").strip()
        if not location:
            offices = [o.get("name", "") for o in (job.get("offices") or [])]
            location = ", ".join(x for x in offices if x)
        departments = [d.get("name", "") for d in (job.get("departments") or [])]
        description = strip_html(job.get("content"))
        recruiter, hiring_manager = contacts_from_job(
            job.get("metadata"), description)

        return Posting(
            company=slug,
            source=self.source,
            job_id=job_id,
            title=title,
            location=location or "Unspecified",
            url=job.get("absolute_url") or f"https://job-boards.greenhouse.io/{slug}/jobs/{job_id}",
            posted_at=posted_at,
            description_text=description,
            company_name=(job.get("company_name") or "").strip() or None,
            department=", ".join(d for d in departments if d) or None,
            posted_at_field=field,
            recruiter=recruiter,
            hiring_manager=hiring_manager,
        )

    @staticmethod
    def _posted_at(job: dict) -> tuple[datetime, str]:
        """Prefer first publication. ``updated_at`` moves when a recruiter edits
        a stale req, which would make an old posting look fresh."""
        for field in ("first_published", "published_at", "created_at", "updated_at"):
            parsed = to_utc(job.get(field))
            if parsed is not None:
                return parsed, field
        return datetime.now(timezone.utc), "missing"
