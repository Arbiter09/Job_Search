from datetime import datetime, timezone

import httpx
import respx

from atspoll.adapters.netflix import DETAIL, LIST, NetflixAdapter
from atspoll.http import Fetcher
from conftest import load_fixture

DETAIL_SWE = DETAIL.format(job_id="790317755516")
DETAIL_OPS = DETAIL.format(job_id="1")


def test_parse_keeps_software_roles():
    listing = load_fixture("netflix_list.json")
    listing["details"] = {"790317755516": load_fixture("netflix_detail.json")}
    postings = NetflixAdapter().parse("netflix", listing)
    assert [p.job_id for p in postings] == ["JR42055"]
    first = postings[0]
    assert first.key == "netflix:netflix:JR42055"
    assert first.location == "USA - Remote"
    assert "consider candidates requiring sponsorship" in first.description_text
    assert first.posted_at == datetime.fromtimestamp(1786406400, tz=timezone.utc)
    assert first.url.endswith("/careers/job/790317755516")


@respx.mock
async def test_collect_fetches_details_for_software_titles_only(monkeypatch):
    from atspoll.adapters import netflix as netflix_mod
    monkeypatch.setattr(netflix_mod, "PAGE_SIZE", 2)

    list_route = respx.get(url__regex=r"https://explore.jobs.netflix.net/api/apply/v2/jobs\?.*").mock(
        return_value=httpx.Response(200, json=load_fixture("netflix_list.json")))
    swe = respx.get(DETAIL_SWE).mock(
        return_value=httpx.Response(200, json=load_fixture("netflix_detail.json")))
    ops = respx.get(DETAIL_OPS).mock(return_value=httpx.Response(200, json={}))

    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await NetflixAdapter().collect("netflix", fetcher)

    assert outcome.error is None
    assert list_route.called
    assert swe.called
    assert not ops.called
    assert [p.job_id for p in outcome.postings] == ["JR42055"]
    assert LIST.startswith("https://explore.jobs.netflix.net")
