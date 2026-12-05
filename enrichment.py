"""
Features 5-9, 16-23, 36-38, 43, 45, 52, 60: Full enrichment pipeline with
website fetch, text extract, Wikidata, tech detection, careers scraping,
social discovery, favicon, email pattern, LLM description/industry/employee,
rate limiting, retry, caching, tech change detection, website change monitor,
incremental enrichment, competitor detection.
"""
import re
import json
import time
import socket
import hashlib
import ipaddress
import requests
import urllib3
from urllib.parse import urlsplit, urljoin
from datetime import datetime
from bs4 import BeautifulSoup
from config import RATE_LIMIT, COMPETITORS, LLM_CONFIG, ALLOW_PRIVATE_HOSTS
from database import cache_get, cache_set, cache_key_for, get_company
from llm_engine import llm_available, mark_llm_down

# Domains under these endings are reserved for examples and tests (RFC 2606 / 6761).
# They never have a website, so no network lookups are made for them.
RESERVED_TLDS = (".example", ".test", ".invalid", ".localhost", ".local")

# Columns a CSV may already carry. They are kept when the web lookup finds nothing better.
PROVIDED_FIELDS = ("hq_country", "industry", "founding_year", "employee_estimate",
                   "description", "tech_stack", "social_linkedin")


TECH_PATTERNS = {
    "Google Analytics": [r"google-analytics\.com", r"gtag\(", r"googletagmanager\.com/gtag"],
    "Google Tag Manager": [r"googletagmanager\.com", r"gtm\.js"],
    "HubSpot": [r"hubspot\.com", r"hs-scripts\.com", r"hbspt\."],
    "Segment": [r"segment\.com/analytics", r"cdn\.segment\.com", r"segment\.io"],
    "Intercom": [r"intercom\.io", r"widget\.intercom"],
    "Drift": [r"drift\.com", r"js\.driftt\.com"],
    "Mixpanel": [r"mixpanel\.com"],
    "Amplitude": [r"amplitude\.com", r"cdn\.amplitude"],
    "Hotjar": [r"hotjar\.com", r"static\.hotjar"],
    "Salesforce": [r"salesforce\.com", r"pardot\.com", r"force\.com"],
    "Marketo": [r"marketo\.com", r"munchkin\.marketo"],
    "WordPress": [r"wp-content", r"wp-includes"],
    "Shopify": [r"cdn\.shopify", r"shopify\.com"],
    "React/Next.js": [r"__NEXT_DATA__", r"_next/static"],
    "Cloudflare": [r"cdnjs\.cloudflare\.com", r"cloudflareinsights\.com", r"cdn-cgi/", r"cf-ray"],
    "Stripe": [r"js\.stripe\.com", r"stripe\.js"],
    "Zendesk": [r"zendesk\.com", r"zdassets\.com"],
    "Clearbit": [r"clearbit\.com", r"clearbit\.js"],
    "6sense": [r"6sense\.com", r"6sc\.co"],
    "Gong": [r"gong\.io"],
    "Outreach": [r"outreach\.io"],
    "ZoomInfo": [r"zoominfo\.com"],
    "Heap": [r"heap\.io", r"heapanalytics"],
    "FullStory": [r"fullstory\.com"],
    "Pendo": [r"pendo\.io"],
    "LaunchDarkly": [r"launchdarkly\.com"],
    "Datadog": [r"datadoghq\.com", r"datadog-rum", r"dd_rum"],
    "Sentry": [r"sentry\.io", r"sentry-cdn"],
}

REQUEST_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_last_request_time = 0


def _rate_limit():
    """Feature 36: Polite delay between requests."""
    global _last_request_time
    elapsed = time.time() - _last_request_time
    min_interval = 1.0 / RATE_LIMIT["requests_per_second"]
    if elapsed < min_interval:
        time.sleep(min_interval - elapsed)
    _last_request_time = time.time()


# ---------------------------------------------------------------------------
# Safe fetching of URLs built from lead data
#
# A lead list is outside input. Its domains decide which hosts this program
# calls, so every such fetch goes through safe_get() below:
#   1. only http and https, no user names in the address, no bare IP addresses
#   2. the host is resolved once and EVERY address it resolves to must be public
#   3. the connection is made to the address that was checked, so a second DNS
#      answer cannot swap the target (TLS still checks the certificate against
#      the host name)
#   4. redirects are not followed automatically: each Location goes through
#      steps 1 to 3 again, at most MAX_REDIRECTS times
#   5. the response is cut at MAX_RESPONSE_BYTES and read against a deadline
# ---------------------------------------------------------------------------
MAX_REDIRECTS = 3
MAX_RESPONSE_BYTES = 2_000_000
REDIRECT_CODES = (301, 302, 303, 307, 308)

# Addresses that cloud providers use for instance metadata. Most already count
# as link-local or private; they are named here so the reason is clear.
METADATA_ADDRESSES = frozenset(ipaddress.ip_address(a) for a in (
    "169.254.169.254", "169.254.170.2", "100.100.100.200", "192.0.0.192", "fd00:ec2::254",
))
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class BlockedHost(Exception):
    """A fetch was refused: the address is not a public web address."""


def _resolve(host: str, port: int) -> list[str]:
    """Every address the host name resolves to (IPv4 and IPv6), as strings."""
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    seen = []
    for info in infos:
        address = info[4][0].split("%")[0]
        if address not in seen:
            seen.append(address)
    return seen


def address_problem(address: str) -> str | None:
    """None when an IP address is a public one, else a short reason it is refused."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "Not an IP address"
    # An IPv6 address can carry an IPv4 one inside it. Check the inner address as well.
    inner = []
    if ip.version == 6:
        if ip.ipv4_mapped:
            inner.append(ip.ipv4_mapped)
        if ip.sixtofour:
            inner.append(ip.sixtofour)
        if ip.teredo:
            inner.extend(ip.teredo)
        if ip in _NAT64:
            inner.append(ipaddress.ip_address(int(ip) & 0xFFFFFFFF))
    candidates = [ip] + inner
    if any(candidate in METADATA_ADDRESSES for candidate in candidates):
        return "Domain points at a cloud metadata address"
    for candidate in candidates:
        if (candidate.is_private or candidate.is_loopback or candidate.is_link_local or candidate.is_reserved
                or candidate.is_multicast or candidate.is_unspecified or not candidate.is_global
                or getattr(candidate, "is_site_local", False)):     # fec0::/10, which Python still counts as global
            return "Domain points at a private network address"
    return None


def checked_addresses(host: str, port: int = 443) -> list[str]:
    """
    Resolve a host name once and return its addresses, all of them checked.
    Raises BlockedHost when the name is not usable or any address is not public.
    """
    host = (host or "").strip().lower().rstrip(".")
    is_ip = True
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        is_ip = False
    if ALLOW_PRIVATE_HOSTS:
        if is_ip:
            return [host.strip("[]")]
    else:
        if is_ip:
            raise BlockedHost("An IP address is not a company domain")
        if not host or "." not in host:
            raise BlockedHost("Not a valid domain name")
    try:
        addresses = _resolve(host, port)
    except (socket.gaierror, UnicodeError):
        raise BlockedHost("Domain does not resolve (no such website)")
    if not addresses:
        raise BlockedHost("Domain does not resolve (no such website)")
    if not ALLOW_PRIVATE_HOSTS:
        for address in addresses:
            problem = address_problem(address)
            if problem:
                raise BlockedHost(problem)
    return addresses


def check_public_host(domain: str) -> str | None:
    """
    Return None when the domain points at a public address, else a short reason.
    This stops a lead list (or a web upload) from making the server call
    machines on its own private network. The fetch itself checks again and
    connects to the address it checked (see safe_get).
    """
    if ALLOW_PRIVATE_HOSTS:
        return None
    try:
        checked_addresses(domain)
    except BlockedHost as blocked:
        return str(blocked)
    return None


def _pinned_request(scheme: str, host: str, port: int, address: str, target: str,
                    timeout: float, headers: dict) -> tuple[int, dict, bytes]:
    """
    One GET to a fixed IP address, sent as a request for the given host name.
    Returns (status, headers, body). Redirects are never followed here.
    """
    limits = urllib3.Timeout(connect=min(timeout, 8), read=timeout)
    if scheme == "https":
        import certifi
        pool = urllib3.HTTPSConnectionPool(
            address, port, timeout=limits, retries=False, maxsize=1,
            cert_reqs="CERT_REQUIRED", ca_certs=certifi.where(),
            server_hostname=host, assert_hostname=host,
        )
        default_port = 443
    else:
        pool = urllib3.HTTPConnectionPool(address, port, timeout=limits, retries=False, maxsize=1)
        default_port = 80
    send = dict(headers)
    send["Host"] = host if port == default_port else f"{host}:{port}"
    send.setdefault("Accept-Encoding", "gzip, deflate")
    deadline = time.time() + timeout + 10
    try:
        raw = pool.urlopen("GET", target, headers=send, redirect=False, retries=False,
                           assert_same_host=False, preload_content=False)
        try:
            body = b""
            if raw.status not in REDIRECT_CODES:
                for chunk in raw.stream(65536, decode_content=True):
                    body += chunk
                    if len(body) >= MAX_RESPONSE_BYTES or time.time() > deadline:
                        body = body[:MAX_RESPONSE_BYTES]
                        break
            return raw.status, dict(raw.headers), body
        finally:
            raw.close()
    finally:
        pool.close()


def safe_get(url: str, timeout: float = 15, headers: dict = None) -> requests.Response:
    """
    GET a URL that was built from lead data, following the rules at the top of
    this section. Raises BlockedHost when the address or a redirect is refused,
    and requests.RequestException when the network call itself fails.
    """
    headers = headers or REQUEST_HEADERS
    for _hop in range(MAX_REDIRECTS + 1):
        try:
            parts = urlsplit(url)
        except ValueError:
            raise BlockedHost("Not a valid web address")
        if parts.scheme not in ("http", "https"):
            raise BlockedHost("Only http and https addresses are fetched")
        if parts.username or parts.password:
            raise BlockedHost("Addresses with a user name in them are not fetched")
        try:
            host = (parts.hostname or "").encode("idna").decode("ascii")
            port = parts.port or (443 if parts.scheme == "https" else 80)
        except (UnicodeError, ValueError):
            raise BlockedHost("Not a valid web address")
        addresses = checked_addresses(host, port)
        # Prefer IPv4 when there is one: every address was checked, any of them is safe to use.
        address = next((a for a in addresses if ":" not in a), addresses[0])
        target = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
        try:
            status, response_headers, body = _pinned_request(
                parts.scheme, host, port, address, target, timeout, headers)
        except (urllib3.exceptions.HTTPError, OSError) as failed:
            raise requests.ConnectionError(str(failed)[:200])
        location = next((v for k, v in response_headers.items() if k.lower() == "location"), None)
        if status in REDIRECT_CODES and location:
            # Header text arrives as Latin-1. A site that sends raw UTF-8 in Location means UTF-8.
            try:
                location = location.encode("latin-1").decode("utf-8")
            except UnicodeError:
                pass
            try:
                url = urljoin(url, location)
            except ValueError:
                raise BlockedHost("Not a valid web address")
            continue
        resp = requests.Response()
        resp.status_code = status
        resp.headers = requests.structures.CaseInsensitiveDict(response_headers)
        resp._content = body
        resp.url = url
        resp.encoding = requests.utils.get_encoding_from_headers(resp.headers)
        return resp
    raise BlockedHost(f"Too many redirects (more than {MAX_REDIRECTS})")


def _fetch_with_retry(url: str, max_retries: int = 2, timeout: int = 15) -> requests.Response | None:
    """
    Feature 37: Retry on transient failure.

    Uses safe_get, so the address checks and the manual redirect handling apply
    to every attempt. A refused address raises BlockedHost and is not retried.
    """
    for attempt in range(max_retries + 1):
        _rate_limit()
        try:
            resp = safe_get(url, timeout=timeout)
            if resp.status_code < 500:
                return resp
        except requests.RequestException:
            if attempt == max_retries:
                return None
        time.sleep(1 * (attempt + 1))
    return None


def is_reserved_domain(domain: str) -> bool:
    d = (domain or "").lower().rstrip(".")
    return d in ("localhost", "example.com", "example.org", "example.net") or d.endswith(RESERVED_TLDS)


def _decode_body(resp: requests.Response) -> str:
    """Decode HTML as UTF-8 unless the server names another charset (avoids garbled text)."""
    content_type = resp.headers.get("Content-Type", "").lower()
    if "charset=" in content_type:
        return resp.text
    try:
        return resp.content.decode("utf-8")
    except UnicodeDecodeError:
        resp.encoding = resp.apparent_encoding or "utf-8"
        return resp.text


def fetch_website(domain: str) -> dict:
    """Feature 5: Pull the company homepage HTML with caching."""
    # Feature 38: Check cache
    ck = cache_key_for("website", domain)
    cached = cache_get(ck)
    if cached:
        data = json.loads(cached)
        data["from_cache"] = True
        return data

    result = {"html": None, "status": None, "error": None, "from_cache": False}
    if is_reserved_domain(domain):
        result["error"] = "Sample or test domain (no live website)"
        return result
    url = f"https://{domain}"
    try:
        resp = _fetch_with_retry(url)
    except BlockedHost as blocked:
        result["error"] = str(blocked)
        return result
    if resp is not None:
        result["status"] = resp.status_code
        if resp.status_code == 200:
            result["html"] = _decode_body(resp)
        else:
            result["error"] = f"HTTP {resp.status_code}"
    else:
        result["error"] = "Request failed after retries"

    # Only a good page is cached. A failed fetch is tried again on the next run.
    if result["status"] == 200 and result["html"]:
        cache_data = {**result}
        if len(cache_data["html"]) > 100000:
            cache_data["html"] = cache_data["html"][:100000]
        cache_set(ck, json.dumps(cache_data))
    return result


def extract_meta_description(html: str) -> str:
    """The site's own one-line description, used when the LLM is off."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for attrs in ({"name": "description"}, {"property": "og:description"}):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            return re.sub(r"\s+", " ", tag["content"]).strip()[:500]
    return ""


def extract_text(html: str, max_chars: int = 3000) -> str:
    """Feature 6: Strip text from the site for LLM to read positioning & product focus."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "svg", "iframe"]):
        tag.decompose()
    text = soup.get_text(separator=" ", strip=True)
    text = re.sub(r'\s+', ' ', text)
    return text[:max_chars]


WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WIKIDATA_HEADERS = {"User-Agent": "ai-lead-scoring-engine/3.1 (open-source lead scoring tool)"}
_wikidata_paused_until = 0.0


class _WikidataBusy(Exception):
    """Wikidata asked this program to slow down."""


def _wikidata_get(params: dict) -> dict:
    """One call to the Wikidata API. Raises _WikidataBusy on a rate-limit answer."""
    global _wikidata_paused_until
    _rate_limit()
    resp = requests.get(WIKIDATA_API, params={**params, "format": "json"}, timeout=10, headers=WIKIDATA_HEADERS)
    if resp.status_code == 429:
        try:
            wait = int(resp.headers.get("Retry-After", "30"))
        except ValueError:
            wait = 30
        _wikidata_paused_until = time.time() + min(max(wait, 5), 300)
        raise _WikidataBusy()
    resp.raise_for_status()
    return resp.json()


def _claim_value(claims: dict, prop: str):
    """The value of the best statement for a property (the one ranked preferred, else the last listed)."""
    statements = claims.get(prop) or []
    ranked = [c for c in statements if c.get("rank") == "preferred"] or statements
    if not ranked:
        return None
    try:
        return ranked[-1]["mainsnak"]["datavalue"]["value"]
    except (KeyError, TypeError):
        return None


def get_wikidata(company_name: str) -> dict:
    """
    Feature 7: Pull founding year, HQ country, industry and head count from Wikidata.

    Three small calls per company: one search, one for the facts of the best
    matches, one for the names of the country and the industry. When Wikidata
    answers "too many requests" the lookups pause for as long as it asks, and
    the lead is scored without these facts.
    """
    result = {"founding_year": None, "hq_country": None, "industry": None, "employee_count": None}

    ck = cache_key_for("wikidata", company_name)
    cached = cache_get(ck)
    if cached:
        return {**result, **json.loads(cached)}
    if time.time() < _wikidata_paused_until:
        print(f"  [ENRICH] Wikidata asked us to slow down. Skipping it for {company_name}.")
        return result
    lookup_failed = False

    try:
        candidates = []
        for term in [company_name, f"{company_name} (company)"]:
            data = _wikidata_get({"action": "wbsearchentities", "search": term, "language": "en",
                                  "limit": 3, "type": "item"})
            for item in data.get("search", []):
                desc = (item.get("description") or "").lower()
                if any(kw in desc for kw in ["company", "software", "platform", "corporation", "technology",
                                             "startup", "business", "organization", "enterprise"]):
                    candidates.insert(0, item)
                else:
                    candidates.append(item)
            if candidates:
                break

        ids = []
        for c in candidates:
            if c["id"] not in ids:
                ids.append(c["id"])
        ids = ids[:3]

        if ids:
            entities = _wikidata_get({"action": "wbgetentities", "ids": "|".join(ids),
                                      "props": "claims"}).get("entities", {})
            country_id = industry_id = None
            for entity_id in ids:
                claims = (entities.get(entity_id) or {}).get("claims") or {}
                founded = _claim_value(claims, "P571")
                if isinstance(founded, dict) and founded.get("time"):
                    try:
                        result["founding_year"] = int(founded["time"][1:5])
                    except ValueError:
                        pass
                country = _claim_value(claims, "P17")
                if isinstance(country, dict):
                    country_id = country.get("id")
                industry = _claim_value(claims, "P452")
                if isinstance(industry, dict):
                    industry_id = industry.get("id")
                staff = _claim_value(claims, "P1128")
                if isinstance(staff, dict) and staff.get("amount"):
                    try:
                        result["employee_count"] = int(float(staff["amount"]))
                    except (ValueError, TypeError):
                        pass
                if result["founding_year"] or country_id or industry_id or result["employee_count"]:
                    break

            wanted = [i for i in (country_id, industry_id) if i]
            if wanted:
                labels = _wikidata_get({"action": "wbgetentities", "ids": "|".join(wanted),
                                        "props": "labels", "languages": "en"}).get("entities", {})

                def label(entity_id):
                    return (((labels.get(entity_id) or {}).get("labels") or {}).get("en") or {}).get("value")

                result["hq_country"] = label(country_id) if country_id else None
                result["industry"] = label(industry_id) if industry_id else None

    except _WikidataBusy:
        lookup_failed = True
        print("  [ENRICH] Wikidata asked us to slow down. Company facts from it are skipped for a short while.")
    except (requests.RequestException, ValueError):
        lookup_failed = True

    # A network failure is not cached, so the next run tries again.
    if not lookup_failed:
        cache_set(ck, json.dumps(result))
    return result


def detect_tech(html: str) -> list[str]:
    """Feature 8: Regex-match site HTML for common tech tags."""
    if not html:
        return []
    detected = []
    html_lower = html.lower()
    for tech_name, patterns in TECH_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, html_lower):
                detected.append(tech_name)
                break
    return sorted(set(detected))


JOB_LINK_PATTERN = re.compile(
    r"(/jobs?/|/careers?/.+|/positions?/|/openings?/|/vacanc|greenhouse\.io|lever\.co|"
    r"ashbyhq\.com|workable\.com|smartrecruiters\.com|myworkdayjobs\.com|bamboohr\.com|recruitee\.com)",
    re.IGNORECASE,
)


def count_job_links(html: str) -> int:
    """Count distinct links on a careers page that look like single job postings."""
    soup = BeautifulSoup(html or "", "html.parser")
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].split("#")[0].split("?")[0].rstrip("/")
        text = a.get_text(" ", strip=True)
        if JOB_LINK_PATTERN.search(href) and 3 <= len(text) <= 120:
            seen.add(href.lower())
    return len(seen)


def scrape_careers(domain: str) -> dict:
    """
    Feature 16: Detect hiring intent from careers page.

    jobs_count is the number of job posting links found on the page. Many
    careers pages load their list with JavaScript, which this plain fetch
    cannot see; then the count falls back to the number of distinct role
    types named in the page text (at most 10).
    """
    result = {"jobs_count": 0, "signal": "none", "roles": [], "method": None}
    if is_reserved_domain(domain):
        return result
    give_up_at = time.time() + 12          # a slow site must not hold up the whole run
    for path in ["/careers", "/jobs", "/about/careers", "/company/careers"]:
        if time.time() > give_up_at:
            break
        url = f"https://{domain}{path}"
        try:
            resp = _fetch_with_retry(url, max_retries=0, timeout=8)
        except BlockedHost:
            break       # the host or a redirect is not a public web address: stop here
        if resp is not None and resp.status_code == 200:
            html = _decode_body(resp)
            soup = BeautifulSoup(html, "html.parser")
            text = soup.get_text(" ", strip=True).lower()
            job_patterns = re.findall(r'(engineer|developer|designer|manager|analyst|sales|marketing|product|data|ops)\b', text)
            roles = sorted(set(job_patterns))
            links = count_job_links(html)
            result["roles"] = roles[:10]
            result["jobs_count"] = links if links > len(roles) else len(roles)
            result["method"] = "job_links" if links > len(roles) else "role_keywords"
            if result["jobs_count"] >= 5:
                result["signal"] = "high_hiring"
            elif result["jobs_count"] >= 2:
                result["signal"] = "moderate_hiring"
            elif result["jobs_count"] >= 1:
                result["signal"] = "some_hiring"
            break
    return result


def discover_social(html: str) -> dict:
    """Feature 18: Find LinkedIn/X handles from site HTML."""
    result = {"linkedin": None, "twitter": None}
    if not html:
        return result
    # LinkedIn
    li_match = re.search(r'https?://(?:www\.)?linkedin\.com/company/([a-zA-Z0-9_-]+)', html)
    if li_match:
        result["linkedin"] = f"https://linkedin.com/company/{li_match.group(1)}"
    # Twitter/X
    tw_match = re.search(r'https?://(?:www\.)?(?:twitter|x)\.com/([a-zA-Z0-9_]+)', html)
    if tw_match and tw_match.group(1).lower() not in ("share", "intent", "home"):
        result["twitter"] = f"https://x.com/{tw_match.group(1)}"
    return result


def get_favicon(domain: str, html: str) -> str | None:
    """Feature 19: Extract favicon URL."""
    if html:
        soup = BeautifulSoup(html, "html.parser")
        icon = soup.find("link", rel=lambda x: x and "icon" in " ".join(x).lower())
        if icon and icon.get("href"):
            href = icon["href"]
            if href.startswith("//"):
                return f"https:{href}"
            if href.startswith("/"):
                return f"https://{domain}{href}"
            if href.startswith("http"):
                return href
    return f"https://{domain}/favicon.ico"


def guess_email_pattern(domain: str) -> str:
    """Feature 20: Infer likely email format."""
    return f"first.last@{domain}"


# Names like "outreach", "drift" or "apollo" are also everyday words, so a plain
# word match on page text gives false hits. These look for the vendor's own
# script or domain instead.
COMPETITOR_PATTERNS = {
    "salesforce": [r"salesforce\.com", r"force\.com", r"salesforceliveagent"],
    "hubspot": [r"hubspot\.com", r"hs-scripts\.com", r"hsforms\.", r"hbspt\."],
    "marketo": [r"marketo\.(com|net)", r"munchkin"],
    "outreach": [r"outreach\.io"],
    "salesloft": [r"salesloft\.com"],
    "apollo": [r"apollo\.io"],
    "zoominfo": [r"zoominfo\.com", r"ws\.zoominfo"],
    "clearbit": [r"clearbit\.com", r"clearbit\.js"],
    "6sense": [r"6sense\.com", r"6sc\.co"],
    "gong": [r"gong\.io"],
    "drift": [r"drift\.com", r"driftt\.com"],
    "intercom": [r"intercom\.io", r"intercomcdn\.com", r"widget\.intercom"],
    "pardot": [r"pardot\.com", r"pi\.pardot"],
}


def detect_competitors(html: str, tech_stack: list[str]) -> list[str]:
    """Feature 60: Flag if they use a competitor's product."""
    detected = []
    if not html:
        return detected
    html_lower = html.lower()
    tech_lower = [t.lower() for t in tech_stack]
    for comp in COMPETITORS:
        name = comp.lower()
        patterns = COMPETITOR_PATTERNS.get(name) or [re.escape(name) + r"\.(com|io|ai|co)\b"]
        if name in tech_lower or any(re.search(p, html_lower) for p in patterns):
            detected.append(comp)
    return sorted(set(detected))


def compute_site_hash(text: str) -> str:
    """Feature 45: Hash for website change detection."""
    return hashlib.md5(text.encode()).hexdigest() if text else ""


def llm_describe_and_classify(company_name: str, domain: str, site_text: str) -> dict:
    """Features 21, 22, 23: LLM-powered description, industry classification, employee estimate."""
    result = {"description": None, "industry_classified": None, "employee_estimate": None}
    if not site_text or not llm_available():
        return result

    prompt = f"""Analyze this company based on their website text. Respond ONLY with valid JSON.

Company: {company_name}
Domain: {domain}
Website text (excerpt): {site_text[:2000]}

Return JSON:
{{"description": "<one paragraph summary of what the company does>", "industry": "<specific industry vertical, e.g. 'B2B SaaS - Project Management'>", "employee_estimate": "<estimated range like '50-200' or '1000-5000' based on product complexity and market signals>"}}"""

    try:
        resp = requests.post(
            f"{LLM_CONFIG['base_url']}/api/generate",
            json={"model": LLM_CONFIG["model"], "prompt": prompt, "stream": False,
                  "options": {"temperature": 0.2, "num_predict": 400}},
            timeout=LLM_CONFIG["timeout"],
        )
        resp.raise_for_status()
        raw = resp.json().get("response", "")
        json_match = re.search(r'\{[^{}]*\}', raw, re.DOTALL)
        if json_match:
            parsed = json.loads(json_match.group())
            result["description"] = str(parsed.get("description") or "")[:500] or None
            result["industry_classified"] = str(parsed.get("industry") or "")[:100] or None
            result["employee_estimate"] = str(parsed.get("employee_estimate") or "")[:50] or None
    except requests.RequestException as e:
        mark_llm_down(f"The LLM stopped answering ({type(e).__name__}).")
    except (ValueError, TypeError):
        pass  # the reply was not valid JSON; leave the fields empty
    return result


# Plain keyword rules, used to name an industry when the LLM is off.
INDUSTRY_KEYWORDS = {
    "Fintech": ["payments", "banking", "fintech", "lending", "invoicing", "payroll", "accounting"],
    "E-commerce": ["e-commerce", "ecommerce", "online store", "marketplace", "checkout", "shopping"],
    "Cybersecurity": ["cybersecurity", "security platform", "threat", "zero trust", "vulnerability"],
    "Healthtech": ["healthcare", "patients", "clinical", "telehealth", "medical"],
    "Edtech": ["students", "learning platform", "courses", "edtech", "education"],
    "AI / Machine Learning": ["artificial intelligence", "machine learning", "large language model", "ai platform"],
    "Developer Tools": ["developers", "api", "sdk", "devops", "open source", "ci/cd"],
    "Marketing Technology": ["marketing automation", "email marketing", "campaigns", "seo", "crm"],
    "HR Technology": ["recruiting", "hiring platform", "hr software", "onboarding", "people operations"],
    "B2B SaaS": ["saas", "software", "platform", "cloud", "workflow", "automation"],
}


def classify_industry_by_keywords(text: str) -> str | None:
    """Pick the industry whose keywords appear most often. None when nothing clear shows up."""
    low = (text or "").lower()
    if not low:
        return None
    best, best_hits = None, 0
    for label, words in INDUSTRY_KEYWORDS.items():
        hits = sum(1 for w in words if re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", low))
        if hits > best_hits:
            best, best_hits = label, hits
    return best if best_hits >= 2 else None


def employee_range(count: int) -> str:
    """Turn a head count into the range text used across the app, for example '201-500'."""
    bands = [(10, "1-10"), (50, "11-50"), (200, "51-200"), (500, "201-500"),
             (1000, "501-1000"), (5000, "1001-5000"), (10000, "5001-10000")]
    for upper, label in bands:
        if count <= upper:
            return label
    return "10001+"


def enrich_lead(lead: dict, incremental: bool = False) -> dict:
    """
    Feature 9, 52: Full enrichment with graceful missing-data handling.
    If incremental=True (Feature 52), skip fields that already exist.
    """
    domain = lead["domain"]
    company = lead["company_name"]
    enriched = {**lead}
    sources = {}
    provided = {k: lead[k] for k in PROVIDED_FIELDS if lead.get(k) not in (None, "", [])}
    reserved = is_reserved_domain(domain)

    # Feature 52: Check existing data for incremental enrichment
    existing = get_company(domain) if incremental else None
    if existing and existing.get("enriched_at"):
        enriched.update({k: v for k, v in existing.items() if v is not None and k != "id"})
        print(f"  [ENRICH] Using cached data for {domain} (incremental)")
        return enriched

    # The built-in sample companies are made up and have no website. Each one
    # comes with a saved snapshot (page text, tools, open roles), so the whole
    # pipeline can be tried with no network.
    if reserved:
        from sample_data import sample_snapshot
        snapshot = sample_snapshot(domain)
        if snapshot:
            print("  [ENRICH] Built-in sample company: using its saved snapshot (nothing is fetched)")
            enriched.update(snapshot)
            enriched["company_name"] = company
            enriched["sources"] = {"sample": "built_in_sample_data"}
            return enriched

    # Feature 5-6: Website fetch + text extract
    print(f"  [ENRICH] Fetching website: {domain}")
    site = fetch_website(domain)
    enriched["website_status"] = site["status"]
    enriched["website_error"] = site.get("error")
    html = site.get("html") or ""
    enriched["site_text"] = extract_text(html)
    enriched["site_text_hash"] = compute_site_hash(enriched["site_text"])
    if html:
        sources["website"] = "direct_fetch"
    elif site.get("error"):
        print(f"  [ENRICH] Website not read: {site['error']}")

    # Feature 8: Tech detection
    enriched["tech_stack"] = detect_tech(html)
    if enriched["tech_stack"]:
        sources["tech_stack"] = "html_regex"

    # Feature 7: Wikidata
    if reserved:
        wiki = {"founding_year": None, "hq_country": None, "industry": None, "employee_count": None}
    else:
        print(f"  [ENRICH] Querying Wikidata: {company}")
        wiki = get_wikidata(company)
    enriched["founding_year"] = wiki["founding_year"]
    enriched["hq_country"] = wiki["hq_country"]
    enriched["industry"] = wiki["industry"]
    if any(v for v in wiki.values()):
        sources["firmographics"] = "wikidata"

    # Feature 16: Careers scraping (only when the website itself answered)
    if site["status"] == 200:
        print(f"  [ENRICH] Checking careers page: {domain}")
        careers = scrape_careers(domain)
    else:
        careers = {"jobs_count": 0, "signal": "none", "roles": [], "method": None}
    enriched["careers_jobs_count"] = careers["jobs_count"]
    enriched["careers_signal"] = json.dumps(careers)
    if careers["jobs_count"] > 0:
        sources["careers"] = "careers_page_scrape"

    # Feature 18: Social discovery
    social = discover_social(html)
    enriched["social_linkedin"] = social["linkedin"]
    enriched["social_twitter"] = social["twitter"]

    # Feature 19: Favicon
    enriched["favicon_url"] = get_favicon(domain, html)

    # Feature 20: Email pattern
    enriched["email_pattern"] = guess_email_pattern(domain)

    # Feature 60: Competitor detection
    enriched["competitor_tech"] = detect_competitors(html, enriched["tech_stack"])

    # Features 21-23: LLM description, industry classification, employee estimate
    if llm_available() and enriched["site_text"]:
        print(f"  [ENRICH] LLM analysis: {company}")
    llm_info = llm_describe_and_classify(company, domain, enriched["site_text"])
    enriched["description"] = llm_info["description"]
    enriched["industry_classified"] = llm_info["industry_classified"]
    enriched["employee_estimate"] = llm_info["employee_estimate"]
    if llm_info["description"]:
        sources["llm_analysis"] = "ollama"

    # Without the LLM, fill the same three fields from plain sources.
    if not enriched["description"]:
        meta = extract_meta_description(html)
        if meta:
            enriched["description"] = meta
            sources["description"] = "site_meta_description"
    if not enriched["industry_classified"]:
        guess = classify_industry_by_keywords(f"{enriched.get('description') or ''} {enriched['site_text']}")
        if guess:
            enriched["industry_classified"] = guess
            sources["industry_classified"] = "keyword_rules"
    if not enriched["employee_estimate"] and wiki.get("employee_count"):
        enriched["employee_estimate"] = employee_range(wiki["employee_count"])
        sources["employee_estimate"] = "wikidata"

    # Values that came with the lead list fill any gap the lookups left.
    for key, value in provided.items():
        if enriched.get(key) in (None, "", []):
            enriched[key] = value
            sources[key] = "provided_in_csv"

    enriched["sources"] = sources
    enriched["enriched_at"] = datetime.now().isoformat()

    return enriched
