"""Graduation-window parsing against a May 2026 graduation date."""

import pytest

from atspoll.classify import classify_grad_window, make_classifier
from atspoll.models import GradWindow
from conftest import make_posting


@pytest.fixture
def settings(config):
    return config.section("graduation")


def window(text, config):
    return classify_grad_window(text, config.graduation_date,
                                config.section("graduation"))[0]


@pytest.mark.parametrize("text", [
    "Candidates must be graduating in Spring 2026.",
    "This role is open to graduates completing a degree in May 2026.",
    "Open to the class of 2026.",
    "You will graduate between December 2025 and June 2026.",
    "Must complete your degree by May 2027.",
    "Graduating December 2025 through Summer 2026.",
    "Degree completion required in Winter 2026 or Spring 2026.",
])
def test_windows_that_contain_may_2026(text, config):
    assert window(text, config) == GradWindow.INSIDE


@pytest.mark.parametrize("text", [
    "Candidates must be graduating in Fall 2026.",
    "This program is for students graduating in Spring 2027.",
    "Open to the class of 2025.",
    "You must graduate between December 2026 and Summer 2027.",
    "Degree completion expected December 2027.",
])
def test_windows_that_exclude_may_2026(text, config):
    assert window(text, config) == GradWindow.OUTSIDE


@pytest.mark.parametrize("text", [
    "",
    "We are hiring a software engineer to join the platform team.",
    "A BS in Computer Science or equivalent practical experience is required.",
    "Acme was founded in 2015 and now serves millions of customers.",
])
def test_no_cohort_language_is_none_stated(text, config):
    assert window(text, config) == GradWindow.NONE_STATED


def test_a_bare_year_needs_cohort_wording_nearby(config):
    # A stray year in a company blurb is not a graduation window.
    far = "Acme was founded in 2026. " + "Filler sentence. " * 20 + \
          "A degree in Computer Science is required."
    assert window(far, config) == GradWindow.NONE_STATED


def test_an_illustrative_date_is_not_a_restriction(config):
    # Real MongoDB phrasing. "including Summer 2026" names an example cohort, and
    # reading it as a boundary would exclude a May graduate from a posting that
    # never restricted anyone.
    text = ("Recent graduates (including Summer 2026) or professionals with up "
            "to 18 months of experience.")
    assert window(text, config) == GradWindow.NONE_STATED


def test_a_matching_window_wins_over_an_earlier_non_matching_one(config):
    text = ("We hire graduates from Fall 2025 as well as those graduating in "
            "Spring 2026.")
    assert window(text, config) == GradWindow.INSIDE


def test_seasonal_pairs_share_their_year(config):
    assert window("Graduating Spring/Summer 2026.", config) == GradWindow.INSIDE
    assert window("Graduating Spring/Summer 2027.", config) == GradWindow.OUTSIDE


def test_the_matched_text_is_reported_for_reading(config):
    _, matched, evidence = classify_grad_window(
        "Applicants must be graduating between December 2025 and June 2026 to "
        "be eligible.", config.graduation_date, config.section("graduation"))
    assert matched == "December 2025 and June 2026"
    assert "graduating between" in evidence[0].snippet


def test_outside_postings_are_classified_not_dropped(config):
    posting = make_classifier(config)(make_posting(
        title="Software Engineer I",
        body="This new grad role is open to candidates graduating in Fall 2027."))
    assert posting is not None, "cohort mismatch sorts down, it does not drop"
    assert posting.grad_window == GradWindow.OUTSIDE
    assert posting.grad_window_text == "Fall 2027"
