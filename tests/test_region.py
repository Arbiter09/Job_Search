"""US-only location filter."""

import pytest

from atspoll.classify import classify_region, make_classifier
from atspoll.models import Region, Tier
from conftest import make_posting


@pytest.fixture
def patterns(config):
    return config.region_patterns


@pytest.mark.parametrize("location", [
    "San Francisco, California, United States",
    "San Francisco, CA",
    "New York, NY",
    "Remote - US",
    "Remote (US)",
    "United States",
    "Austin, Texas",
    "Seattle, WA",
    "Anywhere in the US",
    "US-Remote",
    "Hawthorne, CA",
    "San Francisco, New York, Remote",
    "Albuquerque, New Mexico",
    "Atlanta, Georgia",
    "Boise, ID",
    "Wilmington, DE",
    "Europe, Canada, New York, Remote",
    "New York, New York, London, United Kingdom",
])
def test_us_locations(location, patterns):
    assert classify_region(location, patterns) == Region.US


@pytest.mark.parametrize("location", [
    "London, United Kingdom",
    "Toronto, Canada",
    "Remote (Canada)",
    "Berlin, Germany",
    "Bangalore, India",
    "Dublin, Ireland",
    "Singapore",
    "EMEA",
    "Remote - UK",
    "Prague",
    "Kraków",
    "Malmö",
    "Greece",
    "Remote (North America)",
    "Zürich, CH",
    "Korea, Remote",
])
def test_non_us_locations(location, patterns):
    assert classify_region(location, patterns) == Region.NON_US


@pytest.mark.parametrize("location", [
    "",
    "Unspecified",
    "Remote",
    "Hybrid",
    "Multiple locations",
])
def test_unspecified_and_bare_remote_are_kept_as_unknown(location, patterns):
    assert classify_region(location, patterns) == Region.UNKNOWN


def test_london_only_posting_is_dropped(config):
    classify = make_classifier(config)
    posting = classify(make_posting(
        title="Software Engineer I",
        location="London, United Kingdom",
        body="Visa sponsorship is available for this role.",
    ))
    assert posting is None


def test_prague_is_dropped(config):
    classify = make_classifier(config)
    assert classify(make_posting(
        title="DevOps Engineer", location="Prague",
        body="We build the platform.",
    )) is None


def test_mixed_list_with_a_us_city_is_kept(config):
    classify = make_classifier(config)
    posting = classify(make_posting(
        title="Software Engineer I",
        location="Europe, Canada, New York, Remote",
        body="We build the platform.",
    ))
    assert posting is not None
    assert posting.region == Region.US


def test_us_remote_posting_is_kept(config):
    classify = make_classifier(config)
    posting = classify(make_posting(
        title="Software Engineer I",
        location="Remote - United States",
        body="We build the platform.",
    ))
    assert posting is not None
    assert posting.early_career_tag == Tier.TIER_1_EXPLICIT
    assert posting.region == Region.US
