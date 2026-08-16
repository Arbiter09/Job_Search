"""Lever job board API.

Full requisition text is split across ``description``, ``lists[].content``, and
``additional``. Concatenate all three before classifying; matching any one of
them in isolation would miss the sponsorship clause that usually lives in the
footer ``additional`` block.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..models import Posting, Source
from ..people import contacts_from_job
from ..textutil import strip_html
from .base import BaseAdapter, to_utc

API = "https://api.lever.co/v0/postings/{slug}?mode=json"


class LeverAdapter(BaseAdapter):
    source = str(Source.LEVER)

    def url(self, slug: str) -> str:
        return API.format(slug=slug.strip().strip("/"))

    def parse(self, slug: str, payload: Any) -> list[Posting]:
        jobs = _jobs(payload)
        postings: list[Posting] = []
        for job in jobs:
            posting = self._one(slug, job)
            if posting is not None:
                postings.append(posting)
        return postings

    def _one(self, slug: str, job: dict) -> Posting | None:
        job_id = str(job.get("id") or "").strip()
        title = (job.get("text") or job.get("title") or "").strip()
        if not job_id or not title:
            return None

        categories = job.get("categories") or {}
        posted_at, field = self._posted_at(job)
        description = _body(job)
        recruiter, hiring_manager = contacts_from_job(text=description)
        return Posting(
            company=slug,
            source=self.source,
            job_id=job_id,
            title=title,
            location=_location(categories, job),
            url=job.get("hostedUrl") or job.get("applyUrl")
                or f"https://jobs.lever.co/{slug}/{job_id}",
            posted_at=posted_at,
            description_text=description,
            department=(categories.get("team") or categories.get("department")
                        or "").strip() or None,
            posted_at_field=field,
            recruiter=recruiter,
            hiring_manager=hiring_manager,
        )

    @staticmethod
    def _posted_at(job: dict) -> tuple[datetime, str]:
        parsed = to_utc(job.get("createdAt"))
        if parsed is not None:
            return parsed, "createdAt"
        return datetime.now(timezone.utc), "missing"


def _jobs(payload: Any) -> list[dict]:
    if isinstance(payload, list):
        return [j for j in payload if isinstance(j, dict)]
    if isinstance(payload, dict):
        for key in ("data", "postings", "jobs"):
            value = payload.get(key)
            if isinstance(value, list):
                return [j for j in value if isinstance(j, dict)]
    return []


def _location(categories: dict, job: dict) -> str:
    names = []
    for value in (categories.get("allLocations") or []):
        if value:
            names.append(str(value).strip())
    primary = (categories.get("location") or "").strip()
    if primary and primary not in names:
        names.insert(0, primary)
    workplace = (job.get("workplaceType") or "").strip()
    if workplace and workplace.lower() not in {"unspecified", "onsite", "on-site"}:
        label = workplace.replace("_", " ").title()
        if label.lower() not in {n.lower() for n in names}:
            names.append(label)
    return ", ".join(names) or "Unspecified"


def _body(job: dict) -> str:
    parts: list[str] = []
    for key in ("description", "descriptionBody", "opening"):
        if job.get(key):
            parts.append(str(job[key]))
            break
    for item in job.get("lists") or []:
        if not isinstance(item, dict):
            continue
        heading = (item.get("text") or "").strip()
        content = item.get("content") or ""
        if heading:
            parts.append(f"<h4>{heading}</h4>")
        if content:
            parts.append(str(content))
    if job.get("additional"):
        parts.append(str(job["additional"]))
    return strip_html("\n".join(parts))
