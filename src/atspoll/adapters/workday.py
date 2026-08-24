"""Workday career-site CXS JSON.

Workday does not publish a documented boards API the way Greenhouse does. The
public career page still loads jobs over unauthenticated JSON:

    POST https://{tenant}.{cluster}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs

That is the same feed the portal's own JavaScript uses. We do not scrape HTML.
A config slug is the host plus site path, for example:

    clearwateranalytics.wd1.myworkdayjobs.com/Clearwater_Analytics_Careers

The list payload has titles and locations but not the requisition body, so
sponsorship classification needs a second GET per kept job. Boards like GE
Vernova have thousands of non-software reqs; we only fetch details for titles
that look like software / early-career computing roles.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

from ..http import Fetcher, FetchError, NotFound
from ..models import FetchOutcome, Posting, Source
from ..people import contacts_from_job
from ..textutil import strip_html
from .base import BaseAdapter, to_utc
from .software import is_software_title

log = logging.getLogger("atspoll.adapter")

PAGE_SIZE = 20
MAX_PAGES = 250

# host/site, with optional scheme and /en-US locale prefix.
_BOARD = re.compile(
    r"^(?:https?://)?(?P<tenant>[a-z0-9-]+)\.(?P<cluster>wd\d+)\.myworkdayjobs\.com"
    r"(?:/[a-z]{2}-[A-Z]{2})?/(?P<site>[A-Za-z0-9_-]+)/?$",
)

_POSTED_ON = re.compile(
    r"Posted\s+(?:(?P<today>Today)|(?P<yesterday>Yesterday)|"
    r"(?P<days>\d+)\+?\s+Days?\s+Ago)",
    re.IGNORECASE,
)

_REQ_ID = re.compile(r"_(R\d+|JR\d+)(?:-\d+)?/?$", re.IGNORECASE)


class WorkdayBoard:
    __slots__ = ("tenant", "cluster", "site", "host")

    def __init__(self, tenant: str, cluster: str, site: str) -> None:
        self.tenant = tenant
        self.cluster = cluster
        self.site = site
        self.host = f"{tenant}.{cluster}.myworkdayjobs.com"

    @property
    def cxs_base(self) -> str:
        return f"https://{self.host}/wday/cxs/{self.tenant}/{self.site}"

    @property
    def jobs_url(self) -> str:
        return f"{self.cxs_base}/jobs"

    @property
    def board_url(self) -> str:
        return f"https://{self.host}/{self.site}"

    def detail_url(self, external_path: str) -> str:
        path = external_path if external_path.startswith("/") else f"/{external_path}"
        return f"{self.cxs_base}{path}"

    def posting_url(self, external_path: str) -> str:
        path = external_path if external_path.startswith("/") else f"/{external_path}"
        return f"{self.board_url}{path}"


def parse_board(slug: str) -> WorkdayBoard | None:
    text = (slug or "").strip()
    match = _BOARD.match(text)
    if not match:
        parsed = urlparse(text if "://" in text else f"https://{text}")
        rebuilt = f"{parsed.netloc}{parsed.path}"
        match = _BOARD.match(rebuilt)
    if not match:
        return None
    return WorkdayBoard(match.group("tenant"), match.group("cluster"),
                        match.group("site"))


class WorkdayAdapter(BaseAdapter):
    source = str(Source.WORKDAY)

    def url(self, slug: str) -> str:
        board = parse_board(slug)
        if board is None:
            return ""
        return board.jobs_url

    def parse(self, slug: str, payload: Any) -> list[Posting]:
        board = parse_board(slug)
        if board is None:
            return []
        jobs = (payload or {}).get("jobPostings") or [] if isinstance(payload, dict) else []
        details = (payload or {}).get("details") or {} if isinstance(payload, dict) else {}
        postings: list[Posting] = []
        for job in jobs:
            if not isinstance(job, dict):
                continue
            title = str(job.get("title") or "")
            if not is_software_title(title):
                continue
            posting = self._one(board, job, details.get(job.get("externalPath") or ""))
            if posting is not None:
                postings.append(posting)
        return postings

    async def collect(self, slug: str, fetcher: Fetcher) -> FetchOutcome:
        board = parse_board(slug)
        if board is None:
            log.info("slug unresolved", extra={"source": self.source, "slug": slug})
            return FetchOutcome(source=self.source, slug=slug, unresolved=True,
                                error="malformed workday slug")
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Referer": board.board_url,
        }
        try:
            listings, from_cache = await self._list(board, fetcher, headers)
        except NotFound:
            log.info("slug unresolved", extra={"source": self.source, "slug": slug})
            return FetchOutcome(source=self.source, slug=slug, unresolved=True,
                                error="404")
        except FetchError as exc:
            log.warning("fetch failed", extra={"source": self.source, "slug": slug,
                                               "error": str(exc)})
            return FetchOutcome(source=self.source, slug=slug, error=str(exc))

        kept = [job for job in listings if is_software_title(str(job.get("title") or ""))]
        details: dict[str, dict] = {}
        detail_cached = True
        for job in kept:
            path = str(job.get("externalPath") or "")
            if not path:
                continue
            try:
                payload, cached = await fetcher.get_json(
                    board.detail_url(path), headers={"Accept": "application/json",
                                                     "Referer": board.board_url})
            except (NotFound, FetchError) as exc:
                log.warning("workday detail failed", extra={
                    "source": self.source, "slug": slug, "path": path, "error": str(exc)})
                continue
            if isinstance(payload, dict):
                details[path] = payload
            detail_cached = detail_cached and cached

        postings = []
        for job in kept:
            posting = self._one(board, job, details.get(job.get("externalPath") or ""))
            if posting is not None:
                postings.append(posting)

        log.info("fetched", extra={"source": self.source, "slug": slug,
                                   "listed": len(listings), "postings": len(postings),
                                   "cached": from_cache and detail_cached})
        return FetchOutcome(source=self.source, slug=slug, postings=postings,
                            from_cache=from_cache and detail_cached,
                            raw_count=len(listings))

    async def _list(self, board: WorkdayBoard, fetcher: Fetcher,
                    headers: dict[str, str]) -> tuple[list[dict], bool]:
        listings: list[dict] = []
        from_cache = True
        offset = 0
        total = None
        for _ in range(MAX_PAGES):
            body = {"appliedFacets": {}, "limit": PAGE_SIZE, "offset": offset,
                    "searchText": ""}
            payload, cached = await fetcher.post_json(
                board.jobs_url, body, headers=headers)
            from_cache = from_cache and cached
            if not isinstance(payload, dict):
                break
            batch = [j for j in (payload.get("jobPostings") or []) if isinstance(j, dict)]
            listings.extend(batch)
            # Some tenants report the real total only on the first page and send
            # 0 afterwards. Trusting the later value truncates the board at one
            # page, so keep the first positive total we are given.
            page_total = payload.get("total")
            if total is None and isinstance(page_total, int) and page_total > 0:
                total = page_total
            offset += PAGE_SIZE
            if not batch:
                break
            if total is not None and offset >= total:
                break
            if len(batch) < PAGE_SIZE:
                break
        return listings, from_cache

    def _one(self, board: WorkdayBoard, job: dict,
             detail: dict | None) -> Posting | None:
        info = (detail or {}).get("jobPostingInfo") if isinstance(detail, dict) else None
        if not isinstance(info, dict):
            info = {}
        org = (detail or {}).get("hiringOrganization") if isinstance(detail, dict) else None
        org_name = ""
        if isinstance(org, dict):
            org_name = (org.get("name") or "").strip()

        title = (info.get("title") or job.get("title") or "").strip()
        path = str(job.get("externalPath") or info.get("externalUrl") or "").strip()
        job_id = _job_id(job, info, path)
        if not job_id or not title:
            return None

        posted_at, field = _posted_at(job, info)
        location = _location(job, info)
        description = strip_html(info.get("jobDescription"))
        recruiter, hiring_manager = contacts_from_job(text=description)
        url = (info.get("externalUrl") or "").strip() or (
            board.posting_url(path) if path.startswith("/job/") else board.board_url
        )
        return Posting(
            company=board.tenant,
            source=self.source,
            job_id=job_id,
            title=title,
            location=location,
            url=url,
            posted_at=posted_at,
            description_text=description,
            company_name=org_name or None,
            department=None,
            posted_at_field=field,
            recruiter=recruiter,
            hiring_manager=hiring_manager,
        )


def _job_id(job: dict, info: dict, path: str) -> str:
    for value in (
        info.get("jobReqId"),
        *((job.get("bulletFields") or [])[:1]),
        info.get("id"),
    ):
        text = str(value or "").strip()
        if text:
            return text
    match = _REQ_ID.search(path)
    return match.group(1) if match else ""


def _location(job: dict, info: dict) -> str:
    names: list[str] = []
    for value in (info.get("location"), job.get("locationsText"), info.get("country")):
        label = str(value or "").strip()
        if not label or label.lower() in {"unspecified", "posted"}:
            continue
        if re.fullmatch(r"\d+\s+locations?", label, re.I):
            continue
        if label not in names:
            names.append(label)
    return ", ".join(names) or "Unspecified"


def _posted_at(job: dict, info: dict) -> tuple[datetime, str]:
    parsed = to_utc(info.get("startDate"))
    if parsed is not None:
        return parsed, "startDate"
    parsed = to_utc(info.get("posted"))
    if parsed is not None:
        return parsed, "posted"
    relative = _relative_posted(info.get("postedOn") or job.get("postedOn"))
    if relative is not None:
        return relative, "postedOn"
    return datetime.now(timezone.utc), "missing"


def _relative_posted(value: Any) -> datetime | None:
    text = str(value or "").strip()
    match = _POSTED_ON.search(text)
    if not match:
        return None
    now = datetime.now(timezone.utc)
    if match.group("today"):
        days = 0
    elif match.group("yesterday"):
        days = 1
    else:
        days = int(match.group("days") or 0)
    return now - timedelta(days=days)
