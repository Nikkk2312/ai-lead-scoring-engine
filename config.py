"""
Features 24, 25, 26, 40: Configurable scoring weights, multiple ICP profiles,
negative/disqualifier rules, secrets/config separation.
"""
import os
import secrets
import sys
from pathlib import Path

BASE_DIR = Path(__file__).parent

# Load .env if present
_env_path = BASE_DIR / ".env"
if _env_path.exists():
    for line in _env_path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            os.environ.setdefault(key.strip(), val)


def _env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    """Read a whole number from the environment. A bad value falls back to the default."""
    raw = os.getenv(name, "")
    try:
        return int(raw) if raw.strip() else default
    except ValueError:
        print(f"[CONFIG] {name}={raw!r} is not a whole number. Using {default}.", file=sys.stderr)
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "")
    try:
        return float(raw) if raw.strip() else default
    except ValueError:
        print(f"[CONFIG] {name}={raw!r} is not a number. Using {default}.", file=sys.stderr)
        return default

# --- Feature 40: Secrets/config separation ---
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:8b")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///lead_scorer.db")
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = _env_int("SMTP_PORT", 587)
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
NOTIFY_EMAIL_TO = os.getenv("NOTIFY_EMAIL_TO", "")
HUBSPOT_API_KEY = os.getenv("HUBSPOT_API_KEY", "")
APOLLO_API_KEY = os.getenv("APOLLO_API_KEY", "")
GOOGLE_SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "")
GOOGLE_OAUTH_CLIENT_FILE = os.getenv("GOOGLE_OAUTH_CLIENT_FILE", "")
GOOGLE_SHEET_ID = os.getenv("GOOGLE_SHEET_ID", "")
# Honor a generic PORT env var first so hosted platforms (HuggingFace Spaces,
# Render, Railway, Codespaces, Heroku) that inject $PORT work out of the box.
DASHBOARD_PORT = _env_int("PORT", _env_int("DASHBOARD_PORT", 5000))
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "changeme")
CRON_EXPRESSION = os.getenv("CRON_EXPRESSION", "0 6 * * 1")

# LLM reasoning: "auto" uses Ollama when it answers, "off" never calls it.
LLM_ENABLED = os.getenv("LLM_ENABLED", "auto").strip().lower()
# Optional key for the REST API. Empty means the API is open (fine for local use).
API_KEY = os.getenv("API_KEY", "").strip()
# Demo mode protects the shared login on a public demo (no password change, no user delete).
# Public demo guard. On by default only on Render while the documented demo
# login is still in use, so a visitor cannot lock everyone else out.
ON_RENDER = os.getenv("RENDER", "").strip().lower() == "true"
DEMO_MODE = _env_bool("DEMO_MODE", ON_RENDER and ADMIN_PASSWORD == "changeme")
# Where the dashboard listens. Local runs stay on this machine only; a host
# that sets PORT (Render, Docker and similar) needs every interface.
DASHBOARD_HOST = os.getenv("DASHBOARD_HOST", "").strip() or (
    "0.0.0.0" if (os.getenv("PORT") or ON_RENDER) else "127.0.0.1")
# Limits for scoring started from the web (Import page and webhook).
IMPORT_MAX_LEADS = _env_int("IMPORT_MAX_LEADS", 25)
# Set to true only if you need to score hosts on a private network.
ALLOW_PRIVATE_HOSTS = _env_bool("ALLOW_PRIVATE_HOSTS", False)


def resolve_db_path(url: str | None = None) -> str:
    """
    Where the SQLite file lives.

    DATABASE_URL can be:
      sqlite:///lead_scorer.db        a file next to the code (the default)
      sqlite:////app/data/leads.db    an absolute path (four slashes)
      C:/data/leads.db or ./leads.db  a plain file path
    Other databases (for example PostgreSQL) are not supported yet.
    """
    default = BASE_DIR / DB_FILE
    url = (url if url is not None else DATABASE_URL).strip()
    if not url:
        return str(default)
    if url.startswith("sqlite:///"):
        raw = url[len("sqlite:///"):]
    elif "://" in url:
        scheme = url.split("://", 1)[0]
        if scheme not in _WARNED_SCHEMES:
            _WARNED_SCHEMES.add(scheme)
            print(f"[CONFIG] DATABASE_URL uses '{scheme}', which is not supported yet. "
                  f"Only SQLite works. Using {default} instead.", file=sys.stderr)
        return str(default)
    else:
        raw = url
    if not raw or raw == ":memory:":
        return str(default)
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    return str(path)


_WARNED_SCHEMES: set = set()
_PLACEHOLDER_SECRETS = {"", "dev-secret-key", "demo-secret-key", "change-me-to-random-string"}


def resolve_secret_key() -> str:
    """
    Session signing key for the dashboard.

    If DASHBOARD_SECRET_KEY is unset or still a placeholder, a random key is
    made once and kept in a file next to the database, so nobody runs with a
    key that is printed in the docs.
    """
    key = os.getenv("DASHBOARD_SECRET_KEY", "").strip()
    if key not in _PLACEHOLDER_SECRETS:
        return key
    key_file = Path(resolve_db_path()).parent / ".dashboard_secret"
    try:
        if key_file.exists():
            saved = key_file.read_text(encoding="utf-8").strip()
            if saved:
                return saved
        key = secrets.token_hex(32)
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_text(key, encoding="utf-8")
        return key
    except OSError:
        return secrets.token_hex(32)

# --- Feature 25: Multiple ICP Profiles ---
ICPS = {
    "default": {
        "name": "Mid-Market B2B SaaS",
        "target_geos": ["United States", "Canada", "United Kingdom", "Germany", "Australia"],
        "target_industries": [
            "software", "saas", "technology", "cloud", "fintech",
            "artificial intelligence", "machine learning", "data",
            "e-commerce", "digital", "internet", "automation",
        ],
        "positive_tech_signals": [
            "segment", "hubspot", "marketo", "intercom", "drift",
            "salesforce", "google tag manager", "gtm.js", "mixpanel",
            "amplitude", "hotjar", "clearbit", "6sense", "gong",
        ],
        "negative_tech_signals": [],
        "ideal_age_min": 2,
        "ideal_age_max": 20,
        "ideal_employee_min": 50,
        "ideal_employee_max": 5000,
        # Feature 26: Negative/disqualifier rules
        "disqualifiers": {
            "blocked_geos": ["North Korea", "Iran", "Syria"],
            "blocked_industries": ["gambling", "tobacco", "weapons"],
            "blocked_domains": [],
            "max_employee_count": 50000,
        },
        # Feature 75: Calendar/booking link
        "booking_link": "",
    },
    "enterprise": {
        "name": "Enterprise Tech",
        "target_geos": ["United States", "United Kingdom", "Germany", "Japan"],
        "target_industries": [
            "enterprise software", "cloud computing", "cybersecurity",
            "infrastructure", "devops", "platform",
        ],
        "positive_tech_signals": [
            "salesforce", "marketo", "6sense", "gong", "outreach",
            "zoominfo", "snowflake", "datadog",
        ],
        "negative_tech_signals": [],
        "ideal_age_min": 5,
        "ideal_age_max": 30,
        "ideal_employee_min": 500,
        "ideal_employee_max": 50000,
        "disqualifiers": {
            "blocked_geos": [],
            "blocked_industries": [],
            "blocked_domains": [],
            "max_employee_count": 100000,
        },
        "booking_link": "",
    },
    "smb": {
        "name": "SMB / Startup",
        "target_geos": ["United States", "Canada", "United Kingdom", "Australia", "India"],
        "target_industries": [
            "software", "saas", "e-commerce", "marketplace", "fintech",
            "healthtech", "edtech", "proptech",
        ],
        "positive_tech_signals": [
            "hubspot", "intercom", "segment", "mixpanel", "stripe",
            "google tag manager",
        ],
        "negative_tech_signals": [],
        "ideal_age_min": 0,
        "ideal_age_max": 8,
        "ideal_employee_min": 5,
        "ideal_employee_max": 200,
        "disqualifiers": {
            "blocked_geos": [],
            "blocked_industries": [],
            "blocked_domains": [],
            "max_employee_count": 500,
        },
        "booking_link": "",
    },
}

# Convenience: default ICP
ICP = ICPS["default"]

# --- Feature 24: Configurable scoring weights (must sum to 60) ---
RULE_WEIGHTS = {
    "geo_match": 12,
    "industry_match": 15,
    "tech_signals": 12,
    "company_age": 8,
    "employee_fit": 8,
    "website_quality": 5,
}
assert sum(RULE_WEIGHTS.values()) == 60

# --- LLM scorer config ---
LLM_CONFIG = {
    "model": OLLAMA_MODEL,
    "base_url": OLLAMA_BASE_URL,
    "max_score": 40,
    "timeout": _env_int("LLM_TIMEOUT_SECONDS", 120),
}

# --- Tier thresholds (Feature 7: configurable) ---
TIER_THRESHOLDS = {
    "hot_min": _env_int("TIER_HOT_MIN", 70),
    "warm_min": _env_int("TIER_WARM_MIN", 40),
}
TIERS = {
    "Hot": (TIER_THRESHOLDS["hot_min"], 100),
    "Warm": (TIER_THRESHOLDS["warm_min"], TIER_THRESHOLDS["hot_min"] - 1),
    "Cold": (0, TIER_THRESHOLDS["warm_min"] - 1),
}

# --- Feature 1-4: Tri-dimensional scoring weights (Fit / Engagement / Intent) ---
SCORE_DIMENSIONS = {
    "fit_weight": _env_float("SCORE_FIT_WEIGHT", 0.40),
    "engagement_weight": _env_float("SCORE_ENGAGEMENT_WEIGHT", 0.35),
    "intent_weight": _env_float("SCORE_INTENT_WEIGHT", 0.25),
}

# --- Feature 5: Score decay config ---
SCORE_DECAY = {
    "enabled": os.getenv("SCORE_DECAY_ENABLED", "true").lower() == "true",
    "interval_days": _env_int("SCORE_DECAY_INTERVAL_DAYS", 30),
    "rate": _env_float("SCORE_DECAY_RATE", 0.10),  # 10% per interval
    "mode": os.getenv("SCORE_DECAY_MODE", "linear"),  # linear or exponential
}

# --- Feature 9: Scoring model templates ---
SCORING_TEMPLATES = {
    "enterprise_abm": {"fit_weight": 0.70, "engagement_weight": 0.20, "intent_weight": 0.10},
    "outbound_sdr": {"fit_weight": 0.50, "engagement_weight": 0.30, "intent_weight": 0.20},
    "plg_inbound": {"fit_weight": 0.30, "engagement_weight": 0.45, "intent_weight": 0.25},
    "balanced": {"fit_weight": 0.40, "engagement_weight": 0.35, "intent_weight": 0.25},
}

# --- Feature 6: Negative scoring rules ---
NEGATIVE_SCORE_RULES = {
    "competitor_email_domains": ["gmail.com", "yahoo.com", "hotmail.com"],
    "careers_page_visit": -5,
    "unsubscribe": -15,
    "competitor_domain": -20,
    "no_engagement_days": 90,
    "no_engagement_penalty": -10,
}

# --- Feature 88: Buying stages (6sense-inspired) ---
BUYING_STAGES = {
    "Target": {"min_score": 0, "max_score": 19, "description": "Not in-market"},
    "Awareness": {"min_score": 20, "max_score": 39, "description": "Top of funnel"},
    "Consideration": {"min_score": 40, "max_score": 59, "description": "Evaluating options"},
    "Decision": {"min_score": 60, "max_score": 79, "description": "Active buying signals"},
    "Purchase": {"min_score": 80, "max_score": 100, "description": "Ready to buy"},
}

# --- Feature 36: Rate limiting ---
RATE_LIMIT = {
    "requests_per_second": 2,
    "delay_between_companies": 1.0,
}

# --- Feature 38: Caching ---
CACHE_TTL_HOURS = 72

# --- Feature 47: Intent keywords ---
INTENT_KEYWORDS = [
    "request a demo", "book a demo", "get started", "free trial",
    "pricing", "compare", "alternative to", "migrate from",
    "looking for", "evaluate", "implement", "solution for",
    "roi calculator", "case study", "vs ",
]

# --- Feature 60: Competitors to detect ---
COMPETITORS = [
    "salesforce", "hubspot", "marketo", "outreach", "salesloft",
    "apollo", "zoominfo", "clearbit", "6sense", "gong",
    "drift", "intercom", "pardot",
]

# --- Output ---
OUTPUT_FILE = "scored_leads.xlsx"
OUTPUT_CSV = "scored_leads.csv"
DB_FILE = "lead_scorer.db"

# Share of the final score that comes from the rules when the LLM also scored the lead.
RULES_SHARE = 0.7
LLM_SHARE = 0.3

DASHBOARD_SECRET_KEY = resolve_secret_key()
