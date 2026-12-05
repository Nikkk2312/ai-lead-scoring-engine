# Changelog

All notable changes to this project will be documented in this file.

## [3.1.0] - 2026-12-06

A correctness and usability release. Every page, form, command and API endpoint was walked
end to end, and each fault found got a fix and a regression test.

### Fixed
- Every page: a syntax error in the search box script stopped all page scripts, so the theme
  button, Ctrl+K search, bell, Load Sample Data, feedback buttons and Compare did nothing
- Chart data written into pages could be closed early by a company name holding `</script>`
  (Compare, Analytics, Geography). It is now escaped
- Scores were capped at 70 when the LLM was off. The total now uses the three dimensions alone
- Scoring without Ollama waited on timeouts for every lead. The LLM check now takes about a second
- Data quality always said "poor". Recent Activity rows were blank and the bell showed "undefined"
- Settings were saved but not shown or used. Saved weights and tier limits now re-tier stored leads
- Velocity numbers were random on each load. They now come from the stored data and feedback
- Import page upload did nothing. It now scores the file in the background and shows progress
- `/api/webhook` did nothing, `/api/feedback` accepted anything, `/api/gdpr/delete` only logged.
  All POST endpoints now need a signed-in admin or editor, or an API key
- Funding, news and job signals never fired. They now read news headlines, and a funding flag
  needs a round or an amount and the company as the one raising it
- Wikidata lookups downloaded whole entity files (about 12 seconds a lead). Now three small calls,
  and a rate-limit answer pauses the lookups with a plain note
- Industry matched by substring, website text decoded wrongly, rescore changed scores with no
  data change, a disqualified lead crashed its page, `watchlist create` twice gave a traceback
- Reports and case studies named sources that were not used (Wikidata, Ollama) for sample
  companies and after a rescore. They now cite only the steps that ran
- A second dashboard on a busy port started with no error on Windows. It now stops with a plain message
- Changing `ADMIN_PASSWORD` in `.env` after the first run had no effect
- Security: a website in a lead list could redirect the server to a private or cloud metadata
  address, because only the first address was checked. Redirects are now followed by hand, three
  at most, every hop and every resolved address is checked, the connection goes to the address
  that was checked, and a response is cut at 2 MB
- Security: on the public demo a visitor could add users or change another user's password.
  With `DEMO_MODE` on, every change on the Users page is now refused by the server
- CI never ran: the workflow watched `main`, the branch is `master`

### Changed
- Sample data is now 40 made-up companies on `.example` domains, scored by the real rules.
  The sample file scores end to end with no network
- Tests moved to pytest: 454 tests with a temporary database, no network and no LLM
- The dashboard listens on this computer only by default. Set `DASHBOARD_HOST=0.0.0.0` to open it up
- The login page shows the demo login only while it still works
- Passwords are hashed with scrypt. Older hashes still sign in
- The leads table is filtered, sorted and paged on the server (25 a page)
- OpenAPI spec rewritten to match the 21 endpoints, with a test that compares the two

### Added
- `python main.py schedule leads.csv --every 24` to score a file on an interval
- `python main.py llm` to check the local LLM, and `python main.py leads.csv` as a short form
- `DEMO_MODE`, `LLM_ENABLED`, `API_KEY`, `IMPORT_MAX_LEADS`, `DASHBOARD_HOST`, `ALLOW_PRIVATE_HOSTS` settings
- Delete and export buttons on the lead page, sample CSV download on the Import page
- Screenshots in `docs/screenshots`

## [3.0.0] - 2024-12-01

### Added
- Tri-dimensional scoring (Fit / Engagement / Intent) with configurable weights
- Buying stage pipeline (Target > Awareness > Consideration > Decision > Purchase)
- Fit-Engagement matrix (A1-C3 HubSpot-inspired grid)
- Sales feedback loop with accept/reject/too_high/too_low
- Score decay with linear and exponential modes
- Scoring model templates (Enterprise ABM, Outbound SDR, PLG Inbound, Balanced)
- Negative scoring rules for competitor domains, unsubscribes
- Command palette (Ctrl+K) for quick navigation
- Dark/light mode with localStorage persistence
- CSV export from dashboard
- Activity feed API
- Enrichment coverage tracking on Data Quality page
- Security headers middleware (CSP, HSTS, X-Frame-Options)
- OpenAPI/Swagger specification
- GitHub Actions CI/CD pipeline
- Docker health checks

### Changed
- Dashboard fully rebuilt with glass-box explainability
- Score breakdown now shows tri-dimensional bars
- Lead detail pages include feedback buttons and score history
- Analytics page adds confidence distribution chart

## [2.0.0] - 2024-11-15

### Added
- Tier 3 features: Advanced signals (funding, headcount, tech changes)
- Tier 4 features: HubSpot CRM push, Apollo integration, Google Sheets sync
- Web dashboard with Flask + Chart.js
- Pipeline run history and audit trail
- Watchlists, cron scheduling, webhooks
- Look-alike discovery, TAM estimation, auto-ICP learning
- Contact enrichment, decision-maker finder, org-chart inference
- Case study generator, architecture decision records

## [1.0.0] - 2024-11-01

### Added
- Initial release with 40 core features
- CSV input, domain normalization, website fetch
- Wikidata enrichment, tech detection, careers scraping
- Rule-based scorer (/60) + LLM soft scorer (/40)
- Hot/Warm/Cold tier classification
- Excel + CSV output with color coding
- Multiple ICP profiles (default, enterprise, SMB)
- Slack/email notifications
- SQLite persistence with caching
