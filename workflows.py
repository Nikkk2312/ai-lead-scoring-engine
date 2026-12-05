"""
Features 51, 52: Workflow rules and nurture triggers.

A rule reads "when <trigger> and <condition>, do <action>". Rules are saved in
the settings table, so they survive a restart, and they run after every lead
is scored by the pipeline. Each time a rule fires, the result is written to
the audit log (done, skipped or failed, with the reason).

Actions that need an outside service (Slack, email, CRM) are skipped with a
plain note when that service is not configured. Nothing is sent by default.
"""
import json

from config import SLACK_WEBHOOK_URL, SMTP_HOST, NOTIFY_EMAIL_TO, HUBSPOT_API_KEY
from database import (
    get_setting, save_setting, log_audit, get_company_score_history,
    create_watchlist, add_to_watchlist,
)

SETTING_KEY = "workflow_rules"
WATCHLIST_NAME = "Workflow picks"

TRIGGERS = {
    "score_change": "Score Changes",
    "tier_change": "Tier Changes",
    "new_lead": "New Lead Scored",
    "stage_change": "Stage Changes",
}
CONDITIONS = {
    "score_above_70": "Score > 70",
    "score_above_40": "Score > 40",
    "tier_is_hot": "Tier = Hot",
    "stage_is_purchase": "Stage = Purchase",
    "fit_grade_a": "Fit Grade = A",
}
ACTIONS = {
    "send_slack": "Send Slack Alert",
    "send_email": "Send Email",
    "push_crm": "Push to CRM",
    "add_watchlist": "Add to Watchlist",
    "assign_rep": "Assign to Rep",
}

DEFAULT_RULES = [
    {"trigger": "score_change", "condition": "score_above_70", "action": "send_slack", "enabled": True},
    {"trigger": "tier_change", "condition": "tier_is_hot", "action": "push_crm", "enabled": True},
    {"trigger": "new_lead", "condition": "fit_grade_a", "action": "assign_rep", "enabled": False},
    {"trigger": "stage_change", "condition": "stage_is_purchase", "action": "send_email", "enabled": True},
]

NURTURE_TRIGGERS = [
    {"event": "Cold > Warm", "action": "Send intro email sequence", "delay": "Immediately"},
    {"event": "No activity 7d", "action": "Send check-in email", "delay": "7 days"},
    {"event": "Warm > Hot", "action": "Alert SDR + book meeting", "delay": "Immediately"},
    {"event": "Score drops 20%", "action": "Send re-engagement email", "delay": "24 hours"},
]


def _valid(rule) -> bool:
    return (isinstance(rule, dict) and rule.get("trigger") in TRIGGERS
            and rule.get("condition") in CONDITIONS and rule.get("action") in ACTIONS)


def load_rules() -> list[dict]:
    """Saved rules, or the starter set when nothing has been saved yet."""
    raw = get_setting(SETTING_KEY, "")
    if raw:
        try:
            rules = [r for r in json.loads(raw) if _valid(r)]
            return [{**r, "enabled": bool(r.get("enabled", True))} for r in rules]
        except (ValueError, TypeError):
            pass
    return [dict(r) for r in DEFAULT_RULES]


def save_rules(rules: list[dict], username: str = "system"):
    save_setting(SETTING_KEY, json.dumps([r for r in rules if _valid(r)]), username)


def describe(rule: dict) -> dict:
    """The rule with its display labels, for the Workflows page."""
    return {
        **rule,
        "trigger_label": TRIGGERS[rule["trigger"]],
        "condition_label": CONDITIONS[rule["condition"]],
        "action_label": ACTIONS[rule["action"]],
    }


def add_rule(trigger: str, condition: str, action: str, username: str = "system") -> tuple[bool, str]:
    rule = {"trigger": trigger, "condition": condition, "action": action, "enabled": True}
    if not _valid(rule):
        return False, "Pick a trigger, a condition and an action from the lists."
    rules = load_rules()
    if any(r["trigger"] == trigger and r["condition"] == condition and r["action"] == action for r in rules):
        return False, "That rule already exists."
    if len(rules) >= 25:
        return False, "25 rules is the limit. Delete one first."
    rules.append(rule)
    save_rules(rules, username)
    return True, "Rule added."


def toggle_rule(index: int, username: str = "system") -> bool:
    rules = load_rules()
    if 0 <= index < len(rules):
        rules[index]["enabled"] = not rules[index]["enabled"]
        save_rules(rules, username)
        return True
    return False


def delete_rule(index: int, username: str = "system") -> bool:
    rules = load_rules()
    if 0 <= index < len(rules):
        rules.pop(index)
        save_rules(rules, username)
        return True
    return False


def _trigger_fires(trigger: str, result: dict, previous: dict | None) -> bool:
    if trigger == "new_lead":
        return previous is None
    if previous is None:
        return False
    if trigger == "score_change":
        return previous.get("total_score") != result.get("total_score")
    if trigger == "tier_change":
        return previous.get("tier") != result.get("tier")
    if trigger == "stage_change":
        return (previous.get("buying_stage") or "Target") != (result.get("buying_stage") or "Target")
    return False


def _condition_true(condition: str, result: dict) -> bool:
    score = result.get("total_score") or 0
    if condition == "score_above_70":
        return score > 70
    if condition == "score_above_40":
        return score > 40
    if condition == "tier_is_hot":
        return result.get("tier") == "Hot"
    if condition == "stage_is_purchase":
        return result.get("buying_stage") == "Purchase"
    if condition == "fit_grade_a":
        return result.get("fit_grade") == "A"
    return False


def queue_for(lead: dict) -> str:
    """Routing queue for a lead: tier plus company size. 1,000 or more employees counts as enterprise."""
    from integrations import _parse_employee_count
    tier = lead.get("tier")
    if tier == "Hot":
        count = _parse_employee_count(lead.get("employee_estimate"))
        return "hot_enterprise" if count is not None and count >= 1000 else "hot_smb"
    return "warm_nurture" if tier == "Warm" else "cold_monitor"


def _do_action(action: str, result: dict, label: str) -> tuple[str, str]:
    """Run one action. Returns (status, note) where status is done, skipped or failed."""
    name, domain = result.get("company_name", ""), result.get("domain", "")
    text = (f"Workflow rule: {label}\n{name} ({domain}) scored {result.get('total_score')}/100, "
            f"tier {result.get('tier')}, stage {result.get('buying_stage')}.")
    try:
        if action == "send_slack":
            if not SLACK_WEBHOOK_URL:
                return "skipped", "Slack is not set up (SLACK_WEBHOOK_URL is empty)."
            from notifications import send_slack
            return ("done", "Slack alert sent.") if send_slack(text) else ("failed", "Slack did not accept the message.")
        if action == "send_email":
            if not (SMTP_HOST and NOTIFY_EMAIL_TO):
                return "skipped", "Email is not set up (SMTP_HOST and NOTIFY_EMAIL_TO are empty)."
            from notifications import send_email
            ok = send_email(f"Lead alert: {name}", text)
            return ("done", "Email sent.") if ok else ("failed", "The mail server did not accept the message.")
        if action == "push_crm":
            if not HUBSPOT_API_KEY:
                return "skipped", "No CRM is connected (HUBSPOT_API_KEY is empty)."
            from integrations import push_to_hubspot
            out = push_to_hubspot([result])
            return "done", f"Pushed to HubSpot: {json.dumps(out)[:120]}"
        if action == "add_watchlist":
            if not add_to_watchlist(WATCHLIST_NAME, [domain]):
                create_watchlist(WATCHLIST_NAME, "Leads added by workflow rules", [domain])
            return "done", f"Added to the watchlist '{WATCHLIST_NAME}'."
        if action == "assign_rep":
            return "done", f"Routed to the {queue_for(result).replace('_', ' ')} queue."
    except Exception as e:  # a failing action must never stop a scoring run
        return "failed", str(e)[:200]
    return "skipped", "Unknown action."


def run_rules(result: dict, previous: dict | None = "lookup") -> list[dict]:
    """
    Run every enabled rule against one freshly scored lead.

    Call this BEFORE the new score is written to the score history, so
    "previous" is the last score from an earlier run (None for a new lead).
    """
    if previous == "lookup":
        history = get_company_score_history(result.get("domain", ""))
        previous = history[0] if history else None
    fired = []
    for rule in load_rules():
        if not rule.get("enabled"):
            continue
        if not _trigger_fires(rule["trigger"], result, previous):
            continue
        if not _condition_true(rule["condition"], result):
            continue
        info = describe(rule)
        label = f"{info['trigger_label']} / {info['condition_label']} / {info['action_label']}"
        status, note = _do_action(rule["action"], result, label)
        entry = {"rule": label, "status": status, "note": note, "domain": result.get("domain", "")}
        log_audit("system", "workflow_run", "workflow", result.get("domain", ""), entry)
        fired.append(entry)
    return fired
