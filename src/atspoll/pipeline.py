"""Fetch -> classify -> persist. Sources fan out concurrently and fail softly."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .adapters import available_sources, get_adapter
from .adapters.workday import parse_board
from .cache import ResponseCache
from .config import Config
from .http import Fetcher
from .models import FetchOutcome, Posting
from .store import Store

log = logging.getLogger("atspoll.pipeline")

Classifier = Callable[[Posting], Posting | None]


@dataclass
class RunResult:
    run_id: int
    kept: list[Posting] = field(default_factory=list)
    new_keys: list[str] = field(default_factory=list)
    unresolved: list[tuple[str, str]] = field(default_factory=list)
    empty: list[tuple[str, str]] = field(default_factory=list)
    errors: list[tuple[str, str, str]] = field(default_factory=list)
    fetched: int = 0
    dropped: int = 0
    boards: int = 0
    cached_boards: int = 0

    def stats(self) -> dict[str, Any]:
        return {
            "boards": self.boards,
            "cached_boards": self.cached_boards,
            "fetched": self.fetched,
            "kept": len(self.kept),
            "dropped": self.dropped,
            "new": len(self.new_keys),
            "unresolved": len(self.unresolved),
            "empty": len(self.empty),
            "errors": len(self.errors),
        }


def _targets(config: Config, sources: Sequence[str] | None,
             companies: Sequence[str] | None) -> list[tuple[str, str]]:
    wanted_sources = {s.lower() for s in sources} if sources else None
    wanted_companies = {c.lower() for c in companies} if companies else None
    out: list[tuple[str, str]] = []
    for source, slugs in config.companies.items():
        if wanted_sources and source.lower() not in wanted_sources:
            continue
        if source not in available_sources():
            if slugs:
                log.warning("no adapter for source", extra={"source": source,
                                                            "slugs": len(slugs)})
            continue
        for slug in slugs:
            if wanted_companies and not _matches_company(source, slug, wanted_companies):
                continue
            out.append((source, slug))
    return out


def _matches_company(source: str, slug: str, wanted: set[str]) -> bool:
    if slug.lower() in wanted:
        return True
    if source == "workday":
        board = parse_board(slug)
        if board is not None and board.tenant.lower() in wanted:
            return True
    return False


async def poll(
    config: Config,
    store: Store,
    *,
    sources: Sequence[str] | None = None,
    companies: Sequence[str] | None = None,
    use_cache: bool = True,
    classifier: Classifier | None = None,
) -> RunResult:
    targets = _targets(config, sources, companies)
    http_cfg = config.section("http")
    cache = ResponseCache(config.cache_dir, config.cache_ttl, enabled=use_cache)

    run_id = store.start_run()
    result = RunResult(run_id=run_id, boards=len(targets))
    if not targets:
        log.warning("no company slugs configured for the selected sources")
        store.finish_run(run_id, result.stats())
        return result

    log.info("polling", extra={"boards": len(targets), "run": run_id,
                               "cache": "on" if use_cache else "off"})

    async with Fetcher(
        concurrency=int(http_cfg.get("concurrency", 10)),
        timeout=float(http_cfg.get("timeout_seconds", 30)),
        user_agent=str(http_cfg.get("user_agent", "atspoll/0.1")),
        min_interval=float(http_cfg.get("min_interval_seconds", 0.35)),
        jitter=float(http_cfg.get("jitter_seconds", 0.4)),
        backoff=http_cfg.get("retry_backoff") or [1, 2, 4],
        cache=cache,
    ) as fetcher:
        tasks = []
        for source, slug in targets:
            adapter = get_adapter(source)
            if adapter is None:
                continue
            tasks.append(adapter.collect(slug, fetcher))
        outcomes: list[FetchOutcome] = await asyncio.gather(*tasks)

    for outcome in outcomes:
        result.fetched += len(outcome.postings)
        result.cached_boards += int(outcome.from_cache)
        if outcome.unresolved:
            result.unresolved.append((outcome.source, outcome.slug))
            store.record_unresolved(run_id, outcome.source, outcome.slug, outcome.error)
            continue
        if outcome.error:
            result.errors.append((outcome.source, outcome.slug, outcome.error))
            continue
        # A slug that moved to another ATS keeps answering 200 with an empty
        # list, so without this the board just quietly stops contributing.
        if outcome.raw_count == 0:
            result.empty.append((outcome.source, outcome.slug))
            store.record_unresolved(run_id, outcome.source, outcome.slug, "empty")
        for posting in outcome.postings:
            if classifier is not None:
                classified = classifier(posting)
                if classified is None:
                    result.dropped += 1
                    continue
                posting = classified
            result.kept.append(posting)

    result.new_keys = store.upsert_postings(run_id, result.kept)
    store.finish_run(run_id, result.stats())
    log.info("run complete", extra=result.stats())
    return result
