from datetime import datetime, timezone

import httpx
import respx

from atspoll.adapters.github import LISTS, GitHubAdapter
from atspoll.http import Fetcher
from conftest import load_fixture

SIMPLIFY = LISTS["simplify"]


def test_url():
    assert GitHubAdapter().url("simplify") == SIMPLIFY
    assert GitHubAdapter().url(" unknown ") == ""


def test_parse_keeps_active_apple_google_tesla_software_only():
    postings = GitHubAdapter().parse("simplify", load_fixture("github_listings.json"))
    assert [(p.company, p.job_id) for p in postings] == [
        ("google", "google-campus-1"),
        ("tesla", "tesla-ai"),
    ]
    first = postings[0]
    assert first.key == "github:google:google-campus-1"
    assert first.company_name == "Google"
    assert "Mountain View, CA" in first.location
    assert first.url.startswith("https://www.google.com/about/careers/")
    assert first.posted_at == datetime.fromtimestamp(1786406400, tz=timezone.utc)
    assert "no primary-source description" in first.description_text


def test_parse_skips_empty_payload():
    assert GitHubAdapter().parse("simplify", []) == []


@respx.mock
async def test_collect_uses_the_raw_github_json():
    respx.get(SIMPLIFY).mock(
        return_value=httpx.Response(200, json=load_fixture("github_listings.json")))
    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await GitHubAdapter().collect("simplify", fetcher)
    assert outcome.error is None
    assert [p.job_id for p in outcome.postings] == ["google-campus-1", "tesla-ai"]


@respx.mock
async def test_collect_marks_an_unknown_slug_unresolved():
    async with Fetcher(min_interval=0, jitter=0) as fetcher:
        outcome = await GitHubAdapter().collect("not-a-list", fetcher)
    assert outcome.unresolved is True
    assert outcome.error == "unknown github list"
