"""Outside lookups (news and Wikidata), tested with canned answers. No test here uses the network."""
import pytest

import enrichment
import llm_engine
import signals


# ----- funding news -----

@pytest.mark.parametrize("title,company,expected", [
    ("Acme raises $20M Series B to expand in Europe", "Acme", True),
    ("Acme, Inc. secures 12 million in growth round", "Acme", True),
    ("Acme's $30 million Series A values it at $200M", "Acme", True),
    ("Sequoia leads $50M round in Acme", "Acme", True),
    # a different company that shares the first word
    ("Acme Research Raise $140M Series C Financing Toward New Drugs", "Acme", False),
    ("BigCo invests $10M in Acme Labs", "Acme", False),
    # a raise word with no money or round in sight
    ("Acme Revokes Signing Key After Key Lands in Private Repo", "Acme", False),
    ("Acme closes new office in Austin", "Acme", False),
    ("Acme lands on Mars", "Acme", False),
    # money, but the company is not the one raising it
    ("Rival of Acme fined $5M over data breach", "Acme", False),
])
def test_funding_headline_rule(title, company, expected):
    """Regression: any headline with 'lands' or 'closes' counted as funding news."""
    assert signals.is_funding_headline(title, company) is expected


def test_funding_signal_uses_the_rule():
    news = [{"title": "Acme Research Raise $140M Series C", "published": "x"},
            {"title": "Acme lands on Mars", "published": "x"}]
    assert signals.detect_funding_news("Acme", "acme.example", news)["has_funding_signal"] is False
    news.append({"title": "Acme raises $8M seed round", "published": "y"})
    found = signals.detect_funding_news("Acme", "acme.example", news)
    assert found["has_funding_signal"] is True
    assert found["detail"] == "Acme raises $8M seed round"


# ----- Wikidata -----

class Answer:
    def __init__(self, body=None, status=200, headers=None):
        self._body, self.status_code, self.headers = body or {}, status, headers or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise enrichment.requests.HTTPError(str(self.status_code))


@pytest.fixture()
def wikidata(db, monkeypatch):
    """Replace the network call with canned Wikidata answers and record every call."""
    calls = []
    answers = {
        "wbsearchentities": {"search": [{"id": "Q1", "description": "software company"},
                                        {"id": "Q2", "description": "village"}]},
        "claims": {"entities": {"Q1": {"claims": {
            "P571": [{"mainsnak": {"datavalue": {"value": {"time": "+2014-03-01T00:00:00Z"}}}}],
            "P17": [{"mainsnak": {"datavalue": {"value": {"id": "Q30"}}}}],
            "P452": [{"mainsnak": {"datavalue": {"value": {"id": "Q880371"}}}}],
            "P1128": [{"rank": "normal", "mainsnak": {"datavalue": {"value": {"amount": "+150"}}}},
                      {"rank": "preferred", "mainsnak": {"datavalue": {"value": {"amount": "+2300"}}}}],
        }}}},
        "labels": {"entities": {"Q30": {"labels": {"en": {"value": "United States"}}},
                                "Q880371": {"labels": {"en": {"value": "software industry"}}}}},
    }

    def fake_get(url, params=None, **kwargs):
        calls.append(params)
        if params.get("action") == "wbsearchentities":
            return Answer(answers["wbsearchentities"])
        return Answer(answers[params["props"]])

    monkeypatch.setattr(enrichment.requests, "get", fake_get)
    monkeypatch.setattr(enrichment, "_rate_limit", lambda: None)
    monkeypatch.setattr(enrichment, "_wikidata_paused_until", 0.0)
    return calls


def test_wikidata_facts_take_three_small_calls(wikidata):
    """Regression: every lookup downloaded whole entity files, several MB each, and took over 10 seconds."""
    facts = enrichment.get_wikidata("Acme")
    assert facts == {"founding_year": 2014, "hq_country": "United States", "industry": "software industry",
                     "employee_count": 2300}
    assert len(wikidata) == 3
    assert [c.get("props") for c in wikidata] == [None, "claims", "labels"]
    # the second time the answer comes from the cache
    assert enrichment.get_wikidata("Acme") == facts
    assert len(wikidata) == 3


def test_wikidata_rate_limit_pauses_lookups_and_does_not_crash(db, monkeypatch, capsys):
    calls = []

    def busy(url, params=None, **kwargs):
        calls.append(params)
        return Answer(status=429, headers={"Retry-After": "40"})

    monkeypatch.setattr(enrichment.requests, "get", busy)
    monkeypatch.setattr(enrichment, "_rate_limit", lambda: None)
    monkeypatch.setattr(enrichment, "_wikidata_paused_until", 0.0)
    empty = {"founding_year": None, "hq_country": None, "industry": None, "employee_count": None}
    assert enrichment.get_wikidata("Acme") == empty
    assert enrichment.get_wikidata("Other Co") == empty
    assert len(calls) == 1                      # the second company did not call at all
    assert "slow down" in capsys.readouterr().out
    # the failed answer is not cached, so a later run asks again
    monkeypatch.setattr(enrichment, "_wikidata_paused_until", 0.0)
    enrichment.get_wikidata("Acme")
    assert len(calls) == 2


# ----- LLM status -----

def test_llm_off_is_reported_in_plain_words(monkeypatch):
    monkeypatch.setattr(llm_engine, "LLM_ENABLED", "off")
    status = llm_engine.llm_status(force=True)
    assert status["ok"] is False
    assert "LLM_ENABLED=off" in status["reason"]


def test_missing_ollama_is_noticed_quickly_and_explained(monkeypatch):
    """Regression: with no Ollama every lead waited on a timeout and showed a long error."""
    monkeypatch.setattr(llm_engine, "LLM_ENABLED", "auto")
    monkeypatch.setattr(llm_engine, "_port_answers", lambda base_url: False)
    status = llm_engine.llm_status(force=True)
    assert status["ok"] is False
    assert "Ollama is not reachable" in status["reason"]
    assert llm_engine.llm_available() is False
    monkeypatch.setattr(llm_engine, "LLM_ENABLED", "off")
    llm_engine.llm_status(force=True)


def test_ollama_without_the_model_says_how_to_get_it(monkeypatch):
    monkeypatch.setattr(llm_engine, "LLM_ENABLED", "auto")
    monkeypatch.setattr(llm_engine, "_port_answers", lambda base_url: True)
    monkeypatch.setattr(llm_engine.requests, "get", lambda *a, **k: Answer({"models": [{"name": "other:latest"}]}))
    status = llm_engine.llm_status(force=True)
    assert status["ok"] is False
    assert "ollama pull" in status["reason"]
    monkeypatch.setattr(llm_engine, "LLM_ENABLED", "off")
    llm_engine.llm_status(force=True)


def test_ollama_with_the_model_turns_llm_on(monkeypatch):
    model = llm_engine.LLM_CONFIG["model"]
    monkeypatch.setattr(llm_engine, "LLM_ENABLED", "auto")
    monkeypatch.setattr(llm_engine, "_port_answers", lambda base_url: True)
    monkeypatch.setattr(llm_engine.requests, "get", lambda *a, **k: Answer({"models": [{"name": model}]}))
    assert llm_engine.llm_status(force=True)["ok"] is True
    monkeypatch.setattr(llm_engine, "LLM_ENABLED", "off")
    assert llm_engine.llm_status(force=True)["ok"] is False


# ----- features that need the LLM must answer at once when it is off -----

def test_llm_only_helpers_do_not_wait_on_a_connection_when_the_llm_is_off(seeded, monkeypatch):
    """Regression: embedding similarity tried Ollama twice per company and took minutes with no Ollama."""
    import intelligence

    def no_network(*args, **kwargs):
        raise AssertionError("the LLM is off, so nothing should be sent")

    monkeypatch.setattr(intelligence.requests, "post", no_network)
    assert intelligence.find_similar_by_embedding("brightloop.example") == []
    assert intelligence.compute_embedding_similarity("crm software", "sales software") == 0.0
    family = intelligence.map_account_hierarchy("Brightloop Analytics", "brightloop.example")
    assert family["parent_company"] is None and "LLM is off" in family["note"]


def test_integrations_say_what_is_missing_instead_of_failing(seeded):
    import database
    import integrations
    leads = database.get_latest_scores()[:2]
    assert integrations.push_to_hubspot(leads) == {"status": "skipped", "reason": "HUBSPOT_API_KEY not configured"}
    assert integrations.enrich_via_apollo("brightloop.example")["status"] == "skipped"
    assert integrations.sync_to_sheets(leads)["status"] == "skipped"
    assert integrations.read_from_sheets() == []
