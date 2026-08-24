"""Adapter interface. A new source only has to implement url() and parse()."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any

from ..http import Fetcher, FetchError, NotFound
from ..models import FetchOutcome, Posting

log = logging.getLogger("atspoll.adapter")


class BaseAdapter(ABC):
    """One source of postings.

    The pipeline only ever calls :meth:`collect`. Greenhouse, Lever, and Ashby
    use the default GET collect(); Workday overrides it to paginate a POST list
    and fetch requisition details.
    """

    source: str = ""

    @abstractmethod
    def url(self, slug: str) -> str:
        """Public JSON endpoint for a company slug."""

    @abstractmethod
    def parse(self, slug: str, payload: Any) -> list[Posting]:
        """Normalize a raw payload into Posting records."""

    def raw_count(self, payload: Any) -> int | None:
        """Rows in the payload before parsing drops any of them.

        Covers the shapes the GET-based sources use: Lever returns a bare list,
        Greenhouse and Ashby wrap theirs in `jobs`.
        """
        if isinstance(payload, list):
            return len(payload)
        if isinstance(payload, dict) and isinstance(payload.get("jobs"), list):
            return len(payload["jobs"])
        return None

    async def collect(self, slug: str, fetcher: Fetcher) -> FetchOutcome:
        url = self.url(slug)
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
        except Exception as exc:  # a shape change upstream must not kill the run
            log.exception("parse failed", extra={"source": self.source, "slug": slug})
            return FetchOutcome(source=self.source, slug=slug, error=f"parse: {exc}")
        log.info("fetched", extra={"source": self.source, "slug": slug,
                                   "postings": len(postings), "cached": from_cache})
        return FetchOutcome(source=self.source, slug=slug, postings=postings,
                            from_cache=from_cache, raw_count=self.raw_count(payload))


def to_utc(value: Any) -> datetime | None:
    """Parse ISO-8601 strings or epoch milliseconds into an aware UTC datetime."""
    if value in (None, "", 0):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000.0 if value > 1e11 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if text.isdigit():
        return to_utc(int(text))
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
