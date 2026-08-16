from datetime import datetime, timezone

import httpx
import respx

from atspoll.adapters.lever import LeverAdapter
from atspoll.http import Fetcher
from conftest import load_fixture

BOARD = "https://api.lever.co/v0/postings/acmelever?mode=json"


def test_url():
    assert LeverAdapter().url("acmelever") == BOARD
    assert LeverAdapter().url(" acmelever/ ") == BOARD


def test_parse_concatenates_description_lists_and_additional():
    postings = LeverAdapter().parse("acmelever", load_fixture("lever_board.json"))
    assert [p.job_id for p in postings] == [
        "ac978161-6f46-4f6b-ad9e-a258e642751c",
        "bb111111-2222-3333-4444-555555555555",
    ]
    first = postings[0]
    assert first.key == "lever:acmelever:ac978161-6f46-4f6b-ad9e-a258e642751c"
    assert first.title == "Software Engineer I"
    assert first.department == "Engineering"
    assert "New York, New York" in first.location
    assert "London, United Kingdom" in first.location
    # All three text fields must be present: the sponsorship clause lives in
    # additional, the years requirement in lists[].content.
    assert "We build the platform" in first.description_text
    assert "0-2 years of professional experience" in first.description_text
    assert "not able to offer sponsorship" in first.description_text
    assert "<div>" not in first.description_text
    assert "<li>" not in first.description_text
    assert first.posted_at == datetime(2024, 8, 15, 0, 0, tzinfo=timezone.utc)
    assert first.posted_at_field == "createdAt"
    assert first.url.endswith(first.job_id)


def test_created_at_is_epoch_milliseconds():
    postings = LeverAdapter().parse("acmelever", load_fixture("lever_board.json"))
    second = postings[1]
    assert second.posted_at_field == "createdAt"
    assert second.posted_at == datetime(2024, 3, 25, 21, 50, 16, 463000,
                                        tzinfo=timezone.utc)


def test_parse_accepts_a_wrapped_payload():
    inner = load_fixture("lever_board.json")
    wrapped = LeverAdapter().parse("acmelever", {"data": inner})
    assert len(wrapped) == 2


def test_parse_skips_records_missing_an_id_or_title():
    assert LeverAdapter().parse("acmelever", [{"id": "x"}, {"text": "Ghost"}]) == []


@respx.mock
async def test_collect_marks_a_404_slug_unresolved_without_retrying():
    route = respx.get(BOARD).mock(return_value=httpx.Response(404))
    async with Fetcher(min_interval=0, jitter=0, backoff=[0, 0]) as fetcher:
        outcome = await LeverAdapter().collect("acmelever", fetcher)
    assert outcome.unresolved is True
    assert outcome.postings == []
    assert route.call_count == 1
