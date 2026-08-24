"""Classification pipeline: title tier, experience gate, sponsorship, cohort."""

from __future__ import annotations

import logging

from ..config import Config
from ..models import Evidence, Posting, Region, Tier
from .grad import classify_grad_window
from .region import classify_region
from .sponsorship import classify_sponsorship
from .titles import tag_title
from .yoe import extract_stated_yoe

log = logging.getLogger("atspoll.classify")

__all__ = ["Classifier", "make_classifier", "tag_title", "classify_sponsorship",
           "classify_grad_window", "classify_region", "extract_stated_yoe"]


class Classifier:
    """Turns a raw Posting into a classified one, or None if it should be dropped.

    Title tagging runs first because it is a cheap match against a short string
    and it discards the large majority of a board, which keeps the expensive
    body scans off thousands of irrelevant requisitions.
    """

    def __init__(self, config: Config) -> None:
        self.config = config
        self.title_patterns = config.title_patterns
        self.sponsorship_patterns = config.sponsorship_patterns
        self.region_patterns = config.region_patterns
        self.drop_non_us = bool(config.section("region").get("drop_non_us", True))
        self.yoe_pattern = config.yoe_pattern
        self.yoe_settings = config.section("years_of_experience")
        self.grad_settings = config.section("graduation")
        self.grad_date = config.graduation_date
        gating = config.section("gating")
        self.drop_at = {
            str(tier): (None if gating.get(f"tier_{n}_drop_if_yoe_at_least") is None
                        else int(gating[f"tier_{n}_drop_if_yoe_at_least"]))
            for n, tier in ((1, Tier.TIER_1_EXPLICIT), (2, Tier.TIER_2_ADJACENT),
                            (3, Tier.TIER_3_UNTITLED), (4, Tier.TIER_4_STRETCH))
        }
        self.demote_at = {
            str(tier): (None if gating.get(f"tier_{n}_demote_if_yoe_at_least") is None
                        else int(gating[f"tier_{n}_demote_if_yoe_at_least"]))
            for n, tier in ((1, Tier.TIER_1_EXPLICIT), (2, Tier.TIER_2_ADJACENT),
                            (3, Tier.TIER_3_UNTITLED), (4, Tier.TIER_4_STRETCH))
        }
        self.evidence_chars = int(config.section("output").get("evidence_chars", 200))

    def __call__(self, posting: Posting) -> Posting | None:
        tier, title_evidence = tag_title(posting.title, self.title_patterns)
        if tier == str(Tier.NOT_EARLY_CAREER):
            return None

        region = classify_region(posting.location, self.region_patterns)
        if self.drop_non_us and region == str(Region.NON_US):
            return None

        body = posting.description_text
        stated_yoe, yoe_evidence = extract_stated_yoe(
            body, self.yoe_pattern, self.yoe_settings, self.evidence_chars)

        # Tiers 3/4 drop at the bar. Tiers 1/2 are demoted (kept, sorted low)
        # so a false-positive extractor cannot delete a new-grad row unseen.
        drop_at = self.drop_at.get(tier)
        if drop_at is not None and stated_yoe is not None and stated_yoe >= drop_at:
            return None
        demote_at = self.demote_at.get(tier)
        yoe_conflict = (
            demote_at is not None and stated_yoe is not None and stated_yoe >= demote_at
        )

        verdict, clearance_gated, sponsorship_evidence = classify_sponsorship(
            body, self.sponsorship_patterns, self.evidence_chars)
        grad_window, grad_text, grad_evidence = classify_grad_window(
            body, self.grad_date, self.grad_settings, self.evidence_chars)

        evidence: list[Evidence] = list(sponsorship_evidence)
        evidence.extend(yoe_evidence)
        evidence.extend(grad_evidence)
        if title_evidence:
            evidence.append(title_evidence)

        posting.early_career_tag = tier
        posting.sponsorship_verdict = verdict
        posting.clearance_gated = clearance_gated
        posting.region = region
        posting.grad_window = grad_window
        posting.grad_window_text = grad_text
        posting.stated_yoe = stated_yoe
        posting.yoe_conflict = yoe_conflict
        posting.matched_evidence = evidence
        return posting


def make_classifier(config: Config) -> Classifier:
    return Classifier(config)
