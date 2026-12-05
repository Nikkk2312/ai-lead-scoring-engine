"""
Features 17, 41-47, 50: Advanced signal detection - job news, funding news,
headcount growth, tech-stack change, news sentiment, website-change monitor,
event/webinar mentions, intent keyword scanning, score-change alerts.

News comes from the public Google News RSS feed (no key needed). One request
per company feeds the job, funding and sentiment signals. Only headlines that
start with the company name are used, so a story that merely mentions the
company is not counted as news about it.
"""
import re
import json
import html
import requests
from config import INTENT_KEYWORDS, LLM_CONFIG
from database import (
    get_company_score_history, get_company, cache_get, cache_set, cache_key_for,
)
from llm_engine import llm_available

NEWS_FEED_URL = "https://news.google.com/rss/search"
NEWS_HEADERS = {"User-Agent": "ai-lead-scoring-engine/3.1 (open-source lead scoring tool)"}
NEWS_CACHE_HOURS = 24

# A funding headline names a round or an amount of money...
FUNDING_ROUND = re.compile(
    r"\b(series [a-h]\b|pre-seed|seed round|seed funding|funding round|investment round|growth round|financing round)",
    re.IGNORECASE,
)
FUNDING_MONEY = re.compile(
    r"([$\u20ac\u00a3]\s?\d[\d.,]*\s?(k|m|mn|b|bn|million|billion)?\b|\b\d[\d.,]*\s?(million|billion|mn|bn)\b)",
    re.IGNORECASE,
)
# ...and says that this company is the one raising it.
RAISE_VERBS = (r"raises|raised|raise|secures|secured|lands|landed|closes|closed|bags|nabs|snags|gets|"
               r"announces|announced|completes|completed|receives|received|scores|pulls in|picks up")
HIRING_PATTERN = re.compile(r"\b(hiring|to hire|new jobs|adds jobs|expands team|recruiting)\b", re.IGNORECASE)
POSITIVE_WORDS = ("raises", "raised", "launch", "launches", "growth", "record", "expands",
                  "expansion", "acquires", "partnership", "wins", "profit", "milestone")
NEGATIVE_WORDS = ("layoff", "layoffs", "lawsuit", "sued", "breach", "fine", "fined", "bankrupt",
                  "bankruptcy", "cuts", "probe", "outage", "recall", "fraud", "shuts down")


def fetch_company_news(company_name: str, days: int = 180) -> list[dict]:
    """Recent headlines about a company. Returns [] on any network problem."""
    name = (company_name or "").strip()
    if len(name) < 2:
        return []
    ck = cache_key_for("news", f"{name.lower()}:{days}")
    cached = cache_get(ck)
    if cached:
        return json.loads(cached)
    try:
        resp = requests.get(
            NEWS_FEED_URL,
            params={"q": f'"{name}" when:{days}d', "hl": "en-US", "gl": "US", "ceid": "US:en"},
            timeout=10, headers=NEWS_HEADERS,
        )
        resp.raise_for_status()
    except requests.RequestException:
        return []
    items = []
    for raw_title, pub in re.findall(r"<item><title>(.*?)</title>.*?<pubDate>(.*?)</pubDate>", resp.text, flags=re.S):
        title = html.unescape(raw_title).strip()
        if _is_about(title, name):
            items.append({"title": title[:300], "published": pub.strip()})
    items = items[:30]
    cache_set(ck, json.dumps(items), ttl_hours=NEWS_CACHE_HOURS)
    return items


def _is_about(title: str, company_name: str) -> bool:
    """True when the headline starts with the company name (after a short tag like 'Exclusive:')."""
    cleaned = re.sub(r"^\s*(exclusive|report|breaking|update|analysis)\s*[:|\-]\s*", "", title, flags=re.IGNORECASE)
    return re.match(re.escape(company_name) + r"(?![a-z0-9])", cleaned, flags=re.IGNORECASE) is not None


def scan_job_rss(company_name: str, domain: str, news: list[dict] = None) -> dict:
    """Feature 17: Hiring news from the free news feed."""
    result = {"job_count": 0, "source": None, "roles": []}
    items = fetch_company_news(company_name) if news is None else news
    hits = [n["title"] for n in items if HIRING_PATTERN.search(n["title"])]
    if hits:
        result["job_count"] = len(hits)
        result["source"] = "google_news_rss"
        result["roles"] = hits[:3]
    return result


def is_funding_headline(title: str, company_name: str) -> bool:
    """
    True when a headline says that this company raised money.

    Two things must hold. The headline names a round or an amount. And the
    company is the one raising it: its name comes right before the verb
    ("Acme raises $20M"), owns the round ("Acme's Series B"), or is the
    target ("leads $50M round in Acme"). A headline about "Acme Research"
    is not a headline about "Acme".
    """
    if not (FUNDING_ROUND.search(title) or FUNDING_MONEY.search(title)):
        return False
    name = re.escape((company_name or "").strip())
    if not name:
        return False
    apostrophe = r"(?:'s|\u2019s)"
    subject = re.search(
        r"(?<![\w-])" + name + r"(?:,? (?:inc|corp|ltd|llc|co)\.?)?\s+(?:(?:has|have|just|also|now)\s+)*(?:"
        + RAISE_VERBS + r")\b", title, re.IGNORECASE)
    owner = re.search(
        r"(?<![\w-])" + name + apostrophe + r"\s[^,;:|]{0,60}\b(round|funding|financing|raise|series [a-h])\b",
        title, re.IGNORECASE)
    target = re.search(
        r"\b(?:in|into|for|backs|funds)\s+" + name + r"(?![\w-])(?!\s+[A-Z][a-z])", title)
    return bool(subject or owner or target)


def detect_funding_news(company_name: str, domain: str, news: list[dict] = None) -> dict:
    """Feature 41: Detect recent funding/raises as timing signals."""
    result = {"has_funding_signal": False, "detail": None}
    items = fetch_company_news(company_name) if news is None else news
    for n in items:
        if is_funding_headline(n["title"], company_name):
            result["has_funding_signal"] = True
            result["detail"] = n["title"][:300]
            result["published"] = n.get("published")
            break
    return result


_UNSET = object()


def track_headcount_trend(domain: str, current_jobs: int, previous=_UNSET) -> dict:
    """
    Feature 42: Compare current job count to the last run.

    `previous` is the company row as it was before this run. The pipeline reads
    it before saving the new data; when it is not passed the row is read here.
    """
    result = {"trend": "stable", "previous_count": None}
    existing = get_company(domain) if previous is _UNSET else previous
    current_jobs = current_jobs or 0
    if existing and existing.get("careers_jobs_count") is not None:
        prev = existing["careers_jobs_count"]
        result["previous_count"] = prev
        if current_jobs > prev + 2:
            result["trend"] = "growing"
        elif current_jobs < prev - 2:
            result["trend"] = "shrinking"
    return result


def detect_tech_changes(domain: str, current_tech: list[str], previous=_UNSET) -> dict:
    """Feature 43: Flag when a company adopts/drops a relevant tool."""
    result = {"added": [], "removed": [], "changed": False}
    existing = get_company(domain) if previous is _UNSET else previous
    if existing and existing.get("tech_stack"):
        prev_tech = existing["tech_stack"]
        if isinstance(prev_tech, str):
            try:
                prev_tech = json.loads(prev_tech)
            except json.JSONDecodeError:
                prev_tech = []
        prev_set = set(prev_tech)
        curr_set = set(current_tech)
        result["added"] = sorted(curr_set - prev_set)
        result["removed"] = sorted(prev_set - curr_set)
        result["changed"] = bool(result["added"] or result["removed"])
    return result


def analyze_news_sentiment(company_name: str, news: list[dict] = None) -> dict:
    """Feature 44: Positive/negative news classification (LLM when on, keyword count when off)."""
    result = {"sentiment": "neutral", "summary": None, "method": None}
    items = fetch_company_news(company_name) if news is None else news
    if not items:
        return result
    text = " | ".join(n["title"] for n in items[:8])
    result["summary"] = text[:300]

    if llm_available():
        try:
            llm_resp = requests.post(
                f"{LLM_CONFIG['base_url']}/api/generate",
                json={
                    "model": LLM_CONFIG["model"],
                    "prompt": f'Classify the sentiment of these news headlines about {company_name} as "positive", "negative", or "neutral". Respond with ONLY one word.\n\nHeadlines: {text[:500]}',
                    "stream": False,
                    "options": {"temperature": 0.1, "num_predict": 10},
                },
                timeout=60,
            )
            sentiment = llm_resp.json().get("response", "").strip().lower()
            if "positive" in sentiment or "negative" in sentiment:
                result["sentiment"] = "positive" if "positive" in sentiment else "negative"
                result["method"] = "llm"
                return result
        except (requests.RequestException, ValueError):
            pass

    low = text.lower()
    pos = sum(1 for w in POSITIVE_WORDS if re.search(r"\b" + re.escape(w) + r"\b", low))
    neg = sum(1 for w in NEGATIVE_WORDS if re.search(r"\b" + re.escape(w) + r"\b", low))
    if pos > neg:
        result["sentiment"] = "positive"
    elif neg > pos:
        result["sentiment"] = "negative"
    result["method"] = "keywords"
    return result


def detect_website_changes(domain: str, current_hash: str, previous=_UNSET) -> dict:
    """Feature 45: Detect website content changes between runs."""
    result = {"changed": False, "previous_hash": None}
    existing = get_company(domain) if previous is _UNSET else previous
    if existing and existing.get("site_text_hash") and current_hash:
        result["previous_hash"] = existing["site_text_hash"]
        if existing["site_text_hash"] != current_hash:
            result["changed"] = True
    return result


def scan_events(site_text: str) -> list[str]:
    """Feature 46: Surface conference or webinar activity."""
    if not site_text:
        return []
    patterns = [
        r'\b(webinar|conference|summit|meetup|workshop|demo day|hackathon)\b',
        r'\b(aws re:invent|dreamforce|saastr|web summit|google next|microsoft ignite)\b',
    ]
    mentions = []
    text_lower = site_text.lower()
    for pattern in patterns:
        matches = re.findall(pattern, text_lower)
        mentions.extend(matches)
    return sorted(set(mentions))


def scan_intent_keywords(site_text: str) -> list[str]:
    """Feature 47: Scan site for buying-intent language."""
    if not site_text:
        return []
    found = []
    text_lower = site_text.lower()
    for kw in INTENT_KEYWORDS:
        if kw.lower() in text_lower:
            found.append(kw)
    return found


def check_score_changes(domain: str, new_score: int, new_tier: str) -> dict:
    """Feature 50: Notify when a company crosses into Hot."""
    result = {"tier_changed": False, "score_delta": 0, "prev_tier": None, "became_hot": False}
    history = get_company_score_history(domain)
    if history:
        prev = history[0]
        result["prev_tier"] = prev["tier"]
        result["score_delta"] = new_score - prev["total_score"]
        if prev["tier"] != new_tier:
            result["tier_changed"] = True
        if prev["tier"] != "Hot" and new_tier == "Hot":
            result["became_hot"] = True
    return result


def gather_signals(lead: dict, previous=_UNSET, network: bool = True) -> dict:
    """
    Gather all advanced signals for a lead.

    previous: the company row from before this run (for the change checks).
    network:  False skips the news lookups (used by --fast and for sample domains).
    """
    domain = lead.get("domain", "")
    company = lead.get("company_name", "")
    site_text = lead.get("site_text", "")
    current_hash = lead.get("site_text_hash", "")
    tech = lead.get("tech_stack") or []
    if previous is _UNSET:
        previous = get_company(domain)

    signals = {}

    # Features 17, 41, 44: one news lookup feeds all three
    news = fetch_company_news(company) if network else []
    signals["job_rss"] = scan_job_rss(company, domain, news)
    signals["funding"] = detect_funding_news(company, domain, news)
    signals["news_sentiment"] = analyze_news_sentiment(company, news)

    # Feature 42: Headcount trend
    jobs_count = lead.get("careers_jobs_count", 0)
    signals["headcount_trend"] = track_headcount_trend(domain, jobs_count, previous)

    # Feature 43: Tech changes
    signals["tech_changes"] = detect_tech_changes(domain, tech, previous)

    # Feature 45: Website changes
    signals["website_changes"] = detect_website_changes(domain, current_hash, previous)

    # Feature 46: Events
    signals["events"] = scan_events(site_text)

    # Feature 47: Intent keywords
    signals["intent_keywords"] = scan_intent_keywords(site_text)

    return signals


def signal_flags(signals: dict) -> dict:
    """The timing signals that feed the intent score, in a small form that is saved with the company."""
    flags = {}
    funding = signals.get("funding") or {}
    if funding.get("has_funding_signal"):
        flags["funding"] = funding.get("detail") or "funding news"
    trend = (signals.get("headcount_trend") or {}).get("trend")
    if trend and trend != "stable":
        flags["headcount_trend"] = trend
    added = (signals.get("tech_changes") or {}).get("added") or []
    if added:
        flags["tech_added"] = added
    if (signals.get("website_changes") or {}).get("changed"):
        flags["website_changed"] = True
    sentiment = (signals.get("news_sentiment") or {}).get("sentiment")
    if sentiment and sentiment != "neutral":
        flags["news_sentiment"] = sentiment
    return flags
