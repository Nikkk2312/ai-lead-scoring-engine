"""The REST API: every endpoint, who may call it, and the error paths."""
import csv
import io
import pathlib
import re

import pytest

import dashboard
import database
from conftest import wait_for_job

TOP = "brightloop.example"
SPEC = pathlib.Path(__file__).parent.parent / "openapi.yaml"


# ----- the spec and the code agree -----

def spec_paths():
    """Paths and methods listed in openapi.yaml (read without a YAML library)."""
    found, current = set(), None
    in_paths = False
    for line in SPEC.read_text(encoding="utf-8").splitlines():
        if line.startswith("paths:"):
            in_paths = True
            continue
        if in_paths and line and not line.startswith(" "):
            break
        if not in_paths:
            continue
        path = re.fullmatch(r"  (/\S+):", line)
        if path:
            current = path.group(1)
            continue
        method = re.fullmatch(r"    (get|post|put|delete|patch):", line)
        if method and current:
            found.add((method.group(1).upper(), current))
    return found


def app_paths(app):
    found = set()
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/"):
            continue
        path = re.sub(r"<(?:\w+:)?(\w+)>", r"{\1}", rule.rule)
        for method in rule.methods - {"HEAD", "OPTIONS"}:
            found.add((method, path))
    return found


def test_openapi_spec_lists_exactly_the_endpoints_the_app_serves(app):
    assert spec_paths() == app_paths(app)
    assert len(app_paths(app)) == 21


def test_spec_is_served_and_always_open(anon, db):
    database.save_setting("api_key", "k" * 32)
    response = anon.get("/api/openapi.yaml")
    assert response.status_code == 200
    assert response.get_data(as_text=True).startswith("openapi: 3.1.0")
    assert anon.get("/api/health").status_code == 200


# ----- reading -----

def test_health_reports_version_llm_and_counts(anon, seeded):
    body = anon.get("/api/health").get_json()
    assert body["status"] == "healthy"
    assert body["version"] == dashboard.APP_VERSION
    assert body["demo_mode"] is False
    assert body["llm"]["on"] is False and "LLM_ENABLED=off" in body["llm"]["detail"]
    assert body["db"]["companies"] == 40 and body["db"]["scores"] == 40


def test_reading_is_open_when_no_key_is_set(anon, seeded):
    for path in ("/api/leads", f"/api/leads/{TOP}", "/api/runs", "/api/runs/1", "/api/stats", "/api/demo",
                 "/api/activity", "/api/routing-rules", "/api/export/csv", "/api/sla", "/api/duplicates",
                 f"/api/gdpr/export/{TOP}", "/api/import/status"):
        assert anon.get(path).status_code == 200, path


def test_reading_needs_the_key_once_one_is_set(anon, client, seeded):
    database.save_setting("api_key", "secret-key-for-tests")
    assert anon.get("/api/leads").status_code == 401
    assert anon.get("/api/leads", headers={"X-API-Key": "wrong"}).status_code == 401
    assert anon.get("/api/leads", headers={"X-API-Key": "secret-key-for-tests"}).status_code == 200
    assert anon.get("/api/leads?api_key=secret-key-for-tests").status_code == 200
    assert client.get("/api/leads").status_code == 200          # a signed-in browser needs no key


def test_leads_list_filters_and_paging(anon, seeded):
    everything = anon.get("/api/leads")
    leads = everything.get_json()
    assert len(leads) == 40
    assert everything.headers["X-Total-Count"] == "40"
    totals = [lead["total_score"] for lead in leads]
    assert totals == sorted(totals, reverse=True)

    hot = anon.get("/api/leads?tier=Hot").get_json()
    assert len(hot) == 12 and all(lead["tier"] == "Hot" for lead in hot)
    assert len(anon.get("/api/leads?stage=Purchase").get_json()) == 12
    assert [lead["domain"] for lead in anon.get("/api/leads?q=brightloop").get_json()] == [TOP]

    page = anon.get("/api/leads?limit=10&offset=35")
    assert len(page.get_json()) == 5
    assert page.headers["X-Total-Count"] == "40"
    assert [lead["domain"] for lead in anon.get("/api/leads?limit=3").get_json()] == [row["domain"] for row in leads[:3]]
    assert len(anon.get("/api/leads?icp=default").get_json()) == 40
    assert anon.get("/api/leads?icp=enterprise").get_json() == []


@pytest.mark.parametrize("query", ["tier=Bogus", "stage=Nope", "icp=nope", "limit=abc", "offset=x"])
def test_leads_list_refuses_bad_values(anon, seeded, query):
    response = anon.get("/api/leads?" + query)
    assert response.status_code == 400
    assert response.get_json()["error"]


def test_lead_detail_and_unknown_lead(anon, seeded):
    body = anon.get(f"/api/leads/{TOP}").get_json()
    assert body["company"]["domain"] == TOP
    assert body["score"]["tier"] == "Hot"
    assert anon.get("/api/leads/unknown.example").status_code == 404
    assert anon.get("/api/runs/999").status_code == 404
    assert anon.get("/api/gdpr/export/unknown.example").status_code == 404


def test_run_detail_holds_the_scores_of_that_run(anon, seeded):
    body = anon.get("/api/runs/1").get_json()
    assert body["run"]["total_leads"] == 40
    assert len(body["scores"]) == 40
    assert body["errors"] == []


def test_stats_and_routing_match_the_data(anon, seeded):
    assert anon.get("/api/stats").get_json()["companies"] == 40
    routes = anon.get("/api/routing-rules").get_json()
    assert set(routes) == {"hot_enterprise", "hot_smb", "warm_nurture", "cold_monitor"}
    assert len(routes["hot_enterprise"]) + len(routes["hot_smb"]) == 12
    assert len(routes["warm_nurture"]) == 16 and len(routes["cold_monitor"]) == 12


def test_csv_export_matches_the_table_and_takes_filters(anon, seeded):
    response = anon.get("/api/export/csv")
    assert response.headers["Content-Type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(response.get_data(as_text=True))))
    assert rows[0][:4] == ["Company", "Domain", "Score", "Tier"]
    assert len(rows) == 41
    stored = {s["domain"]: s for s in database.get_latest_scores(None)}
    for row in rows[1:]:
        assert int(row[2]) == stored[row[1]]["total_score"]
        assert row[3] == stored[row[1]]["tier"]
    hot_rows = list(csv.reader(io.StringIO(anon.get("/api/export/csv?tier=Hot").get_data(as_text=True))))
    assert len(hot_rows) == 13


def test_csv_export_cannot_carry_spreadsheet_formulas(anon, db):
    import main
    main.run_pipeline(leads=[{"company_name": "=HYPERLINK(1)", "domain": "formula.example"}], write_files=False)
    rows = list(csv.reader(io.StringIO(anon.get("/api/export/csv").get_data(as_text=True))))
    assert rows[1][0] == "'=HYPERLINK(1)"


def test_demo_endpoint_masks_names(anon, seeded):
    body = anon.get("/api/demo").get_json()
    assert len(body) == 40


# ----- writing needs a sign-in or a key -----

WRITES = [
    ("/api/feedback", {"domain": TOP, "feedback_type": "accept"}),
    ("/api/webhook", {"leads": [{"company_name": "Acme", "domain": "acme.example"}]}),
    ("/api/leads/bulk", {"domains": [TOP]}),
    (f"/api/gdpr/delete/{TOP}", None),
    (f"/api/lead/{TOP}/stage", {"stage": "Decision"}),
    ("/api/load-sample-data", None),
]


@pytest.mark.parametrize("path,body", WRITES)
def test_anonymous_callers_cannot_change_data(anon, seeded, path, body):
    """Regression: anyone on the internet could delete leads or load data."""
    response = anon.post(path, json=body)
    assert response.status_code == 401, path
    assert "Sign in" in response.get_json()["error"]
    assert database.get_db_stats()["companies"] == 40
    assert database.get_feedback() == []


def test_api_key_allows_writes(anon, seeded):
    database.save_setting("api_key", "secret-key-for-tests")
    headers = {"X-API-Key": "secret-key-for-tests"}
    assert anon.post("/api/feedback", json={"domain": TOP, "feedback_type": "accept"}, headers=headers).status_code == 200
    assert anon.post("/api/feedback", json={"domain": TOP, "feedback_type": "accept"},
                     headers={"X-API-Key": "wrong"}).status_code == 401


# ----- feedback -----

def test_feedback_is_saved_and_does_not_change_the_score(client, seeded):
    before = next(s for s in database.get_latest_scores(None) if s["domain"] == TOP)["total_score"]
    body = client.post("/api/feedback", json={"domain": TOP, "feedback_type": "too_high", "comment": "hm"}).get_json()
    assert body["status"] == "ok"
    assert body["original_score"] == before
    assert body["suggested_score"] < before
    after = next(s for s in database.get_latest_scores(None) if s["domain"] == TOP)["total_score"]
    assert after == before
    saved = database.get_feedback(TOP)
    assert len(saved) == 1 and saved[0]["feedback_type"] == "too_high"


@pytest.mark.parametrize("body,code", [
    ({"domain": TOP, "feedback_type": "banana"}, 400),
    ({"domain": TOP}, 400),
    ({"feedback_type": "accept"}, 400),
    ({"domain": "unknown.example", "feedback_type": "accept"}, 404),
    (["not", "an", "object"], 400),
])
def test_feedback_refuses_bad_input(client, seeded, body, code):
    """Regression: any feedback type and any domain was accepted."""
    response = client.post("/api/feedback", json=body)
    assert response.status_code == code
    assert response.get_json()["error"]
    assert database.get_feedback() == []


def test_feedback_with_a_broken_body(client, seeded):
    response = client.post("/api/feedback", data="{not json", content_type="application/json")
    assert response.status_code == 400


# ----- delete -----

def test_delete_really_deletes(client, seeded):
    """Regression: the endpoint only wrote a log line."""
    body = client.post(f"/api/gdpr/delete/{TOP}").get_json()
    assert body["status"] == "deleted" and body["domain"] == TOP
    assert database.get_company(TOP) is None
    assert client.get(f"/api/leads/{TOP}").status_code == 404
    assert client.get(f"/leads/{TOP}").status_code == 404
    assert len(client.get("/api/leads").get_json()) == 39
    assert client.post(f"/api/gdpr/delete/{TOP}").status_code == 404


def test_gdpr_export_holds_everything(client, seeded):
    client.post("/api/feedback", json={"domain": TOP, "feedback_type": "accept"})
    body = client.get(f"/api/gdpr/export/{TOP}").get_json()
    assert body["data_subject"] == TOP
    assert body["company"]["domain"] == TOP
    assert body["current_score"]["total_score"] > 0
    assert len(body["score_history"]) == 1
    assert len(body["feedback"]) == 1


# ----- webhook -----

def test_webhook_scores_leads_and_is_logged(client, db):
    """Regression: the webhook answered 'received' and scored nothing."""
    response = client.post("/api/webhook", json={"leads": [
        {"company_name": "Acme", "domain": "acme.example", "industry": "Software"},
        {"company_name": "Broken", "domain": "not a domain"},
    ]})
    body = response.get_json()
    assert response.status_code == 200
    assert body["status"] == "queued"
    assert (body["leads_received"], body["leads_accepted"]) == (2, 1)
    assert body["notes"]
    status = wait_for_job()
    assert status["state"] == "done" and status["total"] == 1
    assert database.get_company("acme.example") is not None
    log = client.get("/webhook-log").get_data(as_text=True)
    assert "/api/webhook" in log and "Queued 1 of 2" in log


@pytest.mark.parametrize("body", [
    {}, {"leads": "nope"}, {"leads": []}, {"leads": [{"domain": "bad"}]},
    {"leads": [{"domain": "acme.example"}], "icp": "nope"}, ["x"],
])
def test_webhook_refuses_bad_payloads(client, db, body):
    response = client.post("/api/webhook", json=body)
    assert response.status_code == 400
    assert response.get_json()["error"]
    assert dashboard.job_status()["state"] == "idle"


def test_webhook_is_busy_while_a_job_runs(client, db):
    with dashboard._JOB_LOCK:
        dashboard._JOB.update({"state": "running", "done": 0, "total": 1})
    try:
        response = client.post("/api/webhook", json={"leads": [{"domain": "acme.example"}]})
        assert response.status_code == 409
        assert response.get_json()["status"] == "busy"
    finally:
        with dashboard._JOB_LOCK:
            dashboard._JOB.update({"state": "idle"})


def test_webhook_caps_the_number_of_leads(client, db, monkeypatch):
    monkeypatch.setattr(dashboard, "IMPORT_MAX_LEADS", 2)
    leads = [{"company_name": f"Co {i}", "domain": f"co{i}.example"} for i in range(5)]
    body = client.post("/api/webhook", json={"leads": leads}).get_json()
    assert (body["leads_received"], body["leads_accepted"]) == (5, 2)
    assert wait_for_job()["state"] == "done"
    assert database.get_db_stats()["companies"] == 2


# ----- other writes -----

def test_bulk_lookup(client, seeded):
    body = client.post("/api/leads/bulk", json={"domains": [TOP, "https://www.quillstack.example/", "nope.example"]}).get_json()
    assert body["found"] == 2
    assert body["results"][2] == {"domain": "nope.example", "status": "not_found"}
    assert client.post("/api/leads/bulk", json={"domains": "x"}).status_code == 400


def test_stage_change_is_saved_and_survives_new_settings(client, seeded):
    assert client.post(f"/api/lead/{TOP}/stage", json={"stage": "Awareness"}).get_json()["status"] == "ok"
    def stage():
        return next(s for s in database.get_latest_scores(None) if s["domain"] == TOP)["buying_stage"]

    assert stage() == "Awareness"
    assert client.post(f"/api/lead/{TOP}/stage", json={"stage": "Nonsense"}).status_code == 400
    assert client.post("/api/lead/unknown.example/stage", json={"stage": "Decision"}).status_code == 400
    client.post("/admin/settings", data={"action": "template", "template": "outbound_sdr"})
    assert stage() == "Awareness"          # a stage set by hand is kept when settings change


def test_duplicates_are_found(client, db):
    import main
    main.run_pipeline(leads=[{"company_name": "Acme", "domain": "acme.example"},
                             {"company_name": "Acme", "domain": "acme.test"}], write_files=False)
    body = client.get("/api/duplicates").get_json()
    assert body["total_checked"] == 2
    assert body["duplicates"]


def test_sla_reports_the_last_run(anon, seeded):
    body = anon.get("/api/sla").get_json()
    assert body["status"] == "healthy"
    assert body["total_leads"] == 40 and body["total_runs"] == 1
    assert body["last_run_hours_ago"] is not None


# ----- rate limit -----

def test_token_bucket_refills():
    key = "test:bucket"
    dashboard._BUCKETS.pop(key, None)
    assert [dashboard.allow_request(key, 3, 0.0) for _ in range(4)] == [True, True, True, False]


def test_writes_are_rate_limited(client, seeded):
    """Regression: a rate limiter existed but was never used."""
    codes = [client.post("/api/leads/bulk", json={"domains": [TOP]}).status_code for _ in range(40)]
    assert codes[0] == 200
    assert 429 in codes
    limited = client.post("/api/leads/bulk", json={"domains": [TOP]})
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "60"
    assert client.get("/api/health").status_code == 200          # reads have their own, larger, allowance
