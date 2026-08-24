"""Amazon.jobs public search JSON.

The careers UI loads ``search.json`` with no login. List rows already include
the requisition body (description plus qualifications), so one paginated GET
is enough to classify sponsorship. Query is restricted to software-shaped
searches so warehouse and ops reqs never enter the pipeline.
"""

from __future__ import annotations

import logging
import re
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

SEARCH = "https://www.amazon.jobs/en/search.json"
PAGE_SIZE = 100
MAX_OFFSET = 3000
QUERIES = (
    "software engineer",
    "software development intern",
    "new grad software",
)
_JOB_PATH_ID = re.compile(r"/jobs/(\d+)")
_LONG_DATE = re.compile(
    r"^(January|February|March|April|May|June|July|August|September|"
    r"October|November|December)\s+\d{1,2},\s+\d{4}$",
    re.IGNORECASE,
)


class AmazonAdapter(BaseAdapter):
    source = str(Source.AMAZON)

    def url(self, slug: str) -> str:
        return SEARCH + "?" + urlencode({
            "base_query": "software engineer",
            "offset": 0,
            "result_limit": PAGE_SIZE,
            "sort": "recent",
        })

    def parse(self, slug: str, payload: Any) -> list[Posting]:
        jobs = (payload or {}).get("jobs") or [] if isinstance(payload, dict) else []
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
        seen: set[str] = set()
        postings: list[Posting] = []
        from_cache = True
        raw = 0
        try:
            for query in QUERIES:
                offset = 0
                while offset <= MAX_OFFSET:
                    url = SEARCH + "?" + urlencode({
                        "base_query": query,
                        "offset": offset,
                        "result_limit": PAGE_SIZE,
                        "sort": "recent",
                    })
                    payload, cached = await fetcher.get_json(url)
                    from_cache = from_cache and cached
                    if not isinstance(payload, dict):
                        break
                    batch = [j for j in (payload.get("jobs") or []) if isinstance(j, dict)]
                    raw += len(batch)
                    for job in batch:
                        posting = self._one(job)
                        if posting is None or posting.job_id in seen:
                            continue
                        seen.add(posting.job_id)
                        postings.append(posting)
                    hits = payload.get("hits")
                    offset += PAGE_SIZE
                    if not batch:
                        break
                    if isinstance(hits, int) and offset >= hits:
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

        log.info("fetched", extra={"source": self.source, "slug": slug,
                                   "postings": len(postings), "cached": from_cache})
        return FetchOutcome(source=self.source, slug=slug, postings=postings,
                            from_cache=from_cache, raw_count=raw)

    def _one(self, job: dict) -> Posting | None:
        title = (job.get("title") or "").strip()
        if not title or not is_software_title(title):
            return None
        path = str(job.get("job_path") or "")
        match = _JOB_PATH_ID.search(path)
        job_id = match.group(1) if match else str(job.get("id") or "").strip()
        if not job_id:
            return None
        posted_at, field = _posted_at(job)
        body = "\n\n".join(part for part in (
            strip_html(job.get("description")),
            _labelled("Basic Qualifications", job.get("basic_qualifications")),
            _labelled("Preferred Qualifications",
                      job.get("preferred_qualifications")),
        ) if part)
        recruiter, hiring_manager = contacts_from_job(text=body)
        url = path if path.startswith("http") else f"https://www.amazon.jobs{path}"
        return Posting(
            company="amazon",
            source=self.source,
            job_id=job_id,
            title=title,
            location=_location(job),
            url=url,
            posted_at=posted_at,
            description_text=body,
            company_name=(job.get("company_name") or "").strip() or "Amazon",
            department=(job.get("job_category") or job.get("job_family") or "").strip() or None,
            posted_at_field=field,
            recruiter=recruiter,
            hiring_manager=hiring_manager,
        )


def _labelled(heading: str, raw: Any) -> str:
    """Amazon ships the two qualification lists as unheaded fields.

    The classifier reads a required list differently from a preferred one, so
    the heading has to exist in the flattened body for it to tell them apart.
    """
    text = strip_html(raw)
    return f"{heading}\n\n{text}" if text else ""


def _location(job: dict) -> str:
    names: list[str] = []
    for value in (job.get("normalized_location"), job.get("location"), job.get("city")):
        label = str(value or "").strip()
        if label and label not in names:
            names.append(label)
    return ", ".join(names) or "Unspecified"


def _posted_at(job: dict) -> tuple[datetime, str]:
    parsed = to_utc(job.get("updated_time"))
    if parsed is not None:
        return parsed, "updated_time"
    parsed = _parse_long_date(job.get("posted_date"))
    if parsed is not None:
        return parsed, "posted_date"
    return datetime.now(timezone.utc), "missing"


def _parse_long_date(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not _LONG_DATE.match(text):
        return None
    try:
        return datetime.strptime(text, "%B %d, %Y").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
