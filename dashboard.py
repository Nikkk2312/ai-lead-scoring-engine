"""
AI Lead Scoring Engine - Web Dashboard
Features: Tri-dimensional scoring, glass-box explainability, buying stages,
feedback loops, command palette, dark/light mode, activity feed, and more.
"""
import json
import functools
import hmac
import os
import re
import secrets
import threading
import time
from pathlib import Path
from datetime import datetime
import csv
import io

from config import (
    DASHBOARD_PORT, DASHBOARD_HOST, DASHBOARD_SECRET_KEY, ICPS, SCORE_DIMENSIONS,
    SCORING_TEMPLATES, SCORE_DECAY, TIER_THRESHOLDS, RULE_WEIGHTS,
    ADMIN_USERNAME, ADMIN_PASSWORD, API_KEY, DEMO_MODE, ON_RENDER, IMPORT_MAX_LEADS,
)

try:
    from flask import (Flask, render_template_string, request, jsonify,
                       redirect, url_for, session, Response, flash)
    from markupsafe import Markup
    from werkzeug.utils import secure_filename
    HAS_FLASK = True
except ImportError:
    HAS_FLASK = False

from database import (
    init_db, get_latest_scores, get_scores_for_run, get_runs, get_run,
    get_company, get_errors_for_run, get_db_stats,
    get_company_score_history, get_all_score_history, get_scored_icps,
    authenticate_user, list_users, create_user, change_password,
    get_password_hash, verify_password,
    save_feedback, get_feedback, get_feedback_stats, get_latest_feedback_by_domain,
    log_audit, get_audit_log,
    save_setting, get_setting, delete_setting,
    get_enrichment_coverage, get_activity_feed, update_lead_stage,
    delete_company, update_score_totals,
)
from scoring import (
    active_weights, active_thresholds, normalize_weights, rescore_stored,
    classify_buying_stage, apply_feedback,
)
from ingestion import (
    IngestionError, parse_lead_bytes, leads_from_records, normalize_domain, IMPORT_TEMPLATES,
)
from llm_engine import llm_status
from reports import sanitize_for_demo, generate_explainability_report, check_bias_quality
from sample_data import SAMPLE_ROWS, seed_sample_data, sample_csv_text
import workflows as workflow_rules
from workflows import queue_for
from dashboard_pages import (
    KANBAN_CONTENT, VELOCITY_CONTENT, MARKETPLACE_CONTENT,
    WORKFLOW_CONTENT, CHAMPION_CONTENT, WEBHOOK_LOG_CONTENT,
    ABM_CONTENT, LEADERBOARD_CONTENT, GEO_CONTENT, IMPORT_CONTENT,
)


# ---------------------------------------------------------------------------
# HTML Templates
# ---------------------------------------------------------------------------

LOGIN_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign In - AI Lead Scoring Engine</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#060918;color:#e2e8f0;
     display:flex;justify-content:center;align-items:center;min-height:100vh;
     background-image:radial-gradient(ellipse at 50% 0%,rgba(99,102,241,.12) 0%,transparent 60%)}
.login{background:rgba(17,24,39,.8);backdrop-filter:blur(20px);padding:48px 40px;border-radius:20px;
       width:380px;border:1px solid rgba(99,102,241,.2);box-shadow:0 25px 60px rgba(0,0,0,.4)}
.login h1{text-align:center;font-size:1.5em;background:linear-gradient(135deg,#818cf8,#6366f1);
           -webkit-background-clip:text;-webkit-text-fill-color:transparent;margin-bottom:4px}
.login .sub{text-align:center;color:#64748b;font-size:.85em;margin-bottom:32px}
.login input{width:100%;padding:12px 16px;margin-bottom:16px;border-radius:10px;border:1px solid #1e293b;
             background:#0f172a;color:#e2e8f0;font-size:.95em;transition:border .2s}
.login input:focus{outline:none;border-color:#6366f1}
.login button{width:100%;padding:12px;border-radius:10px;border:none;background:linear-gradient(135deg,#6366f1,#8b5cf6);
              color:white;font-weight:600;font-size:1em;cursor:pointer;transition:opacity .2s}
.login button:hover{opacity:.9}
.err{background:rgba(239,68,68,.15);color:#fca5a5;padding:10px 14px;border-radius:10px;margin-bottom:16px;
     font-size:.85em;text-align:center;border:1px solid rgba(239,68,68,.2)}
</style></head><body>
<div class="login">
  <h1>AI Lead Scoring</h1>
  <p class="sub">Sign in to your dashboard</p>
  {% if error %}<div class="err">{{ error }}</div>{% endif %}
  <form method="POST">
    <input type="text" name="username" placeholder="Username" value="{{ demo_user }}" required autofocus>
    <input type="password" name="password" placeholder="Password" value="{{ demo_pass }}" required>
    <button type="submit">Sign In</button>
  </form>
  {% if show_demo %}<p class="sub" style="margin:18px 0 0;font-size:.78em">Demo login is pre-filled. Just click <strong>Sign In</strong>.<br>Username <code>{{ demo_user }}</code>, password <code>{{ demo_pass }}</code></p>{% endif %}
</div></body></html>"""

BASE_HTML = """<!DOCTYPE html>
<html lang="en" data-theme="dark"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ title }} - AI Lead Scoring Engine</title>
<script src="/static/chart.umd.min.js"></script>
<script>/* tier thresholds, set first because page scripts further down use them */
const HOT_MIN={{ thresholds.hot_min }},WARM_MIN={{ thresholds.warm_min }};</script>
<script>if(typeof Chart==='undefined'){document.write('<script src="https://cdn.jsdelivr.net/npm/chart.js@4"><\\/script>');}</script>
<style>
:root,[data-theme="dark"]{--bg:#060918;--surface:#0d1224;--card:#111827;--card-hover:#1a2236;--border:#1e293b;
      --accent:#6366f1;--accent2:#8b5cf6;--text:#f1f5f9;--text2:#94a3b8;--text3:#64748b;
      --hot:#ef4444;--warm:#f59e0b;--cold:#22c55e;--sidebar-w:260px}
[data-theme="light"]{--bg:#f8fafc;--surface:#ffffff;--card:#ffffff;--card-hover:#f1f5f9;--border:#e2e8f0;
      --accent:#4f46e5;--accent2:#7c3aed;--text:#0f172a;--text2:#475569;--text3:#94a3b8;
      --hot:#dc2626;--warm:#d97706;--cold:#16a34a}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:var(--bg);color:var(--text);line-height:1.6;transition:background .3s,color .3s}
a{color:var(--accent);text-decoration:none}a:hover{color:#818cf8}

/* Sidebar */
.sidebar{position:fixed;left:0;top:0;bottom:0;width:var(--sidebar-w);background:linear-gradient(180deg,var(--surface) 0%,var(--bg) 100%);
         border-right:1px solid var(--border);z-index:100;display:flex;flex-direction:column;overflow-y:auto;transition:background .3s}
.sidebar .brand{padding:24px 20px;display:flex;align-items:center;gap:12px}
.sidebar .brand .logo{width:36px;height:36px;border-radius:10px;background:linear-gradient(135deg,var(--accent),var(--accent2));
                      display:flex;align-items:center;justify-content:center;font-weight:800;font-size:1.1em;color:white;flex-shrink:0}
.sidebar .brand span{font-weight:700;font-size:.95em;color:var(--text)}
.sidebar nav{flex:1;padding:8px 12px;overflow-y:auto;min-height:0}
.sidebar nav .nav-label{font-size:.68em;letter-spacing:.08em;text-transform:uppercase;color:var(--text3);padding:10px 14px 4px}
.flash{padding:12px 16px;border-radius:10px;margin-bottom:12px;font-size:.88em;border:1px solid var(--border);background:var(--card);word-break:break-word}
.flash-ok{border-color:rgba(34,197,94,.4);color:#4ade80}
.flash-error{border-color:rgba(239,68,68,.45);color:#fca5a5}
.flash-note{color:var(--text2)}
.pill{display:inline-flex;align-items:center;gap:6px;padding:5px 12px;border-radius:20px;font-size:.76em;font-weight:600;border:1px solid var(--border);color:var(--text2);text-decoration:none}
.pill-on{border-color:rgba(34,197,94,.4);color:#4ade80}.pill-off{border-color:rgba(245,158,11,.45);color:#fbbf24}
.note-bar{padding:10px 16px;border-radius:10px;margin-bottom:16px;font-size:.84em;color:var(--text2);border:1px dashed var(--border);background:rgba(99,102,241,.05)}
.pager{display:flex;gap:6px;align-items:center;flex-wrap:wrap;padding:14px 18px;border-top:1px solid var(--border);font-size:.84em;color:var(--text2)}
.pager a,.pager span.cur{padding:5px 11px;border-radius:6px;border:1px solid var(--border);text-decoration:none;color:var(--text2)}
.pager span.cur{background:var(--accent);border-color:var(--accent);color:#fff}
.mono{width:40px;height:40px;border-radius:10px;display:inline-flex;align-items:center;justify-content:center;font-weight:700;font-size:.8em;background:rgba(99,102,241,.14);color:#a5b4fc;margin-bottom:8px}
th a{color:inherit;text-decoration:none}
.sort-ind{display:inline-block;margin-left:5px;border-left:4px solid transparent;border-right:4px solid transparent;vertical-align:middle}
.sort-ind.desc{border-top:6px solid currentColor}.sort-ind.asc{border-bottom:6px solid currentColor}
.sidebar nav a{display:flex;align-items:center;gap:12px;padding:10px 14px;border-radius:10px;color:var(--text2);
               font-size:.9em;font-weight:500;transition:all .15s;margin-bottom:2px}
.sidebar nav a:hover{background:rgba(99,102,241,.08);color:var(--text)}
.sidebar nav a.active{background:rgba(99,102,241,.15);color:var(--accent)}
.sidebar nav a .icon{width:20px;display:inline-flex;justify-content:center}
.sidebar nav a{padding-top:8px;padding-bottom:8px}
.sidebar .sep{height:1px;background:var(--border);margin:12px 20px}
.sidebar .bottom{padding:16px 20px}
.sidebar .bottom .user{display:flex;align-items:center;gap:10px;padding:10px 0}
.sidebar .bottom .avatar{width:32px;height:32px;border-radius:8px;background:var(--accent);display:flex;
                          align-items:center;justify-content:center;font-weight:600;font-size:.8em;color:white}
.sidebar .bottom .uname{font-size:.85em;color:var(--text)}
.sidebar .bottom .urole{font-size:.75em;color:var(--text3)}

/* Main */
.main{margin-left:var(--sidebar-w);min-height:100vh}
.topbar{padding:16px 32px;border-bottom:1px solid var(--border);display:flex;align-items:center;gap:16px;
        background:rgba(13,18,36,.8);backdrop-filter:blur(10px);position:sticky;top:0;z-index:50;transition:background .3s}
[data-theme="light"] .topbar{background:rgba(255,255,255,.9)}
.topbar h2{font-size:1.15em;font-weight:600;color:var(--text)}
.topbar .spacer{flex:1}
.topbar .sample-btn{padding:8px 18px;border-radius:8px;border:1px solid var(--accent);background:transparent;
                    color:var(--accent);font-weight:600;font-size:.85em;cursor:pointer;transition:all .2s}
.topbar .sample-btn:hover{background:var(--accent);color:white}
.topbar .theme-btn{padding:6px 10px;border-radius:8px;border:1px solid var(--border);background:transparent;
                   color:var(--text2);cursor:pointer;font-size:1em;transition:all .2s}
.topbar .theme-btn:hover{border-color:var(--accent);color:var(--accent)}
.topbar .cmd-btn{padding:6px 14px;border-radius:8px;border:1px solid var(--border);background:transparent;
                 color:var(--text3);cursor:pointer;font-size:.8em;transition:all .2s;display:flex;align-items:center;gap:6px}
.topbar .cmd-btn:hover{border-color:var(--accent);color:var(--text2)}
.topbar .cmd-btn kbd{background:var(--surface);padding:2px 6px;border-radius:4px;font-size:.8em;border:1px solid var(--border)}
.content{padding:24px 32px}

/* KPI Cards */
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:16px;margin-bottom:24px}
.kpi{background:var(--card);border-radius:14px;padding:22px;border:1px solid var(--border);position:relative;overflow:hidden;transition:border-color .2s,background .3s}
.kpi:hover{border-color:#334155}
.kpi::before{content:'';position:absolute;top:0;left:0;right:0;height:3px;border-radius:14px 14px 0 0}
.kpi.total::before{background:linear-gradient(90deg,var(--accent),var(--accent2))}
.kpi.hot::before{background:var(--hot)}.kpi.warm::before{background:var(--warm)}.kpi.cold::before{background:var(--cold)}
.kpi.score::before{background:linear-gradient(90deg,#06b6d4,#3b82f6)}
.kpi .value{font-size:2em;font-weight:700;line-height:1.2}
.kpi .label{font-size:.8em;color:var(--text3);margin-top:4px;text-transform:uppercase;letter-spacing:.5px}
.kpi .change{font-size:.75em;margin-top:6px}
.val-hot{color:var(--hot)}.val-warm{color:var(--warm)}.val-cold{color:var(--cold)}.val-accent{color:var(--accent)}

/* Cards */
.card{background:var(--card);border-radius:14px;padding:24px;border:1px solid var(--border);margin-bottom:20px;transition:background .3s}
.card h3{font-size:1em;font-weight:600;margin-bottom:16px;color:var(--text)}
.grid-2{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px}
.grid-3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:20px}
@media(max-width:1100px){.grid-2,.grid-3{grid-template-columns:1fr}}

/* Table */
.tbl-wrap{overflow-x:auto;border-radius:12px;border:1px solid var(--border)}
table{width:100%;border-collapse:collapse;font-size:.88em}
thead th{background:var(--surface);padding:12px 14px;text-align:left;font-weight:600;color:var(--text2);
         cursor:pointer;user-select:none;white-space:nowrap;border-bottom:1px solid var(--border);position:sticky;top:0}
thead th:hover{color:var(--text)}
tbody td{padding:10px 14px;border-bottom:1px solid rgba(30,41,59,.5);white-space:nowrap}
tbody tr{transition:background .1s}
tbody tr:hover{background:rgba(99,102,241,.04)}
tbody tr:last-child td{border-bottom:none}
.badge{padding:4px 12px;border-radius:20px;font-size:.78em;font-weight:600;display:inline-block}
.badge-hot{background:rgba(239,68,68,.15);color:#f87171}
.badge-warm{background:rgba(245,158,11,.15);color:#fbbf24}
.badge-cold{background:rgba(34,197,94,.15);color:#4ade80}
.badge-completed{background:rgba(34,197,94,.15);color:#4ade80}
.badge-running{background:rgba(99,102,241,.15);color:#818cf8}
.badge-purchase{background:rgba(139,92,246,.15);color:#a78bfa}
.badge-decision{background:rgba(239,68,68,.15);color:#f87171}
.badge-consideration{background:rgba(245,158,11,.15);color:#fbbf24}
.badge-awareness{background:rgba(34,197,94,.15);color:#4ade80}
.badge-target{background:rgba(100,116,139,.15);color:#94a3b8}

/* Score bar */
.score-bar{display:flex;align-items:center;gap:8px}
.score-bar .bar{flex:1;height:6px;background:var(--border);border-radius:3px;overflow:hidden;max-width:80px}
.score-bar .fill{height:100%;border-radius:3px;transition:width .3s}
.score-bar .num{font-weight:600;font-size:.9em;min-width:32px}

/* Tri-dimensional bars */
.dim-bars{display:flex;flex-direction:column;gap:10px;margin-top:8px}
.dim-bar{display:flex;align-items:center;gap:10px}
.dim-bar .lbl{width:90px;font-size:.82em;color:var(--text2);text-align:right}
.dim-bar .track{flex:1;height:10px;background:var(--border);border-radius:5px;overflow:hidden;max-width:200px}
.dim-bar .fill{height:100%;border-radius:5px;transition:width .5s}
.dim-bar .pct{font-size:.82em;font-weight:600;width:40px}
.fill-fit{background:linear-gradient(90deg,#6366f1,#818cf8)}
.fill-eng{background:linear-gradient(90deg,#f59e0b,#fbbf24)}
.fill-int{background:linear-gradient(90deg,#22c55e,#4ade80)}

/* Buttons */
.btn{padding:8px 18px;border-radius:8px;border:none;font-weight:600;font-size:.85em;cursor:pointer;transition:all .2s;display:inline-flex;align-items:center;gap:6px}
.btn:hover{opacity:.9}.btn-primary{background:var(--accent);color:white}
.btn-outline{background:transparent;border:1px solid var(--border);color:var(--text2)}.btn-outline:hover{border-color:var(--accent);color:var(--accent)}
.btn-sm{padding:6px 12px;font-size:.8em;border-radius:6px}
.btn-danger{background:rgba(239,68,68,.15);color:#f87171;border:1px solid rgba(239,68,68,.2)}
.btn-success{background:rgba(34,197,94,.15);color:#4ade80;border:1px solid rgba(34,197,94,.2)}
.btn-warn{background:rgba(245,158,11,.15);color:#fbbf24;border:1px solid rgba(245,158,11,.2)}

/* Filters */
.filters{display:flex;gap:10px;margin-bottom:20px;flex-wrap:wrap;align-items:center}
.filters select,.filters input[type=text]{background:var(--surface);color:var(--text);border:1px solid var(--border);
    padding:8px 14px;border-radius:8px;font-size:.85em;min-width:140px;transition:background .3s}
.filters select:focus,.filters input:focus{outline:none;border-color:var(--accent)}

/* Charts */
.chart-box{position:relative;max-height:280px}

/* Tech badges */
.tech-badge{display:inline-block;padding:3px 10px;border-radius:6px;font-size:.78em;background:rgba(99,102,241,.1);
            color:#a5b4fc;margin:2px;border:1px solid rgba(99,102,241,.15)}
.comp-badge{background:rgba(245,158,11,.1);color:#fcd34d;border-color:rgba(245,158,11,.15)}

/* Detail */
.detail-header{display:flex;align-items:center;gap:20px;margin-bottom:24px}
.detail-header .score-circle{width:80px;height:80px;border-radius:50%;display:flex;align-items:center;justify-content:center;
    font-size:1.5em;font-weight:800;border:3px solid}
.detail-header .meta{flex:1}
.detail-header .meta h1{font-size:1.5em;margin-bottom:2px}
.detail-header .meta p{color:var(--text3);font-size:.9em}

/* Forms */
.form-row{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}
.form-row input,.form-row select{background:var(--surface);color:var(--text);border:1px solid var(--border);
    padding:8px 14px;border-radius:8px;font-size:.85em;transition:background .3s}
.form-row input:focus{outline:none;border-color:var(--accent)}

/* Empty state */
.empty{text-align:center;padding:60px 20px}
.empty .icon{font-size:3em;margin-bottom:16px;opacity:.3}
.empty p{color:var(--text3);margin-bottom:20px}

/* Toast */
.toast{position:fixed;top:20px;right:20px;padding:14px 20px;border-radius:10px;background:#065f46;color:#6ee7b7;
       border:1px solid #059669;z-index:200;animation:slideIn .3s;font-size:.9em}
@keyframes slideIn{from{transform:translateX(100%);opacity:0}to{transform:translateX(0);opacity:1}}

/* Command Palette */
.cmd-overlay{position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:300;display:none;align-items:flex-start;justify-content:center;padding-top:20vh}
.cmd-overlay.open{display:flex}
.cmd-box{background:var(--card);border:1px solid var(--border);border-radius:14px;width:500px;max-height:400px;overflow:hidden;box-shadow:0 25px 60px rgba(0,0,0,.5)}
.cmd-box input{width:100%;padding:16px 20px;border:none;border-bottom:1px solid var(--border);background:transparent;color:var(--text);font-size:1em;outline:none}
.cmd-results{max-height:320px;overflow-y:auto;padding:8px}
.cmd-item{padding:10px 16px;border-radius:8px;cursor:pointer;display:flex;align-items:center;gap:12px;color:var(--text2);font-size:.9em}
.cmd-item:hover,.cmd-item.selected{background:rgba(99,102,241,.1);color:var(--text)}
.cmd-item .cmd-icon{width:20px;text-align:center;opacity:.6}

/* Funnel */
.funnel{display:flex;flex-direction:column;gap:4px;margin-top:8px}
.funnel-step{display:flex;align-items:center;gap:12px;padding:8px 16px;border-radius:8px;transition:background .2s}
.funnel-step:hover{background:rgba(99,102,241,.05)}
.funnel-bar{height:24px;border-radius:4px;display:flex;align-items:center;padding:0 10px;font-size:.78em;font-weight:600;color:white;min-width:30px}

/* Factor list */
.factor{display:flex;align-items:center;gap:8px;padding:6px 0;font-size:.85em}
.factor .dot{width:8px;height:8px;border-radius:50%;flex-shrink:0}
.factor .dot.pos{background:#22c55e}.factor .dot.neg{background:#ef4444}.factor .dot.neu{background:#f59e0b}
.factor .impact{margin-left:auto;font-weight:600;font-size:.8em}

/* Matrix heatmap */
.matrix{display:grid;grid-template-columns:auto repeat(3,1fr);gap:2px;font-size:.82em;margin-top:8px}
.matrix .cell{padding:10px;text-align:center;border-radius:6px;font-weight:600;cursor:default}
.matrix .header{color:var(--text3);font-weight:600;padding:8px}

/* Activity feed */
.feed{max-height:300px;overflow-y:auto}
.feed-item{display:flex;gap:12px;padding:10px 0;border-bottom:1px solid rgba(30,41,59,.3);font-size:.85em}
.feed-item:last-child{border-bottom:none}
.feed-dot{width:8px;height:8px;border-radius:50%;margin-top:6px;flex-shrink:0}
.feed-dot.score{background:var(--accent)}.feed-dot.feedback{background:var(--warm)}

/* Feedback */
.fb-btns{display:flex;gap:8px;margin-top:12px}

/* Misc */
pre{background:var(--surface);padding:16px;border-radius:10px;overflow-x:auto;font-size:.82em;border:1px solid var(--border)}
.text-muted{color:var(--text3)}
.mt-2{margin-top:8px}.mt-4{margin-top:16px}.mb-4{margin-bottom:16px}

/* Kanban Board */
.kanban{display:flex;gap:12px;overflow-x:auto;padding-bottom:16px}
.kanban-col{min-width:220px;flex:1;background:var(--surface);border-radius:12px;border:1px solid var(--border);padding:12px}
.kanban-col h4{font-size:.82em;color:var(--text3);text-transform:uppercase;letter-spacing:.5px;margin-bottom:10px;display:flex;justify-content:space-between}
.kanban-col h4 .cnt{background:var(--border);padding:2px 8px;border-radius:10px;font-size:.9em}
.kanban-card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:12px;margin-bottom:8px;cursor:grab;transition:transform .15s}
.kanban-card:hover{transform:translateY(-2px);box-shadow:0 4px 12px rgba(0,0,0,.15)}
.kanban-card .kc-name{font-weight:600;font-size:.88em}.kanban-card .kc-score{font-size:.78em;margin-top:4px}
.kanban-card .kc-meta{font-size:.72em;color:var(--text3);margin-top:4px}
.kanban-card.dragging{opacity:.5}

/* Sparkline */
.sparkline{display:inline-block;vertical-align:middle}

/* Freshness */
.fresh-badge{font-size:.7em;padding:2px 6px;border-radius:4px;margin-left:4px}
.fresh-new{background:rgba(34,197,94,.12);color:#4ade80}
.fresh-recent{background:rgba(245,158,11,.1);color:#fbbf24}
.fresh-stale{background:rgba(239,68,68,.1);color:#f87171}

/* Marketplace */
.mkt-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:16px}
.mkt-card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:20px;text-align:center;transition:border-color .2s}
.mkt-card:hover{border-color:var(--accent)}
.mkt-card .mkt-icon{font-size:2em;margin-bottom:8px}.mkt-card .mkt-name{font-weight:600;font-size:.92em}
.mkt-card .mkt-desc{font-size:.78em;color:var(--text3);margin-top:4px}
.mkt-card .mkt-status{font-size:.75em;margin-top:8px;padding:4px 10px;border-radius:12px;display:inline-block}
.mkt-on{background:rgba(34,197,94,.12);color:#4ade80}.mkt-off{background:rgba(100,116,139,.12);color:#94a3b8}

/* Workflow */
.wf-canvas{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:20px;min-height:200px}
.wf-node{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:12px;display:inline-block;min-width:160px}
.wf-node:hover{border-color:var(--accent)}.wf-node .wf-type{font-size:.72em;text-transform:uppercase;color:var(--text3);letter-spacing:.5px}
.wf-node .wf-label{font-weight:600;font-size:.85em;margin-top:4px}
.wf-arrow{color:var(--text3);font-size:.78em;text-transform:uppercase;letter-spacing:.06em;display:inline-block;vertical-align:middle;margin:0 6px}
.wf-trigger{border-left:3px solid var(--accent)}.wf-condition{border-left:3px solid var(--warm)}.wf-action{border-left:3px solid var(--cold)}

/* Velocity */
.vel-val{font-size:1.8em;font-weight:700}.vel-label{font-size:.78em;color:var(--text3);margin-top:4px}

/* Leaderboard */
.lb-row{display:flex;align-items:center;gap:12px;padding:10px 0;border-bottom:1px solid rgba(30,41,59,.3)}
.lb-row:last-child{border-bottom:none}
.lb-rank{width:28px;height:28px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:.82em}
.lb-gold{background:rgba(245,158,11,.2);color:#fbbf24}.lb-silver{background:rgba(148,163,184,.2);color:#94a3b8}
.lb-bronze{background:rgba(194,120,3,.2);color:#ca8a04}
.lb-info{flex:1}.lb-score-val{font-weight:700;font-size:1.1em}

/* Skeleton loading */
@keyframes shimmer{0%{background-position:-200px 0}100%{background-position:200px 0}}
.skeleton{background:linear-gradient(90deg,var(--border) 25%,rgba(99,102,241,.08) 50%,var(--border) 75%);
          background-size:200px 100%;animation:shimmer 1.5s infinite;border-radius:6px;height:20px}

/* Mobile */
@media(max-width:768px){
  .sidebar{display:none}
  .main{margin-left:0}
  .content{padding:16px}
  .grid-2,.grid-3{grid-template-columns:1fr}
  .kpis{grid-template-columns:repeat(2,1fr)}
}
</style></head><body>

<!-- Sidebar -->
<aside class="sidebar">
  <div class="brand">
    <div class="logo">AI</div>
    <span>Lead Scoring<br>Engine</span>
  </div>
  <nav>
    <a href="/" class="{% if page=='dashboard' %}active{% endif %}"><span class="icon">{{ icon('home') }}</span> Dashboard</a>
    <a href="/leads" class="{% if page=='leads' %}active{% endif %}"><span class="icon">{{ icon('list') }}</span> Leads</a>
    <a href="/import" class="{% if page=='import' %}active{% endif %}"><span class="icon">{{ icon('upload') }}</span> Import Leads</a>
    <a href="/kanban" class="{% if page=='kanban' %}active{% endif %}"><span class="icon">{{ icon('board') }}</span> Pipeline Board</a>
    <a href="/routing" class="{% if page=='routing' %}active{% endif %}"><span class="icon">{{ icon('route') }}</span> Lead Routing</a>
    <a href="/abm" class="{% if page=='abm' %}active{% endif %}"><span class="icon">{{ icon('building') }}</span> Accounts</a>
    <a href="/compare" class="{% if page=='compare' %}active{% endif %}"><span class="icon">{{ icon('compare') }}</span> Compare</a>
    <div class="sep"></div>
    <a href="/analytics" class="{% if page=='analytics' %}active{% endif %}"><span class="icon">{{ icon('chart') }}</span> Analytics</a>
    <a href="/velocity" class="{% if page=='velocity' %}active{% endif %}"><span class="icon">{{ icon('speed') }}</span> Velocity</a>
    <a href="/geo" class="{% if page=='geo' %}active{% endif %}"><span class="icon">{{ icon('globe') }}</span> Geography</a>
    <a href="/leaderboard" class="{% if page=='leaderboard' %}active{% endif %}"><span class="icon">{{ icon('trophy') }}</span> Leaderboard</a>
    <a href="/runs" class="{% if page=='runs' %}active{% endif %}"><span class="icon">{{ icon('play') }}</span> Pipeline Runs</a>
    <a href="/quality" class="{% if page=='quality' %}active{% endif %}"><span class="icon">{{ icon('check') }}</span> Data Quality</a>
    <div class="sep"></div>
    <a href="/marketplace" class="{% if page=='marketplace' %}active{% endif %}"><span class="icon">{{ icon('plug') }}</span> Integrations</a>
    <a href="/workflows" class="{% if page=='workflows' %}active{% endif %}"><span class="icon">{{ icon('flow') }}</span> Workflows</a>
    <a href="/champion-challenger" class="{% if page=='champion' %}active{% endif %}"><span class="icon">{{ icon('scale') }}</span> Model Test</a>
    <a href="/api-docs" class="{% if page=='api' %}active{% endif %}"><span class="icon">{{ icon('code') }}</span> API</a>
    <a href="/webhook-log" class="{% if page=='webhooklog' %}active{% endif %}"><span class="icon">{{ icon('log') }}</span> Webhook Log</a>
    {% if role in ('admin', 'editor') %}
    <a href="/admin/settings" class="{% if page=='settings' %}active{% endif %}"><span class="icon">{{ icon('gear') }}</span> Settings</a>
    {% endif %}
    {% if role == 'admin' %}
    <a href="/admin/users" class="{% if page=='admin' %}active{% endif %}"><span class="icon">{{ icon('users') }}</span> Users</a>
    {% endif %}
  </nav>
  <div class="bottom">
    <div class="sep"></div>
    <div class="user">
      <div class="avatar">{{ (username or 'G')[0]|upper }}</div>
      <div><div class="uname">{{ username or 'Guest' }}</div><div class="urole">{{ role or 'viewer' }}</div></div>
    </div>
    <a href="/logout" style="font-size:.8em;color:var(--text3)">Sign out</a>
  </div>
</aside>

<!-- Command Palette -->
<div class="cmd-overlay" id="cmdPalette">
  <div class="cmd-box">
    <input type="text" id="cmdInput" placeholder="Type a command..." autocomplete="off">
    <div class="cmd-results" id="cmdResults"></div>
  </div>
</div>

<!-- Main -->
<div class="main">
  <div class="topbar">
    <h2>{{ title }}</h2>
    <div class="spacer"></div>
    {% if scored_icps|length > 1 %}
    <form method="POST" action="/set-icp" style="margin:0">
      <input type="hidden" name="next" value="{{ request.full_path }}">
      <select name="icp" onchange="this.form.submit()" title="Which ICP profile to show"
              style="background:var(--surface);color:var(--text);border:1px solid var(--border);padding:6px 10px;border-radius:8px;font-size:.8em">
        <option value="">Newest score per lead</option>
        {% for name in scored_icps %}<option value="{{ name }}" {% if icp_view == name %}selected{% endif %}>ICP: {{ name }}</option>{% endfor %}
      </select>
    </form>
    {% endif %}
    {% if llm_on %}<span class="pill pill-on" title="Using {{ llm_model }}">LLM reasoning: on</span>
    {% else %}<a class="pill pill-off" href="/admin/settings#llm" title="{{ llm_reason }}">LLM reasoning: off</a>{% endif %}
    <button class="cmd-btn" onclick="toggleCmd()"><span>Search</span> <kbd>Ctrl+K</kbd></button>
    <button class="theme-btn" onclick="toggleNotifs()" title="Recent activity" id="notifBtn" style="position:relative">{{ icon('bell') }}
      <span id="notifBadge" style="position:absolute;top:-4px;right:-4px;background:var(--hot);color:white;font-size:.6em;padding:1px 5px;border-radius:10px;display:none">0</span>
    </button>
    <button class="theme-btn" onclick="toggleTheme()" title="Switch between dark and light">{{ icon('sun') }}</button>
    {% if role in ('admin', 'editor') %}<button class="sample-btn" onclick="loadSampleData()">Load Sample Data</button>{% endif %}
  </div>
  <div class="content">
    {% for category, message in get_flashed_messages(with_categories=true) %}
    <div class="flash flash-{{ category if category in ('ok', 'error', 'note') else 'note' }}">{{ message }}</div>
    {% endfor %}
    {{ content|safe }}
  </div>
</div>

<!-- Notification Panel -->
<div id="notifPanel" style="position:fixed;top:60px;right:20px;width:340px;background:var(--card);border:1px solid var(--border);
     border-radius:14px;box-shadow:0 10px 40px rgba(0,0,0,.3);z-index:200;display:none;max-height:400px;overflow-y:auto">
  <div style="padding:14px 18px;border-bottom:1px solid var(--border);font-weight:600;font-size:.9em;display:flex;justify-content:space-between;align-items:center">
    Recent activity <button onclick="toggleNotifs()" style="background:none;border:none;color:var(--text3);cursor:pointer;font-size:.8em">Close</button>
  </div>
  <div id="notifList" style="padding:8px"></div>
</div>

<div id="toast" class="toast" style="display:none"></div>

<script>
// Theme toggle
function toggleTheme(){
  const html=document.documentElement;
  const t=html.dataset.theme==='dark'?'light':'dark';
  html.dataset.theme=t;localStorage.setItem('theme',t);
}
(function(){const t=localStorage.getItem('theme');if(t)document.documentElement.dataset.theme=t;})();

// Command palette
const cmdPages=[
  {name:'Dashboard',url:'/'},
  {name:'Leads',url:'/leads'},
  {name:'Import Leads',url:'/import'},
  {name:'Analytics',url:'/analytics'},
  {name:'Pipeline Runs',url:'/runs'},
  {name:'Data Quality',url:'/quality'},
  {name:'Integrations',url:'/integrations'},
  {name:'API Docs',url:'/api-docs'},
  {name:'Settings',url:'/admin/settings'},
  {name:'Users',url:'/admin/users'},
  {name:'Pipeline Board',url:'/kanban'},
  {name:'Lead Routing',url:'/routing'},
  {name:'Compare Leads',url:'/compare'},
  {name:'Pipeline Velocity',url:'/velocity'},
  {name:'Geographic View',url:'/geo'},
  {name:'Account-Based',url:'/abm'},
  {name:'Leaderboard',url:'/leaderboard'},
  {name:'Marketplace',url:'/marketplace'},
  {name:'Workflows',url:'/workflows'},
  {name:'Champion/Challenger',url:'/champion-challenger'},
  {name:'Webhook Log',url:'/webhook-log'},
  {name:'Export CSV',url:'/api/export/csv'},
];
function toggleCmd(){
  const o=document.getElementById('cmdPalette');
  o.classList.toggle('open');
  if(o.classList.contains('open')){document.getElementById('cmdInput').value='';document.getElementById('cmdInput').focus();renderCmd('');}
}
function renderCmd(q){
  const r=document.getElementById('cmdResults');
  const filtered=cmdPages.filter(p=>p.name.toLowerCase().includes(q.toLowerCase()));
  r.innerHTML=filtered.map((p,i)=>'<div class="cmd-item" data-i="'+i+'">'+esc(p.name)+'</div>').join('');
  r.querySelectorAll('.cmd-item').forEach(el=>{el.onclick=()=>{location.href=filtered[+el.dataset.i].url;};});
}
document.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&e.key==='k'){e.preventDefault();toggleCmd();}
  if(e.key==='Escape')document.getElementById('cmdPalette').classList.remove('open');
});
document.getElementById('cmdInput')?.addEventListener('input',e=>renderCmd(e.target.value));
document.getElementById('cmdPalette')?.addEventListener('click',e=>{if(e.target.classList.contains('cmd-overlay'))toggleCmd();});

// Sample data loader
function loadSampleData(){
  if(!confirm('Load the 40 built-in sample companies? They are made-up companies, scored by the real rules.')) return;
  fetch('/api/load-sample-data',{method:'POST'})
    .then(r=>r.json()).then(d=>{
      if(d.status==='ok'){showToast('Loaded '+d.companies+' sample companies!');setTimeout(()=>location.reload(),800);}
      else showToast('Error: '+(d.reason||d.error||'could not load'),'error');
    }).catch(()=>showToast('Failed to load sample data','error'));
}
function showToast(msg){
  const t=document.getElementById('toast');t.textContent=msg;t.style.display='block';
  setTimeout(()=>t.style.display='none',3000);
}
function sortTable(tableId,col){
  const table=document.getElementById(tableId);if(!table)return;
  const rows=Array.from(table.tBodies[0].rows);
  const dir=table.dataset.sortCol==col&&table.dataset.sortDir==='asc'?-1:1;
  table.dataset.sortCol=col;table.dataset.sortDir=dir===1?'asc':'desc';
  rows.sort((a,b)=>{
    let va=a.cells[col].dataset.val||a.cells[col].textContent.trim();
    let vb=b.cells[col].dataset.val||b.cells[col].textContent.trim();
    const na=parseFloat(va),nb=parseFloat(vb);
    if(!isNaN(na)&&!isNaN(nb))return(na-nb)*dir;
    return va.localeCompare(vb)*dir;
  });
  rows.forEach(r=>table.tBodies[0].appendChild(r));
}
function filterLeads(){
  const tier=document.getElementById('tierF')?.value||'';
  const stage=document.getElementById('stageF')?.value||'';
  const q=(document.getElementById('searchF')?.value||'').toLowerCase();
  document.querySelectorAll('#leadsTable tbody tr').forEach(r=>{
    const mt=!tier||r.dataset.tier===tier;
    const ms2=!stage||r.dataset.stage===stage;
    const ms=!q||r.textContent.toLowerCase().includes(q);
    r.style.display=mt&&ms&&ms2?'':'none';
  });
}
function scoreColor(s){return s>=HOT_MIN?'var(--hot)':s>=WARM_MIN?'var(--warm)':'var(--cold)';}
function esc(t){const d=document.createElement('div');d.textContent=t==null?'':String(t);return d.innerHTML;}

// Keyboard shortcuts
let gPending=false;
document.addEventListener('keydown',e=>{
  if(e.target.tagName==='INPUT'||e.target.tagName==='TEXTAREA'||e.target.tagName==='SELECT')return;
  if(e.key==='?'&&!e.ctrlKey){showToast('Shortcuts: g+d=Dashboard, g+l=Leads, g+a=Analytics, g+r=Runs, g+q=Quality, g+s=Settings, Ctrl+K=Search, ?=Help');}
  if(gPending){
    gPending=false;
    const map={d:'/',l:'/leads',a:'/analytics',r:'/runs',q:'/quality',s:'/admin/settings',i:'/marketplace',c:'/compare',k:'/kanban',v:'/velocity',w:'/workflows',b:'/abm',e:'/leaderboard'};
    if(map[e.key])location.href=map[e.key];
    return;
  }
  if(e.key==='g'&&!e.ctrlKey&&!e.metaKey){gPending=true;setTimeout(()=>gPending=false,1000);}
});

// Notifications
function toggleNotifs(){
  const p=document.getElementById('notifPanel');
  if(p.style.display==='none'){
    p.style.display='block';
    fetch('/api/activity').then(r=>r.json()).then(data=>{
      const list=document.getElementById('notifList');
      if(!Array.isArray(data)||!data.length){list.innerHTML='<p style="padding:16px;color:var(--text3);text-align:center;font-size:.85em">No recent activity</p>';return;}
      list.innerHTML=data.slice(0,10).map(a=>'<div style="padding:8px 10px;border-bottom:1px solid rgba(30,41,59,.3);font-size:.82em">'
        +'<strong>'+esc(a.message)+'</strong>'+(a.detail?' <span style="color:var(--text3)">'+esc(a.detail)+'</span>':'')
        +'<div style="color:var(--text3);font-size:.9em;margin-top:2px">'+esc((a.timestamp||'').substring(0,16))+'</div></div>').join('');
      document.getElementById('notifBadge').style.display='none';
    });
  } else p.style.display='none';
}
// Show badge on load if there's activity
fetch('/api/activity').then(r=>r.json()).then(data=>{
  if(Array.isArray(data)&&data.length){const b=document.getElementById('notifBadge');b.textContent=Math.min(data.length,9);b.style.display='inline';}
}).catch(()=>{});

// Compare
function compareSelected(){
  const checked=Array.from(document.querySelectorAll('.lead-check:checked')).map(c=>c.value);
  if(checked.length<2){showToast('Select at least 2 leads to compare');return;}
  location.href='/compare?domains='+checked.join(',');
}

// Feedback
function sendFeedback(domain,type){
  fetch('/api/feedback',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({domain:domain,feedback_type:type})})
    .then(r=>r.json()).then(d=>{
      if(d.status==='ok')showToast('Feedback saved: '+type.replace('_',' ')+'. The score is not changed.');
      else showToast('Error: '+(d.error||'unknown'));
    }).catch(()=>showToast('Failed to send feedback'));
}
</script>
</body></html>"""


# ---------------------------------------------------------------------------
# Page Templates
# ---------------------------------------------------------------------------

DASHBOARD_CONTENT = """
<div class="kpis">
  <div class="kpi total"><div class="value val-accent">{{ total }}</div><div class="label">Total Leads</div></div>
  <div class="kpi hot"><div class="value val-hot">{{ hot }}</div><div class="label">Hot Leads</div></div>
  <div class="kpi warm"><div class="value val-warm">{{ warm }}</div><div class="label">Warm Leads</div></div>
  <div class="kpi cold"><div class="value val-cold">{{ cold }}</div><div class="label">Cold Leads</div></div>
  <div class="kpi score"><div class="value">{{ '%.1f'|format(avg) }}</div><div class="label">Avg Score</div></div>
</div>

{% if total == 0 %}
<div class="card empty">
  <h3>No leads scored yet</h3>
  <p>Click "Load Sample Data" to fill the dashboard with 40 made-up sample companies, or go to Import Leads to score your own CSV.</p>
  {% if role in ('admin', 'editor') %}<button class="btn btn-primary" onclick="loadSampleData()">Load Sample Data</button>
  <a class="btn btn-outline" href="/import" style="margin-left:8px">Import Leads</a>{% endif %}
</div>
{% else %}
{% if sample_count %}
<div class="note-bar">{{ sample_count }} of these {{ total }} leads are built-in sample companies. They are made up
  (the .example domains are not real websites). Their fit, engagement and intent scores come from the real rules.
  Their LLM notes were written by hand to show what LLM output looks like. <a href="/import">Import your own CSV</a> to score real companies.</div>
{% endif %}
<div class="grid-2">
  <div class="card">
    <h3>Tier Distribution</h3>
    <div class="chart-box"><canvas id="tierChart"></canvas></div>
  </div>
  <div class="card">
    <h3>Score Distribution</h3>
    <div class="chart-box"><canvas id="scoreChart"></canvas></div>
  </div>
</div>

<div class="grid-2">
  <div class="card">
    <h3>Buying Stage Pipeline</h3>
    <div class="funnel">
      {% for stage, count in stages %}
      <div class="funnel-step">
        <span style="width:100px;font-size:.82em;color:var(--text2)">{{ stage }}</span>
        <div class="funnel-bar" style="width:{{ count * 100 // (max_stage if max_stage > 0 else 1) }}%;background:{{ stage_colors[loop.index0 % 5] }}">{{ count }}</div>
      </div>
      {% endfor %}
    </div>
  </div>
  <div class="card">
    <h3>Fit-Engagement Matrix</h3>
    <div class="matrix">
      <div class="header"></div><div class="header">Eng 1 (High)</div><div class="header">Eng 2 (Med)</div><div class="header">Eng 3 (Low)</div>
      {% for row in ['A','B','C'] %}
      <div class="header">Fit {{ row }}</div>
      {% for col in ['1','2','3'] %}
      <div class="cell" style="background:{{ matrix_colors[row+col] }}">{{ matrix_counts[row+col] }}</div>
      {% endfor %}
      {% endfor %}
    </div>
  </div>
</div>

<div class="card">
  <h3>Top Leads</h3>
  <div class="tbl-wrap">
  <table>
    <thead><tr><th>Company</th><th>Score</th><th>Tier</th><th>Stage</th><th>Matrix</th><th>Industry</th><th>Key Signal</th></tr></thead>
    <tbody>
    {% for l in top_leads %}
    <tr>
      <td><a href="/leads/{{ l.domain }}"><strong>{{ l.company_name }}</strong></a></td>
      <td><div class="score-bar"><span class="num" style="color:{{ l._color }}">{{ l.total_score }}</span>
          <div class="bar"><div class="fill" style="width:{{ l.total_score }}%;background:{{ l._color }}"></div></div></div></td>
      <td><span class="badge badge-{{ l.tier|lower }}">{{ l.tier }}</span></td>
      <td><span class="badge badge-{{ (l.buying_stage or 'target')|lower }}">{{ l.buying_stage or 'Target' }}</span></td>
      <td><strong>{{ l.matrix_cell or '-' }}</strong></td>
      <td>{{ l.industry_classified or l.industry or '-' }}</td>
      <td style="max-width:250px;overflow:hidden;text-overflow:ellipsis">{{ (l.key_signal or '-')[:80] }}</td>
    </tr>
    {% endfor %}
    </tbody>
  </table></div>
  {% if total > 10 %}<div class="mt-2"><a href="/leads">View all {{ total }} leads</a></div>{% endif %}
</div>

{% if activity %}
<div class="card">
  <h3>Recent Activity</h3>
  <div class="feed">
    {% for a in activity %}
    <div class="feed-item">
      <div class="feed-dot {{ a.type|default('score') }}"></div>
      <div>{% if a.domain %}<a href="/leads/{{ a.domain }}"><strong>{{ a.message }}</strong></a>{% else %}<strong>{{ a.message }}</strong>{% endif %}
        <div class="text-muted" style="font-size:.82em">{{ (a.timestamp or '')[:16] }}{% if a.detail %} | {{ a.detail }}{% endif %}</div>
      </div>
    </div>
    {% endfor %}
  </div>
</div>
{% endif %}

{% if runs %}
<div class="card">
  <h3>Recent Pipeline Runs</h3>
  <div class="tbl-wrap"><table>
    <thead><tr><th>Run</th><th>Date</th><th>Leads</th><th>Hot</th><th>Warm</th><th>Cold</th><th>Status</th></tr></thead>
    <tbody>{% for r in runs %}
    <tr><td><a href="/runs/{{ r.id }}">#{{ r.id }}</a></td><td>{{ (r.started_at or '')[:16] }}</td>
        <td>{{ r.total_leads }}</td><td class="val-hot">{{ r.hot_count }}</td><td class="val-warm">{{ r.warm_count }}</td>
        <td class="val-cold">{{ r.cold_count }}</td>
        <td><span class="badge badge-{{ r.status or 'running' }}">{{ r.status or 'running' }}</span></td></tr>
    {% endfor %}</tbody>
  </table></div>
</div>
{% endif %}

<script>
new Chart(document.getElementById('tierChart'),{type:'doughnut',data:{
  labels:['Hot','Warm','Cold'],datasets:[{data:[{{ hot }},{{ warm }},{{ cold }}],
  backgroundColor:['#ef4444','#f59e0b','#22c55e'],borderWidth:0,borderRadius:4}]},
  options:{cutout:'65%',plugins:{legend:{position:'bottom',labels:{color:'#94a3b8',padding:16,usePointStyle:true}}}}});

const scores={{ scores_json|safe }};
const bins=[0,0,0,0,0,0,0,0,0,0];
scores.forEach(s=>{const i=Math.min(Math.floor(s/10),9);bins[i]++;});
new Chart(document.getElementById('scoreChart'),{type:'bar',data:{
  labels:['0-9','10-19','20-29','30-39','40-49','50-59','60-69','70-79','80-89','90-100'],
  datasets:[{data:bins,backgroundColor:bins.map((_,i)=>i*10>=HOT_MIN?'#ef4444':i*10>=WARM_MIN?'#f59e0b':'#22c55e'),borderRadius:6,borderSkipped:false}]},
  options:{scales:{x:{grid:{display:false},ticks:{color:'#64748b'}},y:{grid:{color:'rgba(30,41,59,.5)'},ticks:{color:'#64748b'}}},
  plugins:{legend:{display:false}}}});
</script>
{% endif %}
"""

LEADS_CONTENT = """
{% macro sort_link(key, label) -%}
<a href="{{ url_for('leads_list', q=q or None, tier=tier or None, stage=stage or None, sort=key,
            dir=('asc' if sort == key and direction == 'desc' else 'desc')) }}">{{ label }}{% if sort == key %}<span class="sort-ind {{ direction }}"></span>{% endif %}</a>
{%- endmacro %}
<form class="filters" method="GET" action="/leads">
  <input type="text" id="searchF" name="q" value="{{ q }}" placeholder="Search company, domain, industry...">
  <select id="tierF" name="tier" onchange="this.form.submit()">
    <option value="">All Tiers</option>
    {% for t in ['Hot','Warm','Cold'] %}<option value="{{ t }}" {% if tier == t %}selected{% endif %}>{{ t }}</option>{% endfor %}
  </select>
  <select id="stageF" name="stage" onchange="this.form.submit()">
    <option value="">All Stages</option>
    {% for st in ['Purchase','Decision','Consideration','Awareness','Target'] %}<option value="{{ st }}" {% if stage == st %}selected{% endif %}>{{ st }}</option>{% endfor %}
  </select>
  <input type="hidden" name="sort" value="{{ sort }}"><input type="hidden" name="dir" value="{{ direction }}">
  <button class="btn btn-outline btn-sm" type="submit">Search</button>
  {% if filters %}<a class="btn btn-outline btn-sm" href="/leads">Clear</a>{% endif %}
  <div style="flex:1"></div>
  <a href="{{ url_for('api_export_csv', **filters) }}" class="btn btn-outline btn-sm">Export CSV</a>
  <a href="{{ url_for('api_leads', **filters) }}" target="_blank" class="btn btn-outline btn-sm">Export JSON</a>
  <button class="btn btn-outline btn-sm" type="button" onclick="compareSelected()">Compare Selected</button>
</form>
{% if total_all == 0 %}
<div class="card empty"><h3>No leads yet</h3><p>Load the sample data from the top bar, or import your own CSV.</p>
  <a class="btn btn-primary" href="/import">Import Leads</a></div>
{% elif total_matched == 0 %}
<div class="card empty"><h3>No leads match these filters</h3><p>{{ total_all }} leads are stored. Clear the filters to see them all.</p>
  <a class="btn btn-outline" href="/leads">Clear filters</a></div>
{% else %}
<div class="card" style="padding:0;overflow:hidden">
<div class="tbl-wrap" style="border:0">
<table id="leadsTable">
  <thead><tr>
    <th><input type="checkbox" onchange="document.querySelectorAll('.lead-check').forEach(c=>c.checked=this.checked)"></th>
    <th>{{ sort_link('company', 'Company') }}</th>
    <th>{{ sort_link('score', 'Score') }}</th>
    <th>{{ sort_link('tier', 'Tier') }}</th>
    <th>{{ sort_link('stage', 'Stage') }}</th>
    <th>{{ sort_link('fit', 'Fit') }}</th>
    <th>{{ sort_link('engagement', 'Engagement') }}</th>
    <th>{{ sort_link('intent', 'Intent') }}</th>
    <th>{{ sort_link('confidence', 'Confidence') }}</th>
    <th>{{ sort_link('industry', 'Industry') }}</th>
    <th>Key Signal</th>
  </tr></thead>
  <tbody>
  {% for l in leads %}
  <tr data-tier="{{ l.tier }}" data-stage="{{ l.buying_stage or 'Target' }}">
    <td><input type="checkbox" class="lead-check" value="{{ l.domain }}"></td>
    <td><a href="/leads/{{ l.domain }}"><strong>{{ l.company_name }}</strong></a><br><span class="text-muted" style="font-size:.78em">{{ l.domain }}</span></td>
    <td data-val="{{ l.total_score }}"><div class="score-bar"><span class="num" style="color:{{ l._color }}">{{ l.total_score }}</span>
        <div class="bar"><div class="fill" style="width:{{ l.total_score }}%;background:{{ l._color }}"></div></div></div></td>
    <td><span class="badge badge-{{ l.tier|lower }}">{{ l.tier }}</span></td>
    <td><span class="badge badge-{{ (l.buying_stage or 'target')|lower }}">{{ l.buying_stage or 'Target' }}</span></td>
    <td data-val="{{ l.fit_score_pct or 0 }}">{{ l.fit_score_pct or 0 }}%</td>
    <td data-val="{{ l.engagement_score_pct or 0 }}">{{ l.engagement_score_pct or 0 }}%</td>
    <td data-val="{{ l.intent_score_pct or 0 }}">{{ l.intent_score_pct or 0 }}%</td>
    <td data-val="{{ (l.confidence or 0) * 100 }}">{{ '%.0f'|format((l.confidence or 0) * 100) }}%</td>
    <td>{{ l.industry_classified or l.industry or '-' }}</td>
    <td style="max-width:200px;overflow:hidden;text-overflow:ellipsis">{{ (l.key_signal or '-')[:60] }}</td>
  </tr>
  {% endfor %}
  </tbody>
</table></div>
<div class="pager">
  <span>Showing {{ first_row }} to {{ last_row }} of {{ total_matched }}{% if total_matched != total_all %} (filtered from {{ total_all }}){% endif %}</span>
  <div style="flex:1"></div>
  {% if page_no > 1 %}<a href="{{ url_for('leads_list', page=page_no - 1, sort=sort, dir=direction, **filters) }}">Previous</a>{% endif %}
  {% for n in range(1, pages + 1) %}
    {% if n == page_no %}<span class="cur">{{ n }}</span>
    {% elif n <= 2 or n > pages - 2 or (n - page_no)|abs <= 2 %}<a href="{{ url_for('leads_list', page=n, sort=sort, dir=direction, **filters) }}">{{ n }}</a>{% endif %}
  {% endfor %}
  {% if page_no < pages %}<a href="{{ url_for('leads_list', page=page_no + 1, sort=sort, dir=direction, **filters) }}">Next</a>{% endif %}
</div>
</div>
{% endif %}
"""

DETAIL_CONTENT = """
<div style="margin-bottom:8px"><a href="/leads">Back to all leads</a></div>

<div class="detail-header">
  <div class="score-circle" style="border-color:{{ color }};color:{{ color }}">{{ score.total_score }}</div>
  <div class="meta">
    <h1>{{ company.company_name }}</h1>
    <p>{{ company.domain }} | {{ company.hq_country or 'Unknown' }} | Founded {{ company.founding_year or '?' }}
       | {{ company.employee_estimate or '?' }} employees</p>
    <div style="margin-top:6px">
      <span class="badge badge-{{ score.tier|lower }}" style="font-size:.9em;padding:6px 16px">{{ score.tier }}</span>
      <span class="badge badge-{{ (score.buying_stage or 'target')|lower }}" style="font-size:.9em;padding:6px 16px;margin-left:4px">{{ score.buying_stage or 'Target' }}</span>
      <span class="badge" style="background:rgba(99,102,241,.15);color:#a5b4fc;font-size:.9em;padding:6px 16px;margin-left:4px">{{ score.matrix_cell or '-' }}</span>
    </div>
  </div>
</div>

{% if score_explanation %}
<div class="card" style="border-left:3px solid var(--accent)">
  <p style="font-size:.95em"><strong>Score Explanation:</strong> {{ score_explanation }}</p>
</div>
{% endif %}

{% if company.description %}
<div class="card"><p style="color:var(--text2)">{{ company.description }}</p></div>
{% endif %}

<div class="grid-2">
  <div class="card">
    <h3>Score Breakdown</h3>
    <div class="chart-box"><canvas id="radarChart"></canvas></div>
  </div>
  <div class="card">
    <h3>Score Components</h3>
    <div class="dim-bars">
      <div class="dim-bar"><span class="lbl">Fit</span>
        <div class="track"><div class="fill fill-fit" style="width:{{ score.fit_score_pct or 0 }}%"></div></div>
        <span class="pct" style="color:#818cf8">{{ score.fit_score_pct or 0 }}%</span></div>
      <div class="dim-bar"><span class="lbl">Engagement</span>
        <div class="track"><div class="fill fill-eng" style="width:{{ score.engagement_score_pct or 0 }}%"></div></div>
        <span class="pct" style="color:#fbbf24">{{ score.engagement_score_pct or 0 }}%</span></div>
      <div class="dim-bar"><span class="lbl">Intent</span>
        <div class="track"><div class="fill fill-int" style="width:{{ score.intent_score_pct or 0 }}%"></div></div>
        <span class="pct" style="color:#4ade80">{{ score.intent_score_pct or 0 }}%</span></div>
    </div>
    <div style="margin-top:16px">
      <p><strong>Fit points:</strong> {{ score.fit_score if score.fit_score is not none else score.rule_score }}/60
         | <strong>Engagement:</strong> {{ score.engagement_score or 0 }}/40
         | <strong>Intent:</strong> {{ score.intent_score or 0 }}/30</p>
      <p class="text-muted" style="font-size:.82em;margin:6px 0 12px">Fit rules (points earned out of the most each rule can give):</p>
      {% for k,v in breakdown.items() %}
      <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px">
        <span style="width:110px;font-size:.82em;color:var(--text2)">{{ k|replace('_',' ')|title }}</span>
        <div style="flex:1;height:8px;background:var(--border);border-radius:4px;overflow:hidden">
          <div style="height:100%;width:{{ [(v / (rule_max.get(k) or 15) * 100)|int, 100]|min }}%;background:var(--accent);border-radius:4px"></div></div>
        <span style="font-size:.82em;font-weight:600;width:44px;text-align:right">{{ v }}/{{ rule_max.get(k) or 15 }}</span>
      </div>
      {% endfor %}
      {% if llm_used %}
      <p style="margin-top:16px"><strong>LLM Score:</strong> {{ score.soft_score }}/40{% if is_sample %} <span class="text-muted">(sample note, written by hand)</span>{% endif %}</p>
      {% else %}
      <p style="margin-top:16px"><strong>LLM Score:</strong> not used. LLM reasoning is off, so this score comes from the rules only.</p>
      {% endif %}
      <p class="text-muted mt-2"><strong>Confidence:</strong> {{ '%.0f'|format((score.confidence or 0) * 100) }}%</p>
      <p class="text-muted mt-2" style="font-size:.82em"><strong>How the score is built:</strong>
        Fit {{ score.fit_score_pct or 0 }}% x {{ (weights.fit_weight * 100)|round|int }}%
        + Engagement {{ score.engagement_score_pct or 0 }}% x {{ (weights.engagement_weight * 100)|round|int }}%
        + Intent {{ score.intent_score_pct or 0 }}% x {{ (weights.intent_weight * 100)|round|int }}%{% if llm_used %},
        then 70% of that plus 30% of the LLM score{% endif %}. The weights shown are the current settings.</p>
    </div>
  </div>
</div>

<div class="grid-2">
  <div class="card">
    <h3>Tech Stack</h3>
    {% for t in tech_stack %}<span class="tech-badge">{{ t }}</span>{% endfor %}
    {% if not tech_stack %}<p class="text-muted">No tech detected</p>{% endif %}
    {% if comp_tech %}
    <h3 style="margin-top:16px">Competitor Tools</h3>
    {% for c in comp_tech %}<span class="tech-badge comp-badge">{{ c }}</span>{% endfor %}
    {% endif %}
  </div>
  <div class="card">
    <h3>AI Insights</h3>
    {% if not llm_used %}<p class="text-muted" style="font-size:.84em;margin-bottom:10px">LLM reasoning is off. The notes below come from the scoring rules.</p>{% endif %}
    <p><strong>Key Signal:</strong> {{ score.key_signal or 'None found' }}</p>
    <p class="mt-2"><strong>Reasoning:</strong> <span class="text-muted">{{ score.reasoning or 'None' }}</span></p>
    {% if score.outreach_line %}<p class="mt-4"><strong>Suggested Outreach:</strong><br><em style="color:#a5b4fc">{{ score.outreach_line }}</em></p>{% endif %}
    {% if next_action %}<p class="mt-2"><strong>Next Action:</strong> {{ (next_action.action or '')|replace('_',' ')|capitalize }}{% if next_action.urgency %} (urgency: {{ next_action.urgency }}){% endif %}
      {% if next_action.reason %}<br><span class="text-muted" style="font-size:.86em">{{ next_action.reason }}</span>{% endif %}</p>
    {% elif score.next_action %}<p class="mt-2"><strong>Next Action:</strong> {{ score.next_action }}</p>{% endif %}
    {% if persona %}<p class="mt-2"><strong>Who to contact:</strong> {{ persona.primary_title or '' }}{% if persona.department %} ({{ persona.department }}){% endif %}{% if persona.secondary_title %}, or {{ persona.secondary_title }}{% endif %}
      {% if persona.approach %}<br><span class="text-muted" style="font-size:.86em">{{ persona.approach }}</span>{% endif %}</p>{% endif %}
    {% if objections and objections.objections %}<p class="mt-2"><strong>Likely objections:</strong></p>
      <ul style="margin:4px 0 0 18px;font-size:.88em;color:var(--text2)">{% for o in objections.objections %}<li>{{ o }}</li>{% endfor %}</ul>{% endif %}
  </div>
</div>

<div class="grid-2">
  <div class="card">
    <h3>What helped</h3>
    {% if positives %}<ul style="margin-left:18px;font-size:.9em">{% for f in positives %}<li>{{ f.factor }} <span class="text-muted">(+{{ f.impact }})</span></li>{% endfor %}</ul>
    {% else %}<p class="text-muted">Nothing scored points for this lead.</p>{% endif %}
    <h3 style="margin-top:16px">What held it back</h3>
    {% if negatives %}<ul style="margin-left:18px;font-size:.9em">{% for f in negatives %}<li>{{ f.factor }}{% if f.impact %} <span class="text-muted">({{ f.impact }})</span>{% endif %}</li>{% endfor %}</ul>
    {% else %}<p class="text-muted">No negative factors were found.</p>{% endif %}
  </div>
  <div class="card">
    <h3>Signals found</h3>
    <p><strong>Buying words on the site:</strong> {% if intent_words %}{% for w in intent_words %}<span class="tech-badge">{{ w }}</span>{% endfor %}{% else %}<span class="text-muted">none</span>{% endif %}</p>
    <p class="mt-2"><strong>Events mentioned:</strong> {% if events %}{% for w in events %}<span class="tech-badge">{{ w }}</span>{% endfor %}{% else %}<span class="text-muted">none</span>{% endif %}</p>
    <p class="mt-2"><strong>Open roles counted:</strong> {{ company.careers_jobs_count if company.careers_jobs_count is not none else 'unknown' }}</p>
    {% if signal_flags %}<p class="mt-2"><strong>Timing signals:</strong></p>
    <ul style="margin-left:18px;font-size:.88em">{% for k, v in signal_flags.items() %}<li>{{ k|replace('_',' ')|capitalize }}: <span class="text-muted">{{ v if v is string else (v|join(', ') if v is iterable and v is not mapping else v) }}</span></li>{% endfor %}</ul>{% endif %}
  </div>
</div>

<div class="grid-2">
  <div class="card">
    <h3>Sales Feedback</h3>
    <p class="text-muted">Tell the team whether this score looks right. Feedback is saved for review and feeds the Model Test page. It does not change the score.</p>
    <div class="fb-btns">
      <button class="btn btn-success btn-sm" onclick="sendFeedback('{{ company.domain }}','accept')">Accept</button>
      <button class="btn btn-danger btn-sm" onclick="sendFeedback('{{ company.domain }}','reject')">Reject</button>
      <button class="btn btn-warn btn-sm" onclick="sendFeedback('{{ company.domain }}','too_high')">Too High</button>
      <button class="btn btn-outline btn-sm" onclick="sendFeedback('{{ company.domain }}','too_low')">Too Low</button>
    </div>
    {% if feedback %}<p class="mt-4 text-muted" style="font-size:.84em">Latest on this lead: {% for f in feedback %}{{ f.feedback_type|replace('_',' ') }} by {{ f.username }}{% if not loop.last %}, {% endif %}{% endfor %}</p>{% endif %}
    {% if feedback_stats.total > 0 %}
    <p class="mt-2 text-muted">Across all leads: {{ feedback_stats.accuracy_rate }}% accepted ({{ feedback_stats.total }} reviews)</p>
    {% endif %}
  </div>
  {% if history %}
  <div class="card">
    <h3>Score History</h3>
    <div class="chart-box"><canvas id="histChart"></canvas></div>
  </div>
  {% endif %}
</div>

<div class="card" style="display:flex;gap:10px">
  <a href="/leads/{{ company.domain }}/report" class="btn btn-outline btn-sm">View Report</a>
  <a href="/api/gdpr/export/{{ company.domain }}" target="_blank" class="btn btn-outline btn-sm">Export all data (JSON)</a>
  {% if company.social_linkedin and not is_sample %}<a href="{{ company.social_linkedin }}" target="_blank" rel="noopener" class="btn btn-outline btn-sm">LinkedIn</a>{% endif %}
  {% if role in ('admin', 'editor') %}<button class="btn btn-danger btn-sm" style="margin-left:auto" onclick="deleteLead('{{ company.domain }}')">Delete this lead</button>{% endif %}
</div>

<script>
function deleteLead(domain){
  if(!confirm('Delete '+domain+' and everything stored about it? This cannot be undone.'))return;
  fetch('/api/gdpr/delete/'+encodeURIComponent(domain),{method:'POST'}).then(r=>r.json()).then(d=>{
    if(d.status==='deleted'){showToast('Deleted '+domain);setTimeout(()=>location.href='/leads',700);}
    else showToast('Not deleted: '+(d.error||'unknown error'));
  }).catch(()=>showToast('Delete failed'));
}
const bd={{ breakdown_json|safe }};
const bdMax={{ rule_max_json|safe }};
new Chart(document.getElementById('radarChart'),{type:'radar',data:{
  labels:Object.keys(bd).map(k=>k.replace(/_/g,' ')),
  datasets:[{label:'Share of the rule maximum',data:Object.keys(bd).map(k=>Math.min(100,Math.round(100*bd[k]/(bdMax[k]||15)))),
    backgroundColor:'rgba(99,102,241,.15)',borderColor:'#6366f1',pointBackgroundColor:'#6366f1'}]},
  options:{maintainAspectRatio:false,scales:{r:{beginAtZero:true,min:0,max:100,ticks:{display:false,stepSize:25},
  grid:{color:'rgba(100,116,139,.35)'},angleLines:{color:'rgba(100,116,139,.35)'},
  pointLabels:{color:'#94a3b8',font:{size:11}}}},plugins:{legend:{display:false},
  tooltip:{callbacks:{label:c=>c.parsed.r+'% of the points this rule can give'}}}}});
{% if history %}
const hist={{ history_json|safe }};
new Chart(document.getElementById('histChart'),{type:'line',data:{
  labels:hist.map(h=>h.date),datasets:[{label:'Score',data:hist.map(h=>h.score),borderColor:'#6366f1',
  backgroundColor:'rgba(99,102,241,.1)',fill:true,tension:.3,pointRadius:4,pointBackgroundColor:'#6366f1'}]},
  options:{scales:{x:{grid:{display:false},ticks:{color:'#64748b'}},y:{min:0,max:100,grid:{color:'rgba(30,41,59,.5)'},ticks:{color:'#64748b'}}},
  plugins:{legend:{display:false}}}});
{% endif %}
</script>
"""

ANALYTICS_CONTENT = """
<div class="grid-2">
  <div class="card"><h3>Industry Breakdown</h3><div class="chart-box"><canvas id="indChart"></canvas></div></div>
  <div class="card"><h3>Geography</h3><div class="chart-box"><canvas id="geoChart"></canvas></div></div>
</div>
<div class="grid-2">
  <div class="card"><h3>Confidence Distribution</h3><div class="chart-box"><canvas id="confChart"></canvas></div></div>
  <div class="card"><h3>Rule vs LLM Scores</h3>{% if llm_scored == 0 %}<p class="text-muted" style="font-size:.84em">No lead has an LLM score yet (LLM reasoning is off), so this chart is empty.</p>{% endif %}<div class="chart-box"><canvas id="scatterChart"></canvas></div></div>
</div>
<div class="grid-2">
  <div class="card"><h3>Fit vs Engagement vs Intent</h3><div class="chart-box"><canvas id="dimChart"></canvas></div></div>
  <div class="card"><h3>Score Distribution by Stage</h3><div class="chart-box"><canvas id="stageChart"></canvas></div></div>
</div>
<script>
const analytics={{ analytics_json|safe }};
const colors=['#6366f1','#8b5cf6','#a855f7','#ec4899','#f43f5e','#ef4444','#f59e0b','#22c55e','#14b8a6','#06b6d4','#3b82f6','#64748b'];
new Chart(document.getElementById('indChart'),{type:'bar',data:{
  labels:analytics.industries.map(i=>i[0]),datasets:[{data:analytics.industries.map(i=>i[1]),
  backgroundColor:analytics.industries.map((_,i)=>colors[i%colors.length]),borderRadius:6,borderSkipped:false}]},
  options:{indexAxis:'y',scales:{x:{grid:{color:'rgba(30,41,59,.5)'},ticks:{color:'#64748b'}},y:{grid:{display:false},ticks:{color:'#94a3b8'}}},
  plugins:{legend:{display:false}}}});
new Chart(document.getElementById('geoChart'),{type:'doughnut',data:{
  labels:analytics.geos.map(g=>g[0]),datasets:[{data:analytics.geos.map(g=>g[1]),
  backgroundColor:colors,borderWidth:0}]},
  options:{cutout:'60%',plugins:{legend:{position:'right',labels:{color:'#94a3b8',padding:10,usePointStyle:true}}}}});
new Chart(document.getElementById('confChart'),{type:'bar',data:{
  labels:['0-20%','20-40%','40-60%','60-80%','80-100%'],datasets:[{data:analytics.conf_bins,
  backgroundColor:['#ef4444','#f59e0b','#eab308','#22c55e','#6366f1'],borderRadius:6,borderSkipped:false}]},
  options:{scales:{x:{grid:{display:false},ticks:{color:'#64748b'}},y:{grid:{color:'rgba(30,41,59,.5)'},ticks:{color:'#64748b'}}},
  plugins:{legend:{display:false}}}});
new Chart(document.getElementById('scatterChart'),{type:'scatter',data:{
  datasets:[{label:'Leads',data:analytics.scatter,backgroundColor:analytics.scatter.map(p=>p.tier==='Hot'?'#ef4444':p.tier==='Warm'?'#f59e0b':'#22c55e'),
  pointRadius:6}]},
  options:{scales:{x:{title:{display:true,text:'Fit points (/60)',color:'#64748b'},grid:{color:'rgba(30,41,59,.5)'},ticks:{color:'#64748b'}},
  y:{title:{display:true,text:'LLM Score (/40)',color:'#64748b'},grid:{color:'rgba(30,41,59,.5)'},ticks:{color:'#64748b'}}},
  plugins:{legend:{display:false}}}});
if(analytics.dimensions){
  new Chart(document.getElementById('dimChart'),{type:'radar',data:{
    labels:['Fit','Engagement','Intent'],
    datasets:analytics.dimensions.map((d,i)=>({label:d.name,data:[d.fit,d.eng,d.intent],
      backgroundColor:colors[i%colors.length]+'22',borderColor:colors[i%colors.length],pointBackgroundColor:colors[i%colors.length]}))},
    options:{scales:{r:{beginAtZero:true,max:100,ticks:{color:'#64748b'},grid:{color:'rgba(30,41,59,.5)'},
      pointLabels:{color:'#94a3b8'}}},plugins:{legend:{labels:{color:'#94a3b8'}}}}});}
if(analytics.stage_scores){
  new Chart(document.getElementById('stageChart'),{type:'bar',data:{
    labels:Object.keys(analytics.stage_scores),
    datasets:[{data:Object.values(analytics.stage_scores),
      backgroundColor:['#8b5cf6','#ef4444','#f59e0b','#22c55e','#64748b'],borderRadius:6,borderSkipped:false}]},
    options:{scales:{x:{grid:{display:false},ticks:{color:'#64748b'}},y:{grid:{color:'rgba(30,41,59,.5)'},ticks:{color:'#64748b'}}},
      plugins:{legend:{display:false}}}});}
</script>
"""

RUNS_CONTENT = """
{% if not runs %}
<div class="card empty"><h3>No pipeline runs yet</h3><p>Score some leads or load sample data.</p></div>
{% else %}
<div class="card" style="padding:0;overflow:hidden"><div class="tbl-wrap" style="border:0"><table>
  <thead><tr><th>Run</th><th>Date</th><th>ICP</th><th>Total</th><th>Hot</th><th>Warm</th><th>Cold</th><th>Errors</th><th>Status</th></tr></thead>
  <tbody>{% for r in runs %}
  <tr><td><a href="/runs/{{ r.id }}">#{{ r.id }}</a></td><td>{{ (r.started_at or '')[:16] }}</td><td>{{ r.icp_name }}</td>
      <td>{{ r.total_leads }}</td><td class="val-hot">{{ r.hot_count }}</td><td class="val-warm">{{ r.warm_count }}</td>
      <td class="val-cold">{{ r.cold_count }}</td><td>{{ r.error_count }}</td>
      <td><span class="badge badge-{{ r.status or 'running' }}">{{ r.status or 'running' }}</span></td></tr>
  {% endfor %}</tbody>
</table></div></div>
{% if runs|length > 1 %}
<div class="card"><h3>Runs Over Time</h3><div class="chart-box"><canvas id="runsChart"></canvas></div></div>
<script>
const rns={{ runs_json|safe }};
new Chart(document.getElementById('runsChart'),{type:'bar',data:{
  labels:rns.map(r=>'#'+r.id),datasets:[
    {label:'Hot',data:rns.map(r=>r.hot_count),backgroundColor:'#ef4444',borderRadius:4},
    {label:'Warm',data:rns.map(r=>r.warm_count),backgroundColor:'#f59e0b',borderRadius:4},
    {label:'Cold',data:rns.map(r=>r.cold_count),backgroundColor:'#22c55e',borderRadius:4}]},
  options:{scales:{x:{stacked:true,grid:{display:false},ticks:{color:'#64748b'}},
  y:{stacked:true,grid:{color:'rgba(30,41,59,.5)'},ticks:{color:'#64748b'}}},
  plugins:{legend:{labels:{color:'#94a3b8',usePointStyle:true}}}}});
</script>
{% endif %}
{% endif %}
"""

QUALITY_CONTENT = """
<div class="kpis">
  <div class="kpi total"><div class="value val-accent">{{ q.stats.total }}</div><div class="label">Total Scored</div></div>
  <div class="kpi score"><div class="value">{{ q.quality_score }}</div><div class="label">Quality Rating</div></div>
  <div class="kpi warm"><div class="value val-warm">{{ q.stats.low_confidence }}</div><div class="label">Low Confidence</div></div>
  <div class="kpi cold"><div class="value">{{ q.stats.missing_geo }}</div><div class="label">Missing Geo</div></div>
</div>
{% if coverage.total > 0 %}
<div class="card"><h3>Enrichment Coverage</h3>
<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px">
{% for field, info in coverage.fields.items() %}
<div>
  <div style="display:flex;justify-content:space-between;font-size:.82em;margin-bottom:4px">
    <span class="text-muted">{{ field|replace('_',' ')|title }}</span><span>{{ info.pct }}%</span></div>
  <div style="height:6px;background:var(--border);border-radius:3px;overflow:hidden">
    <div style="height:100%;width:{{ info.pct }}%;background:{{ 'var(--cold)' if info.pct >= 80 else 'var(--warm)' if info.pct >= 50 else 'var(--hot)' }};border-radius:3px"></div></div>
</div>
{% endfor %}
</div></div>
{% endif %}
{% if q.issues %}
<div class="card"><h3>Issues ({{ q.issues|length }})</h3>
<div class="tbl-wrap"><table>
  <thead><tr><th>Domain</th><th>Issue</th><th>Detail</th></tr></thead>
  <tbody>{% for i in q.issues %}<tr><td>{{ i.domain }}</td><td>{{ i.issue }}</td><td class="text-muted">{{ i.detail }}</td></tr>{% endfor %}</tbody>
</table></div></div>
{% else %}<div class="card"><p style="color:var(--cold)">No quality issues detected.</p></div>{% endif %}
"""

INTEGRATIONS_CONTENT = """
<div class="grid-3">
  <div class="card">
    <h3>Google Sheets</h3>
    <p class="text-muted mt-2">{{ sheets_status }}</p>
    {% if sheet_url %}<p class="mt-2"><a href="{{ sheet_url }}" target="_blank" rel="noopener">Open the sheet</a></p>{% endif %}
    {% if not sheets_ready %}<p class="text-muted mt-2" style="font-size:.84em">To turn this on, add GOOGLE_OAUTH_CLIENT_FILE to .env. Until then Sync Now has nothing to send to.</p>{% endif %}
    <form method="POST" action="/integrations/sync-sheets" class="mt-4"><button class="btn btn-primary btn-sm" id="sync-sheets">Sync Now</button></form>
  </div>
  <div class="card">
    <h3>HubSpot CRM</h3>
    <p class="text-muted mt-2">{{ hubspot_status }}</p>
    <p class="text-muted mt-2" style="font-size:.84em">Set HUBSPOT_API_KEY in .env. Workflow rules with the "Push to CRM" action then send leads to HubSpot.</p>
  </div>
  <div class="card">
    <h3>Webhooks</h3>
    <p class="text-muted mt-2">POST endpoint: <code>/api/webhook</code></p>
    <p class="text-muted">Compatible with Zapier, Make, n8n</p>
    <p class="text-muted mt-2" style="font-size:.84em">Send a JSON body with a "leads" array and an X-API-Key header. Calls show up in the <a href="/webhook-log">Webhook Log</a>.</p>
  </div>
</div>
<p class="mt-4"><a href="/marketplace">Back to all integrations</a></p>
"""

API_CONTENT = """
{% macro row(method, path, text) -%}
<tr><td><span class="badge" style="{{ 'background:rgba(34,197,94,.15);color:#4ade80' if method == 'GET' else 'background:rgba(245,158,11,.15);color:#fbbf24' }}">{{ method }}</span></td><td><code>{{ path }}</code></td><td>{{ text }}</td></tr>
{%- endmacro %}
<div class="card"><h3>REST API Endpoints</h3>
<p class="text-muted mb-4">Full OpenAPI spec available at <a href="/api/openapi.yaml" target="_blank"><code>/api/openapi.yaml</code></a>. API key auth is optional for reading. Endpoints that change data (POST) need a signed-in session or an API key.</p>
<div class="tbl-wrap"><table>
  <thead><tr><th>Method</th><th>Endpoint</th><th>Description</th></tr></thead>
  <tbody>
  {{ row('GET', '/api/leads', 'List all scored leads (JSON). Filters: tier, stage, q, icp. Paging: limit, offset') }}
  {{ row('GET', '/api/leads?tier=Hot', 'Filter leads by tier') }}
  {{ row('GET', '/api/leads/<domain>', 'Get single lead with full details') }}
  {{ row('POST', '/api/leads/bulk', 'Bulk lookup by domains array') }}
  {{ row('GET', '/api/routing-rules', 'Lead routing assignments') }}
  {{ row('GET', '/api/runs', 'List pipeline runs') }}
  {{ row('GET', '/api/runs/<id>', 'Get run details with scores') }}
  {{ row('POST', '/api/webhook', 'Score new leads (up to ' ~ import_max ~ ' per call, in the background)') }}
  {{ row('GET', '/api/import/status', 'Progress of the scoring job started by the webhook or the Import page') }}
  {{ row('POST', '/api/feedback', 'Submit lead feedback (accept, reject, too_high, too_low)') }}
  {{ row('POST', '/api/lead/<domain>/stage', 'Move a lead to another buying stage') }}
  {{ row('POST', '/api/load-sample-data', 'Load demo data (40 companies)') }}
  {{ row('GET', '/api/export/csv', 'Export leads as CSV') }}
  {{ row('GET', '/api/gdpr/export/<domain>', 'Everything stored about one company') }}
  {{ row('POST', '/api/gdpr/delete/<domain>', 'Delete everything stored about one company') }}
  {{ row('GET', '/api/duplicates', 'Possible duplicate companies') }}
  {{ row('GET', '/api/sla', 'Response time and last run age') }}
  {{ row('GET', '/api/health', 'Health check (always open)') }}
  {{ row('GET', '/api/stats', 'Database statistics') }}
  {{ row('GET', '/api/activity', 'Activity feed') }}
  {{ row('GET', '/api/demo', 'Sanitized demo data') }}
  {{ row('GET', '/api/openapi.yaml', 'OpenAPI specification (always open)') }}
  </tbody>
</table></div></div>

<div class="card">
  <h3>Authentication</h3>
  <p class="text-muted">{% if api_key_set %}An API key is set. Every API call from outside the dashboard must send it.{% else %}No API key is set, so reading is open to anyone who can reach this address. Set <code>API_KEY</code> in .env, or create a key on the Settings page, to lock it.{% endif %} Pass the key like this:</p>
  <pre>curl -H "X-API-Key: your-key" {{ base_url }}/api/leads
# or
curl "{{ base_url }}/api/leads?api_key=your-key"</pre>
  <p class="text-muted mt-2">Send new leads for scoring:</p>
  <pre>curl -X POST {{ base_url }}/api/webhook -H "X-API-Key: your-key" -H "Content-Type: application/json" -d '{"leads": [{"company_name": "Acme", "domain": "acme.com"}]}'</pre>
</div>
"""

SETTINGS_CONTENT = """
<div class="grid-2">
  <div class="card">
    <h3>Scoring Weights</h3>
    <p class="text-muted mb-4">Adjust how much each dimension contributes to the final score. Saved weights are used for new runs, and stored leads are re-tiered at once.</p>
    <form method="POST" action="/admin/settings">
      <input type="hidden" name="action" value="weights">
      {% for key, val in dimensions.items() %}
      <div style="display:flex;align-items:center;gap:12px;margin-bottom:12px">
        <label style="width:140px;font-size:.88em;color:var(--text2)">{{ key|replace('_',' ')|title }}</label>
        <input type="range" name="{{ key }}" min="0" max="100" value="{{ (val * 100)|round|int }}" style="flex:1"
               oninput="this.nextElementSibling.textContent=this.value+'%'">
        <span style="width:40px;font-size:.88em;font-weight:600">{{ (val * 100)|round|int }}%</span>
      </div>
      {% endfor %}
      <p class="text-muted" style="font-size:.8em">The three weights are scaled to add up to 100%. Current model: {{ active_template }}.</p>
      <button class="btn btn-primary btn-sm mt-2">Save Weights</button>
    </form>
  </div>
  <div class="card">
    <h3>Scoring Templates</h3>
    <p class="text-muted mb-4">Apply a pre-built scoring model.</p>
    <form method="POST" action="/admin/settings">
      <input type="hidden" name="action" value="template">
      {% for name, weights in templates.items() %}
      <div style="display:flex;align-items:center;gap:12px;padding:10px;border:1px solid var(--border);border-radius:8px;margin-bottom:8px;cursor:pointer"
           onclick="this.querySelector('input').checked=true">
        <input type="radio" name="template" value="{{ name }}" {% if name|replace('_',' ')|title == active_template or (active_template == 'Custom' and loop.first) %}checked{% endif %}>
        <div>
          <strong style="font-size:.88em">{{ name|replace('_',' ')|title }}</strong>
          <div class="text-muted" style="font-size:.78em">Fit: {{ (weights.fit_weight*100)|int }}% | Eng: {{ (weights.engagement_weight*100)|int }}% | Int: {{ (weights.intent_weight*100)|int }}%</div>
        </div>
      </div>
      {% endfor %}
      <button class="btn btn-primary btn-sm mt-2">Apply Template</button>
    </form>
  </div>
</div>
<div class="grid-2">
  <div class="card">
    <h3>Tier Thresholds</h3>
    <form method="POST" action="/admin/settings">
      <input type="hidden" name="action" value="tiers">
      <div class="form-row">
        <div><label class="text-muted" style="font-size:.82em">Hot minimum</label>
          <input type="number" name="hot_min" value="{{ thresholds.hot_min }}" min="2" max="100" style="width:80px"></div>
        <div><label class="text-muted" style="font-size:.82em">Warm minimum</label>
          <input type="number" name="warm_min" value="{{ thresholds.warm_min }}" min="1" max="99" style="width:80px"></div>
        <button class="btn btn-primary btn-sm" style="align-self:flex-end">Save</button>
      </div>
    </form>
    <p class="text-muted mt-2" style="font-size:.8em">Defaults: Hot {{ default_thresholds.hot_min }}, Warm {{ default_thresholds.warm_min }}.</p>
    <form method="POST" action="/admin/settings" class="mt-4" onsubmit="return confirm('Put the weights and tier thresholds back to the defaults?')">
      <input type="hidden" name="action" value="reset">
      <button class="btn btn-outline btn-sm">Reset weights and thresholds to defaults</button>
    </form>
  </div>
  <div class="card">
    <h3>Score Decay</h3>
    <p class="text-muted">{{ 'Enabled' if decay.enabled else 'Disabled' }} | {{ decay.mode }} | {{ (decay.rate * 100)|int }}% every {{ decay.interval_days }} days</p>
    <p class="text-muted mt-2" style="font-size:.84em">Decay lowers the confidence figure as a lead's data gets older. Change it with the SCORE_DECAY settings in .env.</p>
  </div>
</div>
<div class="grid-2">
  <div class="card" id="llm">
    <h3>LLM Reasoning</h3>
    {% if llm.ok %}<p><span class="pill pill-on">On</span> Using <code>{{ llm.model }}</code> at <code>{{ llm.base_url }}</code>.</p>
    {% else %}<p><span class="pill pill-off">Off</span> {{ llm.reason }}</p>
    <p class="text-muted mt-2" style="font-size:.84em">Scoring still works. Fit, engagement and intent come from rules that need no LLM. To add LLM notes, install Ollama, run <code>ollama pull {{ llm.model }}</code>, start it, then score again.</p>{% endif %}
    <p class="mt-2"><a class="btn btn-outline btn-sm" href="/admin/settings?recheck=1#llm">Check again</a></p>
  </div>
  <div class="card">
    <h3>API Key</h3>
    {% if api_key_source == 'env' %}<p class="text-muted">An API key is set through <code>API_KEY</code> in .env. Change it there.</p>
    {% elif api_key_source == 'saved' %}<p class="text-muted">An API key is saved. Calls from outside the dashboard must send it in the <code>X-API-Key</code> header.</p>
    {% else %}<p class="text-muted">No API key is set. Reading the API is open to anyone who can reach this address. Endpoints that change data still need a sign-in.</p>{% endif %}
    {% if role == 'admin' and api_key_source != 'env' and not demo_mode %}
    <form method="POST" action="/admin/settings" class="form-row">
      <button class="btn btn-primary btn-sm" name="action" value="api_key_new">{{ 'Replace key' if api_key_source else 'Create key' }}</button>
      {% if api_key_source %}<button class="btn btn-outline btn-sm" name="action" value="api_key_clear">Remove key</button>{% endif %}
    </form>
    {% elif demo_mode %}<p class="text-muted mt-2" style="font-size:.84em">The key cannot be changed on the public demo.</p>{% endif %}
  </div>
</div>
"""

ROUTING_CONTENT = """
<div class="grid-2">
  <div class="card">
    <h3>Lead Routing Summary</h3>
    <p class="text-muted mb-4">Automatic lead assignment based on tier, company size, and geography.</p>
    <div class="tbl-wrap"><table>
      <thead><tr><th>Queue</th><th>Criteria</th><th>Count</th></tr></thead>
      <tbody>
      <tr><td><span class="badge badge-hot">Hot Enterprise</span></td><td>Hot tier + 1000+ employees</td><td>{{ routes.hot_enterprise|length }}</td></tr>
      <tr><td><span class="badge badge-hot">Hot SMB</span></td><td>Hot tier + &lt;1000 employees</td><td>{{ routes.hot_smb|length }}</td></tr>
      <tr><td><span class="badge badge-warm">Warm Nurture</span></td><td>Warm tier - all sizes</td><td>{{ routes.warm_nurture|length }}</td></tr>
      <tr><td><span class="badge badge-cold">Cold Monitor</span></td><td>Cold tier - periodic review</td><td>{{ routes.cold_monitor|length }}</td></tr>
      </tbody>
    </table></div>
  </div>
  <div class="card">
    <h3>Assignment Chart</h3>
    <div class="chart-box"><canvas id="routeChart"></canvas></div>
  </div>
</div>
{% for queue_name, queue_label in [('hot_enterprise','Hot Enterprise'),('hot_smb','Hot SMB'),('warm_nurture','Warm Nurture'),('cold_monitor','Cold Monitor')] %}
{% if routes[queue_name] %}
<div class="card">
  <h3>{{ queue_label }} ({{ routes[queue_name]|length }})</h3>
  <div class="tbl-wrap"><table>
    <thead><tr><th>Company</th><th>Score</th><th>Industry</th><th>Country</th></tr></thead>
    <tbody>{% for l in routes[queue_name] %}
    <tr><td><a href="/leads/{{ l.domain }}"><strong>{{ l.company_name }}</strong></a></td>
        <td>{{ l.total_score }}</td><td>{{ l.industry_classified or l.industry or '-' }}</td><td>{{ l.hq_country or '-' }}</td></tr>
    {% endfor %}</tbody>
  </table></div>
</div>
{% endif %}
{% endfor %}
<script>
const rc={{ route_counts|safe }};
new Chart(document.getElementById('routeChart'),{type:'doughnut',data:{
  labels:['Hot Enterprise','Hot SMB','Warm Nurture','Cold Monitor'],
  datasets:[{data:[rc[0],rc[1],rc[2],rc[3]],backgroundColor:['#ef4444','#f97316','#f59e0b','#22c55e'],borderWidth:0}]},
  options:{cutout:'60%',plugins:{legend:{position:'bottom',labels:{color:'#94a3b8',padding:12,usePointStyle:true}}}}});
</script>
"""

COMPARE_CONTENT = """
<h3 class="mb-4">Lead Comparison</h3>
{% if leads|length < 2 %}
<div class="card"><p class="text-muted">Pick two to six leads to compare side by side. You can also tick leads on the <a href="/leads">Leads</a> page and press Compare Selected.</p>
  {% if all_leads %}
  <form method="GET" action="/compare" onsubmit="this.domains.value=Array.from(this.querySelectorAll('select[multiple] option:checked')).map(o=>o.value).join(',')">
    <input type="hidden" name="domains" value="">
    <select multiple size="10" style="width:100%;margin-top:12px;background:var(--surface);color:var(--text);border:1px solid var(--border);border-radius:8px;padding:6px">
      {% for l in all_leads %}<option value="{{ l.domain }}">{{ l.company_name }} ({{ l.total_score }}, {{ l.tier }})</option>{% endfor %}
    </select>
    <p class="text-muted" style="font-size:.8em;margin-top:6px">Hold Ctrl (Cmd on a Mac) to pick more than one.</p>
    <button class="btn btn-primary btn-sm mt-2">Compare</button>
    {% if examples %}<a class="btn btn-outline btn-sm mt-2" href="/compare?domains={{ examples }}">Compare the top two</a>{% endif %}
  </form>
  {% else %}<p class="text-muted mt-2">No leads are stored yet.</p>{% endif %}
</div>
{% else %}
<div class="tbl-wrap"><table>
  <thead><tr><th>Attribute</th>{% for l in leads %}<th>{{ l.company_name }}</th>{% endfor %}</tr></thead>
  <tbody>
  <tr><td><strong>Score</strong></td>{% for l in leads %}<td style="color:{{ l._color }};font-weight:700;font-size:1.2em">{{ l.total_score }}</td>{% endfor %}</tr>
  <tr><td><strong>Tier</strong></td>{% for l in leads %}<td><span class="badge badge-{{ l.tier|lower }}">{{ l.tier }}</span></td>{% endfor %}</tr>
  <tr><td><strong>Buying Stage</strong></td>{% for l in leads %}<td><span class="badge badge-{{ (l.buying_stage or 'target')|lower }}">{{ l.buying_stage or 'Target' }}</span></td>{% endfor %}</tr>
  <tr><td><strong>Matrix Cell</strong></td>{% for l in leads %}<td>{{ l.matrix_cell or '-' }}</td>{% endfor %}</tr>
  <tr><td><strong>Fit</strong></td>{% for l in leads %}<td>{{ l.fit_score_pct or 0 }}%</td>{% endfor %}</tr>
  <tr><td><strong>Engagement</strong></td>{% for l in leads %}<td>{{ l.engagement_score_pct or 0 }}%</td>{% endfor %}</tr>
  <tr><td><strong>Intent</strong></td>{% for l in leads %}<td>{{ l.intent_score_pct or 0 }}%</td>{% endfor %}</tr>
  <tr><td><strong>Confidence</strong></td>{% for l in leads %}<td>{{ '%.0f'|format((l.confidence or 0) * 100) }}%</td>{% endfor %}</tr>
  <tr><td><strong>Rule Score</strong></td>{% for l in leads %}<td>{{ l.rule_score }}/60</td>{% endfor %}</tr>
  <tr><td><strong>LLM Score</strong></td>{% for l in leads %}<td>{% if l.llm_used %}{{ l.soft_score }}/40{% else %}<span class="text-muted">not used</span>{% endif %}</td>{% endfor %}</tr>
  <tr><td><strong>Industry</strong></td>{% for l in leads %}<td>{{ l.industry_classified or l.industry or '-' }}</td>{% endfor %}</tr>
  <tr><td><strong>Country</strong></td>{% for l in leads %}<td>{{ l.hq_country or '-' }}</td>{% endfor %}</tr>
  <tr><td><strong>Employees</strong></td>{% for l in leads %}<td>{{ l.employee_estimate or '-' }}</td>{% endfor %}</tr>
  <tr><td><strong>Key Signal</strong></td>{% for l in leads %}<td style="max-width:200px">{{ (l.key_signal or '-')[:80] }}</td>{% endfor %}</tr>
  </tbody>
</table></div>
<div class="card mt-4"><h3>Score Comparison</h3><div class="chart-box"><canvas id="compareChart"></canvas></div></div>
<script>
const names={{ names_json|safe }};
const scores={{ scores_json|safe }};
const colors=['#6366f1','#f59e0b','#ef4444','#22c55e','#8b5cf6','#ec4899'];
new Chart(document.getElementById('compareChart'),{type:'bar',data:{
  labels:['Total','Rule','LLM','Fit%','Engagement%','Intent%'],
  datasets:names.map((n,i)=>({label:n,data:[scores[i].total,scores[i].rule,scores[i].llm,scores[i].fit,scores[i].eng,scores[i].intent],
    backgroundColor:colors[i%colors.length]+'44',borderColor:colors[i%colors.length],borderWidth:2,borderRadius:4}))},
  options:{scales:{x:{grid:{display:false},ticks:{color:'#64748b'}},y:{grid:{color:'rgba(30,41,59,.5)'},ticks:{color:'#64748b'}}},
  plugins:{legend:{labels:{color:'#94a3b8'}}}}});
</script>
{% endif %}
"""

ADMIN_CONTENT = """
<div class="grid-2">
  <div class="card">
    <h3>Current Users</h3>
    <div class="tbl-wrap"><table>
      <thead><tr><th>Username</th><th>Role</th><th>Created</th></tr></thead>
      <tbody>{% for u in users %}<tr><td>{{ u.username }}</td><td><span class="badge" style="background:rgba(99,102,241,.15);color:#a5b4fc">{{ u.role }}</span></td><td class="text-muted">{{ u.created_at }}</td></tr>{% endfor %}</tbody>
    </table></div>
  </div>
  <div>
    <div class="card">
      <h3>Add User</h3>
      {% if demo_mode %}<p class="text-muted" style="font-size:.9em;margin-bottom:10px">{{ users_locked_note }}</p>{% endif %}
      <form method="POST" class="form-row">
        <input type="hidden" name="action" value="create">
        <input name="username" placeholder="Username" required {% if demo_mode %}disabled{% endif %}>
        <input name="password" type="password" placeholder="Password (8+ characters)" minlength="8" required {% if demo_mode %}disabled{% endif %}>
        <select name="role" {% if demo_mode %}disabled{% endif %}><option value="viewer">Viewer</option><option value="editor">Editor</option><option value="admin">Admin</option></select>
        <button class="btn btn-primary btn-sm" {% if demo_mode %}disabled{% endif %}>Create</button>
      </form>
    </div>
    <div class="card">
      <h3>Change Password</h3>
      <form method="POST" class="form-row">
        <input type="hidden" name="action" value="change_pw">
        <input name="username" placeholder="Username" required {% if demo_mode %}disabled{% endif %}>
        <input name="new_password" type="password" placeholder="New Password (8+ characters)" minlength="8" required {% if demo_mode %}disabled{% endif %}>
        <button class="btn btn-primary btn-sm" {% if demo_mode %}disabled{% endif %}>Update</button>
      </form>
      {% if demo_mode %}<p class="text-muted mt-2" style="font-size:.84em">{{ users_locked_note }}</p>{% endif %}
    </div>
  </div>
</div>

{% if audit_log %}
<div class="card">
  <h3>Audit Log</h3>
  <div class="tbl-wrap"><table>
    <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Entity</th></tr></thead>
    <tbody>{% for a in audit_log %}
    <tr><td class="text-muted">{{ (a.created_at or '')[:16] }}</td><td>{{ a.username }}</td><td>{{ a.action|replace('_',' ') }}</td><td>{{ a.entity_type }} {{ a.entity_id }}</td></tr>
    {% endfor %}</tbody>
  </table></div>
</div>
{% endif %}
"""

PRINT_REPORT_HTML = """<!DOCTYPE html>
<html><head><meta charset="UTF-8">
<title>Lead Report - {{ score.company_name }}</title>
<style>
@media print{body{font-size:11pt}@page{margin:1.5cm}}
body{font-family:'Inter',-apple-system,sans-serif;max-width:800px;margin:0 auto;padding:40px 20px;color:#1e293b;line-height:1.6}
h1{font-size:1.5em;border-bottom:2px solid #6366f1;padding-bottom:8px;margin-bottom:4px}
.meta{color:#64748b;font-size:.9em;margin-bottom:24px}
.badge{display:inline-block;padding:4px 14px;border-radius:16px;font-size:.82em;font-weight:600}
.hot{background:#fef2f2;color:#dc2626}.warm{background:#fffbeb;color:#d97706}.cold{background:#f0fdf4;color:#16a34a}
pre{background:#f8fafc;padding:16px;border-radius:8px;white-space:pre-wrap;font-size:.85em;border:1px solid #e2e8f0}
.footer{margin-top:32px;padding-top:12px;border-top:1px solid #e2e8f0;color:#94a3b8;font-size:.8em}
.score-big{font-size:2.5em;font-weight:800;margin:8px 0}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:16px 0}
.stat{background:#f8fafc;padding:12px;border-radius:8px;border:1px solid #e2e8f0}
.stat .label{font-size:.78em;color:#64748b;text-transform:uppercase}.stat .value{font-size:1.2em;font-weight:600}
</style></head><body>
<h1>{{ score.company_name }}</h1>
<div class="meta">{{ score.domain }} | Generated {{ generated }} | AI Lead Scoring Engine</div>
<div class="score-big" style="color:{{ '#dc2626' if score.tier == 'Hot' else '#d97706' if score.tier == 'Warm' else '#16a34a' }}">{{ score.total_score }}/100</div>
<span class="badge {{ score.tier|lower }}">{{ score.tier }}</span>
<span class="badge" style="background:#f5f3ff;color:#7c3aed;margin-left:4px">{{ score.buying_stage or 'Target' }}</span>
<span class="badge" style="background:#eff6ff;color:#3b82f6;margin-left:4px">{{ score.matrix_cell or '-' }}</span>
<div class="grid">
  <div class="stat"><div class="label">Fit Score</div><div class="value">{{ score.fit_score_pct or 0 }}%</div></div>
  <div class="stat"><div class="label">Engagement</div><div class="value">{{ score.engagement_score_pct or 0 }}%</div></div>
  <div class="stat"><div class="label">Intent</div><div class="value">{{ score.intent_score_pct or 0 }}%</div></div>
  <div class="stat"><div class="label">Confidence</div><div class="value">{{ '%.0f'|format((score.confidence or 0) * 100) }}%</div></div>
</div>
<h2>Full Report</h2>
<pre>{{ report }}</pre>
<div class="footer">AI Lead Scoring Engine | Confidential</div>
<script>window.onload=function(){if(window.location.search.includes('auto_print'))window.print();}</script>
</body></html>"""


ERROR_CONTENT = """
<div class="card empty">
  <h3>{{ heading }}</h3>
  <p>{{ detail }}</p>
  <a class="btn btn-primary" href="/">Back to the dashboard</a>
</div>
"""

REPORT_CONTENT = """
<div style="margin-bottom:8px"><a href="/leads/{{ domain }}">Back to the lead</a></div>
<div class="card"><pre style="white-space:pre-wrap">{{ report }}</pre></div>
<div class="mt-2"><a href="?format=print" target="_blank" class="btn btn-outline btn-sm">Print / PDF</a></div>
"""

RUN_DETAIL_CONTENT = """
<div style="margin-bottom:8px"><a href="/runs">Back to all runs</a></div>
<h1 style="margin-bottom:4px">Run #{{ run.id }}</h1>
<p class="text-muted mb-4">{{ run.status or 'running' }} | {{ run.total_leads }} leads | ICP: {{ run.icp_name }}{% if run.source_file %} | Source: {{ run.source_file }}{% endif %}
  | Started {{ (run.started_at or '')[:16] }}</p>
{% if errors %}
<div class="card"><h3>Errors ({{ errors|length }})</h3><ul style="margin-left:18px">
  {% for e in errors %}<li><strong>{{ e.company_name }}</strong> ({{ e.stage }}): {{ e.error_message }}</li>{% endfor %}
</ul></div>
{% endif %}
{% if scores %}
<div class="card"><h3>Scored Leads</h3><div class="tbl-wrap"><table>
  <thead><tr><th>Company</th><th>Score</th><th>Tier</th><th>Stage</th><th>Key Signal</th></tr></thead>
  <tbody>{% for s in scores %}
  <tr><td><a href="/leads/{{ s.domain }}">{{ s.company_name }}</a></td><td style="color:{{ s._color }};font-weight:700">{{ s.total_score }}</td>
      <td><span class="badge badge-{{ (s.tier or 'cold')|lower }}">{{ s.tier }}</span></td>
      <td>{{ s.buying_stage or 'Target' }}</td><td>{{ (s.key_signal or '-')[:80] }}</td></tr>
  {% endfor %}</tbody>
</table></div></div>
{% else %}
<div class="card"><p class="text-muted">This run has no scored leads{% if run.status != 'completed' %} yet. It may still be running{% endif %}.</p></div>
{% endif %}
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

APP_VERSION = "3.1.0"
STAGE_ORDER = ["Purchase", "Decision", "Consideration", "Awareness", "Target"]
FUNNEL_ORDER = ["Target", "Awareness", "Consideration", "Decision", "Purchase"]
STAGE_COLORS = ["#8b5cf6", "#ef4444", "#f59e0b", "#22c55e", "#64748b"]
VALID_TIERS = ("Hot", "Warm", "Cold")
FEEDBACK_TYPES = ("accept", "reject", "too_high", "too_low")
LEADS_PER_PAGE = 25
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
SAMPLE_DOMAINS = {row["domain"] for row in SAMPLE_ROWS}
USERS_LOCKED_ON_DEMO = ("User accounts cannot be added or changed on the public demo. "
                        "The demo login is shared by every visitor.")

_ICON_PATHS = {
    "home": "M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
    "list": "M4 6h16M4 12h16M4 18h16",
    "upload": "M12 16V4m0 0l-4 4m4-4l4 4M4 20h16",
    "board": "M4 4h5v16H4zM10 4h5v10h-5zM16 4h4v13h-4z",
    "route": "M6 4v6a4 4 0 0 0 4 4h8m0 0l-3-3m3 3l-3 3",
    "building": "M5 21V5a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v16M15 9h3a1 1 0 0 1 1 1v11M3 21h18M8 8h4M8 12h4M8 16h4",
    "chart": "M4 20V10m6 10V4m6 16v-7M2 20h20",
    "speed": "M12 14l4-5M5 19a9 9 0 1 1 14 0",
    "globe": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
    "trophy": "M8 4h8v5a4 4 0 0 1-8 0zM8 6H5a3 3 0 0 0 3 4M16 6h3a3 3 0 0 1-3 4M12 13v4M8 20h8",
    "play": "M7 5l12 7-12 7z",
    "check": "M5 12l5 5 9-10",
    "plug": "M9 3v5M15 3v5M7 8h10v3a5 5 0 0 1-10 0zM12 16v5",
    "flow": "M5 4h6v5H5zM13 15h6v5h-6zM8 9v4a2 2 0 0 0 2 2h3",
    "scale": "M12 4v16M6 20h12M5 8h14M5 8l-2 6a3 3 0 0 0 4 0zM19 8l-2 6a3 3 0 0 0 4 0z",
    "code": "M8 7l-5 5 5 5M16 7l5 5-5 5",
    "log": "M6 3h9l4 4v14H6zM9 9h6M9 13h6M9 17h4",
    "gear": "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1",
    "users": "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 6.5M18 14.5a6 6 0 0 1 3.5 5.5",
    "bell": "M6 16v-5a6 6 0 0 1 12 0v5l2 2H4zM10 21h4",
    "sun": "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
    "compare": "M8 4v16M8 4L4 8M16 20V4M16 20l4-4",
}


def _icon(name, size=16):
    """A small inline line icon (no icon font, no emoji)."""
    path = _ICON_PATHS.get(name, _ICON_PATHS["list"])
    return Markup(
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<path d="{path}"/></svg>')


def _color_for_score(score, thresholds=None):
    t = thresholds or active_thresholds()
    score = score or 0
    if score >= t["hot_min"]:
        return "var(--hot)"
    if score >= t["warm_min"]:
        return "var(--warm)"
    return "var(--cold)"


def _sparkline_svg(values, width=60, height=16):
    """Generate an inline SVG sparkline from a list of values."""
    if not values or len(values) < 2:
        return ""
    mn, mx = min(values), max(values)
    rng = max(mx - mn, 1)
    points = []
    step = width / max(len(values) - 1, 1)
    for i, v in enumerate(values):
        x = round(i * step, 1)
        y = round(height - (v - mn) / rng * (height - 2) - 1, 1)
        points.append(f"{x},{y}")
    color = "#6366f1" if values[-1] >= values[0] else "#ef4444"
    return (f'<svg class="sparkline" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
            f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="1.5"/></svg>')


def _enrich_leads(leads):
    thresholds = active_thresholds()
    for lead in leads:
        lead["_color"] = _color_for_score(lead.get("total_score"), thresholds)
    return leads


def broad_industry(score: dict, default: str) -> str:
    """
    The broad sector of a lead, for charts that count leads per industry.

    A classified industry reads "B2B SaaS - Revenue Analytics". Counting the
    full label gives one bar per lead, so charts use the part before the dash.
    """
    label = (score.get("industry_classified") or score.get("industry") or "").split(" - ")[0].strip()
    return label or default


def js_json(value) -> str:
    """
    JSON for use inside a <script> block.

    Plain json.dumps leaves "</script>" as it is, so a company name from a lead
    file could end the script and add its own HTML. The characters that matter
    are written as JSON escapes instead, which JavaScript reads back unchanged.
    """
    text = json.dumps(value)
    for char, escaped in (("<", "u003c"), (">", "u003e"), ("&", "u0026"),
                          (chr(0x2028), "u2028"), (chr(0x2029), "u2029")):
        text = text.replace(char, chr(92) + escaped)
    return text


def _page(title, page, content_template, **kwargs):
    content = Markup(render_template_string(content_template, **kwargs))
    return render_template_string(BASE_HTML, title=title, page=page, content=content)


def _numeric_breakdown(breakdown) -> dict:
    """The fit rule points as numbers only (a disqualified lead stores a text reason instead)."""
    if isinstance(breakdown, str):
        try:
            breakdown = json.loads(breakdown)
        except ValueError:
            breakdown = {}
    if not isinstance(breakdown, dict):
        return {}
    return {k: v for k, v in breakdown.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}


def _as_dict(value) -> dict:
    """Stored LLM extras are JSON text. Returns {} when the text is not a JSON object."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip().startswith("{"):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def _matrix_data(scores):
    """Compute fit-engagement matrix counts and colors."""
    counts = {}
    for r in ["A", "B", "C"]:
        for c in ["1", "2", "3"]:
            counts[r + c] = 0
    for s in scores:
        cell = s.get("matrix_cell") or "C3"
        if cell in counts:
            counts[cell] += 1
    colors = {}
    for cell in counts:
        if cell[0] == "A" and cell[1] == "1":
            colors[cell] = "rgba(34,197,94,.25)"
        elif cell[0] == "A" or cell[1] == "1":
            colors[cell] = "rgba(34,197,94,.12)"
        elif cell[0] == "C" and cell[1] == "3":
            colors[cell] = "rgba(239,68,68,.15)"
        elif cell[0] == "C" or cell[1] == "3":
            colors[cell] = "rgba(245,158,11,.1)"
        else:
            colors[cell] = "rgba(99,102,241,.08)"
    return counts, colors


def _stage_data(scores):
    """Compute buying stage counts."""
    counts = {s: 0 for s in STAGE_ORDER}
    for s in scores:
        stage = s.get("buying_stage") or "Target"
        if stage in counts:
            counts[stage] += 1
    stages = [(s, counts[s]) for s in STAGE_ORDER]
    max_stage = max(counts.values()) if counts else 1
    return stages, max_stage


def _filter_scores(scores, q="", tier="", stage=""):
    """Filter a score list by search text, tier and buying stage."""
    q = (q or "").strip().lower()
    out = []
    for s in scores:
        if tier and s.get("tier") != tier:
            continue
        if stage and (s.get("buying_stage") or "Target") != stage:
            continue
        if q:
            hay = " ".join(str(s.get(k) or "") for k in (
                "company_name", "domain", "industry", "industry_classified", "hq_country", "key_signal")).lower()
            if q not in hay:
                continue
        out.append(s)
    return out


_SORT_KEYS = {
    "score": lambda s: s.get("total_score") or 0,
    "company": lambda s: (s.get("company_name") or "").lower(),
    "tier": lambda s: {"Hot": 3, "Warm": 2, "Cold": 1}.get(s.get("tier"), 0),
    "stage": lambda s: FUNNEL_ORDER.index(s.get("buying_stage")) if s.get("buying_stage") in FUNNEL_ORDER else 0,
    "fit": lambda s: s.get("fit_score_pct") or 0,
    "engagement": lambda s: s.get("engagement_score_pct") or 0,
    "intent": lambda s: s.get("intent_score_pct") or 0,
    "confidence": lambda s: s.get("confidence") or 0,
    "industry": lambda s: (s.get("industry_classified") or s.get("industry") or "").lower(),
}


def _sort_scores(scores, sort="score", direction="desc"):
    key = _SORT_KEYS.get(sort, _SORT_KEYS["score"])
    return sorted(scores, key=key, reverse=(direction != "asc"))


def _safe_cell(value):
    """Stop a spreadsheet from running a cell as a formula when the CSV is opened."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def _parse_ts(value):
    try:
        return datetime.fromisoformat(str(value).replace("T", " ")[:19])
    except (ValueError, TypeError):
        return None


def route_leads(scores) -> dict:
    """Split leads into the four routing queues (tier plus company size)."""
    routes = {"hot_enterprise": [], "hot_smb": [], "warm_nurture": [], "cold_monitor": []}
    for s in scores:
        routes[queue_for(s)].append(s)
    return routes


def reapply_settings() -> int:
    """
    Re-tier every stored lead with the saved weights and tier thresholds.
    Uses the saved dimension points, so nothing is fetched again. A buying
    stage that was changed by hand on the Pipeline Board is kept.
    """
    weights, thresholds = active_weights(), active_thresholds()
    changed = []
    for icp in get_scored_icps():
        for s in get_latest_scores(icp):
            new = rescore_stored(s, weights, thresholds)
            auto_before = classify_buying_stage(s.get("total_score") or 0)["buying_stage"]
            current_stage = s.get("buying_stage") or auto_before
            if current_stage != auto_before:
                new["buying_stage"] = current_stage
            if (new["total_score"], new["tier"], new["buying_stage"]) != (
                    s.get("total_score"), s.get("tier"), current_stage):
                changed.append(new)
    if changed:
        update_score_totals(changed)
    return len(changed)


def velocity_data(scores, history_rows, feedback_stats) -> dict:
    """Pipeline velocity numbers, all computed from stored scores and score history."""
    total = len(scores)
    hot = sum(1 for s in scores if s.get("tier") == "Hot")
    warm = sum(1 for s in scores if s.get("tier") == "Warm")

    by_domain = {}
    for h in history_rows:
        by_domain.setdefault(h["domain"], []).append(h)
    now = datetime.utcnow()
    days_to_hot, changes, age_days = [], [], {}
    for domain, rows in by_domain.items():
        first = _parse_ts(rows[0].get("recorded_at"))
        if first:
            age_days[domain] = max((now - first).total_seconds() / 86400, 0)
        if len(rows) >= 2:
            changes.append(rows[-1]["total_score"] - rows[-2]["total_score"])
        if rows[0].get("tier") != "Hot":
            hot_row = next((r for r in rows[1:] if r.get("tier") == "Hot"), None)
            when = _parse_ts(hot_row.get("recorded_at")) if hot_row else None
            if first and when:
                days_to_hot.append((when - first).total_seconds() / 86400)

    stage_counts = {st: 0 for st in FUNNEL_ORDER}
    for s in scores:
        stage_counts[s.get("buying_stage") if s.get("buying_stage") in stage_counts else "Target"] += 1
    reached = {}
    running = 0
    for st in reversed(FUNNEL_ORDER):
        running += stage_counts[st]
        reached[st] = running
    funnel = [(st, round(reached[st] * 100 / total) if total else 0) for st in FUNNEL_ORDER]

    stage_details = []
    for i, st in enumerate(FUNNEL_ORDER):
        in_stage = [s for s in scores if (s.get("buying_stage") or "Target") == st]
        ages = [age_days[s["domain"]] for s in in_stage if s.get("domain") in age_days]
        nxt = FUNNEL_ORDER[i + 1] if i + 1 < len(FUNNEL_ORDER) else None
        stage_details.append({
            "stage": st,
            "count": len(in_stage),
            "avg_score": round(sum(s.get("total_score") or 0 for s in in_stage) / len(in_stage), 1) if in_stage else 0,
            "avg_days": round(sum(ages) / len(ages), 1) if ages else None,
            "conversion_pct": round(reached[nxt] * 100 / reached[st]) if nxt and reached[st] else None,
        })

    reviewed = sum(feedback_stats.get(k, 0) for k in ("accepts", "rejects", "too_high", "too_low"))
    return {
        "avg_days_to_hot": round(sum(days_to_hot) / len(days_to_hot), 1) if days_to_hot else None,
        "became_hot_count": len(days_to_hot),
        "hot_rate": round(hot * 100 / total) if total else 0,
        "hot_of_qualified": round(hot * 100 / (hot + warm)) if (hot + warm) else 0,
        "avg_score_change": round(sum(changes) / len(changes), 1) if changes else None,
        "rescored_count": len(changes),
        "funnel": funnel,
        "stage_details": list(reversed(stage_details)),
        "winloss": {"accept": feedback_stats.get("accepts", 0), "reject": feedback_stats.get("rejects", 0),
                    "too_high": feedback_stats.get("too_high", 0), "too_low": feedback_stats.get("too_low", 0),
                    "reviewed": reviewed},
    }


def _weights_name(weights: dict) -> str:
    """The template name that matches a set of weights, else 'Custom'."""
    w = normalize_weights(weights)
    for name, tmpl in SCORING_TEMPLATES.items():
        t = normalize_weights(tmpl)
        if all(abs(w[k] - t[k]) < 0.005 for k in w):
            return name.replace("_", " ").title()
    return "Custom"


def model_report(scores, weights, thresholds, feedback_by_domain) -> dict:
    """How one set of weights would tier the stored leads, and how often that agrees with sales feedback."""
    w = normalize_weights(weights)
    rows = [rescore_stored(s, w, thresholds) for s in scores]
    judged = agree = 0
    for s, r in zip(scores, rows):
        fb = feedback_by_domain.get(s.get("domain"))
        if fb == "accept":
            judged += 1
            agree += r["tier"] in ("Hot", "Warm")
        elif fb == "reject":
            judged += 1
            agree += r["tier"] == "Cold"
    return {
        "name": _weights_name(w),
        "fit_w": round(w["fit_weight"] * 100), "eng_w": round(w["engagement_weight"] * 100),
        "int_w": round(w["intent_weight"] * 100),
        "leads_scored": len(rows),
        "hot": sum(1 for r in rows if r["tier"] == "Hot"),
        "warm": sum(1 for r in rows if r["tier"] == "Warm"),
        "cold": sum(1 for r in rows if r["tier"] == "Cold"),
        "avg_score": round(sum(r["total_score"] for r in rows) / len(rows), 1) if rows else 0,
        "accuracy": round(agree * 100 / judged) if judged else None,
        "judged": judged,
        "rows": rows,
        "weights": w,
    }


def group_accounts(scores) -> list[dict]:
    """
    Group leads into accounts by the name part of the domain, so acme.com and
    acme.io count as one account.
    """
    groups = {}
    for s in scores:
        key = (s.get("domain") or "").split(".")[0]
        groups.setdefault(key, []).append(s)
    tier_rank = {"Hot": 3, "Warm": 2, "Cold": 1}
    accounts = []
    for leads in groups.values():
        best = max(leads, key=lambda x: x.get("total_score") or 0)
        avg = round(sum(x.get("total_score") or 0 for x in leads) / len(leads), 1)
        accounts.append({
            "name": best.get("company_name", ""),
            "domain": best.get("domain", ""),
            "domains": [x.get("domain", "") for x in leads],
            "lead_count": len(leads),
            "avg_score": int(avg) if avg == int(avg) else avg,
            "top_tier": max((x.get("tier") or "Cold" for x in leads), key=lambda t: tier_rank.get(t, 0)),
            "industry": best.get("industry_classified") or best.get("industry") or "-",
            "stage": best.get("buying_stage") or "Target",
            "color": _color_for_score(avg),
        })
    accounts.sort(key=lambda a: -a["avg_score"])
    return accounts


# --- Scoring started from the web (Import page and webhook) -----------------
# One job at a time, in a background thread, so the page answers at once.

_JOB_LOCK = threading.Lock()
_JOB = {"state": "idle"}


def job_status() -> dict:
    with _JOB_LOCK:
        return dict(_JOB)


def start_scoring_job(leads, icp_name="default", source_label="upload", username="system", fast=False):
    """Start scoring a list of leads in the background. Returns (started, message)."""
    with _JOB_LOCK:
        if _JOB.get("state") == "running":
            return False, "A scoring job is already running. Wait for it to finish, then try again."
        _JOB.clear()
        _JOB.update({
            "state": "running", "done": 0, "total": len(leads), "current": "",
            "source": source_label, "icp": icp_name,
            "started_at": datetime.now().isoformat(timespec="seconds"), "finished_at": None,
            "run_id": None, "hot": 0, "warm": 0, "cold": 0, "errors": 0, "message": "",
        })

    def progress(done, total, name):
        with _JOB_LOCK:
            _JOB.update({"done": done, "total": total, "current": name})

    def work():
        started = time.time()
        try:
            from main import run_pipeline
            results = run_pipeline(leads=leads, icp_name=icp_name, write_files=False,
                                   source_label=source_label, on_progress=progress, skip_signals=fast)
            run = (get_runs(1) or [{}])[0]
            summary = {
                "state": "done", "run_id": run.get("id"),
                "hot": sum(1 for r in results if r.get("tier") == "Hot"),
                "warm": sum(1 for r in results if r.get("tier") == "Warm"),
                "cold": sum(1 for r in results if r.get("tier") == "Cold"),
                "errors": run.get("error_count") or 0,
                "message": f"Scored {len(results)} lead(s) in {time.time() - started:.0f} s.",
            }
        except Exception as e:  # the job must always end in a state the page can show
            summary = {"state": "failed", "message": f"Scoring stopped: {e}"}
        summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
        with _JOB_LOCK:
            _JOB.update(summary)
        try:
            log_audit(username, "import", "leads", source_label, {
                "status": 200 if summary["state"] == "done" else 500, "leads": len(leads),
                "run_id": summary.get("run_id"), "duration_ms": int((time.time() - started) * 1000),
                "note": summary["message"]})
        except Exception:
            pass

    threading.Thread(target=work, name="scoring-job", daemon=True).start()
    return True, f"Scoring {len(leads)} lead(s) in the background."


# --- Soft rate limit ---------------------------------------------------------

_BUCKETS = {}
_BUCKET_LOCK = threading.Lock()


def allow_request(key: str, capacity: int = 60, per_second: float = 1.0) -> bool:
    """Token bucket. True when the caller identified by key may go ahead."""
    now = time.time()
    with _BUCKET_LOCK:
        if len(_BUCKETS) > 5000:
            _BUCKETS.clear()
        bucket = _BUCKETS.get(key)
        if bucket is None:
            bucket = _BUCKETS[key] = {"tokens": float(capacity), "last": now}
        bucket["tokens"] = min(capacity, bucket["tokens"] + (now - bucket["last"]) * per_second)
        bucket["last"] = now
        if bucket["tokens"] < 1:
            return False
        bucket["tokens"] -= 1
        return True


_DEMO_LOGIN = {"hash": None, "works": False}


def demo_login_works() -> bool:
    """
    True while the default admin / changeme login is still valid.

    Checking a password is slow on purpose, so the answer is kept until the
    stored password changes.
    """
    if ADMIN_PASSWORD != "changeme":
        return False
    stored = get_password_hash(ADMIN_USERNAME)
    if stored != _DEMO_LOGIN["hash"]:
        _DEMO_LOGIN["works"] = bool(stored) and verify_password(stored, ADMIN_PASSWORD)
        _DEMO_LOGIN["hash"] = stored
    return _DEMO_LOGIN["works"]


def configured_api_key() -> str:
    """The API key in force: the API_KEY setting from .env, else the one saved on the Settings page."""
    return API_KEY or get_setting("api_key", "")


# ---------------------------------------------------------------------------
# Flask App
# ---------------------------------------------------------------------------

def create_app():
    if not HAS_FLASK:
        return None

    app = Flask(__name__)
    app.secret_key = DASHBOARD_SECRET_KEY
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        JSON_SORT_KEYS=False,
    )
    if ON_RENDER or os.getenv("TRUST_PROXY", "").lower() in ("1", "true", "yes"):
        # Behind one reverse proxy: use the visitor's address and scheme, not the proxy's.
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
        app.config["SESSION_COOKIE_SECURE"] = True

    init_db()

    # --- Security Headers Middleware ---
    @app.after_request
    def set_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.is_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        # CSP: allow inline styles/scripts for dashboard, Chart.js CDN
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "font-src 'self'; "
            "connect-src 'self'"
        )
        return response

    def login_required(f):
        @functools.wraps(f)
        def decorated(*args, **kwargs):
            if "username" not in session:
                return redirect(url_for("login"))
            return f(*args, **kwargs)
        return decorated

    def current_user():
        return session.get("username") or "api"

    def view_icp():
        """The ICP profile the dashboard is showing. None means the newest score of each lead."""
        icp = session.get("icp_view") or ""
        return icp if icp in ICPS else None

    def view_scores():
        return get_latest_scores(view_icp())

    @app.context_processor
    def inject_common():
        status = llm_status()
        scored_icps = get_scored_icps() if "username" in session else []
        return {
            "username": session.get("username"), "role": session.get("role"),
            "icon": _icon, "llm_on": status["ok"], "llm_reason": status["reason"],
            "llm_model": status["model"], "demo_mode": DEMO_MODE,
            "thresholds": active_thresholds(), "scored_icps": scored_icps,
            "icp_view": session.get("icp_view") or "", "icps": ICPS,
            "import_max": IMPORT_MAX_LEADS,
        }

    # --- Errors: plain words, and JSON for API callers ---
    def error_page(code, heading, detail):
        if request.path.startswith("/api/"):
            return jsonify({"error": detail}), code
        if "username" not in session:
            return f"{heading}. {detail}", code
        return _page(heading, "", ERROR_CONTENT, heading=heading, detail=detail), code

    @app.errorhandler(404)
    def handle_404(e):
        return error_page(404, "Page not found", "not found" if request.path.startswith("/api/")
                          else "There is nothing at this address. Use the menu on the left.")

    @app.errorhandler(405)
    def handle_405(e):
        return error_page(405, "Method not allowed", "This address does not accept that kind of request.")

    @app.errorhandler(413)
    def handle_413(e):
        detail = "The file is too large. The limit is 5 MB."
        if request.path == "/import":
            flash(detail, "error")
            return redirect(url_for("import_leads"))
        return error_page(413, "File too large", detail)

    @app.errorhandler(500)
    def handle_500(e):
        return error_page(500, "Something went wrong",
                          "The server hit an error. The details are in the server log.")

    # --- API guard: soft rate limit, then the optional API key ---
    OPEN_API_PATHS = {"/api/health", "/api/openapi.yaml"}

    @app.before_request
    def guard_api():
        path = request.path
        if not path.startswith("/api/"):
            return None
        is_write = request.method not in ("GET", "HEAD", "OPTIONS")
        capacity, refill = (30, 0.5) if is_write else (120, 2.0)
        if not allow_request(f"api:{'w' if is_write else 'r'}:{request.remote_addr}", capacity, refill):
            response = jsonify({"error": "Rate limit exceeded. Wait a minute and try again."})
            response.status_code = 429
            response.headers["Retry-After"] = "60"
            return response
        if path in OPEN_API_PATHS:
            return None
        logged_in = "username" in session
        key = configured_api_key()
        provided = request.headers.get("X-API-Key") or request.args.get("api_key") or ""
        key_ok = bool(key) and hmac.compare_digest(provided.encode(), key.encode())
        if not is_write:
            if key and not (logged_in or key_ok):
                return jsonify({"error": "Invalid or missing API key"}), 401
            return None
        if key_ok:
            return None
        if logged_in:
            if session.get("role") not in ("admin", "editor"):
                return jsonify({"error": "Your role is read-only."}), 403
            return None
        return jsonify({"error": "This endpoint changes data. Sign in, or set an API key "
                                 "(API_KEY in .env, or the Settings page) and send it in the "
                                 "X-API-Key header."}), 401

    # --- Auth ---
    @app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            if not allow_request(f"login:{request.remote_addr}", 10, 0.1):
                error = "Too many sign-in attempts. Wait a minute and try again."
            else:
                username = (request.form.get("username") or "").strip()
                password = request.form.get("password") or ""
                user = authenticate_user(username, password) if username and password else None
                if user:
                    session.clear()
                    session["username"] = user["username"]
                    session["role"] = user["role"]
                    return redirect(url_for("index"))
                error = "Invalid username or password"
        # The demo login is shown only while the default password still works.
        show_demo = demo_login_works()
        return render_template_string(LOGIN_HTML, error=error, show_demo=show_demo,
                                      demo_user=ADMIN_USERNAME if show_demo else "",
                                      demo_pass=ADMIN_PASSWORD if show_demo else "")

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/set-icp", methods=["POST"])
    @login_required
    def set_icp():
        icp = request.form.get("icp") or ""
        session["icp_view"] = icp if icp in ICPS else ""
        target = request.form.get("next") or "/"
        if not target.startswith("/") or target.startswith("//"):
            target = "/"
        return redirect(target)

    # --- Dashboard ---
    @app.route("/")
    @login_required
    def index():
        scores = _enrich_leads(view_scores())
        hot = sum(1 for s in scores if s.get("tier") == "Hot")
        warm = sum(1 for s in scores if s.get("tier") == "Warm")
        cold = sum(1 for s in scores if s.get("tier") == "Cold")
        avg = sum(s.get("total_score", 0) for s in scores) / max(len(scores), 1)
        top = sorted(scores, key=lambda x: -x.get("total_score", 0))[:10]
        runs = get_runs(5)
        score_vals = [s.get("total_score", 0) for s in scores]
        stages, max_stage = _stage_data(scores)
        matrix_counts, matrix_colors = _matrix_data(scores)
        activity = get_activity_feed(5)
        sample_count = sum(1 for s in scores if s.get("domain") in SAMPLE_DOMAINS)
        return _page("Dashboard", "dashboard", DASHBOARD_CONTENT,
                      total=len(scores), hot=hot, warm=warm, cold=cold, avg=avg,
                      top_leads=top, runs=runs, scores_json=js_json(score_vals),
                      stages=stages, max_stage=max_stage, stage_colors=STAGE_COLORS,
                      matrix_counts=matrix_counts, matrix_colors=matrix_colors,
                      activity=activity, sample_count=sample_count)

    # --- Leads ---
    @app.route("/leads")
    @login_required
    def leads_list():
        q = (request.args.get("q") or "").strip()
        tier = request.args.get("tier") or ""
        stage = request.args.get("stage") or ""
        sort = request.args.get("sort") or "score"
        direction = request.args.get("dir") or "desc"
        if tier not in VALID_TIERS:
            tier = ""
        if stage not in FUNNEL_ORDER:
            stage = ""
        if sort not in _SORT_KEYS:
            sort = "score"
        if direction not in ("asc", "desc"):
            direction = "desc"
        everything = view_scores()
        matched = _sort_scores(_filter_scores(everything, q, tier, stage), sort, direction)
        pages = max((len(matched) + LEADS_PER_PAGE - 1) // LEADS_PER_PAGE, 1)
        try:
            page_no = min(max(int(request.args.get("page", 1)), 1), pages)
        except ValueError:
            page_no = 1
        start = (page_no - 1) * LEADS_PER_PAGE
        rows = _enrich_leads(matched[start:start + LEADS_PER_PAGE])
        filters = {k: v for k, v in (("q", q), ("tier", tier), ("stage", stage)) if v}
        return _page("Leads", "leads", LEADS_CONTENT, leads=rows, total_all=len(everything),
                      total_matched=len(matched), page_no=page_no, pages=pages,
                      first_row=start + 1 if matched else 0, last_row=start + len(rows),
                      q=q, tier=tier, stage=stage, sort=sort, direction=direction,
                      filters=filters, stage_names=FUNNEL_ORDER)

    @app.route("/leads/<domain>")
    @login_required
    def lead_detail(domain):
        domain = normalize_domain(domain)
        company = get_company(domain)
        if not company:
            return error_page(404, "Lead not found", f"There is no lead with the domain {domain}.")
        candidates = [s for s in get_latest_scores(view_icp()) if s.get("domain") == domain]
        if not candidates:
            candidates = [s for s in get_latest_scores(None) if s.get("domain") == domain]
        score = candidates[0] if candidates else {}
        breakdown = _numeric_breakdown(score.get("rule_breakdown", {}))
        raw_breakdown = score.get("rule_breakdown") if isinstance(score.get("rule_breakdown"), dict) else {}
        history = get_company_score_history(domain)
        hist_data = [{"date": (h.get("recorded_at") or "")[:10], "score": h["total_score"]}
                     for h in reversed(history[:20])]
        tech = company.get("tech_stack") or []
        comp = company.get("competitor_tech") or []
        color = _color_for_score(score.get("total_score", 0))
        fb_stats = get_feedback_stats()
        tier = score.get("tier", "Cold")
        total = score.get("total_score", 0)
        fit = score.get("fit_score_pct", 0)
        eng = score.get("engagement_score_pct", 0)
        intent = score.get("intent_score_pct", 0)
        stage = score.get("buying_stage") or "Target"
        positives = score.get("top_positive_factors") or []
        negatives = score.get("top_negative_factors") or []
        if raw_breakdown.get("disqualified"):
            explanation = (f"{company['company_name']} is disqualified ({str(raw_breakdown['disqualified']).replace('_', ' ')}), "
                           "so the score is 0 whatever the other signals say.")
        else:
            top_factor = positives[0]["factor"] if positives else (
                max(breakdown.items(), key=lambda x: x[1])[0].replace("_", " ") if breakdown else "overall fit")
            explanation = (
                f"{company['company_name']} scored {total}/100 ({tier}), placing them in the {stage} buying stage. "
                f"Their strongest signal is {top_factor} (Fit: {fit}%, Engagement: {eng}%, Intent: {intent}%). ")
            if tier == "Hot":
                explanation += "This lead is sales-ready and should be prioritized for immediate outreach."
            elif tier == "Warm":
                explanation += "This lead shows promise and should be nurtured with targeted content."
            else:
                explanation += "This lead needs more qualification before investing sales resources."
        weights = active_weights()
        llm_used = bool(score.get("llm_used", True))
        return _page(company["company_name"], "leads", DETAIL_CONTENT,
                      company=company, score=score, breakdown=breakdown, rule_max=RULE_WEIGHTS,
                      breakdown_json=js_json(breakdown), rule_max_json=js_json(RULE_WEIGHTS), history=hist_data,
                      history_json=js_json(hist_data), tech_stack=tech,
                      comp_tech=comp, color=color, feedback_stats=fb_stats,
                      score_explanation=explanation, positives=positives, negatives=negatives,
                      llm_used=llm_used, weights=weights,
                      next_action=_as_dict(score.get("next_action")),
                      objections=_as_dict(score.get("objections")),
                      persona=_as_dict(score.get("target_persona")),
                      signal_flags=company.get("signal_flags") or {},
                      events=company.get("event_mentions") or [],
                      intent_words=company.get("intent_signals") or [],
                      is_sample=domain in SAMPLE_DOMAINS,
                      feedback=get_feedback(domain, 5))

    @app.route("/leads/<domain>/report")
    @login_required
    def lead_report(domain):
        domain = normalize_domain(domain)
        score = next((s for s in get_latest_scores(None) if s.get("domain") == domain), None)
        if not score:
            return error_page(404, "Lead not found", f"There is no scored lead with the domain {domain}.")
        report = generate_explainability_report(score)
        if request.args.get("format") == "print":
            return render_template_string(PRINT_REPORT_HTML, score=score, report=report,
                                          generated=datetime.now().strftime("%Y-%m-%d %H:%M"))
        return _page("Report", "leads", REPORT_CONTENT, report=report, domain=domain)

    # --- Analytics ---
    @app.route("/analytics")
    @login_required
    def analytics():
        scores = view_scores()
        ind_count = {}
        for s in scores:
            ind = broad_industry(s, "Unknown")
            ind_count[ind] = ind_count.get(ind, 0) + 1
        industries = sorted(ind_count.items(), key=lambda x: -x[1])[:10]
        geo_count = {}
        for s in scores:
            geo = s.get("hq_country") or "Unknown"
            geo_count[geo] = geo_count.get(geo, 0) + 1
        geos = sorted(geo_count.items(), key=lambda x: -x[1])[:8]
        conf_bins = [0] * 5
        for s in scores:
            c = (s.get("confidence") or 0) * 100
            conf_bins[min(int(c / 20), 4)] += 1
        scatter = [{"x": s.get("rule_score", 0), "y": s.get("soft_score", 0), "tier": s.get("tier", "Cold")}
                   for s in scores if s.get("llm_used", True)]
        dims = []
        for s in sorted(scores, key=lambda x: -x.get("total_score", 0))[:5]:
            dims.append({"name": s.get("company_name", "?")[:15],
                         "fit": s.get("fit_score_pct", 0), "eng": s.get("engagement_score_pct", 0),
                         "intent": s.get("intent_score_pct", 0)})
        stage_scores = {}
        for s in scores:
            stage_scores.setdefault(s.get("buying_stage") or "Target", []).append(s.get("total_score", 0))
        stage_avgs = {k: round(sum(stage_scores[k]) / len(stage_scores[k]), 1)
                      for k in STAGE_ORDER if k in stage_scores}
        data = {"industries": industries, "geos": geos, "conf_bins": conf_bins,
                "scatter": scatter, "dimensions": dims, "stage_scores": stage_avgs}
        return _page("Analytics", "analytics", ANALYTICS_CONTENT, analytics_json=js_json(data),
                      llm_scored=len(scatter), total=len(scores))

    # --- Runs ---
    @app.route("/runs")
    @login_required
    def runs_list():
        runs = get_runs(50)
        return _page("Pipeline Runs", "runs", RUNS_CONTENT, runs=runs, runs_json=js_json(runs))

    @app.route("/runs/<int:run_id>")
    @login_required
    def run_detail(run_id):
        run = get_run(run_id)
        if not run:
            return error_page(404, "Run not found", f"There is no pipeline run number {run_id}.")
        scores = _enrich_leads(get_scores_for_run(run_id))
        return _page("Run #{}".format(run_id), "runs", RUN_DETAIL_CONTENT, run=run, scores=scores,
                      errors=get_errors_for_run(run_id))

    # --- Quality ---
    @app.route("/quality")
    @login_required
    def quality():
        scores = view_scores()
        q = check_bias_quality(scores)
        coverage = get_enrichment_coverage()
        return _page("Data Quality", "quality", QUALITY_CONTENT, q=q, coverage=coverage)

    # --- Integrations ---
    @app.route("/integrations")
    @login_required
    def integrations():
        from config import GOOGLE_SHEET_ID, GOOGLE_OAUTH_CLIENT_FILE, HUBSPOT_API_KEY
        sheets_status = "Connected" if GOOGLE_SHEET_ID else ("OAuth configured" if GOOGLE_OAUTH_CLIENT_FILE else "Not configured")
        sheet_url = "https://docs.google.com/spreadsheets/d/{}".format(GOOGLE_SHEET_ID) if GOOGLE_SHEET_ID else ""
        hubspot_status = "API key configured" if HUBSPOT_API_KEY else "Not configured"
        return _page("Integrations", "marketplace", INTEGRATIONS_CONTENT,
                      sheets_status=sheets_status, sheet_url=sheet_url, hubspot_status=hubspot_status,
                      sheets_ready=bool(GOOGLE_OAUTH_CLIENT_FILE))

    @app.route("/integrations/sync-sheets", methods=["POST"])
    @login_required
    def sync_sheets():
        if session.get("role") not in ("admin", "editor"):
            flash("Your role is read-only.", "error")
            return redirect(url_for("integrations"))
        from integrations import sync_to_sheets
        try:
            result = sync_to_sheets(view_scores()) or {}
        except Exception as e:
            result = {"status": "error", "reason": str(e)[:200]}
        status = result.get("status")
        if status == "ok":
            flash("Synced {} lead(s) to Google Sheets.".format(result.get("rows_written", 0)), "ok")
        elif status == "skipped":
            flash("Google Sheets is not set up, so nothing was synced. "
                  "Add GOOGLE_OAUTH_CLIENT_FILE to .env (see the README).", "error")
        else:
            flash("Google Sheets sync did not finish: {}".format(result.get("reason") or result.get("error") or "unknown error"), "error")
        return redirect(url_for("integrations"))

    # --- Lead Routing ---
    @app.route("/routing")
    @login_required
    def routing():
        routes = route_leads(_enrich_leads(view_scores()))
        counts = [len(routes[k]) for k in ("hot_enterprise", "hot_smb", "warm_nurture", "cold_monitor")]
        return _page("Lead Routing", "routing", ROUTING_CONTENT, routes=routes, route_counts=js_json(counts))

    # --- Comparison ---
    @app.route("/compare")
    @login_required
    def compare():
        domains = [normalize_domain(d) for d in request.args.get("domains", "").split(",") if d.strip()][:6]
        scores = _enrich_leads(view_scores())
        selected = [s for s in scores if s.get("domain") in domains]
        names = [s.get("company_name", "") for s in selected]
        chart_data = [{"total": s.get("total_score", 0), "rule": s.get("rule_score", 0),
                       "llm": s.get("soft_score", 0), "fit": s.get("fit_score_pct", 0),
                       "eng": s.get("engagement_score_pct", 0), "intent": s.get("intent_score_pct", 0)}
                      for s in selected]
        examples = ",".join(s["domain"] for s in scores[:2])
        return _page("Compare", "compare", COMPARE_CONTENT, leads=selected, all_leads=scores,
                      names_json=js_json(names), scores_json=js_json(chart_data), examples=examples)

    # --- Kanban Board ---
    @app.route("/kanban")
    @login_required
    def kanban():
        scores = _enrich_leads(view_scores())
        stage_counts = {}
        for stage in FUNNEL_ORDER:
            stage_counts[stage] = sum(1 for s in scores if (s.get("buying_stage") or "Target") == stage)
        return _page("Pipeline Board", "kanban", KANBAN_CONTENT,
                      kanban_leads=scores, stage_counts=stage_counts)

    # --- Pipeline Velocity ---
    @app.route("/velocity")
    @login_required
    def velocity():
        vel = velocity_data(view_scores(), get_all_score_history(), get_feedback_stats())
        return _page("Pipeline Velocity", "velocity", VELOCITY_CONTENT,
                      velocity=vel, stage_colors=STAGE_COLORS, winloss_json=js_json(vel["winloss"]))

    # --- Marketplace ---
    @app.route("/marketplace")
    @login_required
    def marketplace():
        from config import HUBSPOT_API_KEY, APOLLO_API_KEY, SLACK_WEBHOOK_URL, GOOGLE_SHEET_ID

        def setup(flag):
            return ("Connected", True) if flag else ("Not set up", False)

        raw = [
            ("GS", "Google Sheets", "Two-way sync with Google Sheets", setup(GOOGLE_SHEET_ID)),
            ("HS", "HubSpot CRM", "Push leads and scores to HubSpot", setup(HUBSPOT_API_KEY)),
            ("AP", "Apollo.io", "Enrich with Apollo contact data", setup(APOLLO_API_KEY)),
            ("SL", "Slack", "Score alerts and notifications", setup(SLACK_WEBHOOK_URL)),
            ("ZP", "Zapier", "Connect via webhooks to 5000+ apps", ("Via webhook", False)),
            ("MK", "Make (Integromat)", "Visual automation workflows", ("Via webhook", False)),
            ("N8", "n8n", "Self-hosted workflow automation", ("Via webhook", False)),
            ("SF", "Salesforce", "Import account exports as CSV. Two-way sync is planned.", ("CSV import", False)),
            ("LI", "LinkedIn Sales Nav", "Import leads from LinkedIn", ("CSV import", False)),
            ("OR", "Outreach", "Sequence hand-off for outreach", ("Via webhook", False)),
            ("BI", "Looker/Tableau", "BI dashboard integration", ("Via CSV or API", False)),
            ("SS", "SSO/SAML", "Enterprise single sign-on", ("Planned", False)),
        ]
        items = [{"abbr": a, "name": n, "description": d, "status": st[0], "connected": st[1]}
                 for a, n, d, st in raw]
        return _page("Marketplace", "marketplace", MARKETPLACE_CONTENT, integrations_list=items)

    # --- Workflow Builder ---
    @app.route("/workflows", methods=["GET", "POST"])
    @login_required
    def workflows():
        if request.method == "POST":
            if session.get("role") not in ("admin", "editor"):
                flash("Your role is read-only.", "error")
                return redirect(url_for("workflows"))
            action = request.form.get("form_action") or "add"
            user = current_user()
            if action == "add":
                ok, msg = workflow_rules.add_rule(request.form.get("trigger", ""), request.form.get("condition", ""),
                                                  request.form.get("action", ""), user)
                flash(msg, "ok" if ok else "error")
                if ok:
                    log_audit(user, "workflow_created", "workflow", request.form.get("trigger", ""))
            elif action in ("toggle", "delete"):
                try:
                    index = int(request.form.get("index", "-1"))
                except ValueError:
                    index = -1
                done = (workflow_rules.toggle_rule if action == "toggle" else workflow_rules.delete_rule)(index, user)
                flash(("Rule updated." if action == "toggle" else "Rule deleted.") if done else "That rule no longer exists.",
                      "ok" if done else "error")
            return redirect(url_for("workflows"))
        rules = [workflow_rules.describe(r) for r in workflow_rules.load_rules()]
        runs = get_audit_log(15, "workflow_run")
        return _page("Workflows", "workflows", WORKFLOW_CONTENT, rules=rules,
                      nurture_triggers=workflow_rules.NURTURE_TRIGGERS, rule_runs=runs,
                      triggers=workflow_rules.TRIGGERS, conditions=workflow_rules.CONDITIONS,
                      actions=workflow_rules.ACTIONS)

    # --- Champion/Challenger ---
    @app.route("/champion-challenger", methods=["GET", "POST"])
    @login_required
    def champion_challenger():
        challenger_name = get_setting("challenger_template", "enterprise_abm")
        if challenger_name not in SCORING_TEMPLATES:
            challenger_name = "enterprise_abm"
        if request.method == "POST":
            if session.get("role") not in ("admin", "editor"):
                flash("Your role is read-only.", "error")
                return redirect(url_for("champion_challenger"))
            action = request.form.get("action")
            user = current_user()
            if action == "set_challenger":
                picked = request.form.get("template", "")
                if picked in SCORING_TEMPLATES:
                    save_setting("challenger_template", picked, user)
                    flash("Challenger set to {}.".format(picked.replace("_", " ").title()), "ok")
                else:
                    flash("Pick a template from the list.", "error")
            elif action == "promote":
                new_weights = SCORING_TEMPLATES[challenger_name]
                for key, val in new_weights.items():
                    save_setting(key, str(val), user)
                changed = reapply_settings()
                log_audit(user, "promote_challenger", "model", challenger_name, dict(new_weights))
                flash("{} is now the live model. {} stored lead(s) changed score or tier.".format(
                    challenger_name.replace("_", " ").title(), changed), "ok")
            return redirect(url_for("champion_challenger"))
        scores = view_scores()
        thresholds = active_thresholds()
        fb = get_latest_feedback_by_domain()
        champion = model_report(scores, active_weights(), thresholds, fb)
        challenger = model_report(scores, SCORING_TEMPLATES[challenger_name], thresholds, fb)
        movers = []
        for s, a, b in zip(scores, champion["rows"], challenger["rows"]):
            if a["tier"] != b["tier"] or a["total_score"] != b["total_score"]:
                movers.append({"company_name": s.get("company_name"), "domain": s.get("domain"),
                               "champion_score": a["total_score"], "champion_tier": a["tier"],
                               "challenger_score": b["total_score"], "challenger_tier": b["tier"],
                               "delta": b["total_score"] - a["total_score"],
                               "tier_changed": a["tier"] != b["tier"]})
        movers.sort(key=lambda m: (-int(m["tier_changed"]), -abs(m["delta"])))
        history = get_audit_log(10, "promote_challenger")
        return _page("Champion/Challenger", "champion", CHAMPION_CONTENT,
                      champion=champion, challenger=challenger, movers=movers[:15],
                      tier_changes=sum(1 for m in movers if m["tier_changed"]),
                      templates=SCORING_TEMPLATES, challenger_key=challenger_name, history=history,
                      same_model=champion["weights"] == challenger["weights"])

    # --- Webhook Log ---
    @app.route("/webhook-log")
    @login_required
    def webhook_log():
        endpoints = {"webhook": "/api/webhook", "feedback": "/api/feedback", "gdpr_delete": "/api/gdpr/delete",
                     "stage_change": "/api/lead/{domain}/stage", "sample_data": "/api/load-sample-data",
                     "import": "/import"}
        events = []
        for a in get_audit_log(200):
            if a.get("action") not in endpoints:
                continue
            details = a.get("details") or {}
            events.append({
                "time": (a.get("created_at") or "")[:16], "type": a.get("action", ""),
                "endpoint": endpoints[a["action"]], "status": details.get("status", 200),
                "duration_ms": details.get("duration_ms"), "user": a.get("username") or "",
                "payload_preview": (details.get("note") or a.get("entity_id") or "")[:90],
            })
        return _page("Webhook Log", "webhooklog", WEBHOOK_LOG_CONTENT, events=events[:50])

    # --- ABM View ---
    @app.route("/abm")
    @login_required
    def abm_view():
        accounts = group_accounts(view_scores())
        hot_accounts = sum(1 for a in accounts if a["top_tier"] == "Hot")
        avg_score = sum(a["avg_score"] for a in accounts) / max(len(accounts), 1)
        return _page("Account-Based", "abm", ABM_CONTENT,
                      accounts=accounts, hot_accounts=hot_accounts, avg_account_score=avg_score)

    # --- Leaderboard ---
    @app.route("/leaderboard")
    @login_required
    def leaderboard():
        scores = _enrich_leads(view_scores())
        leaders = sorted(scores, key=lambda x: -x.get("total_score", 0))[:20]
        total = len(scores)
        hot = sum(1 for s in scores if s.get("tier") == "Hot")
        hot_min = active_thresholds()["hot_min"]
        badges = [
            {"name": "First Hot Lead", "description": f"Score a lead at {hot_min} or above", "earned": hot > 0},
            {"name": "On Fire", "description": "5+ Hot leads in pipeline", "earned": hot >= 5},
            {"name": "Data Driven", "description": "Score 10+ companies", "earned": total >= 10},
            {"name": "Perfect Score", "description": "Any lead scores 90+", "earned": any(s.get("total_score", 0) >= 90 for s in scores)},
            {"name": "Pipeline Builder", "description": "15+ leads scored", "earned": total >= 15},
            {"name": "ICP Master", "description": "Use multiple ICP profiles", "earned": len(get_scored_icps()) > 1},
        ]
        return _page("Leaderboard", "leaderboard", LEADERBOARD_CONTENT,
                      leaders=leaders, badges=badges, enumerate=enumerate)

    # --- Geographic View ---
    @app.route("/geo")
    @login_required
    def geo_view():
        scores = view_scores()
        geo_map = {}
        for s in scores:
            country = s.get("hq_country") or "Unknown"
            if country not in geo_map:
                geo_map[country] = {"scores": [], "hot": 0, "warm": 0, "cold": 0, "industries": {}}
            geo_map[country]["scores"].append(s.get("total_score", 0))
            tier = (s.get("tier") or "Cold").lower()
            geo_map[country][tier] = geo_map[country].get(tier, 0) + 1
            ind = broad_industry(s, "Other")
            geo_map[country]["industries"][ind] = geo_map[country]["industries"].get(ind, 0) + 1
        geo_data = []
        for country, data in sorted(geo_map.items(), key=lambda x: -len(x[1]["scores"])):
            top_ind = max(data["industries"], key=data["industries"].get) if data["industries"] else "-"
            geo_data.append({
                "country": country, "count": len(data["scores"]),
                "avg_score": round(sum(data["scores"]) / max(len(data["scores"]), 1), 1),
                "hot": data["hot"], "warm": data["warm"], "cold": data["cold"],
                "top_industry": top_ind,
            })
        return _page("Geographic View", "geo", GEO_CONTENT,
                      geo_data=geo_data, geo_json=js_json(geo_data))

    # --- Import ---
    @app.route("/import", methods=["GET", "POST"])
    @login_required
    def import_leads():
        if request.method == "POST":
            if session.get("role") not in ("admin", "editor"):
                flash("Your role is read-only, so you cannot import leads.", "error")
                return redirect(url_for("import_leads"))
            upload = request.files.get("csv_file")
            icp = request.form.get("icp") or "default"
            if upload is None or not upload.filename:
                flash("Choose a CSV file first.", "error")
                return redirect(url_for("import_leads"))
            if icp not in ICPS:
                flash("Unknown ICP profile. Pick one from the list.", "error")
                return redirect(url_for("import_leads"))
            columns = {}
            if (request.form.get("company_col") or "").strip():
                columns["company_name"] = request.form["company_col"].strip()
            if (request.form.get("domain_col") or "").strip():
                columns["domain"] = request.form["domain_col"].strip()
            try:
                leads, notes = parse_lead_bytes(upload.read(), columns or None)
            except IngestionError as e:
                flash(str(e), "error")
                return redirect(url_for("import_leads"))
            if len(leads) > IMPORT_MAX_LEADS:
                notes.append(f"The file has {len(leads)} leads. Only the first {IMPORT_MAX_LEADS} are scored from "
                             "the web. For a bigger list use the command line: python main.py yourfile.csv")
                leads = leads[:IMPORT_MAX_LEADS]
            name = secure_filename(upload.filename) or "upload.csv"
            started, msg = start_scoring_job(leads, icp, f"upload:{name}", current_user(),
                                             fast=bool(request.form.get("fast")))
            flash(msg, "ok" if started else "error")
            for note in notes[:6]:
                flash(note, "note")
            return redirect(url_for("import_leads"))
        return _page("Import Leads", "import", IMPORT_CONTENT, templates=IMPORT_TEMPLATES, icps=ICPS,
                      job=job_status(), max_leads=IMPORT_MAX_LEADS)

    @app.route("/import/sample.csv")
    @login_required
    def import_sample_csv():
        return Response(sample_csv_text(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment;filename=sample_leads.csv"})

    # --- Settings ---
    @app.route("/admin/settings", methods=["GET", "POST"])
    @login_required
    def admin_settings():
        if session.get("role") not in ("admin", "editor"):
            return error_page(403, "Access denied", "Only admins and editors can change settings.")
        if request.method == "POST":
            action = request.form.get("action")
            user = current_user()
            rescore = False
            if action == "weights":
                try:
                    vals = {k: max(0.0, min(float(request.form.get(k, "")), 100.0))
                            for k in ("fit_weight", "engagement_weight", "intent_weight")}
                except ValueError:
                    vals = None
                if not vals or sum(vals.values()) <= 0:
                    flash("Enter a number from 0 to 100 for each weight. At least one must be above 0.", "error")
                else:
                    for key, val in normalize_weights(vals).items():
                        save_setting(key, str(val), user)
                    rescore = True
                    flash("Scoring weights saved. They are scaled to add up to 100%.", "ok")
            elif action == "template":
                tmpl = request.form.get("template")
                if tmpl in SCORING_TEMPLATES:
                    for key, val in SCORING_TEMPLATES[tmpl].items():
                        save_setting(key, str(val), user)
                    rescore = True
                    flash("Applied template: {}.".format(tmpl.replace("_", " ").title()), "ok")
                else:
                    flash("Pick a template from the list.", "error")
            elif action == "tiers":
                try:
                    hot_min, warm_min = int(request.form.get("hot_min", "")), int(request.form.get("warm_min", ""))
                except ValueError:
                    hot_min = warm_min = None
                if hot_min is None or not (1 <= warm_min < hot_min <= 100):
                    flash("Tier thresholds must be whole numbers with 1 <= Warm < Hot <= 100.", "error")
                else:
                    save_setting("hot_min", str(hot_min), user)
                    save_setting("warm_min", str(warm_min), user)
                    rescore = True
                    flash("Tier thresholds saved.", "ok")
            elif action == "reset":
                for key in ("fit_weight", "engagement_weight", "intent_weight", "hot_min", "warm_min"):
                    delete_setting(key)
                rescore = True
                flash("Weights and tier thresholds are back to the defaults.", "ok")
            elif action in ("api_key_new", "api_key_clear"):
                if session.get("role") != "admin":
                    flash("Only an admin can change the API key.", "error")
                elif DEMO_MODE:
                    flash("The API key cannot be changed on the public demo.", "error")
                elif action == "api_key_new":
                    new_key = secrets.token_urlsafe(24)
                    save_setting("api_key", new_key, user)
                    flash("New API key (copy it now, it is not shown again): {}".format(new_key), "ok")
                else:
                    delete_setting("api_key")
                    flash("The saved API key was removed.", "ok")
            else:
                flash("Unknown settings action.", "error")
            if rescore:
                changed = reapply_settings()
                flash("{} stored lead(s) changed score or tier with the new settings.".format(changed), "note")
            log_audit(user, "settings_update", "settings", action or "")
            return redirect(url_for("admin_settings"))
        status = llm_status(force=bool(request.args.get("recheck")))
        return _page("Settings", "settings", SETTINGS_CONTENT,
                      dimensions=active_weights(), defaults=normalize_weights(SCORE_DIMENSIONS),
                      templates=SCORING_TEMPLATES, active_template=_weights_name(active_weights()),
                      thresholds=active_thresholds(), default_thresholds=TIER_THRESHOLDS, decay=SCORE_DECAY,
                      llm=status, api_key_source=("env" if API_KEY else "saved" if get_setting("api_key", "") else ""))

    # --- API docs ---
    @app.route("/api-docs")
    @login_required
    def api_docs():
        return _page("API", "api", API_CONTENT, api_key_set=bool(configured_api_key()),
                      base_url=request.host_url.rstrip("/"))

    # --- Admin ---
    @app.route("/admin/users", methods=["GET", "POST"])
    @login_required
    def admin_users():
        if session.get("role") != "admin":
            return error_page(403, "Access denied", "Only admins can manage users.")
        if request.method == "POST":
            action = request.form.get("action")
            username = (request.form.get("username") or "").strip()
            if DEMO_MODE:
                # The demo login is shared by every visitor. No account may be added,
                # changed or removed from it, whatever the form or the action says.
                flash(USERS_LOCKED_ON_DEMO, "error")
                return redirect(url_for("admin_users"))
            if action == "create":
                password = request.form.get("password") or ""
                role = request.form.get("role", "viewer")
                if not re.fullmatch(r"[A-Za-z0-9_.-]{3,40}", username):
                    flash("A username needs 3 to 40 letters, digits, dots, dashes or underscores.", "error")
                elif len(password) < 8:
                    flash("A password needs at least 8 characters.", "error")
                elif role not in ("viewer", "editor", "admin"):
                    flash("Pick a role from the list.", "error")
                elif create_user(username, password, role):
                    log_audit(current_user(), "user_created", "user", username, {"role": role})
                    flash("User created.", "ok")
                else:
                    flash("Username already exists.", "error")
            elif action == "change_pw":
                new_password = request.form.get("new_password") or ""
                if len(new_password) < 8:
                    flash("A password needs at least 8 characters.", "error")
                elif change_password(username, new_password):
                    log_audit(current_user(), "password_changed", "user", username)
                    flash("Password updated.", "ok")
                else:
                    flash("There is no user named {}.".format(username or "(blank)"), "error")
            else:
                flash("Unknown action.", "error")
            return redirect(url_for("admin_users"))
        return _page("Users", "admin", ADMIN_CONTENT, users=list_users(), audit_log=get_audit_log(20),
                     users_locked_note=USERS_LOCKED_ON_DEMO)

    # --- API Endpoints ---
    def api_scores():
        """Scores for an API call. ?icp=name picks a profile; default is the newest score per lead."""
        icp = request.args.get("icp")
        if icp and icp not in ICPS:
            return None
        return get_latest_scores(icp or None)

    def find_score(domain):
        return next((s for s in get_latest_scores(None) if s.get("domain") == domain), None)

    @app.route("/api/leads")
    def api_leads():
        tier = request.args.get("tier")
        if tier and tier not in VALID_TIERS:
            return jsonify({"error": "tier must be Hot, Warm or Cold"}), 400
        stage = request.args.get("stage")
        if stage and stage not in FUNNEL_ORDER:
            return jsonify({"error": "stage must be one of: " + ", ".join(FUNNEL_ORDER)}), 400
        scores = api_scores()
        if scores is None:
            return jsonify({"error": "Unknown icp. Choose one of: " + ", ".join(ICPS)}), 400
        scores = _filter_scores(scores, request.args.get("q", ""), tier or "", stage or "")
        total = len(scores)
        try:
            offset = max(int(request.args.get("offset", 0)), 0)
            limit = request.args.get("limit")
            limit = min(max(int(limit), 1), 1000) if limit is not None else None
        except ValueError:
            return jsonify({"error": "limit and offset must be whole numbers"}), 400
        page = scores[offset:offset + limit] if limit is not None else scores[offset:]
        response = jsonify(page)
        response.headers["X-Total-Count"] = str(total)
        return response

    @app.route("/api/leads/<domain>")
    def api_lead_detail(domain):
        domain = normalize_domain(domain)
        company = get_company(domain)
        if not company:
            return jsonify({"error": "not found"}), 404
        return jsonify({"company": company, "score": find_score(domain) or {}})

    @app.route("/api/runs")
    def api_runs():
        return jsonify(get_runs(50))

    @app.route("/api/runs/<int:run_id>")
    def api_run_detail(run_id):
        run = get_run(run_id)
        if not run:
            return jsonify({"error": "not found"}), 404
        return jsonify({"run": run, "scores": get_scores_for_run(run_id), "errors": get_errors_for_run(run_id)})

    @app.route("/api/webhook", methods=["POST"])
    def api_webhook():
        started = time.time()

        def reply(code, body, note, received=0, accepted=0):
            log_audit(current_user(), "webhook", "webhook", "", {
                "status": code, "received": received, "accepted": accepted,
                "duration_ms": int((time.time() - started) * 1000), "note": note})
            return jsonify(body), code

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get("leads"), list):
            return reply(400, {"error": "POST JSON with 'leads' array, for example "
                                        "{\"leads\": [{\"company_name\": \"Acme\", \"domain\": \"acme.com\"}]}"},
                         "Rejected: no leads array")
        received = len(payload["leads"])
        icp = payload.get("icp") or "default"
        if icp not in ICPS:
            return reply(400, {"error": "Unknown icp. Choose one of: " + ", ".join(ICPS)},
                         "Rejected: unknown ICP", received)
        leads, notes = leads_from_records(payload["leads"])
        if not leads:
            return reply(400, {"error": "No usable leads. Each lead needs a valid domain.", "notes": notes[:10]},
                         "Rejected: no valid domains", received)
        if len(leads) > IMPORT_MAX_LEADS:
            notes.append(f"Only the first {IMPORT_MAX_LEADS} leads are scored per call.")
            leads = leads[:IMPORT_MAX_LEADS]
        ok, msg = start_scoring_job(leads, icp, "webhook", current_user(), fast=bool(payload.get("fast")))
        if not ok:
            return reply(409, {"status": "busy", "error": msg}, "Busy: another job is running", received)
        return reply(200, {"status": "queued", "leads_received": received, "leads_accepted": len(leads),
                           "notes": notes[:10], "status_url": "/api/import/status"},
                     f"Queued {len(leads)} of {received} lead(s)", received, len(leads))

    @app.route("/api/import/status")
    def api_import_status():
        return jsonify(job_status())

    @app.route("/api/health")
    def api_health():
        try:
            status = llm_status()
            return jsonify({"status": "healthy", "db": get_db_stats(), "timestamp": datetime.now().isoformat(),
                            "version": APP_VERSION, "demo_mode": DEMO_MODE,
                            "llm": {"on": status["ok"], "model": status["model"], "detail": status["reason"]}})
        except Exception as e:
            return jsonify({"status": "unhealthy", "error": str(e)}), 500

    @app.route("/api/stats")
    def api_stats():
        return jsonify(get_db_stats())

    @app.route("/api/demo")
    def api_demo():
        return jsonify(sanitize_for_demo(get_latest_scores(None)))

    @app.route("/api/feedback", methods=["POST"])
    def api_feedback():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not data.get("domain") or not data.get("feedback_type"):
            return jsonify({"error": "domain and feedback_type required"}), 400
        domain = normalize_domain(str(data["domain"]))
        fb_type = str(data["feedback_type"]).strip().lower()
        if fb_type not in FEEDBACK_TYPES:
            return jsonify({"error": "feedback_type must be one of: " + ", ".join(FEEDBACK_TYPES)}), 400
        score = find_score(domain)
        if not score:
            return jsonify({"error": f"No scored lead with the domain {domain}"}), 404
        original = score.get("total_score", 0)
        suggested = apply_feedback({"total_score": original, "tier": score.get("tier")}, fb_type)["total_score"]
        username = current_user()
        save_feedback(domain, username, fb_type, original, suggested, str(data.get("comment") or "")[:500])
        log_audit(username, "feedback", "lead", domain, {"type": fb_type, "note": f"{fb_type} on {domain}"})
        return jsonify({"status": "ok", "domain": domain, "feedback_type": fb_type,
                        "original_score": original, "suggested_score": suggested,
                        "note": "Feedback is saved for review. The stored score is not changed."})

    @app.route("/api/activity")
    def api_activity():
        return jsonify(get_activity_feed(30))

    @app.route("/api/leads/bulk", methods=["POST"])
    def api_bulk_leads():
        """Bulk lookup: accept array of domains, return their stored scores."""
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("domains"), list):
            return jsonify({"error": "POST JSON with 'domains' array"}), 400
        by_domain = {s.get("domain"): s for s in get_latest_scores(None)}
        results = []
        for raw in data["domains"][:100]:  # Cap at 100
            domain = normalize_domain(str(raw))
            results.append(by_domain.get(domain) or {"domain": domain, "status": "not_found"})
        return jsonify({"results": results, "found": sum(1 for r in results if "total_score" in r)})

    @app.route("/api/routing-rules")
    def api_routing_rules():
        """Lead routing: assign leads to queues based on tier and company size."""
        routes = route_leads(get_latest_scores(None))
        return jsonify({k: [{"domain": s.get("domain"), "company_name": s.get("company_name"),
                             "total_score": s.get("total_score")} for s in v]
                        for k, v in routes.items()})

    @app.route("/api/export/csv")
    def api_export_csv():
        scores = api_scores()
        if scores is None:
            return jsonify({"error": "Unknown icp. Choose one of: " + ", ".join(ICPS)}), 400
        tier = request.args.get("tier") or ""
        stage = request.args.get("stage") or ""
        scores = _filter_scores(scores, request.args.get("q", ""),
                                tier if tier in VALID_TIERS else "", stage if stage in FUNNEL_ORDER else "")
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Company", "Domain", "Score", "Tier", "Buying Stage", "Fit%", "Engagement%", "Intent%",
                         "Confidence", "Industry", "Country", "Employees", "Key Signal", "LLM Used", "ICP"])
        for s in scores:
            writer.writerow([_safe_cell(v) for v in (
                s.get("company_name", ""), s.get("domain", ""), s.get("total_score", 0),
                s.get("tier", ""), s.get("buying_stage", ""), s.get("fit_score_pct", 0),
                s.get("engagement_score_pct", 0), s.get("intent_score_pct", 0),
                s.get("confidence", 0), s.get("industry_classified") or s.get("industry", ""),
                s.get("hq_country", ""), s.get("employee_estimate", ""),
                s.get("key_signal", ""), "yes" if s.get("llm_used", True) else "no", s.get("icp_name", ""),
            )])
        return Response(output.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment;filename=scored_leads.csv"})

    @app.route("/api/gdpr/export/<domain>")
    def api_gdpr_export(domain):
        """GDPR: Export all data for a domain."""
        domain = normalize_domain(domain)
        company = get_company(domain)
        if not company:
            return jsonify({"error": "not found"}), 404
        return jsonify({
            "data_subject": domain,
            "company": company,
            "current_score": find_score(domain) or {},
            "score_history": get_company_score_history(domain),
            "feedback": get_feedback(domain),
            "exported_at": datetime.now().isoformat(),
        })

    @app.route("/api/gdpr/delete/<domain>", methods=["POST"])
    def api_gdpr_delete(domain):
        """GDPR: Delete everything stored about a domain."""
        domain = normalize_domain(domain)
        if DEMO_MODE and domain in SAMPLE_DOMAINS:
            return jsonify({"error": "The built-in sample companies cannot be deleted on the public demo."}), 403
        removed = delete_company(domain)
        if not removed.get("found"):
            return jsonify({"error": "not found"}), 404
        removed.pop("found", None)
        log_audit(current_user(), "gdpr_delete", "company", domain,
                  {"removed": removed, "note": f"Deleted all data for {domain}"})
        return jsonify({"status": "deleted", "domain": domain, "removed": removed})

    @app.route("/api/sla")
    def api_sla():
        """SLA monitoring: response times and system health."""
        start = time.time()
        stats = get_db_stats()
        db_time = (time.time() - start) * 1000
        runs = get_runs(5)
        last_run_age = None
        if runs and runs[0].get("completed_at"):
            try:
                completed = datetime.fromisoformat(runs[0]["completed_at"])
                last_run_age = (datetime.now() - completed).total_seconds() / 3600
            except (ValueError, TypeError):
                pass
        return jsonify({
            "status": "healthy",
            "db_query_ms": round(db_time, 2),
            "total_leads": stats.get("companies", stats.get("scores", 0)),
            "total_runs": stats.get("runs", 0),
            "last_run_hours_ago": round(last_run_age, 1) if last_run_age is not None else None,
            "uptime_status": "green" if db_time < 100 else "yellow" if db_time < 500 else "red",
        })

    @app.route("/api/duplicates")
    def api_duplicates():
        """Duplicate detection: find potential duplicate companies."""
        scores = get_latest_scores(None)
        seen_names = {}
        duplicates = []
        for s in scores:
            name = (s.get("company_name") or "").lower().strip()
            if name in seen_names:
                duplicates.append({"name": s.get("company_name"), "domain1": seen_names[name],
                                   "domain2": s.get("domain")})
            else:
                seen_names[name] = s.get("domain")
        by_base = {}
        for s in scores:
            domain = s.get("domain") or ""
            if domain:
                by_base.setdefault(domain.split(".")[0], []).append(domain)
        for group in by_base.values():
            for i, d1 in enumerate(group):
                for d2 in group[i + 1:]:
                    duplicates.append({"domain1": d1, "domain2": d2, "reason": "same base domain"})
        return jsonify({"duplicates": duplicates, "total_checked": len(scores)})

    @app.route("/api/openapi.yaml")
    def api_openapi():
        spec_path = Path(__file__).parent / "openapi.yaml"
        if spec_path.exists():
            return Response(spec_path.read_text(encoding="utf-8"), mimetype="text/yaml",
                            headers={"Content-Disposition": "inline;filename=openapi.yaml"})
        return jsonify({"error": "OpenAPI spec not found"}), 404

    @app.route("/api/lead/<domain>/stage", methods=["POST"])
    def api_update_stage(domain):
        """Persist a Kanban drag-drop stage change."""
        domain = normalize_domain(domain)
        data = request.get_json(silent=True) or request.form
        stage = str(data.get("stage") or "").strip()
        if update_lead_stage(domain, stage):
            log_audit(current_user(), "stage_change", "lead", domain, {"note": f"{domain} moved to {stage}"})
            return jsonify({"status": "ok", "domain": domain, "stage": stage})
        return jsonify({"status": "error", "reason": "invalid domain or stage"}), 400

    # --- Sample Data Loader ---
    @app.route("/api/load-sample-data", methods=["POST"])
    def load_sample_data():
        try:
            count = seed_sample_data()
            run_id = (get_runs(1) or [{}])[0].get("id")
            log_audit(current_user(), "sample_data", "run", str(run_id), {"note": f"Loaded {count} sample companies"})
            return jsonify({"status": "ok", "companies": count, "run_id": run_id})
        except Exception as e:
            return jsonify({"status": "error", "reason": str(e)[:200]}), 500

    return app


def port_in_use(port: int) -> bool:
    """True when something on this computer already answers on the port."""
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def run_dashboard():
    if not HAS_FLASK:
        print("[DASHBOARD] Flask is not installed. Run: pip install -r requirements.txt")
        return
    # Checked by hand: on Windows a second copy can start on a busy port without any error.
    if port_in_use(DASHBOARD_PORT):
        print("[DASHBOARD] Port {} is already in use. The dashboard may already be running: "
              "try http://localhost:{} in your browser.".format(DASHBOARD_PORT, DASHBOARD_PORT))
        print("[DASHBOARD] To use another port, set DASHBOARD_PORT in .env, for example 5050.")
        raise SystemExit(1)
    init_db()
    # Auto-seed sample data so a fresh/empty database never shows a blank dashboard.
    try:
        if get_db_stats().get("scores", 0) == 0:
            count = seed_sample_data()
            print("[DASHBOARD] Empty database: loaded {} fictional sample companies".format(count))
    except Exception as e:
        print("[DASHBOARD] Sample data was not loaded: {}".format(e))
    app = create_app()
    shown_host = "localhost" if DASHBOARD_HOST in ("127.0.0.1", "0.0.0.0") else DASHBOARD_HOST
    print("[DASHBOARD] Open http://{}:{} in your browser".format(shown_host, DASHBOARD_PORT))
    if ADMIN_PASSWORD == "changeme":
        print("[DASHBOARD] Sign in with {} / changeme (the demo login). "
              "Set ADMIN_PASSWORD in .env before sharing this address.".format(ADMIN_USERNAME))
    status = llm_status()
    if not status["ok"]:
        print("[DASHBOARD] LLM reasoning is off. {}".format(status["reason"]))
    print("[DASHBOARD] Press Ctrl+C to stop.")
    try:
        app.run(host=DASHBOARD_HOST, port=DASHBOARD_PORT, debug=False, threaded=True)
    except OSError as e:
        print("[DASHBOARD] Could not start on port {}: {}".format(DASHBOARD_PORT, e))
        print("[DASHBOARD] Another program may be using that port. "
              "Set DASHBOARD_PORT in .env to a free port, for example 5050.")
        raise SystemExit(1)
