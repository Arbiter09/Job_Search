from fastapi.testclient import TestClient

from atspoll.adapters import available_sources, get_adapter
from atspoll.config import Config
from atspoll.models import Evidence
from atspoll.store import Store
from atspoll.web.server import CANONICAL_QS, TRACKER_QS, create_app
from conftest import make_posting


def test_registered_sources():
    assert set(available_sources()) == {
        "amazon", "ashby", "github", "greenhouse", "lever", "netflix", "workday",
    }
    for source in available_sources():
        assert get_adapter(source) is not None


def _app(tmp_path, config: Config, postings) -> TestClient:
    config.data["runtime"]["db_path"] = str(tmp_path / "ui.db")
    with Store(config.db_path) as store:
        run_id = store.start_run()
        store.upsert_postings(run_id, postings)
        store.finish_run(run_id, {})
    return TestClient(create_app(config))


def test_bare_slash_redirects_to_the_default_view(tmp_path, config):
    client = _app(tmp_path, config, [])
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert CANONICAL_QS in response.headers["location"]
    assert "verdict=YES" in response.headers["location"]
    assert "days=7" in response.headers["location"]


def test_default_view_is_yes_or_silent_tiers_1_to_3_last_7_days(tmp_path, config):
    client = _app(tmp_path, config, [
        make_posting(job_id="keep", title="Software Engineer I",
                     sponsorship_verdict="YES", early_career_tag="TIER_1_EXPLICIT",
                     days_old=1),
        make_posting(job_id="silent", title="Software Engineer",
                     sponsorship_verdict="SILENT", early_career_tag="TIER_3_UNTITLED",
                     days_old=2),
        make_posting(job_id="no", title="Software Engineer I",
                     sponsorship_verdict="NO", early_career_tag="TIER_1_EXPLICIT",
                     days_old=1),
        make_posting(job_id="stretch", title="Software Engineer II",
                     sponsorship_verdict="YES", early_career_tag="TIER_4_STRETCH",
                     days_old=1),
        make_posting(job_id="stale", title="Software Engineer I",
                     sponsorship_verdict="YES", early_career_tag="TIER_1_EXPLICIT",
                     days_old=20),
    ])
    html = client.get(f"/?{CANONICAL_QS}").text
    assert "Software Engineer I" in html
    assert "keep" in html
    assert "silent" in html
    assert "showing" in html
    assert 'name="verdict"' in html
    assert "greenhouse:acme:no" not in html
    assert "greenhouse:acme:stretch" not in html
    assert "greenhouse:acme:stale" not in html


def test_new_rows_are_flagged_and_evidence_is_already_in_the_page(tmp_path, config):
    posting = make_posting(
        job_id="ev",
        title="Associate Software Engineer",
        sponsorship_verdict="YES",
        early_career_tag="TIER_1_EXPLICIT",
        stated_yoe=1,
        grad_window="INSIDE",
        grad_window_text="Spring 2026",
        matched_evidence=[Evidence(
            kind="sponsorship_yes",
            pattern="sponsorship (is )?available",
            snippet="Visa sponsorship is available for this role.",
        )],
    )
    client = _app(tmp_path, config, [posting])
    html = client.get(f"/?{CANONICAL_QS}").text
    assert 'class="flag">NEW</span>' in html
    assert "Visa sponsorship is available for this role." in html
    assert "Spring 2026" in html
    assert "YOE 1" in html
    assert posting.url in html


def test_default_view_hides_non_us_unless_all_regions(tmp_path, config):
    client = _app(tmp_path, config, [
        make_posting(job_id="us", title="US Software Engineer I",
                     sponsorship_verdict="YES", early_career_tag="TIER_1_EXPLICIT",
                     region="US"),
        make_posting(job_id="london", title="London Software Engineer I",
                     sponsorship_verdict="YES", early_career_tag="TIER_1_EXPLICIT",
                     location="London, United Kingdom", region="NON_US"),
    ])
    html = client.get(f"/?{CANONICAL_QS}").text
    assert "US Software Engineer I" in html
    assert "London Software Engineer I" not in html
    shown = client.get(f"/?{CANONICAL_QS}&all_regions=1").text
    assert "London Software Engineer I" in shown


def test_status_and_dismiss_persist(tmp_path, config):
    client = _app(tmp_path, config, [
        make_posting(job_id="x", sponsorship_verdict="YES",
                     early_career_tag="TIER_1_EXPLICIT"),
    ])
    key = "greenhouse:acme:x"
    dismissed = client.post(f"/postings/{key}/dismiss", data={
        "next": f"/?{CANONICAL_QS}",
    }, follow_redirects=False)
    assert dismissed.status_code == 303

    with Store(config.db_path) as store:
        row = store.get(key)
        assert row["dismissed"] == 1

    hidden = client.get(f"/?{CANONICAL_QS}").text
    assert key not in hidden
    shown = client.get(f"/?{CANONICAL_QS}&dismissed=1").text
    assert key in shown


def test_applied_leaves_inbox_and_appears_on_tracker(tmp_path, config):
    client = _app(tmp_path, config, [
        make_posting(job_id="keep", title="Inbox Software Engineer I",
                     sponsorship_verdict="YES", early_career_tag="TIER_1_EXPLICIT"),
        make_posting(job_id="gone", title="Applied Software Engineer I",
                     sponsorship_verdict="YES", early_career_tag="TIER_1_EXPLICIT"),
    ])
    key = "greenhouse:acme:gone"
    status = client.post(f"/postings/{key}/status", data={
        "status": "applied", "next": f"/?{CANONICAL_QS}",
    }, follow_redirects=False)
    assert status.status_code == 303

    inbox = client.get(f"/?{CANONICAL_QS}").text
    assert "Inbox Software Engineer I" in inbox
    assert "Applied Software Engineer I" not in inbox

    tracker = client.get(f"/?{TRACKER_QS}").text
    assert "Applied Software Engineer I" in tracker
    assert "Inbox Software Engineer I" not in tracker
    assert ">Tracker" in tracker

    rejected = client.post(f"/postings/{key}/status", data={
        "status": "rejected", "next": f"/?{TRACKER_QS}",
    }, follow_redirects=False)
    assert rejected.status_code == 303
    still = client.get(f"/?{TRACKER_QS}").text
    assert "Applied Software Engineer I" in still


def test_tracker_keeps_jobs_that_left_the_board(tmp_path, config):
    config.data["runtime"]["db_path"] = str(tmp_path / "stale.db")
    posting = make_posting(
        job_id="stale", title="Stale Applied Engineer I",
        sponsorship_verdict="YES", early_career_tag="TIER_1_EXPLICIT",
        days_old=40,
    )
    key = "greenhouse:acme:stale"
    with Store(config.db_path) as store:
        run_id = store.start_run()
        store.upsert_postings(run_id, [posting])
        store.finish_run(run_id, {})
        store.set_status(key, "applied")
        gone = store.start_run()
        store.upsert_postings(gone, [])
        store.finish_run(gone, {})

    client = TestClient(create_app(config))
    inbox = client.get(f"/?{CANONICAL_QS}").text
    assert "Stale Applied Engineer I" not in inbox
    tracker = client.get(f"/?{TRACKER_QS}").text
    assert "Stale Applied Engineer I" in tracker


def test_tracker_path_redirects_to_canonical_tracker_view(tmp_path, config):
    client = _app(tmp_path, config, [])
    response = client.get("/tracker", follow_redirects=False)
    assert response.status_code == 302
    assert TRACKER_QS in response.headers["location"]
    assert "tab=tracker" in response.headers["location"]


def test_expanded_row_links_to_job_scoped_recruiter_searches(tmp_path, config):
    client = _app(tmp_path, config, [
        make_posting(
            job_id="x", title="Software Engineer I, Platform",
            location="San Francisco, CA",
            sponsorship_verdict="YES",
            early_career_tag="TIER_1_EXPLICIT",
            department="Engineering",
            company_name="Acme",
        ),
    ])
    html = client.get(f"/?{CANONICAL_QS}").text
    assert "Find recruiter" not in html
    assert "/postings/greenhouse:acme:x/contacts" not in html
    assert "LinkedIn recruiter" in html
    assert "Google (LinkedIn)" in html
    assert "linkedin.com/search/results/people" in html
    assert "titleFreeText=Recruiter" in html
    assert "site:linkedin.com/in" in html or "site%3Alinkedin.com" in html
    assert "San+Francisco" in html or "San Francisco" in html
    assert "Platform" in html
