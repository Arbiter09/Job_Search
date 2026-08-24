"""Netflix careers via Phenom's public apply API.

``explore.jobs.netflix.net/api/apply/v2/jobs`` is the JSON the public board
loads. List rows omit the requisition body, so software-shaped titles get a
second GET for the description.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

from ..http import Fetcher, FetchError, NotFound
from ..models import FetchOutcome, Posting, Source
from ..people import contacts_from_job
from ..textutil import strip_html
from .base import BaseAdapter, to_utc
from .software import is_software_title

log = logging.getLogger("atspoll.adapter")

LIST = "https://explore.jobs.netflix.net/api/apply/v2/jobs"
DETAIL = "https://explore.jobs.netflix.net/api/apply/v2/jobs/{job_id}"
PAGE_SIZE = 20
MAX_START = 400


class NetflixAdapter(BaseAdapter):
    source = str(Source.NETFLIX)

    def url(self, slug: str) -> str:
        return LIST + "?" + urlencode({
            "domain": "netflix.com",
            "start": 0,
            "num": PAGE_SIZE,
            "query": "software",
        })

    def parse(self, slug: str, payload: Any) -> list[Posting]:
        jobs = (payload or {}).get("positions") or [] if isinstance(payload, dict) else []
        details = (payload or {}).get("details") or {} if isinstance(payload, dict) else {}
        postings: list[Posting] = []
        for job in jobs:
            if not isinstance(job, dict):
                continue
            title = str(job.get("name") or job.get("posting_name") or "")
            if not is_software_title(title):
                continue
            job_id = str(job.get("id") or "")
            posting = self._one(job, details.get(job_id) if job_id else None)
            if posting is not None:
                postings.append(posting)
        return postings

    async def collect(self, slug: str, fetcher: Fetcher) -> FetchOutcome:
        listings: list[dict] = []
        from_cache = True
        try:
            start = 0
            while start <= MAX_START:
                url = LIST + "?" + urlencode({
                    "domain": "netflix.com",
                    "start": start,
                    "num": PAGE_SIZE,
                    "query": "software",
                })
                payload, cached = await fetcher.get_json(url)
                from_cache = from_cache and cached
                if not isinstance(payload, dict):
                    break
                batch = [j for j in (payload.get("positions") or []) if isinstance(j, dict)]
                listings.extend(batch)
                count = payload.get("count")
                start += PAGE_SIZE
                if not batch:
                    break
                if isinstance(count, int) and start >= count:
                    break
                if len(batch) < PAGE_SIZE:
                    break
        except NotFound:
            log.info("slug unresolved", extra={"source": self.source, "slug": slug})
            return FetchOutcome(source=self.source, slug=slug, unresolved=True,
                                error="404")
        except FetchError as exc:
            log.warning("fetch failed", extra={"source": self.source, "slug": slug,
                                               "error": str(exc)})
            return FetchOutcome(source=self.source, slug=slug, error=str(exc))

        kept = [job for job in listings
                if is_software_title(str(job.get("name") or job.get("posting_name") or ""))]
        details: dict[str, dict] = {}
        detail_cached = True
        for job in kept:
            job_id = str(job.get("id") or "")
            if not job_id:
                continue
            try:
                payload, cached = await fetcher.get_json(DETAIL.format(job_id=job_id))
            except (NotFound, FetchError) as exc:
                log.warning("netflix detail failed", extra={
                    "source": self.source, "slug": slug, "job_id": job_id,
                    "error": str(exc)})
                continue
            if isinstance(payload, dict):
                details[job_id] = payload
            detail_cached = detail_cached and cached

        postings = []
        for job in kept:
            posting = self._one(job, details.get(str(job.get("id") or "")))
            if posting is not None:
                postings.append(posting)

        log.info("fetched", extra={"source": self.source, "slug": slug,
                                   "listed": len(listings), "postings": len(postings),
                                   "cached": from_cache and detail_cached})
        return FetchOutcome(source=self.source, slug=slug, postings=postings,
                            from_cache=from_cache and detail_cached,
                            raw_count=len(listings))

    def _one(self, job: dict, detail: dict | None) -> Posting | None:
        info = detail if isinstance(detail, dict) else {}
        title = (info.get("name") or job.get("name") or job.get("posting_name") or "").strip()
        job_id = str(info.get("id") or job.get("id") or "").strip()
        if not job_id or not title:
            return None
        posted_at, field = _posted_at(job, info)
        description = strip_html(info.get("job_description") or job.get("job_description"))
        recruiter, hiring_manager = contacts_from_job(text=description)
        url = (info.get("canonicalPositionUrl") or job.get("canonicalPositionUrl")
               or f"https://explore.jobs.netflix.net/careers/job/{job_id}")
        req = str(info.get("display_job_id") or job.get("display_job_id") or job_id)
        return Posting(
            company="netflix",
            source=self.source,
            job_id=req,
            title=title,
            location=_location(job, info),
            url=url,
            posted_at=posted_at,
            description_text=description,
            company_name="Netflix",
            department=(info.get("department") or job.get("department") or "").strip() or None,
            posted_at_field=field,
            recruiter=recruiter,
            hiring_manager=hiring_manager,
        )


def _location(job: dict, info: dict) -> str:
    names: list[str] = []
    for blob in (info, job):
        locs = blob.get("locations")
        if isinstance(locs, list):
            for item in locs:
                label = str(item).strip()
                if label and label not in names:
                    names.append(label)
        label = str(blob.get("location") or "").strip()
        if label and label not in names:
            names.append(label)
    return ", ".join(names) or "Unspecified"


def _posted_at(job: dict, info: dict) -> tuple[datetime, str]:
    for field in ("t_create", "t_update"):
        parsed = to_utc(info.get(field) if info.get(field) not in (None, "") else job.get(field))
        if parsed is not None:
            return parsed, field
    return datetime.now(timezone.utc), "missing"
