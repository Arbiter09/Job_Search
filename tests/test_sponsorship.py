"""Sponsorship classification, driven by real requisition language."""

import pytest

from atspoll.classify import classify_sponsorship, make_classifier
from atspoll.models import Sponsorship, Tier
from conftest import make_posting


@pytest.fixture
def patterns(config):
    return config.sponsorship_patterns


def verdict(text, patterns):
    return classify_sponsorship(text, patterns)[0]


# -- the three cases that motivated the project ---------------------------

REAL_REFUSAL = (
    "Acme does not provide sponsorship for employment visa status (e.g., H-1B, "
    "OPT, or TN status) for this employment position."
)
REAL_ASSOCIATE_REFUSAL = (
    "This is a full-time role based in our Denver office. We are not able to "
    "offer sponsorship for this position."
)
REAL_BENEFITS_BLURB = (
    "Benefits: comprehensive medical, dental and vision coverage, a 401(k) with "
    "match, generous PTO, stock options, and relocation and immigration support "
    "for eligible employees."
)


def test_hide_verdicts_is_the_string_no_not_a_yaml_boolean(config):
    # Unquoted NO in YAML is False. That would leave ITAR/clearance rows in
    # the default view, which is the opposite of the point of classifying them.
    assert config.section("output").get("hide_verdicts") == ["NO"]


def test_explicit_refusal_naming_h1b_and_opt_is_no(patterns):
    assert verdict(REAL_REFUSAL, patterns) == Sponsorship.NO


def test_not_able_to_offer_sponsorship_is_no(patterns):
    assert verdict(REAL_ASSOCIATE_REFUSAL, patterns) == Sponsorship.NO


def test_relocation_and_immigration_support_is_silent_not_yes(patterns):
    # Vague goodwill in a benefits list is not a commitment to sponsor, and
    # "stock options ... support" must not trip the OPT proximity pattern.
    assert verdict(REAL_BENEFITS_BLURB, patterns) == Sponsorship.SILENT


def test_tag_and_verdict_are_independent(config):
    classify = make_classifier(config)
    posting = classify(make_posting(title="Associate Software Engineer",
                                    body=REAL_ASSOCIATE_REFUSAL))

    assert posting is not None, "a refusal must not drop the posting"
    assert posting.early_career_tag == Tier.TIER_1_EXPLICIT
    assert posting.sponsorship_verdict == Sponsorship.NO


# -- the rest of the taxonomy ---------------------------------------------

@pytest.mark.parametrize("text", [
    "We are unable to sponsor applicants for work visas at this time.",
    "Acme will not sponsor employment visas for this role.",
    "No visa sponsorship is available for this position.",
    "We are not currently sponsoring new work authorization.",
    "We cannot sponsor or take over sponsorship of an employment visa.",
    "Sponsorship is not available for this opening.",
    "Applicants must be legally authorized to work in the US without "
    "sponsorship now or in the future.",
    "Permanent work authorization is required.",
])
def test_negative_phrasings(text, patterns):
    assert verdict(text, patterns) == Sponsorship.NO


@pytest.mark.parametrize("text", [
    "Visa sponsorship is available for this role.",
    "We will sponsor qualified candidates.",
    "Acme is able to sponsor work visas for this position.",
    "We offer visa sponsorship to exceptional candidates.",
    "We will consider candidates requiring sponsorship now or in the future.",
    "We are open to candidates requiring sponsorship.",
    "We sponsor H-1B and other employment visas.",
    "We support STEM OPT extensions and H-1B transfers for this role.",
])
def test_positive_phrasings(text, patterns):
    assert verdict(text, patterns) == Sponsorship.YES


@pytest.mark.parametrize("text", [
    "",
    "We are looking for a curious engineer to join a growing platform team.",
    "Acme is an equal opportunity employer committed to a diverse workforce.",
    "Relocation assistance is available for this role.",
])
def test_silence_is_the_common_case_and_is_not_a_refusal(text, patterns):
    assert verdict(text, patterns) == Sponsorship.SILENT


def test_citizenship_and_clearance_are_no_and_flagged_separately(patterns):
    for text in ("This role requires US citizenship.",
                 "Applicants must be a U.S. citizen.",
                 "An active security clearance is required."):
        result, clearance_gated, _ = classify_sponsorship(text, patterns)
        assert result == Sponsorship.NO
        assert clearance_gated is True, text


def test_a_requirements_bullet_reading_only_us_citizen_is_caught(patterns):
    # Real Databricks phrasing: no sentence, just a bullet in the requirements.
    body = ("Requirements:\n- Degree in a quantitative discipline\n- US Citizen\n"
            "Pay Range Transparency")
    result, clearance_gated, _ = classify_sponsorship(body, patterns)
    assert result == Sponsorship.NO
    assert clearance_gated is True


def test_welcoming_language_about_citizens_is_not_a_gate(patterns):
    body = "US citizens and green card holders are encouraged to apply."
    assert verdict(body, patterns) == Sponsorship.SILENT


ITAR_BOILERPLATE = (
    "ITAR REQUIREMENTS:\n\n"
    "To conform to U.S. Government export regulations, applicant must be a "
    "(i) U.S. citizen or national, (ii) U.S. lawful, permanent resident "
    "(aka green card holder), (iii) Refugee under 8 U.S.C. § 1157, or "
    "(iv) Asylee under 8 U.S.C. § 1158, or be eligible to obtain the required "
    "authorizations from the U.S. Department of State. Learn more about the "
    "ITAR here."
)


def test_itar_boilerplate_is_no_and_structurally_gated(patterns):
    result, gated, evidence = classify_sponsorship(ITAR_BOILERPLATE, patterns)
    assert result == Sponsorship.NO
    assert gated is True
    assert any(e.kind == "itar" for e in evidence)
    assert any("export regulations" in e.snippet.lower()
               or "itar" in e.snippet.lower() for e in evidence)


def test_us_person_and_export_control_phrasings_are_no(patterns):
    for text in (
        "This position is subject to ITAR and candidates must be a U.S. person.",
        "Must be a U.S. person under applicable export control regulations.",
        "Role is subject to the International Traffic in Arms Regulations.",
        "This position is subject to the Export Administration Regulations.",
    ):
        result, gated, evidence = classify_sponsorship(text, patterns)
        assert result == Sponsorship.NO, text
        assert gated is True, text
        assert any(e.kind == "itar" for e in evidence), text


def test_fedramp_citizenship_gate_is_no(patterns):
    text = (
        "Applicants must be able to comply with U.S. government security "
        "requirements for access to FedRAMP-authorized systems, which may "
        "include U.S. citizenship"
    )
    result, gated, evidence = classify_sponsorship(text, patterns)
    assert result == Sponsorship.NO
    assert gated is True
    assert any(e.kind == "clearance" for e in evidence)
    assert any("fedramp" in e.snippet.lower()
               or "citizenship" in e.snippet.lower() for e in evidence)


def test_fedramp_as_a_skill_is_not_a_gate(patterns):
    assert verdict(
        "Nice to have: experience with FedRAMP, SOC 2, and ISO 27001.",
        patterns,
    ) == Sponsorship.SILENT


def test_no_security_clearance_required_is_not_a_gate(patterns):
    assert verdict("This role does not require a security clearance.",
                   patterns) == Sponsorship.SILENT


def test_able_to_obtain_clearance_is_a_gate(patterns):
    result, gated, evidence = classify_sponsorship(
        "Must be able to obtain and maintain a U.S. Government security clearance.",
        patterns)
    assert result == Sponsorship.NO
    assert gated is True
    assert any(e.kind == "clearance" for e in evidence)


def test_itar_new_grad_title_is_still_tier_1_and_verdict_no(config):
    classify = make_classifier(config)
    posting = classify(make_posting(
        title="New Graduate Engineer, Software",
        body=ITAR_BOILERPLATE,
        location="Hawthorne, CA",
    ))
    assert posting is not None
    assert posting.early_career_tag == Tier.TIER_1_EXPLICIT
    assert posting.sponsorship_verdict == Sponsorship.NO
    assert posting.clearance_gated is True
    assert posting.region == "US"


def test_an_ordinary_refusal_is_not_flagged_as_clearance_gated(patterns):
    _, clearance_gated, _ = classify_sponsorship(REAL_REFUSAL, patterns)
    assert clearance_gated is False


def test_a_specific_refusal_beats_a_positive_in_the_same_sentence(patterns):
    # Trips both "sponsorship is not available" and the H-1B proximity positive.
    # Reporting this as CONFLICTED would bury a plain refusal in the maybe pile.
    text = "H-1B sponsorship is not available for this position."
    assert verdict(text, patterns) == Sponsorship.NO


def test_a_refusal_written_in_the_reverse_order_is_still_no(patterns):
    # The reverse-order positive ("we support OPT candidates") is the one pattern
    # that a negation can invert, so it has a guard.
    assert verdict("We do not support H-1B or OPT candidates.",
                   patterns) == Sponsorship.NO


def test_contradictions_in_different_sentences_are_conflicted(patterns):
    text = ("Visa sponsorship is available for exceptional candidates. "
            "Please note that we are unable to sponsor for this particular role.")
    result, _, evidence = classify_sponsorship(text, patterns)
    assert result == Sponsorship.CONFLICTED
    kinds = {e.kind for e in evidence}
    assert kinds == {"sponsorship_no", "sponsorship_yes"}


def test_every_verdict_carries_readable_evidence(patterns):
    _, _, evidence = classify_sponsorship(REAL_REFUSAL, patterns)
    assert evidence, "a verdict without evidence is unusable"
    snippet = evidence[0].snippet
    assert "does not provide sponsorship" in snippet
    assert len(snippet) <= 260


def test_evidence_records_where_in_the_body_the_clause_sits(patterns):
    body = "Intro paragraph. " * 40 + REAL_ASSOCIATE_REFUSAL
    _, _, evidence = classify_sponsorship(body, patterns)
    assert evidence[0].start > 100
    assert body[evidence[0].start:evidence[0].end].startswith("not able to offer")
