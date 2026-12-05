# Contributing to AI Lead Scoring Engine

## Development Setup

```bash
git clone https://github.com/Nikkk2312/ai-lead-scoring-engine.git
cd ai-lead-scoring-engine
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS and Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
```

Ollama is optional. Without it the engine scores leads with the rules only.
To work on the LLM parts, install Ollama and run `ollama pull llama3.1:8b`.

## Running Tests

```bash
python -m pytest
```

The tests use a temporary database, turn the LLM off and never use the network,
so they are safe to run next to a real `lead_scorer.db`.

The lint check that CI runs:

```bash
pip install ruff
ruff check --select=E,F,W --ignore=E501,E722,F841,W605 .
```

## Project Structure

```
main.py             - CLI orchestrator
config.py           - ICP profiles, weights, secrets
database.py         - SQLite backend
ingestion.py        - CSV loading, validation
enrichment.py       - Data enrichment pipeline
scoring.py          - Rule + LLM scoring engine
signals.py          - Advanced signal detection
llm_engine.py       - LLM on/off check, synthesis and outreach
workflows.py        - Workflow rules
contacts.py         - Decision-maker finder
intelligence.py     - Look-alikes, TAM, predictive scoring
integrations.py     - CRM and webhook integrations
notifications.py    - Slack/email notifications
scheduler.py        - Interval scheduling, batches
output.py           - Excel/CSV export
reports.py          - Explainability reports
dashboard.py        - Flask web dashboard and REST API
dashboard_pages.py  - Page templates
sample_data.py      - The 40 made-up sample companies
tests/              - Test suite (pytest)
```

## Code Style

- Python 3.10+ with type hints where helpful
- Follow existing patterns in the codebase
- Keep functions focused and under 50 lines where possible
- Use descriptive variable names
- Sample and test data must be made up. Use `.example` domains, never real companies or people.

## Pull Request Process

1. Fork the repo and create a feature branch
2. Make your changes with clear commit messages
3. Add tests if introducing new functionality, and a regression test with every bug fix
4. Ensure `python -m pytest` and the lint check pass
5. If you add or change an API endpoint, update `openapi.yaml` (a test compares the two)
6. Submit a PR with a description of what changed and why

## Reporting Issues

Open an issue with:
- Steps to reproduce
- Expected vs actual behavior
- Python version and OS
