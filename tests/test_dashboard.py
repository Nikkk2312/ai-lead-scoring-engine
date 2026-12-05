"""The web dashboard: every page, every form, sign-in and the error paths."""
import io
import re

import pytest

import dashboard
import database
import main
import sample_data
import scoring
from conftest import wait_for_job

PAGES = [
    "/", "/leads", "/import", "/kanban", "/routing", "/abm", "/compare", "/analytics", "/velocity",
    "/geo", "/leaderboard", "/runs", "/quality", "/integrations", "/marketplace", "/workflows",
    "/champion-challenger", "/api-docs", "/webhook-log", "/admin/settings", "/admin/users",
]
TOP = "brightloop.example"


def text(response):
    return response.get_data(as_text=True)


def table_rows(html):
    """Lead rows in the leads table."""
    return html.count('class="lead-check"')


# ----- sign-in -----

def test_pages_need_a_sign_in(anon):
    for path in PAGES + [f"/leads/{TOP}", "/runs/1"]:
        response = anon.get(path)
        assert response.status_code == 302, path
        assert "/login" in response.headers["Location"], path


def test_login_page_shows_the_demo_login_while_it_works(anon):
    html = text(anon.get("/login"))
    assert "Demo login is pre-filled" in html
    assert 'value="changeme"' in html


def test_login_page_never_shows_a_changed_password(anon, db):
    """Regression: the page printed ADMIN_PASSWORD for every deployment."""
    database.change_password("admin", "a-private-password")
    html = text(anon.get("/login"))
    assert "Demo login" not in html
    assert "changeme" not in html
    assert "a-private-password" not in html


def test_wrong_password_is_refused_and_right_one_signs_in(anon):
    bad = anon.post("/login", data={"username": "admin", "password": "nope"})
    assert bad.status_code == 200
    assert "Invalid username or password" in text(bad)
    assert anon.post("/login", data={"username": "", "password": ""}).status_code == 200
    good = anon.post("/login", data={"username": "admin", "password": "changeme"})
    assert good.status_code == 302
    assert anon.get("/").status_code == 200
    assert anon.get("/logout").status_code == 302
    assert anon.get("/").status_code == 302


def test_sign_in_attempts_are_rate_limited(anon):
    codes = [text(anon.post("/login", data={"username": "admin", "password": "x"})) for _ in range(12)]
    assert "Too many sign-in attempts" in codes[-1]


# ----- every page, empty and with data -----

@pytest.mark.parametrize("path", PAGES)
def test_every_page_loads_on_an_empty_database(client, path):
    response = client.get(path)
    assert response.status_code == 200, path
    html = text(response)
    assert "Traceback" not in html and "Undefined" not in html


@pytest.mark.parametrize("path", PAGES + [
    f"/leads/{TOP}", "/leads/halcyondice.example", "/leads/kitelineprint.example",
    f"/leads/{TOP}/report", f"/leads/{TOP}/report?format=print", "/runs/1",
    f"/compare?domains={TOP},quillstack.example", "/leads?page=2", "/leads?tier=Hot&sort=fit&dir=asc",
    "/import/sample.csv",
])
def test_every_page_loads_with_sample_data(seeded_client, path):
    response = seeded_client.get(path)
    assert response.status_code == 200, path
    html = text(response)
    assert "Traceback" not in html and "Undefined" not in html
    assert not re.search(r"&amp;#\d+;", html), "an icon was printed as raw text"


def test_empty_dashboard_explains_what_to_do(client):
    html = text(client.get("/"))
    assert "No leads scored yet" in html
    assert "40 made-up sample companies" in html
    assert "Import Leads" in html


def test_unknown_pages_and_leads_give_a_friendly_404(seeded_client):
    for path in ("/nope", "/leads/unknown.example", "/runs/999", "/leads/unknown.example/report"):
        response = seeded_client.get(path)
        assert response.status_code == 404, path
        assert "Back to the dashboard" in text(response)


def test_wrong_method_gives_405_not_a_crash(seeded_client):
    assert seeded_client.post("/leads").status_code == 405


# ----- numbers on the pages match the data -----

def test_dashboard_numbers_match_the_stored_scores(seeded_client):
    scores = database.get_latest_scores(None)
    html = text(seeded_client.get("/"))
    hot = sum(1 for s in scores if s["tier"] == "Hot")
    warm = sum(1 for s in scores if s["tier"] == "Warm")
    cold = sum(1 for s in scores if s["tier"] == "Cold")
    assert (len(scores), hot, warm, cold) == (40, 12, 16, 12)
    kpis = [int(n) for n in re.findall(r'<div class="value[^"]*">(\d+)</div>', html)[:4]]
    assert kpis == [40, hot, warm, cold]
    average = round(sum(s["total_score"] for s in scores) / len(scores))
    assert str(average) in html
    assert "40 of these 40 leads are built-in sample companies" in html


def test_recent_activity_shows_real_text(seeded_client):
    """Regression: activity rows were blank and the bell said 'undefined'."""
    feed = seeded_client.get("/api/activity").get_json()
    assert feed and all(item["message"] and item["timestamp"] for item in feed)
    html = text(seeded_client.get("/"))
    assert feed[0]["message"] in html


def test_lead_page_shows_points_out_of_each_rule_maximum(seeded_client):
    html = text(seeded_client.get(f"/leads/{TOP}"))
    score = next(s for s in database.get_latest_scores(None) if s["domain"] == TOP)
    assert f">{score['total_score']}<" in html or str(score["total_score"]) in html
    assert "/12<" in html and "/15<" in html          # geo out of 12, industry out of 15
    assert "How the score is built" in html
    assert "sample note, written by hand" in html


def test_disqualified_lead_page_loads(seeded_client):
    """Regression: a text value in the rule breakdown crashed the page."""
    response = seeded_client.get("/leads/halcyondice.example")
    assert response.status_code == 200
    assert "Blocked industry" in text(response)


def test_lead_scored_without_llm_says_so(client, db):
    main.run_pipeline(leads=[{"company_name": "Acme", "domain": "acme.example", "industry": "Software"}],
                      write_files=False)
    html = text(client.get("/leads/acme.example"))
    assert "LLM reasoning is off" in html
    assert "not used" in html
    assert "LLM reasoning: off" in text(client.get("/"))


# ----- leads table: paging, filters, sorting -----

def test_leads_are_paged_25_at_a_time(seeded_client):
    first = text(seeded_client.get("/leads"))
    second = text(seeded_client.get("/leads?page=2"))
    assert table_rows(first) == 25
    assert table_rows(second) == 15
    assert "Showing 1 to 25 of 40" in first
    assert "Showing 26 to 40 of 40" in second
    # a page number past the end shows the last page instead of an empty table
    assert table_rows(text(seeded_client.get("/leads?page=99"))) == 15
    assert seeded_client.get("/leads?page=abc").status_code == 200


def test_leads_filters_and_search(seeded_client):
    assert table_rows(text(seeded_client.get("/leads?tier=Hot"))) == 12
    assert table_rows(text(seeded_client.get("/leads?tier=Warm"))) == 16
    assert table_rows(text(seeded_client.get("/leads?tier=Cold"))) == 12
    assert table_rows(text(seeded_client.get("/leads?stage=Purchase"))) == 12
    found = text(seeded_client.get("/leads?q=brightloop"))
    assert table_rows(found) == 1 and "Brightloop Analytics" in found
    nothing = text(seeded_client.get("/leads?q=zzzzzz"))
    assert table_rows(nothing) == 0 and "No leads match these filters" in nothing
    # a made-up tier is ignored, not an error
    assert seeded_client.get("/leads?tier=Bogus").status_code == 200


def test_leads_sorting(seeded_client):
    def order(query):
        html = text(seeded_client.get("/leads?" + query))
        return re.findall(r'<td data-val="(\d+)"><div class="score-bar">', html)

    high_first = [int(v) for v in order("sort=score&dir=desc")]
    low_first = [int(v) for v in order("sort=score&dir=asc")]
    assert high_first == sorted(high_first, reverse=True)
    assert low_first == sorted(low_first)
    assert seeded_client.get("/leads?sort=bogus&dir=sideways").status_code == 200


def test_names_from_a_lead_file_cannot_inject_script(client, db):
    """Regression: run and report pages built HTML by hand."""
    evil = "<script>alert(1)</script>"
    main.run_pipeline(leads=[{"company_name": evil, "domain": "evil.example"}], write_files=False)
    for path in ("/", "/leads", "/leads/evil.example", "/leads/evil.example/report", "/runs/1", "/kanban",
                 "/routing", "/abm", "/compare?domains=evil.example"):
        html = text(client.get(path))
        assert evil not in html, path


def test_lead_data_cannot_close_a_script_block(client, db):
    """
    Regression: chart data was written into <script> blocks with plain json.dumps.
    A company name, industry or country holding "</script>" ended the script and
    the rest was read as HTML (Compare, Analytics and Geography pages).
    """
    evil = "</script><img src=x onerror=alert(1)>"
    leads = [{"company_name": f"{evil} {n}", "domain": f"evil{n}.example", "industry": evil, "hq_country": evil}
             for n in (1, 2)]
    main.run_pipeline(leads=leads, write_files=False)
    for path in ("/", "/leads", "/leads/evil1.example", "/leads/evil1.example/report", "/runs", "/runs/1",
                 "/kanban", "/routing", "/abm", "/compare?domains=evil1.example,evil2.example", "/analytics",
                 "/geo", "/velocity", "/quality", "/leaderboard", "/champion-challenger", "/workflows"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert evil not in text(response), path


def test_json_for_scripts_escapes_the_characters_that_matter():
    import json
    value = {"name": "</script><b>&", "n": 3, "line": "a" + chr(0x2028) + "b"}
    dumped = dashboard.js_json(value)
    assert "<" not in dumped and ">" not in dumped and "&" not in dumped and chr(0x2028) not in dumped
    assert json.loads(dumped) == value        # nothing is lost: it reads back the same


# ----- settings -----

def test_saved_weights_are_shown_and_change_stored_tiers(seeded_client):
    """Regression: settings were saved but never shown or used."""
    before = {s["domain"]: s["total_score"] for s in database.get_latest_scores(None)}
    response = seeded_client.post("/admin/settings", data={"action": "template", "template": "enterprise_abm"},
                                  follow_redirects=True)
    html = text(response)
    assert "Applied template: Enterprise Abm" in html
    assert "Current model: Enterprise Abm" in html
    assert scoring.active_weights() == {"fit_weight": 0.7, "engagement_weight": 0.2, "intent_weight": 0.1}
    after = database.get_latest_scores(None)
    assert any(s["total_score"] != before[s["domain"]] for s in after)
    for s in after:
        assert s["total_score"] == scoring.rescore_stored(s)["total_score"], s["domain"]

    seeded_client.post("/admin/settings", data={"action": "reset"})
    assert {s["domain"]: s["total_score"] for s in database.get_latest_scores(None)} == before


def test_tier_thresholds_re_tier_stored_leads(seeded_client):
    seeded_client.post("/admin/settings", data={"action": "tiers", "hot_min": "90", "warm_min": "50"})
    scores = database.get_latest_scores(None)
    assert all((s["tier"] == "Hot") == (s["total_score"] >= 90) for s in scores)
    assert all((s["tier"] == "Cold") == (s["total_score"] < 50) for s in scores)
    assert 'value="90"' in text(seeded_client.get("/admin/settings"))


@pytest.mark.parametrize("form,message", [
    ({"action": "weights", "fit_weight": "abc", "engagement_weight": "1", "intent_weight": "1"}, "Enter a number"),
    ({"action": "weights", "fit_weight": "0", "engagement_weight": "0", "intent_weight": "0"}, "Enter a number"),
    ({"action": "tiers", "hot_min": "30", "warm_min": "60"}, "Tier thresholds must be"),
    ({"action": "tiers", "hot_min": "", "warm_min": ""}, "Tier thresholds must be"),
    ({"action": "template", "template": "nope"}, "Pick a template"),
    ({"action": "whatever"}, "Unknown settings action"),
])
def test_bad_settings_are_refused_with_a_reason(seeded_client, form, message):
    html = text(seeded_client.post("/admin/settings", data=form, follow_redirects=True))
    assert message in html
    assert scoring.active_weights() == {"fit_weight": 0.4, "engagement_weight": 0.35, "intent_weight": 0.25}
    assert scoring.active_thresholds() == {"hot_min": 70, "warm_min": 40}


def test_settings_page_says_plainly_that_the_llm_is_off(client):
    html = text(client.get("/admin/settings"))
    assert "LLM_ENABLED=off" in html
    assert "Scoring still works" in html


# ----- velocity, model test, workflows, accounts -----

def test_velocity_numbers_are_stable_and_come_from_the_data(seeded_client):
    """Regression: the page showed new random numbers on every load."""
    first, second = text(seeded_client.get("/velocity")), text(seeded_client.get("/velocity"))
    assert first == second
    scores = database.get_latest_scores(None)
    data = dashboard.velocity_data(scores, database.get_all_score_history(), database.get_feedback_stats())
    assert data["hot_rate"] == 30                       # 12 of 40
    assert data["avg_days_to_hot"] is None              # one run only, so no lead has moved yet
    assert data["winloss"]["reviewed"] == 0
    assert "No sales feedback yet" in first


def test_win_loss_counts_follow_feedback(seeded_client):
    for domain, kind in ((TOP, "accept"), ("quillstack.example", "reject"), ("pebblecart.example", "accept")):
        assert seeded_client.post("/api/feedback", json={"domain": domain, "feedback_type": kind}).status_code == 200
    data = dashboard.velocity_data(database.get_latest_scores(None), database.get_all_score_history(),
                                   database.get_feedback_stats())
    assert (data["winloss"]["accept"], data["winloss"]["reject"]) == (2, 1)


def test_model_test_compares_and_promotes(seeded_client):
    html = text(seeded_client.post("/champion-challenger", data={"action": "set_challenger", "template": "plg_inbound"},
                                   follow_redirects=True))
    assert "Plg Inbound" in html
    assert "Leads That Would Move" in html
    seeded_client.post("/champion-challenger", data={"action": "promote"})
    assert scoring.active_weights() == {"fit_weight": 0.30, "engagement_weight": 0.45, "intent_weight": 0.25}
    assert "No challenger has been promoted yet" not in text(seeded_client.get("/champion-challenger"))


def test_workflow_rules_can_be_added_paused_and_deleted(seeded_client):
    import workflows
    start = len(workflows.load_rules())
    html = text(seeded_client.post("/workflows", data={
        "form_action": "add", "trigger": "new_lead", "condition": "tier_is_hot", "action": "add_watchlist"},
        follow_redirects=True))
    assert "Rule added" in html
    assert len(workflows.load_rules()) == start + 1
    seeded_client.post("/workflows", data={"form_action": "toggle", "index": str(start)})
    assert workflows.load_rules()[start]["enabled"] is False
    seeded_client.post("/workflows", data={"form_action": "delete", "index": str(start)})
    assert len(workflows.load_rules()) == start
    bad = text(seeded_client.post("/workflows", data={"form_action": "add", "trigger": "x", "condition": "y",
                                                      "action": "z"}, follow_redirects=True))
    assert "Pick a trigger" in bad


def test_accounts_group_domains_that_share_a_name(client, db):
    main.run_pipeline(leads=[{"company_name": "Acme", "domain": "acme.example"},
                             {"company_name": "Acme Labs", "domain": "acme.test"},
                             {"company_name": "Other", "domain": "other.example"}], write_files=False)
    accounts = dashboard.group_accounts(database.get_latest_scores(None))
    sizes = sorted(a["lead_count"] for a in accounts)
    assert sizes == [1, 2]


def test_leads_scored_with_another_icp_are_visible(client, db):
    """Regression: the dashboard only ever showed the 'default' ICP."""
    main.run_pipeline(leads=[{"company_name": "Acme", "domain": "acme.example", "industry": "Software"}],
                      icp_name="enterprise", write_files=False)
    html = text(client.get("/leads"))
    assert "acme.example" in html
    assert table_rows(html) == 1


# ----- import -----

def upload(client, content: bytes, name="leads.csv", **fields):
    data = {"csv_file": (io.BytesIO(content), name), "icp": "default", **fields}
    return client.post("/import", data=data, content_type="multipart/form-data", follow_redirects=True)


def test_upload_scores_the_leads(client, db):
    """Regression: the Import page took the file and did nothing with it."""
    csv_bytes = b"company_name,domain,industry\nAcme,acme.example,Software\nBeta,beta.example,Bakery\n"
    html = text(upload(client, csv_bytes))
    assert "Scoring 2 lead(s) in the background" in html
    status = wait_for_job()
    assert status["state"] == "done", status
    assert status["hot"] + status["warm"] + status["cold"] == 2
    assert {s["domain"] for s in database.get_latest_scores(None)} == {"acme.example", "beta.example"}
    page = text(client.get("/import"))
    assert "See the results" in page
    assert client.get(f"/runs/{status['run_id']}").status_code == 200
    assert client.get("/api/import/status").get_json()["state"] == "done"


def test_upload_with_custom_column_names(client, db):
    html = text(upload(client, b"Firm,Site\nAcme,acme.example\n", company_col="Firm", domain_col="Site"))
    assert "Scoring 1 lead(s)" in html
    assert wait_for_job()["state"] == "done"
    assert database.get_company("acme.example")["company_name"] == "Acme"


@pytest.mark.parametrize("content,message", [
    (b"", "empty"),
    (b"foo,bar\n1,2\n", "No domain column found"),
    (b"PK\x03\x04notacsv", "Excel"),
    (bytes(range(256)) * 4, "not text"),
    (b"company_name,domain\nAcme,not a domain\n", "No usable rows"),
])
def test_bad_uploads_are_refused_with_a_reason(client, db, content, message):
    html = text(upload(client, content))
    assert message in html
    assert dashboard.job_status()["state"] == "idle"
    assert database.get_db_stats()["companies"] == 0


def test_upload_without_a_file_or_with_an_unknown_icp(client, db):
    assert "Choose a CSV file first" in text(client.post("/import", data={"icp": "default"}, follow_redirects=True))
    html = text(upload(client, b"company_name,domain\nAcme,acme.example\n", icp="nope"))
    assert "Unknown ICP profile" in html


def test_upload_is_capped_and_says_so(client, db, monkeypatch):
    monkeypatch.setattr(dashboard, "IMPORT_MAX_LEADS", 3)
    rows = "".join(f"Co {i},co{i}.example\n" for i in range(6))
    html = text(upload(client, ("company_name,domain\n" + rows).encode()))
    assert "Only the first 3 are scored" in html
    assert wait_for_job()["state"] == "done"
    assert database.get_db_stats()["companies"] == 3


def test_sample_csv_download_can_be_uploaded_back(client, db, monkeypatch):
    monkeypatch.setattr(dashboard, "IMPORT_MAX_LEADS", 5)
    sample = client.get("/import/sample.csv")
    assert sample.headers["Content-Type"].startswith("text/csv")
    upload(client, sample.data)
    assert wait_for_job()["state"] == "done"
    assert database.get_db_stats()["companies"] == 5


# ----- users and roles -----

def test_user_management(client, db):
    def create(username, password, role="viewer"):
        return text(client.post("/admin/users", data={"action": "create", "username": username,
                                                      "password": password, "role": role}, follow_redirects=True))

    assert "at least 8 characters" in create("sam", "short")
    assert "3 to 40 letters" in create("x", "long-enough-pw")
    assert "Pick a role" in create("sam", "long-enough-pw", "owner")
    assert "User created" in create("sam", "long-enough-pw", "viewer")
    assert "Username already exists" in create("sam", "long-enough-pw")
    assert database.authenticate_user("sam", "long-enough-pw")["role"] == "viewer"

    changed = text(client.post("/admin/users", data={"action": "change_pw", "username": "sam",
                                                     "new_password": "another-good-pw"}, follow_redirects=True))
    assert "Password updated" in changed
    assert database.authenticate_user("sam", "another-good-pw") is not None
    missing = text(client.post("/admin/users", data={"action": "change_pw", "username": "ghost",
                                                     "new_password": "another-good-pw"}, follow_redirects=True))
    assert "There is no user named ghost" in missing
    assert "<title>Users" in text(client.get("/admin/users"))


def test_viewer_role_is_read_only(app, seeded):
    database.create_user("vera", "viewer-password", "viewer")
    viewer = app.test_client()
    viewer.post("/login", data={"username": "vera", "password": "viewer-password"})
    assert viewer.get("/leads").status_code == 200
    assert viewer.get("/admin/users").status_code == 403
    assert viewer.get("/admin/settings").status_code == 403
    assert viewer.post("/api/feedback", json={"domain": TOP, "feedback_type": "accept"}).status_code == 403
    assert viewer.post(f"/api/gdpr/delete/{TOP}").status_code == 403
    assert viewer.post("/api/load-sample-data").status_code == 403
    assert database.get_company(TOP) is not None


def test_public_demo_guard(seeded_client, monkeypatch):
    """On the public demo nobody can lock others out or wipe the sample data."""
    monkeypatch.setattr(dashboard, "DEMO_MODE", True)
    html = text(seeded_client.post("/admin/users", data={"action": "change_pw", "username": "admin",
                                                         "new_password": "taken-over-pw"}, follow_redirects=True))
    assert "cannot be added or changed on the public demo" in html
    assert database.authenticate_user("admin", "changeme") is not None
    assert seeded_client.post(f"/api/gdpr/delete/{TOP}").status_code == 403
    assert database.get_company(TOP) is not None
    html = text(seeded_client.post("/admin/settings", data={"action": "api_key_new"}, follow_redirects=True))
    assert "cannot be changed on the public demo" in html
    assert database.get_setting("api_key", "") == ""


USER_WRITES_ON_THE_DEMO = [
    {"action": "create", "username": "intruder", "password": "long-enough-pw", "role": "admin"},
    {"action": "create", "username": "intruder", "password": "long-enough-pw", "role": "viewer"},
    {"action": "change_pw", "username": "helper", "new_password": "taken-over-pw"},
    {"action": "change_pw", "username": "admin", "new_password": "taken-over-pw"},
    {"action": "change_role", "username": "helper", "role": "admin"},
    {"action": "delete", "username": "helper"},
    {"action": "", "username": "helper"},
]


@pytest.mark.parametrize("form", USER_WRITES_ON_THE_DEMO, ids=lambda form: f"{form['action'] or 'blank'}-{form['username']}")
def test_public_demo_refuses_every_user_change(client, db, monkeypatch, form):
    """
    Security regression: on the public demo only a change to the admin password was refused.
    A visitor on the shared demo login could still add an admin user of their own, or change
    another user's password. Every write on the Users page is now refused on the server.
    """
    database.create_user("helper", "helper-password", "editor")
    before = [(u["username"], u["role"]) for u in database.list_users()]
    monkeypatch.setattr(dashboard, "DEMO_MODE", True)

    response = client.post("/admin/users", data=form)
    assert response.status_code == 302                      # back to the Users page, nothing done
    html = text(client.get("/admin/users"))
    assert "cannot be added or changed on the public demo" in html
    for done in ("User created", "Password updated"):
        assert done not in html

    assert [(u["username"], u["role"]) for u in database.list_users()] == before
    assert database.authenticate_user("intruder", "long-enough-pw") is None
    assert database.authenticate_user("helper", "taken-over-pw") is None
    assert database.authenticate_user("helper", "helper-password")["role"] == "editor"
    assert database.authenticate_user("admin", "taken-over-pw") is None
    assert database.authenticate_user("admin", "changeme") is not None      # the demo login is untouched


def test_public_demo_users_page_says_it_is_locked(client, db, monkeypatch):
    monkeypatch.setattr(dashboard, "DEMO_MODE", True)
    html = text(client.get("/admin/users"))
    assert "cannot be added or changed on the public demo" in html
    assert html.count("disabled") >= 7                      # both forms are switched off
    monkeypatch.setattr(dashboard, "DEMO_MODE", False)
    html = text(client.get("/admin/users"))
    assert "cannot be added or changed on the public demo" not in html
    assert 'name="username" placeholder="Username" required >' in html


def test_user_changes_still_work_when_the_demo_guard_is_off(client, db, monkeypatch):
    """The same requests that the demo refuses go through on a private install."""
    monkeypatch.setattr(dashboard, "DEMO_MODE", False)
    made = text(client.post("/admin/users", data={"action": "create", "username": "helper",
                                                  "password": "helper-password", "role": "admin"}, follow_redirects=True))
    assert "User created" in made
    assert database.authenticate_user("helper", "helper-password")["role"] == "admin"
    changed = text(client.post("/admin/users", data={"action": "change_pw", "username": "helper",
                                                     "new_password": "another-good-pw"}, follow_redirects=True))
    assert "Password updated" in changed
    assert database.authenticate_user("helper", "another-good-pw") is not None
    own = text(client.post("/admin/users", data={"action": "change_pw", "username": "admin",
                                                 "new_password": "my-own-new-pw"}, follow_redirects=True))
    assert "Password updated" in own
    assert database.authenticate_user("admin", "my-own-new-pw") is not None


def test_load_sample_data_button_endpoint(client, db):
    result = client.post("/api/load-sample-data").get_json()
    assert result["status"] == "ok" and result["companies"] == 40
    assert len(sample_data.SAMPLE_ROWS) == 40
    assert "40" in text(client.get("/"))
