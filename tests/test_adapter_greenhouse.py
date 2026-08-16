from datetime import datetime, timezone

import httpx
import pytest
import respx

from atspoll.adapters.greenhouse import GreenhouseAdapter
from atspoll.cache import ResponseCache
from atspoll.http import Fetcher, FetchError
from conftest import load_fixture

BOARD = "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"


def test_url_uses_the_api_host_not_the_board_front_end():
    assert GreenhouseAdapter().url("acme") == BOARD
    assert GreenhouseAdapter().url(" acme/ ") == BOARD


def test_parse_normalizes_every_field():
    postings = GreenhouseAdapter().parse("acme", load_fixture("greenhouse_board.json"))
    assert len(postings) == 3
    first = postings[0]
    assert first.key == "greenhouse:acme:8024328"
    assert first.title == "Software Engineer I, Platform"
    assert first.company_name == "Acme"
    assert first.location == "San Francisco, California, United States"
    assert first.department == "Engineering"
    assert first.recruiter == "Ada Lovelace (ada@acme.test)"
    assert first.hiring_manager == "Grace Hopper (grace@acme.test)"
    assert "not able to offer sponsorship" in first.description_text
    assert "<p>" not in first.description_text


def test_posted_at_prefers_first_publication_over_updated_at():
    # Boards bulk-refresh updated_at, which would make every stale req look
    # same-day. Recency is the entire premise, so first_published wins.
    postings = GreenhouseAdapter().parse("acme", load_fixture("greenhouse_board.json"))
    senior = next(p for p in postings if p.job_id == "8024329")
    assert senior.posted_at_field == "first_published"
    assert senior.posted_at == datetime(2026, 6, 1, 16, 15, 2, tzinfo=timezone.utc)


def test_posted_at_falls_back_when_first_published_is_absent():
    postings = GreenhouseAdapter().parse("acme", load_fixture("greenhouse_board.json"))
    fallback = next(p for p in postings if p.job_id == "8024330")
    assert fallback.posted_at_field == "updated_at"


def test_parse_skips_records_missing_an_id_or_title():
    payload = {"jobs": [{"id": 1}, {"title": "Ghost"}, {}]}
    assert GreenhouseAdapter().parse("acme", payload) == []


@respx.mock
async def test_collect_marks_a_404_slug_unresolved_without_retrying():
    route = respx.get(BOARD).mock(return_value=httpx.Response(404))
    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await GreenhouseAdapter().collect("acme", fetcher)
    assert outcome.unresolved is True
    assert outcome.postings == []
    assert route.call_count == 1


@respx.mock
async def test_collect_retries_500_then_succeeds():
    route = respx.get(BOARD).mock(side_effect=[
        httpx.Response(500),
        httpx.Response(200, json=load_fixture("greenhouse_board.json")),
    ])
    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await GreenhouseAdapter().collect("acme", fetcher)
    assert route.call_count == 2
    assert len(outcome.postings) == 3
    assert outcome.error is None


@respx.mock
async def test_fetcher_gives_up_after_the_retry_budget():
    route = respx.get(BOARD).mock(return_value=httpx.Response(503))
    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        with pytest.raises(FetchError):
            await fetcher.get_json(BOARD)
    assert route.call_count == 3


@respx.mock
async def test_cache_prevents_a_second_request(tmp_path):
    route = respx.get(BOARD).mock(
        return_value=httpx.Response(200, json=load_fixture("greenhouse_board.json")))
    cache = ResponseCache(tmp_path / "cache", ttl_seconds=3600)
    async with Fetcher(min_interval=0, jitter=0, cache=cache) as fetcher:
        first, from_cache_1 = await fetcher.get_json(BOARD)
        second, from_cache_2 = await fetcher.get_json(BOARD)
    assert route.call_count == 1
    assert from_cache_1 is False and from_cache_2 is True
    assert first == second
