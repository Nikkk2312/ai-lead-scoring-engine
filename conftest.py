"""
Test setup. Runs before any app module is imported.

Every test uses a throwaway database in the system temp folder, so running
the tests never touches lead_scorer.db. The LLM is switched off and every
outside service is blanked, so no test sends anything anywhere.
"""
import os
import pathlib
import sys
import tempfile
import time

import pytest

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="lead-scorer-tests-"))
os.environ["DATABASE_URL"] = "sqlite:///" + (_TMP / "test.db").as_posix()
os.environ["LLM_ENABLED"] = "off"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "changeme"
os.environ["DASHBOARD_SECRET_KEY"] = "pytest-only-secret-key"
os.environ["DEMO_MODE"] = "false"
os.environ.pop("RENDER", None)
os.environ.pop("PORT", None)
for _name in ("API_KEY", "SLACK_WEBHOOK_URL", "SMTP_HOST", "SMTP_USER", "SMTP_PASS", "NOTIFY_EMAIL_TO",
              "HUBSPOT_API_KEY", "APOLLO_API_KEY", "GOOGLE_SERVICE_ACCOUNT_FILE",
              "GOOGLE_OAUTH_CLIENT_FILE", "GOOGLE_SHEET_ID"):
    os.environ[_name] = ""

sys.path.insert(0, str(pathlib.Path(__file__).parent))

import dashboard  # noqa: E402
import database  # noqa: E402
import sample_data  # noqa: E402

_real_connection = database.get_connection


def _fast_connection():
    """Same database, but without waiting for the disk after every write. Tests only."""
    conn = _real_connection()
    conn.execute("PRAGMA synchronous=OFF")
    return conn


database.get_connection = _fast_connection


def _quick_hash(password: str) -> str:
    """Same salted scheme the app can verify, with a tiny work factor so the tests stay fast."""
    from werkzeug.security import generate_password_hash
    return generate_password_hash(password, method="pbkdf2:sha256:1000")


database.hash_password = _quick_hash


def _reset_state():
    conn = database.get_connection()
    conn.execute("PRAGMA foreign_keys=OFF")
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    for table in tables:
        conn.execute(f"DELETE FROM {table}")
    try:
        conn.execute("DELETE FROM sqlite_sequence")     # ids start at 1 again
    except Exception:
        pass
    conn.commit()
    conn.close()
    database.init_db()
    dashboard._BUCKETS.clear()
    dashboard._DEMO_LOGIN["hash"] = None
    with dashboard._JOB_LOCK:
        dashboard._JOB.clear()
        dashboard._JOB.update({"state": "idle"})


def wait_for_job(timeout: float = 90) -> dict:
    """Wait for the background scoring job to end, then return its status."""
    end = time.time() + timeout
    while time.time() < end:
        status = dashboard.job_status()
        if status.get("state") != "running":
            return status
        time.sleep(0.05)
    raise AssertionError("The scoring job did not finish in time")


@pytest.fixture()
def db():
    """An empty database with only the default admin user."""
    wait_for_job()
    database.init_db()
    _reset_state()
    yield database
    wait_for_job()


_SEEDED_ROWS = {}


def _all_tables(conn):
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]


@pytest.fixture()
def seeded(db):
    """
    The database holding the 40 built-in sample companies.

    The sample data is scored by the engine once. Later tests get a copy of
    those rows, which is much quicker than scoring 40 companies again.
    """
    conn = database.get_connection()
    if not _SEEDED_ROWS:
        conn.close()
        assert sample_data.seed_sample_data() == 40
        conn = database.get_connection()
        for table in _all_tables(conn):
            _SEEDED_ROWS[table] = [tuple(row) for row in conn.execute(f"SELECT * FROM {table}")]
    else:
        conn.execute("PRAGMA foreign_keys=OFF")
        for table, rows in _SEEDED_ROWS.items():
            conn.execute(f"DELETE FROM {table}")
            if rows:
                marks = ",".join("?" * len(rows[0]))
                conn.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
        conn.commit()
    conn.close()
    dashboard._DEMO_LOGIN["hash"] = None
    return db


@pytest.fixture()
def app(db):
    application = dashboard.create_app()
    application.config["TESTING"] = True
    return application


@pytest.fixture()
def anon(app):
    """A client that is not signed in."""
    return app.test_client()


@pytest.fixture()
def client(app):
    """A client signed in as the admin."""
    c = app.test_client()
    response = c.post("/login", data={"username": "admin", "password": "changeme"})
    assert response.status_code == 302
    return c


@pytest.fixture()
def seeded_client(seeded, client):
    return client
