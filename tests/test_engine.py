"""Enrichment, signals, database, config and the full pipeline with no LLM and no network."""
import hashlib

import pytest

import config
import database
import enrichment
import main
import signals
import workflows


class FakeResponse:
    def __init__(self, content: bytes, encoding, apparent):
        self.content = content
        self.encoding = encoding
        self.apparent_encoding = apparent
        self.headers = {}

    @property
    def text(self):
        return self.content.decode(self.encoding or "latin-1", "replace")


# ----- enrichment -----

def test_sample_domains_never_touch_the_network():
    assert enrichment.is_reserved_domain("brightloop.example")
    assert not enrichment.is_reserved_domain("brightloop.com")
    result = enrichment.fetch_website("brightloop.example")
    assert result["html"] is None
    assert "no live website" in result["error"]


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.5", "localhost", "", "169.254.169.254"])
def test_private_and_local_hosts_are_refused(host):
    """A lead list must not be able to make the server call its own network."""
    assert enrichment.check_public_host(host) is not None


def test_page_text_is_decoded_as_utf8_when_the_server_gives_no_charset():
    """Regression: accented text came out as mojibake."""
    body = "Café déjà vu, señor".encode("utf-8")
    assert enrichment._decode_body(FakeResponse(body, "ISO-8859-1", "utf-8")) == "Café déjà vu, señor"


def test_open_roles_are_counted_from_job_links_not_keywords():
    """Regression: the count used to be the number of times a keyword appeared."""
    html = ('<a href="/careers/senior-engineer-123">Senior Engineer</a>'
            '<a href="/jobs/designer">Product Designer</a>'
            '<a href="/jobs/designer?ref=footer">Product Designer</a>'
            '<a href="/careers">Careers</a>'
            '<p>careers careers jobs jobs hiring hiring</p>')
    assert enrichment.count_job_links(html) == 2


def test_competitor_tools_need_a_script_not_a_common_word():
    """Regression: the word 'drift' in a sentence counted as the tool Drift."""
    assert enrichment.detect_competitors("<p>We drift toward better outcomes and close deals</p>", []) == []
    assert enrichment.detect_competitors('<script src="https://js.driftt.com/x.js"></script>', []) == ["drift"]


def test_tech_detection_reads_script_tags():
    html = ('<script src="https://js.hs-scripts.com/1.js"></script>'
            '<script src="https://cdn.segment.com/analytics.js"></script>')
    assert enrichment.detect_tech(html) == ["HubSpot", "Segment"]


def test_28_tech_tools_are_known():
    assert len(enrichment.TECH_PATTERNS) == 28


# ----- signals -----

def test_buying_words_and_events_are_found_in_site_text():
    assert signals.scan_intent_keywords("Book a demo today. Start your free trial. Pricing plans.") == [
        "book a demo", "free trial", "pricing"]
    assert signals.scan_events("Join our webinar and the annual summit") == ["summit", "webinar"]
    assert signals.scan_intent_keywords("We bake bread.") == []


def test_news_headline_must_name_the_company():
    assert signals._is_about("Acme raises $20M Series B", "Acme")
    assert not signals._is_about("Pacmen wins the cup", "Acme")


def test_change_detection_compares_with_the_previous_run():
    """Regression: these never fired, because the old values were read after being overwritten."""
    before = {"careers_jobs_count": 5, "tech_stack": ["HubSpot"], "site_text_hash": "aaa"}
    assert signals.track_headcount_trend("a.example", 12, previous=before)["trend"] == "growing"
    assert signals.track_headcount_trend("a.example", 5, previous=before)["trend"] == "stable"
    assert signals.track_headcount_trend("a.example", 1, previous=before)["trend"] == "shrinking"
    changes = signals.detect_tech_changes("a.example", ["HubSpot", "Segment"], previous=before)
    assert changes["added"] == ["Segment"] and changes["changed"] is True
    assert signals.detect_website_changes("a.example", "bbb", previous=before)["changed"] is True
    assert signals.detect_website_changes("a.example", "aaa", previous=before)["changed"] is False
    # a brand new company has nothing to compare with
    assert signals.track_headcount_trend("a.example", 12, previous=None)["trend"] == "stable"


# ----- config and database -----

def test_database_url_is_honoured(tmp_path):
    """Regression: DATABASE_URL was ignored."""
    target = (tmp_path / "x.db").as_posix()
    assert config.resolve_db_path("sqlite:///" + target).replace("\\", "/") == target
    assert config.resolve_db_path("sqlite:///leads.db").replace("\\", "/").endswith("/leads.db")
    # an unsupported database falls back to the default file and says so
    assert config.resolve_db_path("postgresql://u:p@h/db").endswith("lead_scorer.db")


def test_passwords_are_salted_and_old_hashes_still_work(db):
    first, second = database.hash_password("pw"), database.hash_password("pw")
    assert first != second
    assert first != hashlib.sha256(b"pw").hexdigest()
    assert database.verify_password(first, "pw")
    assert not database.verify_password(first, "other")
    # a hash written by the old version (plain SHA-256) still signs in
    assert database.verify_password(hashlib.sha256(b"pw").hexdigest(), "pw")


def test_default_admin_is_created_once(db):
    assert database.authenticate_user("admin", "changeme")["role"] == "admin"
    assert database.authenticate_user("admin", "wrong") is None
    database.init_db()
    assert len(database.list_users()) == 1


def test_password_set_in_env_replaces_the_default_login(db, monkeypatch):
    """Regression: setting ADMIN_PASSWORD after the first run left admin / changeme working."""
    monkeypatch.setattr(database, "ADMIN_PASSWORD", "a-much-better-password")
    database.init_db()
    assert database.authenticate_user("admin", "changeme") is None
    assert database.authenticate_user("admin", "a-much-better-password") is not None


def test_password_changed_on_the_users_page_is_left_alone(db, monkeypatch):
    database.change_password("admin", "set-on-the-users-page")
    monkeypatch.setattr(database, "ADMIN_PASSWORD", "from-the-env-file")
    database.init_db()
    assert database.authenticate_user("admin", "set-on-the-users-page") is not None


def test_creating_the_same_watchlist_twice_is_not_an_error(db):
    """Regression: the second create ended in a traceback."""
    assert database.create_watchlist("Key accounts", "", ["a.example"]) is not None
    assert database.create_watchlist("Key accounts", "", ["a.example"]) is None
    assert len(database.get_watchlists()) == 1


def test_deleting_a_company_removes_everything_about_it(seeded):
    database.save_feedback("brightloop.example", "admin", "accept", 90, 90, "")
    removed = database.delete_company("brightloop.example")
    assert removed["found"] is True
    assert database.get_company("brightloop.example") is None
    assert all(s["domain"] != "brightloop.example" for s in database.get_latest_scores(None))
    assert database.get_company_score_history("brightloop.example") == []
    assert database.get_feedback("brightloop.example") == []
    assert database.delete_company("brightloop.example")["found"] is False


# ----- the whole pipeline -----

# Made-up companies that are not part of the built-in sample set, so nothing but
# the columns given here is known about them.
LEADS = [
    {"company_name": "Acmeflow", "domain": "acmeflow.example", "hq_country": "United States",
     "industry": "Software", "founding_year": 2016, "employee_estimate": "240",
     "description": "Analytics platform for growth teams at scale"},
    {"company_name": "Crumb and Crust", "domain": "crumbandcrust.example", "hq_country": "Ireland",
     "industry": "Food"},
    {"company_name": "Lucky Reel Group", "domain": "luckyreel.example", "industry": "Gambling"},
]


def test_pipeline_scores_leads_with_no_llm_and_no_network(db, capsys):
    results = main.run_pipeline(leads=[dict(lead) for lead in LEADS], write_files=False, source_label="test")
    out = capsys.readouterr().out
    assert "[LLM] Off." in out                      # said once, in plain words
    assert "LLM reasoning: off" in out
    by_domain = {r["domain"]: r for r in results}
    assert len(by_domain) == 3
    assert all(r["llm_used"] is False for r in results)
    good, poor, blocked = (by_domain["acmeflow.example"], by_domain["crumbandcrust.example"],
                           by_domain["luckyreel.example"])
    assert good["total_score"] > poor["total_score"] > blocked["total_score"] == 0
    # fields given in the file are used when the website cannot be read
    stored = database.get_company("acmeflow.example")
    assert stored["hq_country"] == "United States"
    assert stored["industry"] == "Software"
    assert str(stored["employee_estimate"]) == "240"
    run = database.get_runs(1)[0]
    assert run["status"] == "completed"
    assert run["total_leads"] == 3
    assert run["hot_count"] + run["warm_count"] + run["cold_count"] == 3


def test_scoring_the_same_leads_twice_gives_the_same_scores(db):
    """Regression: a rescore changed the score although nothing about the lead had changed."""
    first = main.run_pipeline(leads=[dict(lead) for lead in LEADS], write_files=False)
    second = main.run_pipeline(leads=[dict(lead) for lead in LEADS], write_files=False)
    assert {r["domain"]: r["total_score"] for r in first} == {r["domain"]: r["total_score"] for r in second}
    assert len(database.get_latest_scores(None)) == 3
    assert len(database.get_company_score_history("acmeflow.example")) == 2


def test_sample_file_is_scored_end_to_end_from_saved_snapshots(db, capsys):
    """
    The quick start command. The 40 sample companies have no real website, so
    the pipeline reads a saved snapshot of each one and then runs every later
    step for real: signals, rules, tiers, stages.
    """
    import pathlib
    sample_file = pathlib.Path(main.__file__).parent / "sample_leads.csv"
    results = main.run_pipeline(str(sample_file), write_files=False)
    out = capsys.readouterr().out
    assert "using its saved snapshot" in out
    assert len(results) == 40
    tiers = [r["tier"] for r in results]
    assert tiers.count("Hot") >= 5 and tiers.count("Warm") >= 5 and tiers.count("Cold") >= 5
    assert all(r["llm_used"] is False for r in results)
    by_domain = {r["domain"]: r for r in results}
    assert by_domain["halcyondice.example"]["total_score"] == 0            # blocked industry
    top = by_domain["brightloop.example"]
    assert top["tier"] == "Hot"
    assert top["total_score"] == scoring_total(top)
    stored = database.get_company("brightloop.example")
    assert stored["tech_stack"] and stored["careers_jobs_count"] > 0
    assert stored["intent_signals"]                                         # found in the snapshot text
    from reports import check_bias_quality
    assert check_bias_quality(database.get_latest_scores(None))["quality_score"] in ("good", "fair")


def scoring_total(result: dict) -> int:
    import scoring
    return scoring.compute_total(result["fit_score"], result["engagement_score"], result["intent_score"],
                                 weights={"fit_weight": 0.40, "engagement_weight": 0.35, "intent_weight": 0.25})


def test_unknown_icp_is_refused_with_a_plain_message(db):
    with pytest.raises(main.IngestionError) as error:
        main.run_pipeline(leads=[dict(LEADS[0])], icp_name="nope", write_files=False)
    assert "Unknown ICP" in str(error.value)


def test_data_quality_is_not_poor_for_complete_sample_data(seeded):
    """Regression: the quality check called every run 'poor'."""
    from reports import check_bias_quality
    report = check_bias_quality(database.get_latest_scores(None))
    assert report["quality_score"] in ("good", "fair"), report
    assert report["stats"]["total"] == 40


# ----- workflow rules -----

def test_workflow_rules_are_saved_and_run(db):
    assert len(workflows.load_rules()) == 4
    ok, _ = workflows.add_rule("new_lead", "tier_is_hot", "add_watchlist", "admin")
    assert ok
    assert len(workflows.load_rules()) == 5
    assert workflows.add_rule("new_lead", "tier_is_hot", "add_watchlist", "admin")[0] is False   # no duplicates
    assert workflows.add_rule("bogus", "tier_is_hot", "add_watchlist", "admin")[0] is False

    hot = {"company_name": "Acme", "domain": "acme.example", "total_score": 88, "tier": "Hot",
           "buying_stage": "Purchase", "fit_grade": "A"}
    fired = workflows.run_rules(hot, previous=None)
    assert [f["status"] for f in fired] == ["done"]
    assert any("acme.example" in w["domains"] for w in database.get_watchlists())

    # a Slack rule is skipped with a reason while Slack is not set up
    fired = workflows.run_rules(hot, previous={"total_score": 50, "tier": "Warm", "buying_stage": "Consideration"})
    slack = [f for f in fired if "Slack" in f["rule"]]
    assert slack and slack[0]["status"] == "skipped"
    assert "not set up" in slack[0]["note"]

    cold = dict(hot, total_score=10, tier="Cold", buying_stage="Target", fit_grade="C")
    assert workflows.run_rules(cold, previous=None) == []


def test_routing_queue_uses_tier_and_size():
    assert workflows.queue_for({"tier": "Hot", "employee_estimate": "2500"}) == "hot_enterprise"
    assert workflows.queue_for({"tier": "Hot", "employee_estimate": "120"}) == "hot_smb"
    assert workflows.queue_for({"tier": "Hot", "employee_estimate": ""}) == "hot_smb"
    assert workflows.queue_for({"tier": "Warm"}) == "warm_nurture"
    assert workflows.queue_for({"tier": "Cold"}) == "cold_monitor"


# ----- reports say only what really happened -----

def test_report_for_a_sample_company_does_not_claim_live_sources(seeded):
    """Regression: the report said 'Wikidata API' and 'Ollama LLM' for made-up sample companies."""
    import reports
    score = next(s for s in database.get_latest_scores() if s["domain"] == "brightloop.example")
    cited = reports.get_source_attribution(score)
    assert cited, "a sample company still lists its facts"
    assert {c["source_method"] for c in cited} == {reports.SAMPLE_SOURCE}
    report = reports.generate_explainability_report(score)
    sources_part = report.split("--- DATA SOURCES ---")[1]
    assert "Ollama" not in sources_part and "Wikidata" not in sources_part and "HTTPS fetch" not in sources_part


def test_rescore_keeps_the_recorded_sources(seeded, capsys):
    """Regression: `python main.py rescore` wiped the recorded sources, so later reports guessed them."""
    import reports
    main.cmd_rescore()
    score = next(s for s in database.get_latest_scores() if s["domain"] == "brightloop.example")
    assert score["sources"] == {"sample": "built_in_sample_data"}
    assert "Built-in sample" in reports.generate_explainability_report(score)


def test_sources_are_cited_only_for_steps_that_ran():
    import reports
    lead = {
        "domain": "acmeflow.example", "website_status": "live", "tech_stack": ["HubSpot"],
        "hq_country": "Canada", "founding_year": 2015, "industry_classified": "B2B SaaS",
        "employee_estimate": "51-200", "description": "Workflow tools for finance teams.",
        "sources": {"website": "direct_fetch", "tech_stack": "html_regex", "hq_country": "provided_in_csv",
                    "industry_classified": "keyword_rules", "description": "site_meta_description"},
    }
    cited = {c["field"]: c["source_method"] for c in reports.get_source_attribution(lead)}
    assert cited["Website"] == "Direct HTTPS fetch"
    assert cited["HQ Country"] == "Provided in the lead list"
    assert cited["Industry (AI)"] == "Keyword rules on the website text"
    assert cited["Company Description"] == "Website meta description"
    # Wikidata was not used and the LLM did not run, so neither is named
    assert cited["Founding Year"] == reports.NOT_RECORDED
    assert cited["Employee Estimate"] == reports.NOT_RECORDED
    assert not any("Ollama" in method or "Wikidata" in method for method in cited.values())
    # with the LLM step recorded, it is named
    lead["sources"]["llm_analysis"] = "ollama"
    cited = {c["field"]: c["source_method"] for c in reports.get_source_attribution(lead)}
    assert "Ollama" in cited["Employee Estimate"]


def test_case_study_names_the_real_sources():
    import reports
    sample = reports._case_study_sources({"domain": "brightloop.example", "sources": {}})
    assert "built-in sample company" in sample and "LLM reasoning was off" in sample
    live = reports._case_study_sources({"domain": "acmeflow.example", "llm_used": False,
                                        "sources": {"website": "direct_fetch", "firmographics": "wikidata"}})
    assert "the company website" in live and "the Wikidata API" in live and "Ollama" not in live
    unknown = reports._case_study_sources({"domain": "acmeflow.example", "sources": {}})
    assert "were not recorded" in unknown


# ----- scheduler -----

def test_schedule_command_scores_now_and_again_on_the_interval(db, tmp_path, capsys):
    """Feature 48 was a class nothing used. `python main.py schedule` now runs it."""
    leads = tmp_path / "leads.csv"
    leads.write_text("company_name,domain\nAcme Flow,acmeflow.example\n", encoding="utf-8")
    # an interval of about a third of a second, checked every 0.1 s, stopped after two runs
    done = main.cmd_schedule(str(leads), every_hours=0.0001, max_runs=2, poll_seconds=0.1)
    assert done >= 2
    assert len(database.get_runs()) >= 2
    assert "Scoring" in capsys.readouterr().out


def test_schedule_command_refuses_bad_input(db, tmp_path, capsys):
    assert main.cmd_schedule(str(tmp_path / "missing.csv")) == 0
    assert "File not found" in capsys.readouterr().out
    leads = tmp_path / "leads.csv"
    leads.write_text("company_name,domain\nAcme Flow,acmeflow.example\n", encoding="utf-8")
    assert main.cmd_schedule(str(leads), every_hours=0) == 0
    assert main.cmd_schedule(str(leads), icp_name="nosuch") == 0
    assert database.get_runs() == []


def test_batches_are_cut_to_size():
    from scheduler import BatchManager
    manager = BatchManager(batch_size=2, delay_between_batches=0)
    assert manager.create_batches([1, 2, 3, 4, 5]) == [[1, 2], [3, 4], [5]]
    assert manager.process_batches([1, 2, 3], lambda n: n * 2) == [2, 4, 6]
