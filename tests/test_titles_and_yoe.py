"""Title tiering and the experience gate that sits on tiers 3 and 4."""

import pytest

from atspoll.classify import extract_stated_yoe, make_classifier, tag_title
from atspoll.models import Tier
from conftest import make_posting


@pytest.fixture
def patterns(config):
    return config.title_patterns


def tier(title, patterns):
    return tag_title(title, patterns)[0]


# -- roman numerals and the I / II / III boundary -------------------------

def test_the_roman_numeral_ladder(patterns):
    assert tier("Software Engineer I", patterns) == Tier.TIER_1_EXPLICIT
    assert tier("Software Engineer II", patterns) == Tier.TIER_4_STRETCH
    assert tier("Software Engineer III", patterns) == Tier.NOT_EARLY_CAREER
    assert tier("Software Engineer IV", patterns) == Tier.NOT_EARLY_CAREER


def test_roman_numerals_match_as_standalone_tokens_only(patterns):
    # The exclusion must fire on "III" without catching words that contain it.
    assert tier("Software Engineer, Division Platform", patterns) == Tier.TIER_3_UNTITLED
    assert tier("Software Engineer III, Division Platform", patterns) == Tier.NOT_EARLY_CAREER


@pytest.mark.parametrize("title", [
    "Senior Software Engineer",
    "Sr. Software Engineer",
    "Staff Software Engineer",
    "Principal Engineer",
    "Lead Software Engineer",
    "Engineering Manager",
    "Director of Engineering",
    "Head of Platform",
    "Software Architect",
    "Distinguished Engineer",
    "Technical Fellow",
])
def test_seniority_is_excluded(title, patterns):
    assert tier(title, patterns) == Tier.NOT_EARLY_CAREER


@pytest.mark.parametrize("title", [
    "Software Engineer Intern",
    "Summer 2027 Internship - Backend",
    "Software Engineering Co-Op",
    "Engineering Apprentice",
    "Apprenticeship Program - Software",
    "Working Student Software Engineering",
])
def test_internships_and_apprenticeships_are_excluded(title, patterns):
    # Apprenticeships almost universally exclude sponsorship and often bar
    # applicants who already hold a degree, so they are a dead end, not a stretch.
    assert tier(title, patterns) == Tier.NOT_EARLY_CAREER


@pytest.mark.parametrize("title", [
    "Contract Software Engineer",
    "Software Developer (Contractor)",
    "Temp Software Engineer",
    "Part-Time Software Engineer",
])
def test_non_permanent_roles_are_excluded(title, patterns):
    assert tier(title, patterns) == Tier.NOT_EARLY_CAREER


def test_exclusions_beat_tier_matches(patterns):
    assert tier("Senior Associate Software Engineer", patterns) == Tier.NOT_EARLY_CAREER
    assert tier("New Grad Internship", patterns) == Tier.NOT_EARLY_CAREER


# -- the tiers ------------------------------------------------------------

@pytest.mark.parametrize("title", [
    "Software Engineer 1",
    "Associate Software Engineer",
    "Junior Software Engineer",
    "Jr. Software Engineer",
    "Entry Level Software Engineer",
    "Graduate Software Engineer",
    "Software Engineer, New Grad",
    "University Graduate - Software Engineer",
    "Campus Hire, Backend",
    "Early Career Software Engineer",
    "Technology Development Program",
    "Engineering Development Program 2027",
])
def test_tier_1_explicit(title, patterns):
    assert tier(title, patterns) == Tier.TIER_1_EXPLICIT


@pytest.mark.parametrize("title", [
    "Data Engineer I",
    "Associate Data Engineer",
    "Implementation Engineer",
    "Forward Deployed Engineer",
    "Member of Technical Staff",
    "Associate Solutions Engineer",
    "Analytics Engineer I",
    "Site Reliability Engineer I",
    "Associate Engineer, Infrastructure",
    "Founding Engineer",
    "Founding Software Engineer",
    "Founding Backend Engineer",
    "0-1 Engineer",
])
def test_tier_2_adjacent(title, patterns):
    assert tier(title, patterns) == Tier.TIER_2_ADJACENT


@pytest.mark.parametrize("title", [
    "Software Engineer",
    "Backend Engineer",
    "Data Engineer",
    "Software Engineer, Payments",
    "Full Stack Engineer (Remote)",
])
def test_tier_3_is_a_bare_title_with_no_seniority_marker(title, patterns):
    assert tier(title, patterns) == Tier.TIER_3_UNTITLED


@pytest.mark.parametrize("title", [
    "Software Engineer II",
    "Software Engineer 2",
    "Data Engineer II",
    "Machine Learning Engineer II",
    "Technical Consultant II",
    "Member of Technical Staff II",
])
def test_tier_4_stretch_is_kept_not_dropped(title, patterns):
    assert tier(title, patterns) == Tier.TIER_4_STRETCH


def test_unrelated_roles_are_not_early_career(patterns):
    for title in ("Account Executive", "Recruiting Coordinator",
                  "Product Designer", "Customer Success Manager"):
        assert tier(title, patterns) == Tier.NOT_EARLY_CAREER


@pytest.mark.parametrize("title", [
    "Inbound Sales Development Representative - New Grad",
    "Technical Support Engineer I - Mexico",
    "Sales Engineer II, SE Desk - Midwest",
    "Technical Escalations Engineer 2",
    "Associate Technical Services Engineer II",
    "Deployment Strategist, New Grad",
])
def test_non_software_functions_are_excluded_despite_a_tier_keyword(title, patterns):
    # All of these came back from a real run: they match on "new grad" or on the
    # broad "engineer i"/"engineer 2" patterns while never touching code.
    assert tier(title, patterns) == Tier.NOT_EARLY_CAREER


@pytest.mark.parametrize("title", [
    "Solutions Engineer I",
    "Implementation Engineer",
    "Forward Deployed Engineer",
    "Associate Technical Consultant",
])
def test_customer_facing_engineering_survives_the_function_filter(title, patterns):
    # The tier 2 edge depends on these, so the non-software filter must not eat them.
    assert tier(title, patterns) == Tier.TIER_2_ADJACENT


# -- years of experience --------------------------------------------------

def yoe(text, config):
    return extract_stated_yoe(text, config.yoe_pattern,
                              config.section("years_of_experience"))[0]


def test_a_preferred_section_does_not_raise_the_required_bar(config):
    body = (
        "Requirements:\n- BS in Computer Science\n"
        "- 2 years of professional experience building web services\n"
        "Preferred qualifications:\n"
        "- 5 years of experience with distributed systems\n"
    )
    assert yoe(body, config) == 2


def test_a_required_list_is_conjunctive_so_its_highest_bullet_is_the_bar(config):
    # Amazon's Basic Qualifications, near verbatim. Every bullet is required, so
    # the one-year floor is not the bar the three-year bullet sets.
    body = (
        "Basic Qualifications\n\n"
        "- 3+ years of non-internship professional software development "
        "experience\n\n"
        "- 2+ years of non-internship design or architecture of new and "
        "existing systems experience\n\n"
        "- 1+ years of Object Oriented Design experience\n\n"
        "- Bachelor's degree in computer science or equivalent\n\n"
        "Preferred Qualifications\n\n"
        "- 1+ years of experience with AWS\n"
    )
    assert yoe(body, config) == 3


def test_alternatives_inside_one_bullet_keep_the_lowest_figure(config):
    # A degree ladder is a choice, not a conjunction: the master's route is open.
    body = (
        "Minimum Qualifications\n"
        "- BS and 5 years of professional experience, or MS and 2 years of "
        "professional experience\n"
    )
    assert yoe(body, config) == 2


def test_a_degree_equivalency_is_not_a_bar_on_a_degree_holder(config):
    # SpaceX's house style. The four years replace the degree; the bullet under
    # it is the only thing asked of someone who has one, and the equivalency
    # clause must not silence it either.
    body = (
        "BASIC QUALIFICATIONS:\n\n"
        "- Bachelor's degree in computer science; OR 4+ years of professional "
        "experience building software in lieu of a degree\n\n"
        "- 1+ years of experience in full stack development\n"
    )
    assert yoe(body, config) == 1


def test_a_figure_only_a_nice_to_have_asks_for_is_not_a_bar(config):
    body = (
        "NICE TO HAVES:\n\n"
        "- 10+ years shipping production software\n\n"
        "- You're proficient with React and TypeScript\n"
    )
    assert yoe(body, config) is None


def test_a_bar_stated_without_the_word_experience_is_read(config):
    # Snorkel's Platform req: the gate missed this entirely while "5+ years"
    # sat under a heading with no "experience" anywhere near it.
    body = (
        "What You'll Bring\n\n"
        "- 5+ years building platform infrastructure, backend services, or "
        "data systems in production\n\n"
        "- Strong proficiency in Python\n"
    )
    assert yoe(body, config) == 5


@pytest.mark.parametrize("text,expected", [
    ("3+ years working on distributed systems", 3),
    ("4 years of software development", 4),
    ("2+ years as a backend engineer", 2),
])
def test_bars_phrased_as_an_activity_rather_than_experience(text, expected, config):
    assert yoe(text, config) == expected


@pytest.mark.parametrize("text", [
    # The activity has to follow the figure directly, or every company blurb
    # that mentions how long it has been shipping becomes a requirement.
    "For 10 years, we have been building tools for developers.",
    "Must be 18 years of age or older",
])
def test_prose_that_merely_mentions_years_is_not_a_bar(text, config):
    assert yoe(text, config) is None


@pytest.mark.parametrize("text,expected", [
    ("4+ years of professional experience", 4),
    ("1-2 years of industry experience", 1),
    ("2 to 4 years of experience", 2),
    ("0-2 years of professional experience", 0),
    ("10+ years of experience", 10),
    ("Minimum 3 years experience required", 3),
])
def test_yoe_extraction_forms(text, expected, config):
    assert yoe(text, config) == expected


@pytest.mark.parametrize("text", [
    "",
    "We are hiring engineers to build the platform.",
    "Founded 5 years ago, Acme now serves millions of users.",
    "You will graduate in 2026 with a degree in Computer Science.",
])
def test_yoe_is_none_without_an_experience_requirement(text, config):
    assert yoe(text, config) is None


def test_yoe_ignores_implausible_figures(config):
    assert yoe("Our team has 45 years of combined experience", config) is None


def test_yoe_does_not_take_digits_out_of_a_longer_number(config):
    assert yoe("Since 2026 years of experience have been tracked", config) is None


def test_yoe_ignores_company_history_and_other_peoples_tenure(config):
    assert yoe(
        "The first of its kind in the tech industry, Palantir's PCL team was "
        "formed 15+ years ago as a rejection of the prevailing approach.",
        config) is None
    assert yoe(
        "You will work alongside engineers with 10+ years of experience.",
        config) is None


# -- the gate -------------------------------------------------------------

def classify_body(config, title, body):
    return make_classifier(config)(make_posting(title=title, body=body))


def test_tier_4_with_four_years_required_is_dropped(config):
    assert classify_body(config, "Software Engineer II",
                         "4+ years of professional experience required.") is None


def test_tier_4_with_one_to_two_years_is_kept_with_yoe_recorded(config):
    posting = classify_body(config, "Software Engineer II",
                            "1-2 years of professional experience.")
    assert posting is not None
    assert posting.early_career_tag == Tier.TIER_4_STRETCH
    assert posting.stated_yoe == 1


def test_tier_4_with_no_stated_experience_is_kept(config):
    # An unstated bar is not a high one, and this is the judgement call the tool
    # is supposed to hand back rather than make.
    posting = classify_body(config, "Software Engineer II",
                            "You will build and operate our data platform.")
    assert posting is not None
    assert posting.early_career_tag == Tier.TIER_4_STRETCH
    assert posting.stated_yoe is None


def test_tier_3_with_three_years_required_is_dropped(config):
    assert classify_body(config, "Software Engineer",
                         "3+ years of industry experience.") is None


def test_tier_3_whose_required_list_starts_at_three_years_is_dropped(config):
    body = (
        "Basic Qualifications\n\n"
        "- 3+ years of non-internship professional software development "
        "experience\n\n"
        "- 1+ years of Object Oriented Design experience\n"
    )
    assert classify_body(config, "Software Engineer, S3 Discovery", body) is None


def test_tier_3_whose_bar_omits_the_word_experience_is_dropped(config):
    body = ("What You'll Bring\n\n"
            "- 5+ years building platform infrastructure, backend services, or "
            "data systems in production\n")
    assert classify_body(config, "Software Engineer - Platform", body) is None


def test_a_new_grad_req_with_an_age_floor_is_not_flagged(config):
    posting = classify_body(
        config, "Software Development Engineer, Early Career - 2026",
        "Basic Qualifications\n\n- Must be 18 years of age or older\n")
    assert posting is not None
    assert posting.stated_yoe is None
    assert posting.yoe_conflict is False


def test_tier_3_with_two_years_is_kept(config):
    posting = classify_body(config, "Software Engineer",
                            "2 years of professional experience.")
    assert posting is not None
    assert posting.stated_yoe == 2


def test_tier_1_with_three_years_required_is_kept_and_demoted(config):
    posting = classify_body(
        config, "Software Engineer I",
        "3+ years experience Nice to have - Experience with React.",
    )
    assert posting is not None
    assert posting.early_career_tag == Tier.TIER_1_EXPLICIT
    assert posting.stated_yoe == 3
    assert posting.yoe_conflict is True


def test_new_grad_title_that_mentions_veterans_in_passing_is_kept(config):
    posting = classify_body(
        config, "Associate Software Engineer",
        "You will work alongside engineers with 10+ years of experience.")
    assert posting is not None
    assert posting.early_career_tag == Tier.TIER_1_EXPLICIT
    assert posting.stated_yoe is None
    assert posting.yoe_conflict is False


def test_a_dropped_posting_returns_none_rather_than_a_tagged_record(config):
    assert classify_body(config, "Senior Software Engineer", "") is None


def test_tier_2_with_seven_years_required_is_kept_and_demoted(config):
    posting = classify_body(
        config, "Forward Deployed Engineer",
        "7+ years of professional experience with distributed systems.",
    )
    assert posting is not None
    assert posting.early_career_tag == Tier.TIER_2_ADJACENT
    assert posting.stated_yoe == 7
    assert posting.yoe_conflict is True


def test_founding_engineer_stays_visible_when_the_req_asks_for_three_years(config):
    posting = classify_body(
        config, "Founding Engineer",
        "3+ years of professional experience building production systems.",
    )
    assert posting is not None
    assert posting.early_career_tag == Tier.TIER_2_ADJACENT
    assert posting.stated_yoe == 3
    assert posting.yoe_conflict is True


def test_cofounder_titles_are_not_engineering_roles(patterns):
    assert tier("Co-Founder", patterns) == Tier.NOT_EARLY_CAREER
    assert tier("Cofounder / CTO", patterns) == Tier.NOT_EARLY_CAREER


def test_the_yoe_drop_gate_is_configurable_per_tier(config):
    body = "7+ years of professional experience with distributed systems."
    config.data["gating"]["tier_2_demote_if_yoe_at_least"] = None
    config.data["gating"]["tier_2_drop_if_yoe_at_least"] = 3
    assert classify_body(config, "Forward Deployed Engineer", body) is None
