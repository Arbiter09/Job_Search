"""A slug that moves to another ATS keeps answering 200 with an empty list.

That is indistinguishable from a healthy board with no openings unless the run
reports it, so the board silently stops contributing. These cover the raw_count
signal the pipeline uses to surface it.
"""

import httpx
import respx

from atspoll.adapters.ashby import AshbyAdapter
from atspoll.adapters.greenhouse import GreenhouseAdapter
from atspoll.adapters.lever import LeverAdapter
from atspoll.config import Config
from atspoll.http import Fetcher
from atspoll.pipeline import poll
from atspoll.store import Store

GH = "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"
LV = "https://api.lever.co/v0/postings/acme?mode=json"
AS = "https://api.ashbyhq.com/posting-api/job-board/acme?includeCompensation=true"


@respx.mock
async def test_greenhouse_empty_board_reports_zero_raw_rows():
    respx.get(GH).mock(return_value=httpx.Response(200, json={"jobs": []}))
    async with Fetcher(min_interval=0, jitter=0) as fetcher:
        outcome = await GreenhouseAdapter().collect("acme", fetcher)
    assert outcome.raw_count == 0
    assert outcome.error is None and outcome.unresolved is False


@respx.mock
async def test_lever_empty_board_reports_zero_raw_rows():
    respx.get(LV).mock(return_value=httpx.Response(200, json=[]))
    async with Fetcher(min_interval=0, jitter=0) as fetcher:
        outcome = await LeverAdapter().collect("acme", fetcher)
    assert outcome.raw_count == 0


@respx.mock
async def test_ashby_empty_board_reports_zero_raw_rows():
    respx.get(AS).mock(return_value=httpx.Response(200, json={"jobs": []}))
    async with Fetcher(min_interval=0, jitter=0) as fetcher:
        outcome = await AshbyAdapter().collect("acme", fetcher)
    assert outcome.raw_count == 0


@respx.mock
async def test_raw_count_counts_rows_before_filtering_not_after():
    # Ashby drops unlisted reqs, so postings is empty while the board is fine.
    payload = {"jobs": [
        {"id": "1", "title": "Software Engineer", "isListed": False,
         "jobUrl": "https://jobs.ashbyhq.com/acme/1"},
    ]}
    respx.get(AS).mock(return_value=httpx.Response(200, json=payload))
    async with Fetcher(min_interval=0, jitter=0) as fetcher:
        outcome = await AshbyAdapter().collect("acme", fetcher)
    assert outcome.postings == []
    assert outcome.raw_count == 1


@respx.mock
async def test_poll_reports_an_empty_board_without_failing_the_run(tmp_path):
    respx.get(GH).mock(return_value=httpx.Response(200, json={"jobs": []}))
    config = Config({
        "companies": {"greenhouse": ["acme"]},
        "runtime": {"cache_ttl_seconds": 0},
        "http": {"min_interval_seconds": 0, "jitter_seconds": 0},
    })
    with Store(tmp_path / "t.db") as store:
        result = await poll(config, store, use_cache=False)
        recorded = store.conn.execute(
            "SELECT source, slug, error FROM unresolved").fetchall()

    assert result.empty == [("greenhouse", "acme")]
    # An empty board is a warning, not a 404: the run must not exit non-zero.
    assert result.unresolved == []
    assert result.stats()["empty"] == 1
    assert [tuple(r) for r in recorded] == [("greenhouse", "acme", "empty")]


@respx.mock
async def test_poll_does_not_flag_a_board_that_returned_rows(tmp_path):
    payload = {"jobs": [{"id": 1, "title": "Senior Software Engineer",
                         "absolute_url": "https://example.test/1",
                         "updated_at": "2026-08-01T00:00:00Z"}]}
    respx.get(GH).mock(return_value=httpx.Response(200, json=payload))
    config = Config({
        "companies": {"greenhouse": ["acme"]},
        "runtime": {"cache_ttl_seconds": 0},
        "http": {"min_interval_seconds": 0, "jitter_seconds": 0},
    })
    with Store(tmp_path / "t.db") as store:
        result = await poll(config, store, use_cache=False)
    assert result.empty == []
