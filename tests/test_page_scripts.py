"""
The JavaScript inside the pages.

A single broken line stops a whole script block, so every button that needs
it goes dead while the page still looks fine. These tests read the scripts the
way a browser would.
"""
import re
import shutil
import subprocess

import pytest

import dashboard

PAGES = [
    "/", "/leads", "/leads/brightloop.example", "/leads/halcyondice.example", "/import", "/kanban", "/routing",
    "/abm", "/compare?domains=brightloop.example,quillstack.example", "/analytics", "/velocity", "/geo",
    "/leaderboard", "/runs", "/runs/1", "/quality", "/integrations", "/marketplace", "/workflows",
    "/champion-challenger", "/api-docs", "/webhook-log", "/admin/settings", "/admin/users",
]
SCRIPT = re.compile(r"<script(?P<attrs>[^>]*)>(?P<body>.*?)</script>", re.DOTALL)


def inline_scripts(html):
    return [m.group("body") for m in SCRIPT.finditer(html) if "src=" not in m.group("attrs") and m.group("body").strip()]


def test_search_box_results_are_built_without_nested_quotes(seeded_client):
    """
    Regression: the search box wrote onclick="location.href=''+p.url+''" into the page.
    That is a syntax error, so the browser dropped the whole main script and the theme
    button, search box, bell, Load Sample Data, feedback buttons and Compare did nothing.
    """
    html = seeded_client.get("/").get_data(as_text=True)
    assert "location.href=''+" not in html
    assert "function renderCmd" in html and "function toggleTheme" in html


def test_tier_thresholds_are_set_before_any_script_uses_them(seeded_client):
    html = seeded_client.get("/").get_data(as_text=True)
    first_definition = html.index("const HOT_MIN=")
    uses = [m.start() for m in re.finditer(r"HOT_MIN", html)]
    assert html.count("const HOT_MIN=") == 1
    assert min(uses) == first_definition + len("const ")


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed, so the scripts cannot be parsed here")
def test_every_inline_script_on_every_page_parses(seeded_client, anon, tmp_path):
    """Each inline script must be valid JavaScript. Checked with `node --check`, which parses and does not run."""
    pages = [(path, seeded_client.get(path)) for path in PAGES]
    pages.append(("/login", anon.get("/login")))
    seen, problems = {}, []
    for path, response in pages:
        assert response.status_code == 200, path
        for body in inline_scripts(response.get_data(as_text=True)):
            seen.setdefault(body, path)
    assert len(seen) >= 5
    for number, (body, path) in enumerate(seen.items()):
        target = tmp_path / f"script_{number}.js"
        target.write_text(body, encoding="utf-8")
        result = subprocess.run(["node", "--check", str(target)], capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            problems.append(f"{path}: {result.stderr.strip().splitlines()[-1] if result.stderr.strip() else 'parse error'}")
    assert not problems, problems


def test_dashboard_refuses_to_start_on_a_busy_port(db, monkeypatch, capsys):
    """Regression: on Windows a second copy started on the same port with no error at all."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(8)      # room for both checks below to connect
        port = busy.getsockname()[1]
        assert dashboard.port_in_use(port) is True
        monkeypatch.setattr(dashboard, "DASHBOARD_PORT", port)
        with pytest.raises(SystemExit) as stopped:
            dashboard.run_dashboard()
        assert stopped.value.code == 1
        out = capsys.readouterr().out
        assert "already in use" in out and "DASHBOARD_PORT" in out
    assert dashboard.port_in_use(port) is False
