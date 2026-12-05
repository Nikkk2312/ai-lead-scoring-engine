"""The built-in sample data: made up, and scored by the real rules."""
import math

import sample_data
import scoring
from enrichment import is_reserved_domain


def half_up(value: float) -> int:
    return int(math.floor(round(value, 6) + 0.5))


def test_forty_fictional_companies_with_unique_example_domains():
    rows = sample_data.SAMPLE_ROWS
    assert len(rows) == 40
    domains = [row["domain"] for row in rows]
    assert len(set(domains)) == 40
    assert all(domain.endswith(".example") for domain in domains)
    assert all(is_reserved_domain(domain) for domain in domains)
    assert len({row["company_name"] for row in rows}) == 40


def test_seeding_stores_forty_leads_and_one_run(seeded):
    stats = seeded.get_db_stats()
    assert stats["companies"] == 40
    assert stats["scores"] == 40
    assert stats["runs"] == 1
    run = seeded.get_runs(1)[0]
    assert (run["hot_count"], run["warm_count"], run["cold_count"]) == (12, 16, 12)
    assert run["total_leads"] == 40


def test_seeding_twice_does_not_duplicate_companies(seeded):
    sample_data.seed_sample_data()
    assert seeded.get_db_stats()["companies"] == 40
    assert len(seeded.get_latest_scores(None)) == 40


def test_every_sample_score_follows_the_documented_formula(seeded):
    """
    Independent check. For each stored lead the total is worked out here from
    the stored points, without calling the engine's own total function.
    """
    scores = seeded.get_latest_scores(None)
    assert len(scores) == 40
    checked = 0
    for s in scores:
        breakdown = s.get("rule_breakdown") or {}
        if isinstance(breakdown, dict) and breakdown.get("disqualified"):
            assert s["total_score"] == 0 and s["tier"] == "Cold"
            continue
        fit_pct = s["fit_score"] / 60 * 100
        engagement_pct = s["engagement_score"] / 40 * 100
        intent_pct = s["intent_score"] / 30 * 100
        composite = fit_pct * 0.40 + engagement_pct * 0.35 + intent_pct * 0.25
        expected = composite * 0.70 + (s["soft_score"] / 40 * 100) * 0.30 if s["llm_used"] else composite
        penalties = sum(f.get("impact", 0) for f in (s.get("top_negative_factors") or []) if f.get("penalty"))
        expected = max(0, min(half_up(expected) + penalties, 100))
        assert s["total_score"] == expected, (s["domain"], s["total_score"], expected)
        assert s["tier"] == ("Hot" if expected >= 70 else "Warm" if expected >= 40 else "Cold"), s["domain"]
        # the fit points are the sum of the six fit rules
        assert s["fit_score"] == sum(v for v in breakdown.values() if isinstance(v, (int, float))), s["domain"]
        assert 0 <= s["fit_score"] <= 60 and 0 <= s["engagement_score"] <= 40 and 0 <= s["intent_score"] <= 30
        checked += 1
    assert checked == 39


def test_sample_spread_covers_every_tier_and_stage(seeded):
    scores = seeded.get_latest_scores(None)
    tiers = [s["tier"] for s in scores]
    assert (tiers.count("Hot"), tiers.count("Warm"), tiers.count("Cold")) == (12, 16, 12)
    assert {s["buying_stage"] for s in scores} == {"Target", "Awareness", "Consideration", "Decision", "Purchase"}
    for s in scores:
        assert s["buying_stage"] == scoring.classify_buying_stage(s["total_score"])["buying_stage"]


def test_one_sample_lead_is_disqualified(seeded):
    scores = {s["domain"]: s for s in seeded.get_latest_scores(None)}
    blocked = scores["halcyondice.example"]
    assert blocked["total_score"] == 0
    assert blocked["rule_breakdown"] == {"disqualified": "blocked_industry"}


def test_rescoring_a_stored_sample_gives_the_same_score(seeded):
    """The stored points are enough to rebuild every total."""
    for s in seeded.get_latest_scores(None):
        again = scoring.rescore_stored(s)
        assert again["total_score"] == s["total_score"], s["domain"]
        assert again["tier"] == s["tier"], s["domain"]


def test_sample_csv_lists_the_same_forty_companies():
    lines = sample_data.sample_csv_text().strip().splitlines()
    assert lines[0].startswith("company_name,domain")
    assert len(lines) == 41
    assert all(".example" in line for line in lines[1:])
