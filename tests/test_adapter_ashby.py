from datetime import datetime, timezone

import httpx
import respx

from atspoll.adapters.ashby import AshbyAdapter
from atspoll.http import Fetcher
from conftest import load_fixture

BOARD = "https://api.ashbyhq.com/posting-api/job-board/acmeashby?includeCompensation=true"


def test_url():
    assert AshbyAdapter().url("acmeashby") == BOARD
    assert AshbyAdapter().url(" acmeashby/ ") == BOARD


def test_parse_uses_published_at_and_plain_description():
    postings = AshbyAdapter().parse("acmeashby", load_fixture("ashby_board.json"))
    assert [p.job_id for p in postings] == [
        "34413f8d-26bf-4bbc-8ade-eb309a0e2245",
        "html-only-body",
    ]
    first = postings[0]
    assert first.key == "ashby:acmeashby:34413f8d-26bf-4bbc-8ade-eb309a0e2245"
    assert first.title == "Associate Software Engineer"
    assert first.department == "Engineering / Backend"
    assert "New York, NY (HQ)" in first.location
    assert "Remote (US)" in first.location
    assert "San Francisco, CA" in first.location
    assert "consider candidates requiring sponsorship" in first.description_text
    assert "<p>" not in first.description_text
    assert first.posted_at == datetime(2026, 8, 12, 17, 12, 35, 753000,
                                       tzinfo=timezone.utc)
    assert first.posted_at_field == "publishedAt"
    assert first.url.startswith("https://jobs.ashbyhq.com/acmeashby/")


def test_unlisted_postings_are_skipped():
    postings = AshbyAdapter().parse("acmeashby", load_fixture("ashby_board.json"))
    assert all(p.job_id != "unlisted-should-skip" for p in postings)


def test_html_body_is_used_when_plain_text_is_absent():
    postings = AshbyAdapter().parse("acmeashby", load_fixture("ashby_board.json"))
    html_only = next(p for p in postings if p.job_id == "html-only-body")
    assert "4+ years of professional experience" in html_only.description_text
    assert "<p>" not in html_only.description_text


def test_parse_skips_records_missing_an_id_or_title():
    payload = {"jobs": [{"id": "1"}, {"title": "Ghost"}, {}]}
    assert AshbyAdapter().parse("acmeashby", payload) == []


def test_empty_board_is_resolved_not_unresolved():
    assert AshbyAdapter().parse("acmeashby", {"jobs": [], "apiVersion": "1"}) == []


@respx.mock
async def test_collect_marks_a_404_slug_unresolved_without_retrying():
    route = respx.get(BOARD).mock(return_value=httpx.Response(404))
    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await AshbyAdapter().collect("acmeashby", fetcher)
    assert outcome.unresolved is True
    assert outcome.postings == []
    assert route.call_count == 1
