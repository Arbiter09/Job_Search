from datetime import datetime, timezone

import httpx
import respx

from atspoll.adapters.workday import (
    WorkdayAdapter,
    is_software_title,
    parse_board,
)
from atspoll.http import Fetcher
from conftest import load_fixture

SLUG = "clearwateranalytics.wd1.myworkdayjobs.com/Clearwater_Analytics_Careers"
JOBS = ("https://clearwateranalytics.wd1.myworkdayjobs.com/wday/cxs/"
        "clearwateranalytics/Clearwater_Analytics_Careers/jobs")
DETAIL = ("https://clearwateranalytics.wd1.myworkdayjobs.com/wday/cxs/"
          "clearwateranalytics/Clearwater_Analytics_Careers/job/Office---Boise/"
          "Software-Development-Engineer_JR100508")
DETAIL_REMOTE = ("https://clearwateranalytics.wd1.myworkdayjobs.com/wday/cxs/"
                 "clearwateranalytics/Clearwater_Analytics_Careers/job/"
                 "USA---Remote/Software-Engineer-I_R20001")


def test_parse_board_accepts_host_and_site():
    board = parse_board(SLUG)
    assert board is not None
    assert board.tenant == "clearwateranalytics"
    assert board.cluster == "wd1"
    assert board.site == "Clearwater_Analytics_Careers"
    assert board.jobs_url == JOBS
    assert parse_board("https://" + SLUG).tenant == "clearwateranalytics"
    assert parse_board("factset.wd108.myworkdayjobs.com/FactSetCareers").cluster == "wd108"
    assert parse_board("workiva.wd503.myworkdayjobs.com/careers").site == "careers"
    assert parse_board("not-workday") is None


def test_url():
    assert WorkdayAdapter().url(SLUG) == JOBS
    assert WorkdayAdapter().url(" garbage ") == ""


def test_software_title_prefilter():
    assert is_software_title("Software Development Engineer")
    assert is_software_title("New Grad SDE")
    assert is_software_title("Machine Learning Engineer")
    assert not is_software_title("Implementations Team Lead")
    assert not is_software_title("GE Vernova Early Career Project Engineer")
    assert not is_software_title("Field Service Technician")


def test_parse_keeps_software_roles_and_uses_start_date():
    listing = load_fixture("workday_list.json")
    listing["details"] = {
        listing["jobPostings"][0]["externalPath"]: load_fixture("workday_detail.json"),
    }
    postings = WorkdayAdapter().parse(SLUG, listing)
    assert [p.job_id for p in postings] == ["JR100508", "R20001"]
    first = postings[0]
    assert first.key == "workday:clearwateranalytics:JR100508"
    assert first.company_name == "Clearwater Analytics"
    assert first.location == "Office - Boise, United States"
    assert "consider candidates requiring sponsorship" in first.description_text
    assert "<p>" not in first.description_text
    assert first.posted_at == datetime(2026, 8, 14, tzinfo=timezone.utc)
    assert first.posted_at_field == "startDate"
    assert first.url.endswith("Software-Development-Engineer_JR100508")


def test_parse_skips_records_missing_an_id_or_title():
    payload = {"jobPostings": [{"title": "Software Engineer"}, {"bulletFields": ["R1"]}]}
    assert WorkdayAdapter().parse(SLUG, payload) == []


@respx.mock
async def test_collect_paginates_then_fetches_software_details_only(monkeypatch):
    from atspoll.adapters import workday as workday_mod
    monkeypatch.setattr(workday_mod, "PAGE_SIZE", 2)

    listing = load_fixture("workday_list.json")
    page1 = {"total": 3, "jobPostings": listing["jobPostings"][:2]}
    page2 = {"total": 3, "jobPostings": listing["jobPostings"][2:]}
    jobs_route = respx.post(JOBS).mock(side_effect=[
        httpx.Response(200, json=page1),
        httpx.Response(200, json=page2),
    ])
    detail_sde = respx.get(DETAIL).mock(
        return_value=httpx.Response(200, json=load_fixture("workday_detail.json")))
    detail_remote = respx.get(DETAIL_REMOTE).mock(
        return_value=httpx.Response(200, json={
            "jobPostingInfo": {
                "title": "Software Engineer I",
                "jobDescription": "<p>Write Python.</p>",
                "location": "USA - Remote",
                "startDate": "2026-08-15",
                "jobReqId": "R20001",
                "externalUrl": "https://example.test/R20001",
            },
            "hiringOrganization": {"name": "Clearwater Analytics"},
        }))
    lead_path = listing["jobPostings"][1]["externalPath"]
    lead_url = ("https://clearwateranalytics.wd1.myworkdayjobs.com/wday/cxs/"
                f"clearwateranalytics/Clearwater_Analytics_Careers{lead_path}")
    lead_route = respx.get(lead_url).mock(return_value=httpx.Response(200, json={}))

    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await WorkdayAdapter().collect(SLUG, fetcher)

    assert outcome.error is None
    assert jobs_route.call_count == 2
    assert detail_sde.called and detail_remote.called
    assert not lead_route.called
    assert [p.job_id for p in outcome.postings] == ["JR100508", "R20001"]
    assert outcome.postings[0].company_name == "Clearwater Analytics"


@respx.mock
async def test_pagination_survives_a_tenant_that_reports_total_only_once(monkeypatch):
    # Several tenants (Morningstar among them) send the real total on page 1 and
    # 0 on every page after. Trusting the later value stopped the board at one
    # page and silently capped large Workday boards.
    from atspoll.adapters import workday as workday_mod
    monkeypatch.setattr(workday_mod, "PAGE_SIZE", 2)

    listing = load_fixture("workday_list.json")
    page1 = {"total": 3, "jobPostings": listing["jobPostings"][:2]}
    page2 = {"total": 0, "jobPostings": listing["jobPostings"][2:]}
    jobs_route = respx.post(JOBS).mock(side_effect=[
        httpx.Response(200, json=page1),
        httpx.Response(200, json=page2),
    ])
    respx.get(DETAIL).mock(
        return_value=httpx.Response(200, json=load_fixture("workday_detail.json")))
    respx.get(DETAIL_REMOTE).mock(return_value=httpx.Response(200, json={
        "jobPostingInfo": {
            "title": "Software Engineer I",
            "jobDescription": "<p>Write Python.</p>",
            "location": "USA - Remote",
            "startDate": "2026-08-15",
            "jobReqId": "R20001",
            "externalUrl": "https://example.test/R20001",
        },
    }))
    lead_path = listing["jobPostings"][1]["externalPath"]
    lead_url = ("https://clearwateranalytics.wd1.myworkdayjobs.com/wday/cxs/"
                f"clearwateranalytics/Clearwater_Analytics_Careers{lead_path}")
    respx.get(lead_url).mock(return_value=httpx.Response(200, json={}))

    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await WorkdayAdapter().collect(SLUG, fetcher)

    assert jobs_route.call_count == 2
    assert outcome.raw_count == 3
    assert [p.job_id for p in outcome.postings] == ["JR100508", "R20001"]


@respx.mock
async def test_collect_marks_a_404_slug_unresolved_without_retrying():
    route = respx.post(JOBS).mock(return_value=httpx.Response(404))
    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await WorkdayAdapter().collect(SLUG, fetcher)
    assert outcome.unresolved is True
    assert outcome.postings == []
    assert route.call_count == 1


@respx.mock
async def test_collect_marks_a_malformed_slug_unresolved():
    async with Fetcher(min_interval=0, jitter=0) as fetcher:
        outcome = await WorkdayAdapter().collect("not-a-workday-board", fetcher)
    assert outcome.unresolved is True
    assert outcome.error == "malformed workday slug"
