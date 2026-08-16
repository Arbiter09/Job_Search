from datetime import datetime, timedelta, timezone

from conftest import make_posting

from atspoll.models import AppStatus


def _run(store, postings):
    run_id = store.start_run()
    new_keys = store.upsert_postings(run_id, postings)
    store.finish_run(run_id, {})
    return run_id, new_keys


def test_a_posting_seen_twice_stays_new_inside_the_window(store):
    posting = make_posting(job_id="42")

    _, first = _run(store, [posting])
    assert first == ["greenhouse:acme:42"]

    _, second = _run(store, [posting])
    assert second == []

    rows = store.query(days=None)
    assert len(rows) == 1
    assert rows[0]["is_new"] == 1


def test_new_flag_uses_first_seen_at_not_the_latest_run(store):
    _run(store, [make_posting(job_id="1")])
    _run(store, [make_posting(job_id="1"), make_posting(job_id="2")])
    stale = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat(
        timespec="seconds")
    store.conn.execute(
        "UPDATE postings SET first_seen_at = ? WHERE job_id = '1'", (stale,))

    rows = {r["job_id"]: r["is_new"] for r in store.query(days=None)}
    assert rows == {"1": 0, "2": 1}
    assert [r["job_id"] for r in store.query(days=None, only_new=True)] == ["2"]


def test_repolling_refreshes_api_fields_but_never_triage_state(store):
    _run(store, [make_posting(job_id="7", title="Software Engineer I")])
    store.set_status("greenhouse:acme:7", AppStatus.APPLIED)
    store.set_dismissed("greenhouse:acme:7", True)

    _run(store, [make_posting(job_id="7", title="Software Engineer I, Platform")])

    row = store.get("greenhouse:acme:7")
    assert row["title"] == "Software Engineer I, Platform"
    assert row["status"] == str(AppStatus.APPLIED)
    assert row["applied_at"] is not None
    assert row["dismissed"] == 1


def test_applied_at_is_set_once_and_not_bumped_by_later_transitions(store):
    _run(store, [make_posting(job_id="9")])
    store.set_status("greenhouse:acme:9", AppStatus.APPLIED)
    first_applied = store.get("greenhouse:acme:9")["applied_at"]

    store.set_status("greenhouse:acme:9", AppStatus.SCREENING)
    store.set_status("greenhouse:acme:9", AppStatus.APPLIED)

    assert store.get("greenhouse:acme:9")["applied_at"] == first_applied


def test_a_posting_absent_from_the_latest_run_drops_out_of_the_live_view(store):
    _run(store, [make_posting(job_id="1"), make_posting(job_id="2")])
    _run(store, [make_posting(job_id="1")])

    assert [r["job_id"] for r in store.query(days=None)] == ["1"]
    assert len(store.query(days=None, live_only=False)) == 2


def test_dismissed_postings_are_hidden_unless_asked_for(store):
    _run(store, [make_posting(job_id="1")])
    store.set_dismissed("greenhouse:acme:1")

    assert store.query(days=None) == []
    assert len(store.query(days=None, include_dismissed=True)) == 1


def test_days_filter_uses_posted_at_not_first_seen(store):
    _run(store, [make_posting(job_id="fresh", days_old=2),
                 make_posting(job_id="stale", days_old=40)])

    assert [r["job_id"] for r in store.query(days=14)] == ["fresh"]
    assert len(store.query(days=90)) == 2


def test_default_sort_leads_with_recency_then_sponsorship(store):
    _run(store, [
        make_posting(job_id="old_yes", days_old=9, sponsorship_verdict="YES"),
        make_posting(job_id="new_silent", days_old=1, sponsorship_verdict="SILENT"),
        make_posting(job_id="new_yes", days_old=2, sponsorship_verdict="YES"),
        make_posting(job_id="outside", days_old=0, sponsorship_verdict="YES",
                     grad_window="OUTSIDE"),
    ])

    order = [r["job_id"] for r in store.query(days=None)]
    assert order == ["new_silent", "new_yes", "old_yes", "outside"]


def test_yoe_conflict_sinks_below_clean_rows(store):
    _run(store, [
        make_posting(job_id="conflict", days_old=0, yoe_conflict=True,
                     stated_yoe=5),
        make_posting(job_id="clean", days_old=3),
    ])
    assert [r["job_id"] for r in store.query(days=None)] == ["clean", "conflict"]


def test_summary_counts_live_new_and_recent_applications(store):
    _run(store, [make_posting(job_id="1", sponsorship_verdict="YES"),
                 make_posting(job_id="2", sponsorship_verdict="SILENT")])
    store.set_status("greenhouse:acme:1", AppStatus.APPLIED)

    summary = store.summary()
    assert summary["total_live"] == 2
    assert summary["new_since_last_run"] == 2
    assert summary["new_in_window"] == 2
    assert summary["new_today"] == 2
    assert summary["by_verdict"] == {"YES": 1, "SILENT": 1}
    assert summary["applied_last_days"] == 1
    assert summary["by_status"]["applied"] == 1
    assert summary["tracked"] == 1


def test_applied_sort_puts_recent_applications_first(store):
    _run(store, [
        make_posting(job_id="older", days_old=1),
        make_posting(job_id="newer", days_old=2),
    ])
    store.set_status("greenhouse:acme:older", AppStatus.APPLIED)
    store.conn.execute(
        "UPDATE postings SET applied_at = ? WHERE job_id = 'older'",
        ((datetime.now(timezone.utc) - timedelta(days=3)).isoformat(),),
    )
    store.set_status("greenhouse:acme:newer", AppStatus.APPLIED)
    order = [r["job_id"] for r in store.query(days=None, sort="applied")]
    assert order == ["newer", "older"]


def test_unresolved_slugs_are_recorded_per_run(store):
    run_id = store.start_run()
    store.record_unresolved(run_id, "greenhouse", "confluent", "404")
    store.finish_run(run_id, {})

    rows = store.unresolved_for_run(run_id)
    assert [(r["source"], r["slug"]) for r in rows] == [("greenhouse", "confluent")]


def test_lookup_names_survive_a_repoll_that_has_none(store):
    _run(store, [make_posting(job_id="7")])
    store.set_contacts("greenhouse:acme:7", "Ada Lovelace", "Grace Hopper")

    _run(store, [make_posting(job_id="7", title="Software Engineer I, Platform")])

    row = store.get("greenhouse:acme:7")
    assert row["title"] == "Software Engineer I, Platform"
    assert row["recruiter"] == "Ada Lovelace"
    assert row["hiring_manager"] == "Grace Hopper"
    assert row["contacts_checked_at"]
