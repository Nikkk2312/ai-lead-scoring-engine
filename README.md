# AI Lead Scoring Engine

A self-hosted B2B lead scoring engine: give it a list of companies, and it gathers public data on each one, scores it against your Ideal Customer Profile, and shows the ranked list in a web dashboard.

[![CI](https://github.com/Nikkk2312/ai-lead-scoring-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/Nikkk2312/ai-lead-scoring-engine/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Live Demo](https://img.shields.io/badge/live%20demo-online-brightgreen.svg)](https://ai-lead-scoring-engine-63rl.onrender.com)

![Dashboard with 40 sample leads](docs/screenshots/dashboard.png)

## The problem

Sales and marketing teams get long lists of companies and no quick way to tell which ones are worth a first call.
Paid scoring tools are costly and rarely show why a lead got its score.

## What it does

**136 features** across 4 tiers. **Zero API costs. Fully local. Privacy-first.**

- **Enriches each company from free public sources.** Its own website, Wikidata, its careers page and news headlines. Detects 28 marketing and sales tools from the page code.
- **Scores on three dimensions.** Fit (40%), Engagement (35%) and Intent (25%), combined into one score from 0 to 100, then a tier (Hot, Warm, Cold) and a buying stage.
- **Shows why.** Every lead page lists the points each rule gave, what helped, what held the score back, and where each fact came from.
- **Adds local LLM reasoning when you want it.** With [Ollama](https://ollama.com/download) running, a local model adds a soft score, a summary, an outreach line and a next step. Without it, everything still works and the output says plainly that LLM reasoning is off.
- **Fits different targets.** 3 ICP profiles (mid-market, enterprise, small business), 4 scoring templates, and weights and tier limits you can change on the Settings page.
- **Gives you a full dashboard.** Leads table with search, filters, sorting and paging, pipeline board, analytics, lead routing, accounts view, model test (champion and challenger), workflow rules, data quality, user roles and an audit log.
- **Exports and connects.** Excel, CSV and JSON files, a REST API with 21 endpoints and an OpenAPI spec, a webhook to score new leads, and optional pushes to HubSpot, Slack, email and Google Sheets.

| Leads table | One lead, explained |
|---|---|
| ![Leads table](docs/screenshots/leads.png) | ![Lead detail](docs/screenshots/lead-detail.png) |

| Analytics | Pipeline board |
|---|---|
| ![Analytics](docs/screenshots/analytics.png) | ![Pipeline board](docs/screenshots/kanban.png) |

<details>
<summary>Everything on the dashboard</summary>

- **KPI overview** with tier distribution and score histograms
- **Buying stage funnel** (Target > Awareness > Consideration > Decision > Purchase)
- **Fit-Engagement matrix** (A1-C3 HubSpot-inspired grid)
- **Lead comparison** view for side-by-side analysis
- **Tri-dimensional score breakdown** (Fit / Engagement / Intent bars)
- **Glass-box explainability** with radar charts and factor attribution
- **Sales feedback loop** (accept/reject/too_high/too_low)
- **Score history** with trend charts per lead
- **Dark/light mode** with localStorage persistence
- **Command palette** (Ctrl+K) for quick navigation
- **Keyboard shortcuts** (g+d=Dashboard, g+l=Leads, g+a=Analytics, etc.)
- **Printable PDF reports** for sharing with stakeholders
- **Data quality dashboard** with enrichment coverage tracking
- **Scoring settings UI** with template application
- **User management** with role-based access (admin/editor/viewer)
- **Audit log** for compliance tracking
- **Kanban pipeline board** with drag-and-drop between stages
- **Pipeline velocity metrics** with conversion rates and win/loss analysis
- **Geographic heatmap** view with country-level breakdowns
- **Integration marketplace** with 12 connector cards
- **Workflow automation builder** with visual trigger/condition/action rules
- **Champion/Challenger A/B testing** with model versioning
- **Account-based scoring (ABM)** view with aggregate account scores
- **Leaderboard & achievement badges** for gamification
- **Import templates** for HubSpot, Salesforce, Apollo, LinkedIn
- **Natural language score explanations** on every lead detail page
- **Webhook event log** for debugging and transparency
- **Lead routing** with automatic queue assignments

</details>

<details>
<summary>All 136 features, by tier</summary>

**Tier 1 - Day-1 MVP Core (15 features)**
| # | Feature | Status |
|---|---------|--------|
| 1 | CSV upload input | Done |
| 2 | Manual trigger run | Done |
| 3 | Domain normalizer | Done |
| 4 | Row-by-row loop | Done |
| 5 | Website fetch | Done |
| 6 | About/messaging extract | Done |
| 7 | Wikidata firmographics | Done |
| 8 | Basic tech detection (28 tools) | Done |
| 9 | Graceful missing-data handling | Done |
| 10 | Rule-based scorer (/60) | Done |
| 11 | Local LLM soft scorer (/40) | Done |
| 12 | JSON parse + validate | Done |
| 13 | Combine + tier (Hot/Warm/Cold) | Done |
| 14 | Excel writer | Done |
| 15 | Tier color-coding | Done |

**Tier 2 - V1 Solid Product (25 features)**
| # | Feature | Status |
|---|---------|--------|
| 16 | Careers-page job-signal scraper | Done |
| 17 | Job-board RSS signals | Done |
| 18 | Social/handle discovery (LinkedIn, X) | Done |
| 19 | Favicon + logo capture | Done |
| 20 | Email pattern guesser | Done |
| 21 | Company description summarizer (LLM) | Done |
| 22 | Industry classifier (LLM) | Done |
| 23 | Employee-range estimator (LLM) | Done |
| 24 | Configurable scoring weights | Done |
| 25 | Multiple ICP profiles (default, enterprise, smb) | Done |
| 26 | Negative/disqualifier rules | Done |
| 27 | Confidence score | Done |
| 28 | Score breakdown per signal | Done |
| 29 | Re-score on demand | Done |
| 30 | De-duplication | Done |
| 31 | Run history log (SQLite) | Done |
| 32 | Summary stats row | Done |
| 33 | Error/skip log | Done |
| 34 | CSV export of results | Done |
| 35 | Slack/email run notification | Done |
| 36 | Rate-limit / polite delays | Done |
| 37 | Retry on transient failure | Done |
| 38 | Caching layer (SQLite) | Done |
| 39 | Input validation | Done |
| 40 | Secrets/config separation (.env) | Done |

**Tier 3 - V2 Differentiation (30 features)**
| # | Feature | Status |
|---|---------|--------|
| 41 | Funding-news detector | Done |
| 42 | Headcount-growth trend | Done |
| 43 | Tech-stack change detection | Done |
| 44 | News sentiment tagging (LLM) | Done |
| 45 | Website-change monitor | Done |
| 46 | Event/webinar mentions | Done |
| 47 | Intent keyword scanner | Done |
| 48 | Cron scheduler | Done |
| 49 | Score-freshness decay | Done |
| 50 | Score-change alerts | Done |
| 51 | Watchlist / saved segments | Done |
| 52 | Incremental enrichment | Done |
| 53 | Webhook trigger | Done |
| 54 | Queue / batch manager | Done |
| 55 | Multi-signal LLM synthesis | Done |
| 56 | Personalized outreach line | Done |
| 57 | Recommended next action | Done |
| 58 | Objection/risk flagging | Done |
| 59 | Persona/role targeting | Done |
| 60 | Competitor-usage detection | Done |
| 61 | Web dashboard (Flask) | Done |
| 62 | Filter/sort by tier & score | Done |
| 63 | Per-company detail view | Done |
| 64 | Visual score breakdown (Chart.js) | Done |
| 65 | Pipeline run dashboard | Done |
| 66 | One-click re-score button | Done |
| 67 | Full audit trail per score | Done |
| 68 | Source attribution | Done |
| 69 | Explainability report export | Done |
| 70 | Bias/quality checks | Done |

**Tier 4 - V3 Full Platform (66 features)**
| # | Feature | Status |
|---|---------|--------|
| 71 | HubSpot CRM push | Done |
| 72 | Apollo provider toggle | Done |
| 73 | Clay provider toggle | Done |
| 74 | Sequencer hand-off | Done |
| 75 | Calendar/booking link inject | Done |
| 76 | Zapier/Make webhook export | Done |
| 77 | Google Sheets two-way sync | Done |
| 78 | Look-alike discovery | Done |
| 79 | Auto-ICP learning | Done |
| 80 | Lead deduping across runs | Done |
| 81 | Account hierarchy mapping (LLM) | Done |
| 82 | Total addressable market sizing | Done |
| 83 | Embeddings-based similarity | Done |
| 84 | Predictive conversion score | Done |
| 85 | Decision-maker finder (LLM) | Done |
| 86 | Contact enrichment | Done |
| 87 | Org-chart inference (LLM) | Done |
| 88 | Email verification (MX check) | Done |
| 89 | Database backend (SQLite, Postgres-ready) | Done |
| 90 | Multi-user auth (admin/editor/viewer) | Done |
| 91 | API endpoint (REST) | Done |
| 92 | Containerized deploy (Docker Compose) | Done |
| 93 | Monitoring & health checks | Done |
| 94 | Cost/usage dashboard | Done |
| 95 | Backup & restore | Done |
| 96 | Public demo mode | Done |
| 97 | Sample dataset + walkthrough | Done |
| 98 | Benchmark/metrics page | Done |
| 99 | Case-study write-up | Done |
| 100 | Architecture decision records | Done |
| 101 | Tri-dimensional scoring (Fit/Engagement/Intent) | Done |
| 102 | Buying stage pipeline (6sense-inspired) | Done |
| 103 | Fit-Engagement matrix (A1-C3 grid) | Done |
| 104 | Sales feedback loop | Done |
| 105 | Scoring model templates | Done |
| 106 | Negative scoring rules | Done |
| 107 | Dark/light mode | Done |
| 108 | Command palette (Ctrl+K) | Done |
| 109 | Keyboard shortcuts | Done |
| 110 | Printable PDF reports | Done |
| 111 | Lead comparison view | Done |
| 112 | Security headers (CSP, HSTS) | Done |
| 113 | OpenAPI/Swagger spec | Done |
| 114 | GitHub Actions CI/CD | Done |
| 115 | API key authentication | Done |
| 116 | Scoring settings UI | Done |
| 117 | Kanban pipeline board | Done |
| 118 | Pipeline velocity metrics | Done |
| 119 | Integration marketplace | Done |
| 120 | Workflow automation builder | Done |
| 121 | Lead nurture triggers | Done |
| 122 | Champion/Challenger A/B testing | Done |
| 123 | Scoring model versioning | Done |
| 124 | Webhook event log | Done |
| 125 | Account-based scoring (ABM) | Done |
| 126 | Leaderboard & gamification | Done |
| 127 | Achievement badges | Done |
| 128 | Geographic heatmap view | Done |
| 129 | Import templates (HubSpot/SF/Apollo) | Done |
| 130 | Custom field mapping | Done |
| 131 | Natural language score explanations | Done |
| 132 | API rate limiting | Done |
| 133 | Lead routing page | Done |
| 134 | GDPR data export/deletion | Done |
| 135 | SLA monitoring | Done |
| 136 | Duplicate detection | Done |

</details>

## Live demo

**[ai-lead-scoring-engine-63rl.onrender.com](https://ai-lead-scoring-engine-63rl.onrender.com)**

Sign in with username `admin` and password `changeme`. The form is already filled in, so just click **Sign In**.

It opens with 40 sample leads, already scored. The sample companies are made up (their `.example` domains are not real websites). The demo runs on a free plan that sleeps when idle, so the first visit can take about a minute to wake. It has no LLM, so it shows rule-based scores, and the LLM notes on the sample leads are written by hand to show what that output looks like.

## Quick start

You need Python 3.10 or newer and Git. Nothing else: no Ollama, no API keys, no database to set up.

```bash
git clone https://github.com/Nikkk2312/ai-lead-scoring-engine.git
cd ai-lead-scoring-engine
python -m venv .venv
```

Turn the virtual environment on:

| System | Command |
|---|---|
| Windows (PowerShell) | `.venv\Scripts\Activate.ps1` |
| Windows (Command Prompt) | `.venv\Scripts\activate.bat` |
| macOS and Linux | `source .venv/bin/activate` |

Then install and start:

```bash
pip install -r requirements.txt
python main.py dashboard
```

Open http://localhost:5000 and sign in with `admin` / `changeme`. On first start the dashboard loads the 40 sample companies, so there is no empty screen.

Notes for a first run:

- On Windows, if `python` is not found, use `py` in its place. `Start-Dashboard.bat` does the last step with a double click.
- On macOS, port 5000 is often taken by AirPlay Receiver. The dashboard tells you when the port is busy. Start it on another port with `DASHBOARD_PORT=5050 python main.py dashboard`.
- Set your own `ADMIN_PASSWORD` in `.env` before you share the address with anyone.

### Score your own leads

A lead list is a CSV file with a header row, a company name column and a domain column:

```csv
company_name,domain
Your Company,yourcompany.com
Another Company,anothercompany.org
```

Extra columns (`hq_country`, `industry`, `founding_year`, `employee_estimate`, `description`) are used when present. Column names from HubSpot, Salesforce, Apollo and LinkedIn exports are recognised too.

```bash
python main.py                              # score the built-in sample file
python main.py score your_leads.csv         # score your own file
python main.py score your_leads.csv --icp enterprise
python main.py score your_leads.csv --fast  # skip the news lookups
```

Or upload the file on the **Import Leads** page of the dashboard. Results land in the dashboard and in `scored_leads.xlsx` and `scored_leads.csv` next to your file. Each real company takes a few seconds, because its website is read and public data is looked up.

<details>
<summary>All commands</summary>

```bash
# Scoring
python main.py                              # Score sample data
python main.py score leads.csv              # Score custom CSV
python main.py score leads.csv --icp smb    # Score with SMB ICP
python main.py score leads.csv --all-icps   # Score against all ICPs
python main.py score leads.csv --fast       # Skip advanced signals/LLM
python main.py seed                         # Load the 40 sample companies
python main.py schedule leads.csv --every 24  # Score now, then again every 24 hours

# Re-scoring
python main.py rescore                      # Re-score all (no re-enrichment)
python main.py rescore --domain brightloop.example  # Re-score one company

# Dashboard
python main.py dashboard                    # Start web UI on port 5000

# Reports & Analysis
python main.py report brightloop.example    # Explainability report
python main.py quality                      # Bias/quality checks
python main.py similar brightloop.example   # Find look-alikes
python main.py tam                          # Estimate TAM
python main.py icp-learn                    # Auto-learn ICP weights
python main.py contacts brightloop.example  # Find decision makers
python main.py case-study brightloop.example  # Generate case study

# Export
python main.py export --csv                 # CSV export
python main.py export --json                # JSON export
python main.py demo                         # Export demo-safe data

# Watchlists
python main.py watchlist                    # List watchlists
python main.py watchlist create "my-list"   # Create watchlist
python main.py watchlist add "my-list" brightloop.example,quillstack.example

# System
python main.py stats                        # Database stats
python main.py backup                       # Backup database
python main.py llm                          # Check whether the local LLM is usable
```

</details>

### Add local LLM reasoning (optional)

Install [Ollama](https://ollama.com/download), then:

```bash
ollama pull llama3.1:8b
python main.py llm        # says whether the engine can reach the model
```

The model is about 4.9 GB and wants around 6 GB of free memory. Once Ollama answers, new leads get the LLM soft score and notes with no other change.

### Other ways to run it

| Option | How |
|---|---|
| Docker | `docker compose up`, then open http://localhost:5000. Add `--profile llm` to also start Ollama. |
| GitHub Codespaces | [Open in Codespaces](https://codespaces.new/Nikkk2312/ai-lead-scoring-engine). It installs everything and opens the dashboard on port 5000. |
| Your own Render copy | [Deploy to Render](https://render.com/deploy?repo=https://github.com/Nikkk2312/ai-lead-scoring-engine) using `render.yaml`. |

## How it works

```mermaid
flowchart LR
    A[CSV file, upload or webhook] --> B[Clean and dedupe domains]
    B --> C[Enrich: website, Wikidata, tech, careers, news]
    C --> D[Score: fit, engagement, intent]
    C -. optional .-> E[Local LLM notes with Ollama]
    E -.-> D
    D --> F[Tier, buying stage, next step]
    F --> G[(SQLite)]
    G --> H[Dashboard, REST API, Excel and CSV]
```

How the score is built:

| Dimension | Weight | Points | What earns points |
|---|---|---|---|
| Fit | 40% | 60 | Geography 12, industry 15, tech signals 12, company age 8, company size 8, website quality 5 |
| Engagement | 35% | 40 | Open roles, depth of the website, social profiles, competitor tools in use |
| Intent | 25% | 30 | Buying words on the site, events, growth signals, funding news, a rich tech stack |

- Each dimension becomes a percentage of its own maximum. The composite is fit x 0.40 + engagement x 0.35 + intent x 0.25.
- With the LLM on, the total is 70% composite plus 30% LLM soft score (0 to 40, scaled to 100). With it off, the total is the composite.
- Tiers: Hot from 70, Warm from 40, Cold below that. Buying stages: Target 0-19, Awareness 20-39, Consideration 40-59, Decision 60-79, Purchase 80-100.
- A blocked industry scores 0. Weights and tier limits can be changed on the Settings page or in `.env`.

### REST API

Start the dashboard, then call these. The full spec is in [openapi.yaml](openapi.yaml) and on the **API** page of the dashboard.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/leads` | All scored leads (filters: `tier`, `stage`, `icp`, `q`, `limit`, `offset`) |
| GET | `/api/leads/<domain>` | Single lead detail |
| POST | `/api/leads/bulk` | Bulk lookup by domains |
| GET | `/api/runs` | Pipeline run history |
| GET | `/api/runs/<id>` | Run details + scores |
| POST | `/api/webhook` | Score new leads |
| GET | `/api/import/status` | Progress of the current scoring job |
| POST | `/api/feedback` | Submit lead feedback |
| POST | `/api/lead/<domain>/stage` | Move a lead to another buying stage |
| GET | `/api/export/csv` | CSV download |
| GET | `/api/health` | Health check |
| GET | `/api/stats` | Database statistics |
| GET | `/api/activity` | Activity feed |
| GET | `/api/demo` | Public demo data |
| GET | `/api/routing-rules` | Lead routing assignments |
| GET | `/api/gdpr/export/<domain>` | GDPR data export |
| POST | `/api/gdpr/delete/<domain>` | GDPR deletion |
| GET | `/api/sla` | SLA monitoring metrics |
| GET | `/api/duplicates` | Duplicate detection |
| POST | `/api/load-sample-data` | Load the 40 sample companies |
| GET | `/api/openapi.yaml` | OpenAPI spec |

Reading is open unless you set an API key. Every POST needs a signed-in admin or editor, or a valid key in the `X-API-Key` header. Rate limits per IP address: 120 reads a minute, 30 writes a minute, and 10 sign-in attempts in a row before a short wait.

### Stack

- **Python 3.10 to 3.12** - Core pipeline
- **Ollama + llama3.1:8b** - Local LLM (scoring, synthesis, classification), optional
- **SQLite** - Persistence, caching, run history
- **Flask** - Web dashboard + REST API
- **Chart.js** - Score visualizations
- **Wikidata API** - Free firmographic enrichment
- **BeautifulSoup** - HTML parsing
- **openpyxl** - Excel output
- **Docker** - Containerized deployment

## Project layout

```
main.py             - CLI orchestrator with subcommands
config.py           - ICP profiles, scoring weights, secrets (.env)
database.py         - SQLite backend (runs, scores, cache, watchlists, contacts, audit)
ingestion.py        - CSV loading, validation, domain normalization, dedup
enrichment.py       - Website fetch, Wikidata, tech detect, careers, social, LLM analysis
scoring.py          - Tri-dimensional scorer, LLM scorer, confidence, tiers, multi-ICP
signals.py          - Funding news, headcount trends, tech changes, intent, events
llm_engine.py       - LLM on/off check, synthesis, outreach, next action, objections, persona
workflows.py        - Workflow rules that run each time a lead is scored
contacts.py         - Decision-maker finder, org chart, email verification
intelligence.py     - Look-alikes, auto-ICP, embeddings, TAM, predictive scoring
integrations.py     - HubSpot, Apollo, Clay, Google Sheets, Zapier/webhook
notifications.py    - Slack webhook, email (SMTP) notifications
scheduler.py        - Interval scheduling, batch manager
output.py           - Excel + CSV export with tier color-coding
reports.py          - Audit trail, source attribution, explainability, quality checks
dashboard.py        - Flask web app, routes and REST API
dashboard_pages.py  - Page templates for the newer dashboard pages
sample_data.py      - The 40 made-up sample companies
sample_leads.csv    - The same 40 companies as a lead file
openapi.yaml        - REST API spec
tests/              - Test suite (pytest)
docs/               - Design notes, benchmarks, screenshots
static/             - Chart.js, served locally
```

More reading: [ADR 001: Local-First Architecture](docs/adr-001-local-first.md), [ADR 002: Hybrid Scoring Model](docs/adr-002-hybrid-scoring.md), [ADR 003: SQLite Default Database](docs/adr-003-sqlite-default.md), [Benchmarks & Metrics](docs/benchmarks.md), [Changelog](CHANGELOG.md), [Contributing](CONTRIBUTING.md).

## Configuration

The engine runs with no configuration. To change something, copy `.env.example` to `.env` and edit it. The ones people reach for first:

| Setting | Default | What it does |
|---|---|---|
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | `admin`, `changeme` | The dashboard login. Change the password before sharing the address. |
| `DASHBOARD_PORT` | `5000` | Port for the dashboard. |
| `DASHBOARD_HOST` | `127.0.0.1` | `127.0.0.1` is this computer only. `0.0.0.0` makes it reachable from the network. |
| `LLM_ENABLED` | `auto` | `auto` uses Ollama when it answers. `off` never calls it. |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | `http://localhost:11434`, `llama3.1:8b` | Where the local LLM runs and which model to use. |
| `DATABASE_URL` | `sqlite:///lead_scorer.db` | Where the SQLite file lives. |
| `API_KEY` | empty | Empty leaves API reads open. Set a long random value to require it. |
| `IMPORT_MAX_LEADS` | `25` | Most leads scored per upload or webhook call. |
| `DEMO_MODE` | `false` | `true` is the guard for a public copy: no user can be added or changed, the API key stays as it is and the sample companies cannot be deleted. |
| `TIER_HOT_MIN`, `TIER_WARM_MIN` | `70`, `40` | Tier limits. |
| `SCORE_FIT_WEIGHT`, `SCORE_ENGAGEMENT_WEIGHT`, `SCORE_INTENT_WEIGHT` | `0.40`, `0.35`, `0.25` | Dimension weights. |

`.env.example` also lists the optional keys for Slack, email, HubSpot, Apollo and Google Sheets. Each of those is skipped with a plain note until its key is set.

### Security

- Security headers (CSP, X-Frame-Options, X-Content-Type-Options, Referrer-Policy; HSTS over HTTPS)
- Session-based auth with role-based access control (admin, editor, viewer)
- Salted password hashes, and rate-limited sign-in
- Optional API key authentication
- Secrets separated via .env file
- Input validation and sanitization, and private network addresses are refused during enrichment.
  The check covers every address a name resolves to and every redirect (three at most), and the
  connection goes to the address that was checked. `ALLOW_PRIVATE_HOSTS=true` turns this off on purpose

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

454 tests, about 25 seconds, no network and no Ollama needed. They cover the scoring formula by hand-calculated examples, every dashboard page and form, every API endpoint against the OpenAPI spec, file imports with good and broken files, sign-in and roles, and the full pipeline with the LLM off. GitHub Actions runs them on Python 3.10, 3.11 and 3.12 for every push and pull request, then scores the sample file from a clean checkout, lints the code and builds the Docker image.

## Limits

- **No LLM means rule-based scores.** The summary, next step and other notes then come from simple rules. LLM quality depends on the local model you run.
- **Public data is patchy.** Sites that block automated reads or are built entirely in JavaScript give thin data. Wikidata knows larger companies best and limits how fast it can be asked. Low-data leads get a lower confidence figure.
- **News is matched by company name.** A short or common name can pick up a headline about a different company with the same name.
- **Tech detection is pattern matching** on the home page code, for 28 known tools.
- **Sample data is made up.** The 40 companies are fictional. On the dashboard their LLM notes are hand-written samples. Scoring the sample file from the command line uses the rules only, so its tier counts differ from the dashboard's.
- **Feedback is recorded, not learned from.** Accept and reject buttons feed the velocity and win/loss numbers. They do not change scores.
- **Some features are code-level only.** Account hierarchy mapping, embedding similarity and the predictive conversion score exist as Python functions in `intelligence.py` and are not on the dashboard yet. The first two need the local LLM.
- **Integrations need your own keys** and were tested here only up to the "not configured" path. The decision-maker finder returns likely roles, not named people, unless you connect a data provider.
- **Built for one team.** SQLite is the only database supported today. The dashboard uses Flask's built-in server, runs one scoring job at a time, and web uploads are capped (bigger lists go through the command line). Put it behind a proper web server before heavy use.
- **The public demo resets** when it restarts, and anyone who signs in shares the same data.

## License

MIT - see [LICENSE](LICENSE)

Personal open-source project.
