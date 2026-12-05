"""
Features 55-59: Advanced LLM operations - Multi-signal synthesis, personalized
outreach lines, recommended next actions, objection/risk flagging, persona targeting.
"""
import re
import json
import socket
import time
from urllib.parse import urlparse

import requests
from config import LLM_CONFIG, LLM_ENABLED

LLM_OFF_NOTE = "LLM reasoning is off"

_STATUS = {"checked_at": 0.0, "ok": False, "reason": ""}
_STATUS_TTL_SECONDS = 60          # how long an "on" answer is trusted
_STATUS_OFF_TTL_SECONDS = 300     # an "off" answer is kept longer; every run start checks again


def _port_answers(base_url: str) -> bool:
    """Quick check that something listens at the LLM address, before a slower HTTP call."""
    parsed = urlparse(base_url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    local = host in ("localhost", "127.0.0.1", "::1")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        return False
    # IPv4 first: a closed port on "localhost" is refused at once there on most systems
    for family, kind, proto, _, address in sorted(infos, key=lambda info: info[0] != socket.AF_INET)[:2]:
        sock = socket.socket(family, kind, proto)
        sock.settimeout(0.5 if local else 2.0)
        try:
            sock.connect(address)
            return True
        except OSError:
            continue
        finally:
            sock.close()
    return False


def llm_status(force: bool = False) -> dict:
    """
    Is the local LLM usable right now? Checked once and remembered for a minute,
    so a run without Ollama does not wait on a timeout for every lead.

    Returns {"ok": bool, "reason": str, "model": str, "base_url": str}.
    """
    now = time.time()
    ttl = _STATUS_TTL_SECONDS if _STATUS["ok"] else _STATUS_OFF_TTL_SECONDS
    if not force and _STATUS["checked_at"] and now - _STATUS["checked_at"] < ttl:
        return {**_STATUS, "model": LLM_CONFIG["model"], "base_url": LLM_CONFIG["base_url"]}

    ok, reason = False, ""
    if LLM_ENABLED in ("off", "false", "0", "no"):
        reason = "LLM reasoning is switched off (LLM_ENABLED=off)."
    else:
        try:
            if not _port_answers(LLM_CONFIG["base_url"]):
                raise requests.ConnectionError("nothing listens at the LLM address")
            resp = requests.get(f"{LLM_CONFIG['base_url']}/api/tags", timeout=(2, 5))
            resp.raise_for_status()
            names = [m.get("name", "") for m in resp.json().get("models", [])]
            wanted = LLM_CONFIG["model"]
            if wanted in names or f"{wanted}:latest" in names:
                ok = True
            else:
                reason = (f"Ollama is running but the model '{wanted}' is not installed. "
                          f"Run: ollama pull {wanted}")
        except (requests.RequestException, ValueError):
            reason = (f"Ollama is not reachable at {LLM_CONFIG['base_url']}. "
                      "Leads are scored with the rules only.")
    _STATUS.update({"checked_at": now, "ok": ok, "reason": reason})
    return {**_STATUS, "model": LLM_CONFIG["model"], "base_url": LLM_CONFIG["base_url"]}


def llm_available() -> bool:
    return llm_status()["ok"]


def mark_llm_down(reason: str):
    """Called when a request fails mid-run, so the rest of the run skips the LLM."""
    _STATUS.update({"checked_at": time.time(), "ok": False, "reason": reason})


def _call_llm(prompt: str, max_tokens: int = 400) -> str:
    """Shared LLM call helper. Returns an empty string when the LLM is not usable."""
    if not llm_available():
        return ""
    try:
        resp = requests.post(
            f"{LLM_CONFIG['base_url']}/api/generate",
            json={
                "model": LLM_CONFIG["model"],
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.4, "num_predict": max_tokens},
            },
            timeout=LLM_CONFIG["timeout"],
        )
        resp.raise_for_status()
        return resp.json().get("response", "") or ""
    except (requests.RequestException, ValueError) as e:
        mark_llm_down(f"The LLM stopped answering ({type(e).__name__}). "
                      "The rest of this run uses the rules only.")
        return ""


def _extract_json(raw: str) -> dict:
    match = re.search(r'\{[^{}]*\}', raw, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass
    return {}


def multi_signal_synthesis(lead: dict, signals: dict) -> str:
    """Feature 55: LLM weighs several signals into one narrative."""
    prompt = f"""You are a sales intelligence analyst. Synthesize all available signals about this company into a brief narrative (3-4 sentences) for a sales rep.

Company: {lead.get('company_name')}
Domain: {lead.get('domain')}
Industry: {lead.get('industry_classified') or lead.get('industry') or 'Unknown'}
HQ: {lead.get('hq_country') or 'Unknown'}
Founded: {lead.get('founding_year') or 'Unknown'}
Employees: {lead.get('employee_estimate') or 'Unknown'}
Tech Stack: {', '.join(lead.get('tech_stack') or []) or 'None detected'}
Description: {(lead.get('description') or '')[:300]}
Careers Signal: {lead.get('careers_signal') or 'None'}
Competitor Usage: {', '.join(lead.get('competitor_tech') or []) or 'None'}
Funding Signal: {signals.get('funding', {}).get('detail') or 'None'}
Headcount Trend: {signals.get('headcount_trend', {}).get('trend', 'unknown')}
Intent Keywords: {', '.join(signals.get('intent_keywords', [])) or 'None'}
Events: {', '.join(signals.get('events', [])) or 'None'}

Write a concise synthesis paragraph. No JSON needed, just plain text."""

    raw = _call_llm(prompt, 300)
    if not raw.strip():
        return rule_based_summary(lead, signals)
    # Strip any JSON artifacts
    if raw.startswith("{"):
        raw = _extract_json(raw).get("synthesis", raw)
    return raw.strip()[:600]


def generate_outreach_line(lead: dict) -> str:
    """Feature 56: Generate a one-line opener per Hot lead."""
    prompt = f"""Write a single personalized cold outreach opening line for a sales email to {lead.get('company_name')}.

Context:
- They are a {lead.get('industry_classified') or lead.get('industry') or 'technology'} company
- Based in {lead.get('hq_country') or 'unknown location'}
- Key signal: {lead.get('key_signal', 'N/A')}
- Their tech stack includes: {', '.join((lead.get('tech_stack') or [])[:5]) or 'various tools'}

Write ONLY the one-line opener. Be specific, not generic. Do not use "I hope this email finds you well." """

    raw = _call_llm(prompt, 100)
    if not raw.strip():
        return ""  # an opener needs the LLM; leave it empty instead of inventing one
    line = raw.strip().split("\n")[0].strip('"').strip("'")
    return line[:300]


def recommend_next_action(lead: dict) -> str:
    """Feature 57: LLM suggests the play (demo, nurture, ignore)."""
    prompt = f"""Based on this lead's profile, recommend ONE specific next action for the sales team.

Company: {lead.get('company_name')}
Score: {lead.get('total_score')}/100 (Tier: {lead.get('tier')})
Confidence: {lead.get('confidence', 'N/A')}
Industry: {lead.get('industry_classified') or lead.get('industry') or 'Unknown'}
Key Signal: {lead.get('key_signal', 'N/A')}
Reasoning: {(lead.get('reasoning') or '')[:200]}

Respond with ONLY valid JSON:
{{"action": "<one of: book_demo, send_case_study, nurture_sequence, research_more, disqualify, partner_intro>", "reason": "<one sentence why>", "urgency": "<high/medium/low>"}}"""

    raw = _call_llm(prompt, 150)
    parsed = _extract_json(raw)
    if parsed.get("action"):
        return json.dumps(parsed)
    return json.dumps(rule_based_next_action(lead))


def flag_objections(lead: dict) -> str:
    """Feature 58: Surface likely deal blockers from public info."""
    prompt = f"""Identify potential deal blockers or objections for selling to {lead.get('company_name')}.

Industry: {lead.get('industry_classified') or lead.get('industry') or 'Unknown'}
HQ: {lead.get('hq_country') or 'Unknown'}
Employees: {lead.get('employee_estimate') or 'Unknown'}
Competitor Usage: {', '.join(lead.get('competitor_tech') or []) or 'None detected'}
Description: {(lead.get('description') or '')[:300]}

Respond with ONLY valid JSON:
{{"objections": ["<objection 1>", "<objection 2>"], "risk_level": "<low/medium/high>"}}"""

    raw = _call_llm(prompt, 200)
    parsed = _extract_json(raw)
    if "objections" in parsed:
        return json.dumps(parsed)
    return json.dumps(rule_based_objections(lead))


def suggest_persona(lead: dict) -> str:
    """Feature 59: Suggest which job title to approach."""
    prompt = f"""For a B2B sale to {lead.get('company_name')} ({lead.get('industry_classified') or lead.get('industry') or 'tech company'}), which job title should the sales team contact first?

Company size: {lead.get('employee_estimate') or 'Unknown'}
Their tech stack: {', '.join((lead.get('tech_stack') or [])[:5]) or 'Unknown'}

Respond with ONLY valid JSON:
{{"primary_title": "<job title>", "department": "<department>", "secondary_title": "<backup title>", "approach": "<one sentence on how to approach>"}}"""

    raw = _call_llm(prompt, 150)
    parsed = _extract_json(raw)
    if parsed.get("primary_title"):
        return json.dumps(parsed)
    return json.dumps(rule_based_persona(lead))


# ---------------------------------------------------------------------------
# Rule-based stand-ins, used when the LLM is off or its reply cannot be read.
# They are plain rules on the data already gathered, and say so.
# ---------------------------------------------------------------------------

def _first_number(text) -> int | None:
    match = re.search(r"\d+", str(text or "").replace(",", ""))
    return int(match.group()) if match else None


def rule_based_summary(lead: dict, signals: dict = None) -> str:
    """Short summary built from the scoring factors (no LLM)."""
    name = lead.get("company_name") or lead.get("domain") or "This company"
    parts = [f"{name} scores {lead.get('total_score', 0)}/100 ({lead.get('tier', 'Cold')})."]
    positives = [f.get("factor") for f in (lead.get("top_positive_factors") or [])[:3] if f.get("factor")]
    negatives = [f.get("factor") for f in (lead.get("top_negative_factors") or [])[:2] if f.get("factor")]
    if positives:
        parts.append("Strongest signals: " + "; ".join(positives) + ".")
    if negatives:
        parts.append("Gaps: " + "; ".join(negatives) + ".")
    funding = (signals or {}).get("funding", {}).get("detail")
    if funding:
        parts.append(f"Recent funding news: {funding[:120]}.")
    parts.append("Rule-based summary, written without the LLM.")
    return " ".join(parts)[:600]


def rule_based_next_action(lead: dict) -> dict:
    tier = lead.get("tier", "Cold")
    confidence = lead.get("confidence") or 0
    if lead.get("disqualified"):
        return {"action": "disqualify", "reason": "Matches a disqualifier rule.", "urgency": "low"}
    if confidence < 0.4:
        return {"action": "research_more", "reason": "Too little data was found to trust the score.",
                "urgency": "low"}
    if tier == "Hot":
        return {"action": "book_demo", "reason": "Hot tier on the rule-based score.", "urgency": "high"}
    if tier == "Warm":
        return {"action": "send_case_study", "reason": "Warm tier: a good fit that needs more intent.",
                "urgency": "medium"}
    return {"action": "nurture_sequence", "reason": "Cold tier on the rule-based score.", "urgency": "low"}


def rule_based_objections(lead: dict) -> dict:
    objections = []
    competitors = lead.get("competitor_tech") or []
    if isinstance(competitors, str):
        try:
            competitors = json.loads(competitors)
        except json.JSONDecodeError:
            competitors = []
    if competitors:
        objections.append("Already uses " + ", ".join(str(c) for c in competitors[:3]))
    for f in (lead.get("top_negative_factors") or [])[:3]:
        if f.get("factor"):
            objections.append(f["factor"])
    risk = "high" if len(objections) >= 3 else "medium" if objections else "low"
    return {"objections": objections[:4], "risk_level": risk}


def rule_based_persona(lead: dict) -> dict:
    size = _first_number(lead.get("employee_estimate"))
    if size is not None and size < 50:
        return {"primary_title": "Founder or CEO", "department": "Leadership",
                "secondary_title": "Head of Growth",
                "approach": "Small team: go straight to the founder."}
    if size is not None and size >= 1000:
        return {"primary_title": "VP of Revenue Operations", "department": "Revenue Operations",
                "secondary_title": "Director of Sales Operations",
                "approach": "Large company: start with operations, then reach the VP."}
    return {"primary_title": "VP of Sales", "department": "Sales",
            "secondary_title": "Head of Revenue",
            "approach": "Mid-size company: lead with the sales leader."}


def run_advanced_llm(lead: dict, signals: dict = None) -> dict:
    """Run all advanced LLM features for a scored lead."""
    result = {}
    use_llm = llm_available()

    def say(step: str):
        if use_llm:
            print(f"    [LLM+] {step}: {lead['company_name']}")

    if not use_llm:
        print("    [NOTES] LLM is off: summary, next action, objections and persona come from the rules")

    say("Synthesizing signals")
    result["synthesis"] = multi_signal_synthesis(lead, signals or {})

    # Only generate outreach for Hot/Warm leads
    if lead.get("tier") in ("Hot", "Warm"):
        say("Generating outreach")
        result["outreach_line"] = generate_outreach_line(lead)

        say("Recommending action")
        result["next_action"] = recommend_next_action(lead)

        say("Identifying objections")
        result["objections"] = flag_objections(lead)

        say("Suggesting persona")
        result["target_persona"] = suggest_persona(lead)
    else:
        result["outreach_line"] = ""
        result["next_action"] = json.dumps(rule_based_next_action(lead))
        result["objections"] = json.dumps(rule_based_objections(lead))
        result["target_persona"] = ""

    return result
