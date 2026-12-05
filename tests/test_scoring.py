"""The scoring rules, checked by hand against the documented formula."""
from datetime import datetime

import pytest

import scoring
from config import RULE_WEIGHTS

DEFAULT = {"fit_weight": 0.40, "engagement_weight": 0.35, "intent_weight": 0.25}


def strong_lead(**changes):
    lead = {
        "company_name": "Testco", "domain": "testco.example",
        "hq_country": "United States", "industry": "Software",
        "tech_stack": ["HubSpot", "Segment", "Intercom"],
        "founding_year": datetime.now().year - 10, "employee_estimate": "200",
        "careers_jobs_count": 6, "description": "Billing software for small teams",
        "website_status": 200, "site_text": "Invoices and payments for small teams. " * 20,
    }
    lead.update(changes)
    return lead


def test_formula_without_llm_matches_hand_calculation():
    # fit 45/60 = 75%, engagement 20/40 = 50%, intent 15/30 = 50%
    # 75 x 0.40 + 50 x 0.35 + 50 x 0.25 = 30 + 17.5 + 12.5 = 60
    assert scoring.compute_total(45, 20, 15, weights=DEFAULT) == 60


def test_formula_with_llm_blends_70_30_and_rounds_half_up():
    # composite 60 (see above), LLM 30/40 = 75
    # 60 x 0.70 + 75 x 0.30 = 42 + 22.5 = 64.5, which rounds up to 65
    assert scoring.compute_total(45, 20, 15, soft_score=30, llm_used=True, weights=DEFAULT) == 65


def test_score_is_not_capped_at_70_when_the_llm_is_off():
    """Regression: without an LLM the old formula could never go above 70."""
    assert scoring.compute_total(60, 40, 30, weights=DEFAULT) == 100
    assert scoring.compute_total(60, 40, 30, soft_score=40, llm_used=True, weights=DEFAULT) == 100
    assert scoring.compute_total(0, 0, 0, weights=DEFAULT) == 0


def test_weights_are_scaled_to_add_up_to_one():
    weights = scoring.normalize_weights({"fit_weight": 70, "engagement_weight": 20, "intent_weight": 10})
    assert weights == {"fit_weight": 0.7, "engagement_weight": 0.2, "intent_weight": 0.1}
    # fit only: 30/60 = 50
    assert scoring.compute_total(30, 40, 30, weights={"fit_weight": 1, "engagement_weight": 0, "intent_weight": 0}) == 50


@pytest.mark.parametrize("score,tier", [(100, "Hot"), (70, "Hot"), (69, "Warm"), (40, "Warm"), (39, "Cold"), (0, "Cold")])
def test_tier_boundaries(score, tier):
    assert scoring.tier_for(score, {"hot_min": 70, "warm_min": 40}) == tier


def test_tier_follows_custom_thresholds():
    assert scoring.tier_for(65, {"hot_min": 60, "warm_min": 30}) == "Hot"
    assert scoring.tier_for(35, {"hot_min": 60, "warm_min": 30}) == "Warm"


@pytest.mark.parametrize("score,stage", [(0, "Target"), (19, "Target"), (20, "Awareness"), (39, "Awareness"),
                                         (40, "Consideration"), (59, "Consideration"), (60, "Decision"),
                                         (79, "Decision"), (80, "Purchase"), (100, "Purchase")])
def test_buying_stage_boundaries(score, stage):
    assert scoring.classify_buying_stage(score)["buying_stage"] == stage


def test_fit_rules_award_the_documented_points():
    fit = scoring.compute_fit_score(strong_lead())
    points = fit["fit_breakdown"]
    assert points["geo_match"] == RULE_WEIGHTS["geo_match"] == 12
    assert points["industry_match"] == RULE_WEIGHTS["industry_match"] == 15
    assert points["tech_signals"] == RULE_WEIGHTS["tech_signals"] == 12   # 3 tools x 4 points
    assert points["company_age"] == RULE_WEIGHTS["company_age"] == 8
    assert points["employee_fit"] == RULE_WEIGHTS["employee_fit"] == 8
    assert points["website_quality"] == RULE_WEIGHTS["website_quality"] == 5
    assert fit["fit_score"] == sum(points.values()) == 60
    assert sum(RULE_WEIGHTS.values()) == 60


def test_fit_rules_give_partial_or_no_points_for_a_poor_match():
    fit = scoring.compute_fit_score(strong_lead(hq_country="Brazil", industry="Bakery", tech_stack=[],
                                                founding_year=None, employee_estimate="",
                                                website_status=None, site_text=""))
    points = fit["fit_breakdown"]
    assert points["geo_match"] == 4          # a third of 12 for a known country outside the targets
    assert points["industry_match"] == 0
    assert points["tech_signals"] == 0
    assert points["company_age"] == 0
    assert points["employee_fit"] == 2       # size unknown: a third of 8, rounded down
    assert points["website_quality"] == 0
    assert fit["fit_score"] == 6


def test_industry_is_matched_by_whole_word():
    """Regression: 'data' used to match 'metadata', and 'ai' matched 'retail'."""
    assert scoring._has_term("data", "big data platform")
    assert not scoring._has_term("data", "metadata tooling")
    assert not scoring._has_term("ai", "retail")
    fit = scoring.compute_fit_score(strong_lead(industry="Retail", description="", site_text=""))
    assert fit["fit_breakdown"]["industry_match"] == 0


def test_engagement_and_intent_points():
    lead = strong_lead(careers_jobs_count=40, social_linkedin="https://example.invalid/x",
                       competitor_tech=["drift", "gong"], intent_signals=["book a demo", "pricing"],
                       event_mentions=["webinar"])
    engagement = scoring.compute_engagement_score(lead)
    assert engagement["engagement_score"] == 10 + 5 + 8      # hiring + LinkedIn + 2 competitor tools
    intent = scoring.compute_intent_score(lead)
    assert intent["intent_score"] == 10 + 3                  # 2 buying words x 5 + 1 event x 3


def test_whole_lead_without_llm_follows_the_formula():
    result = scoring.score_lead(strong_lead(), verbose=False)
    assert result["llm_used"] is False
    assert result["soft_score"] == 0
    assert "LLM reasoning is off" in result["reasoning"]
    expected = scoring.compute_total(result["fit_score"], result["engagement_score"], result["intent_score"],
                                     weights=DEFAULT)
    assert result["total_score"] == expected
    # by hand: fit 60/60 = 100%, engagement 5/40 = 12.5%, intent 0 -> 40 + 4.375 = 44.375 -> 44
    assert (result["fit_score"], result["engagement_score"], result["intent_score"]) == (60, 5, 0)
    assert result["total_score"] == 44
    assert result["tier"] == "Warm"
    assert result["buying_stage"] == "Consideration"
    assert result["matrix_cell"] == "A3"


def test_whole_lead_with_an_llm_result_blends_it_in():
    result = scoring.score_lead(strong_lead(), verbose=False,
                                llm_result={"soft_score": 40, "reasoning": "r", "key_signal": "k", "llm_used": True})
    assert result["llm_used"] is True
    # 44.375 x 0.70 + 100 x 0.30 = 61.06 -> 61
    assert result["total_score"] == 61


def test_blocked_industry_is_disqualified():
    result = scoring.score_lead(strong_lead(industry="Online gambling"), verbose=False)
    assert result["total_score"] == 0
    assert result["tier"] == "Cold"
    assert result["rule_breakdown"] == {"disqualified": "blocked_industry"}


def test_rescoring_a_stored_lead_with_new_weights():
    stored = scoring.score_lead(strong_lead(), verbose=False)
    fit_heavy = {"fit_weight": 0.7, "engagement_weight": 0.2, "intent_weight": 0.1}
    again = scoring.rescore_stored(stored, weights=fit_heavy, thresholds={"hot_min": 70, "warm_min": 40})
    # 100 x 0.7 + 12.5 x 0.2 = 70 + 2.5 = 72.5 -> 73
    assert again["total_score"] == 73
    assert again["tier"] == "Hot"
    same = scoring.rescore_stored(stored, weights=DEFAULT, thresholds={"hot_min": 70, "warm_min": 40})
    assert same["total_score"] == stored["total_score"]


def test_rescoring_keeps_a_disqualified_lead_at_zero():
    stored = scoring.score_lead(strong_lead(industry="Tobacco"), verbose=False)
    again = scoring.rescore_stored(stored, weights={"fit_weight": 1, "engagement_weight": 0, "intent_weight": 0})
    assert again["total_score"] == 0
    assert again["tier"] == "Cold"


def test_feedback_suggests_but_never_exceeds_the_scale():
    assert scoring.apply_feedback({"total_score": 95, "tier": "Hot"}, "too_low")["total_score"] <= 100
    assert scoring.apply_feedback({"total_score": 5, "tier": "Cold"}, "too_high")["total_score"] >= 0
