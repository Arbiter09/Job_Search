from datetime import datetime, timezone

import httpx
import respx

from atspoll.adapters.amazon import SEARCH, AmazonAdapter
from atspoll.http import Fetcher
from conftest import load_fixture


def test_parse_keeps_software_roles_and_joins_qualifications():
    postings = AmazonAdapter().parse("amazon", load_fixture("amazon_search.json"))
    assert [p.job_id for p in postings] == ["10502946"]
    first = postings[0]
    assert first.key == "amazon:amazon:10502946"
    assert first.company_name == "Amazon Development Center U.S., Inc."
    assert "Austin, Texas, USA" in first.location
    assert "consider candidates requiring sponsorship" in first.description_text
    assert "<p>" not in first.description_text
    # The two qualification fields arrive unheaded; the experience gate reads a
    # required list differently from a preferred one, so the labels must survive.
    assert "Basic Qualifications\n\nWe consider" in first.description_text
    assert "Preferred Qualifications\n\nPython." in first.description_text
    assert first.posted_at == datetime(2026, 8, 15, 16, 2, tzinfo=timezone.utc)
    assert first.url.endswith("/en/jobs/10502946/software-development-engineer-aws-opensearch")


def test_parse_skips_records_missing_an_id_or_title():
    assert AmazonAdapter().parse("amazon", {"jobs": [{"title": "Software Engineer"}]}) == []


@respx.mock
async def test_collect_paginates_and_skips_non_software(monkeypatch):
    from atspoll.adapters import amazon as amazon_mod
    monkeypatch.setattr(amazon_mod, "PAGE_SIZE", 1)
    monkeypatch.setattr(amazon_mod, "QUERIES", ("software engineer",))

    listing = load_fixture("amazon_search.json")
    page1 = {"hits": 2, "jobs": listing["jobs"][:1]}
    page2 = {"hits": 2, "jobs": listing["jobs"][1:]}
    route = respx.get(url__regex=r"https://www.amazon.jobs/en/search.json.*").mock(
        side_effect=[
            httpx.Response(200, json=page1),
            httpx.Response(200, json=page2),
        ])
    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await AmazonAdapter().collect("amazon", fetcher)
    assert outcome.error is None
    assert route.call_count == 2
    assert [p.job_id for p in outcome.postings] == ["10502946"]


@respx.mock
async def test_collect_marks_a_404_unresolved_without_retrying():
    route = respx.get(url__regex=r"https://www.amazon.jobs/en/search.json.*").mock(
        return_value=httpx.Response(404))
    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await AmazonAdapter().collect("amazon", fetcher)
    assert outcome.unresolved is True
    assert route.call_count == 1
    assert SEARCH.startswith("https://www.amazon.jobs")
