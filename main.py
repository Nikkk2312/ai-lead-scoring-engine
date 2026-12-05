"""
AI Lead Scoring Engine - 136-feature build
CLI entry point with subcommands for all operations.

Usage:
    python main.py                              # Score sample_leads.csv (default ICP)
    python main.py score leads.csv              # Score a specific CSV
    python main.py score leads.csv --icp smb    # Score against SMB ICP
    python main.py score leads.csv --all-icps   # Score against all ICPs
    python main.py score leads.csv --fast       # Skip news lookups and the extra LLM notes
    python main.py seed                         # Load the 40 fictional sample companies
    python main.py rescore                      # Re-score all without re-enriching
    python main.py rescore --domain brightloop.example  # Re-score one company
    python main.py dashboard                    # Start web dashboard
    python main.py export --csv                 # Export latest scores to CSV
    python main.py export --json                # Export as JSON
    python main.py report brightloop.example    # Generate explainability report
    python main.py quality                      # Run bias/quality checks
    python main.py watchlist                    # List watchlists
    python main.py watchlist create "hot-leads" # Create a watchlist
    python main.py watchlist add "hot-leads" brightloop.example,quillstack.example
    python main.py similar brightloop.example   # Find look-alike companies
    python main.py tam                          # Estimate TAM
    python main.py icp-learn                    # Auto-learn ICP weights
    python main.py contacts brightloop.example  # Find decision makers
    python main.py schedule leads.csv --every 24  # Score a CSV now, then again every 24 hours
    python main.py backup                       # Backup database
    python main.py stats                        # Show database stats
    python main.py llm                          # Check whether the local LLM is usable
    python main.py demo                         # Export demo-safe data
    python main.py case-study brightloop.example  # Generate case study

Works without Ollama: leads are then scored with the rules only and the
output says that LLM reasoning is off.
"""
import sys
import time
import json
from pathlib import Path

from config import ICPS, OUTPUT_FILE, OUTPUT_CSV, RATE_LIMIT
from database import (
    init_db, create_run, complete_run, upsert_company, save_score,
    log_error, get_latest_scores, get_company, get_all_companies,
    record_score_history, get_db_stats, backup_db, create_watchlist,
    add_to_watchlist, get_watchlists, cleanup_cache,
)
from ingestion import prepare_leads, IngestionError
from enrichment import enrich_lead, is_reserved_domain
from scoring import score_lead, score_lead_multi_icp
from signals import gather_signals, check_score_changes, signal_flags
from llm_engine import run_advanced_llm, llm_status
from output import write_results, export_csv
from reports import (
    generate_explainability_report, check_bias_quality,
    sanitize_for_demo, generate_case_study,
)
from notifications import notify_run_complete, notify_score_change
from workflows import run_rules


def print_llm_status() -> dict:
    """Say once, in plain words, whether LLM reasoning is on."""
    status = llm_status(force=True)
    if status["ok"]:
        print(f"[LLM] On. Using {status['model']} at {status['base_url']}.")
    else:
        print(f"[LLM] Off. {status['reason']}")
        print("[LLM] Scores use the fit, engagement and intent rules only. "
              "Start Ollama to add LLM reasoning (optional).")
    return status


def run_pipeline(csv_path: str = None, icp_name: str = "default", all_icps: bool = False,
                 skip_signals: bool = False, skip_llm_advanced: bool = False,
                 leads: list[dict] = None, write_files: bool = True,
                 source_label: str = None, on_progress=None) -> list[dict]:
    """
    Execute the full lead scoring pipeline end-to-end.

    Pass csv_path to read a file, or leads to score a ready list (the Import
    page and the webhook do this). on_progress(done, total, lead_name) is
    called after each lead.
    """
    start = time.time()
    init_db()
    cleanup_cache()

    print("=" * 60)
    print("  AI Lead Scoring Engine")
    print("=" * 60)

    if icp_name not in ICPS:
        raise IngestionError(f"Unknown ICP '{icp_name}'. Choose one of: {', '.join(ICPS)}")

    # Ingest
    if leads is None:
        leads = prepare_leads(csv_path)
    if not leads:
        print("[ERROR] No valid leads found.")
        return []

    print_llm_status()

    # Create run record
    run_id = create_run(icp_name=icp_name, total_leads=len(leads),
                        source_file=source_label or csv_path or "")
    print(f"[RUN] #{run_id} started with {len(leads)} leads (ICP: {icp_name})")

    scored = []
    errors = 0
    score_changes = []
    total = len(leads)

    for i, lead in enumerate(leads, 1):
        print(f"\n[{i}/{total}] Processing: {lead['company_name']} ({lead['domain']})")

        try:
            # The row as it was before this run, for the change checks (Features 42, 43, 45)
            previous = get_company(lead["domain"])

            # Enrichment (Features 5-9, 16-23)
            enriched = enrich_lead(lead)

            # Advanced signals (Tier 3). Text signals always run; news lookups
            # are skipped with --fast and for sample domains.
            use_network = not skip_signals and not is_reserved_domain(lead["domain"])
            if use_network:
                print(f"  [SIGNALS] Gathering: {lead['company_name']}")
            signals = gather_signals(enriched, previous=previous, network=use_network)
            enriched["event_mentions"] = signals.get("events", [])
            enriched["intent_signals"] = signals.get("intent_keywords", [])
            flags = signal_flags(signals)
            # A built-in sample company carries its timing signals in its snapshot.
            for key, value in (enriched.pop("sample_signal_flags", None) or {}).items():
                flags.setdefault(key, value)
            enriched["signal_flags"] = flags

            # Save to DB (after the signals, so a later rescore sees the same inputs)
            company_id = upsert_company(enriched)

            # Scoring (Features 10-13, 25-29)
            if all_icps:
                results = score_lead_multi_icp(enriched)
                for result in results:
                    _process_score(result, company_id, run_id, enriched, signals,
                                   skip_llm_advanced, score_changes)
                    scored.append(result)
            else:
                result = score_lead(enriched, icp_name)
                _process_score(result, company_id, run_id, enriched, signals,
                               skip_llm_advanced, score_changes)
                scored.append(result)

            tier = scored[-1]["tier"]
            score = scored[-1]["total_score"]
            conf = scored[-1].get("confidence", 0)
            print(f"  [RESULT] {lead['company_name']}: {score}/100 ({tier}) [conf: {conf:.0%}]")

            # Rate limiting between companies (not needed when nothing was fetched)
            if i < total and not is_reserved_domain(lead["domain"]):
                time.sleep(RATE_LIMIT["delay_between_companies"])

        except Exception as e:
            errors += 1
            print(f"  [ERROR] {lead['company_name']}: {e}")
            log_error(run_id, lead["company_name"], lead["domain"], "pipeline", str(e))
            scored.append({
                **lead,
                "total_score": 0, "tier": "Cold", "rule_score": 0, "soft_score": 0,
                "confidence": 0, "reasoning": f"Error: {e}", "key_signal": "Processing failed",
                "rule_breakdown": {}, "icp_name": icp_name,
            })

        if on_progress:
            try:
                on_progress(i, total, lead["company_name"])
            except Exception:
                pass

    # Complete run
    hot = sum(1 for s in scored if s.get("tier") == "Hot")
    warm = sum(1 for s in scored if s.get("tier") == "Warm")
    cold = sum(1 for s in scored if s.get("tier") == "Cold")
    complete_run(run_id, hot, warm, cold, errors)

    # Output
    xlsx_path = csv_path_out = None
    if write_files:
        output_dir = Path(csv_path).resolve().parent if csv_path else Path.cwd()
        xlsx_path = write_results(scored, str(output_dir / OUTPUT_FILE))
        csv_path_out = export_csv(scored, str(output_dir / OUTPUT_CSV))

    elapsed = time.time() - start

    # Notifications (Feature 35)
    new_hot = [s for s in scored if s.get("tier") == "Hot"]
    notify_run_complete({
        "run_id": run_id, "total": len(scored), "hot": hot, "warm": warm,
        "cold": cold, "errors": errors, "duration": f"{elapsed:.1f}s", "new_hot": new_hot,
    })

    # Score change alerts (Feature 50)
    if score_changes:
        notify_score_change(score_changes)

    # Quality check summary
    quality = check_bias_quality(scored)

    print(f"\n{'=' * 60}")
    print(f"  Pipeline complete! Run #{run_id}")
    print(f"  {len(scored)} leads scored in {elapsed:.1f}s")
    print(f"  Hot: {hot}  |  Warm: {warm}  |  Cold: {cold}  |  Errors: {errors}")
    print(f"  Data quality: {quality['quality_score']}")
    if not llm_status()["ok"]:
        print("  LLM reasoning: off (rule-based scores only)")
    if xlsx_path:
        print(f"  Excel: {Path(xlsx_path).as_uri()}")
        print(f"  CSV:   {Path(csv_path_out).as_uri()}")
    if any(is_reserved_domain(s.get("domain", "")) for s in scored):
        print("  Note: .example domains are made-up sample companies with no real website.")
        print("        The built-in ones were scored from a saved snapshot, nothing was fetched.")
        print("        Put real domains in a CSV to see live enrichment.")
    print("  Dashboard: python main.py dashboard")
    print("=" * 60)

    return scored


def _process_score(result, company_id, run_id, enriched, signals, skip_llm_advanced, score_changes):
    """Save score, run advanced LLM, check for changes."""
    icp_name = result.get("icp_name", "default")

    # Advanced LLM (Features 55-59) - only for Hot/Warm
    if not skip_llm_advanced and result.get("tier") in ("Hot", "Warm"):
        advanced = run_advanced_llm(result, signals)
        result.update(advanced)

    # Audit trail (Feature 67)
    result["sources"] = enriched.get("sources", {})

    # Save score to DB
    save_score(company_id, run_id, result)

    # Check for tier changes against the previous run (Feature 50), then record this one
    changes = check_score_changes(result["domain"], result["total_score"], result["tier"])
    for fired in run_rules(result):
        print(f"  [WORKFLOW] {fired['rule']}: {fired['status']}. {fired['note']}")
    record_score_history(result["domain"], result["total_score"], result["tier"], icp_name, result)
    if changes.get("became_hot"):
        score_changes.append({
            **changes, "company_name": result["company_name"],
            "domain": result["domain"], "score": result["total_score"],
        })


def cmd_rescore(domain: str = None, icp_name: str = "default"):
    """Feature 29: Re-score without re-enriching."""
    init_db()
    if icp_name not in ICPS:
        print(f"[ERROR] Unknown ICP '{icp_name}'. Choose one of: {', '.join(ICPS)}")
        return
    print_llm_status()
    # The data is not fetched again, so each lead keeps the sources recorded when it was enriched.
    recorded = {s["domain"]: s.get("sources") or {} for s in get_latest_scores(None)}

    if domain:
        company = get_company(domain)
        if not company:
            print(f"[ERROR] Company not found: {domain}. Score it first.")
            return
        print(f"Re-scoring: {company['company_name']}")
        result = score_lead(company, icp_name, verbose=False)
        result["sources"] = recorded.get(domain, {})
        company_id = company["id"]
        run_id = create_run(icp_name, 1, "rescore")
        save_score(company_id, run_id, result)
        record_score_history(domain, result["total_score"], result["tier"], icp_name, result)
        complete_run(run_id, int(result["tier"] == "Hot"), int(result["tier"] == "Warm"),
                     int(result["tier"] == "Cold"), 0)
        print(f"  Result: {result['total_score']}/100 ({result['tier']})")
    else:
        companies = get_all_companies()
        if not companies:
            print("Nothing to re-score yet. Score a CSV first, or run: python main.py seed")
            return
        print(f"Re-scoring {len(companies)} companies...")
        run_id = create_run(icp_name, len(companies), "rescore-all")
        hot = warm = cold = 0
        for c in companies:
            result = score_lead(c, icp_name, verbose=False)
            result["sources"] = recorded.get(c["domain"], {})
            save_score(c["id"], run_id, result)
            record_score_history(c["domain"], result["total_score"], result["tier"], icp_name, result)
            if result["tier"] == "Hot":
                hot += 1
            elif result["tier"] == "Warm":
                warm += 1
            else:
                cold += 1
            print(f"  {c['company_name']}: {result['total_score']}/100 ({result['tier']})")
        complete_run(run_id, hot, warm, cold, 0)
        print(f"\nDone. Hot: {hot} | Warm: {warm} | Cold: {cold}")


def cmd_schedule(csv_path: str, every_hours: float = 24.0, icp_name: str = "default",
                 max_runs: int = None, poll_seconds: float = 30.0) -> int:
    """
    Feature 48: score a lead file now and then again on a fixed interval, until Ctrl+C.

    max_runs stops after that many runs (used by the tests). Returns the number of runs done.
    """
    from scheduler import CronScheduler
    if not Path(csv_path).is_file():
        print(f"[ERROR] File not found: {csv_path}")
        return 0
    if icp_name not in ICPS:
        print(f"[ERROR] Unknown ICP '{icp_name}'. Choose one of: {', '.join(ICPS)}")
        return 0
    if every_hours <= 0:
        print("[ERROR] --every needs a number of hours above zero, for example --every 24")
        return 0

    runs = {"done": 0}

    def one_run():
        run_pipeline(csv_path, icp_name)
        runs["done"] += 1

    jobs = CronScheduler(poll_seconds=poll_seconds)
    jobs.add_schedule("score " + Path(csv_path).name, every_hours, one_run)
    print(f"[SCHEDULER] Scoring {csv_path} now and then every {every_hours:g} hours. Press Ctrl+C to stop.")
    jobs.start()
    try:
        while max_runs is None or runs["done"] < max_runs:
            time.sleep(min(poll_seconds, 1.0))
    except KeyboardInterrupt:
        pass
    jobs.stop()
    return runs["done"]


def main():
    args = sys.argv[1:]

    # "python main.py leads.csv" works the same as "python main.py score leads.csv"
    if args and args[0].lower().endswith((".csv", ".tsv", ".txt")):
        args = ["score"] + args

    if not args or args[0] in ("score", "--icp", "--all-icps", "--fast"):
        # Default: run the scoring pipeline
        csv_path = args[1] if len(args) > 1 and args[0] == "score" and not args[1].startswith("--") else str(Path(__file__).parent / "sample_leads.csv")
        icp_name = "default"
        all_icps = False
        skip_signals = False
        skip_llm_adv = False

        for i, arg in enumerate(args):
            if arg == "--icp" and i + 1 < len(args):
                icp_name = args[i + 1]
            elif arg == "--all-icps":
                all_icps = True
            elif arg == "--fast":
                skip_signals = True
                skip_llm_adv = True

        if icp_name not in ICPS:
            print(f"[ERROR] Unknown ICP '{icp_name}'. Choose one of: {', '.join(ICPS)}")
            sys.exit(1)
        try:
            run_pipeline(csv_path, icp_name, all_icps, skip_signals, skip_llm_adv)
        except IngestionError as e:
            print(f"[ERROR] {e}")
            print("        A lead list is a CSV with a header row and two columns, for example:")
            print("        company_name,domain")
            print("        Your Company,yourcompany.com")
            sys.exit(1)

    elif args[0] == "seed":
        from sample_data import seed_sample_data
        init_db()
        count = seed_sample_data()
        print(f"Loaded {count} fictional sample companies. Start the dashboard with: python main.py dashboard")

    elif args[0] == "llm":
        status = print_llm_status()
        sys.exit(0 if status["ok"] else 1)

    elif args[0] == "rescore":
        domain = None
        icp_name = "default"
        for i, arg in enumerate(args):
            if arg == "--domain" and i + 1 < len(args):
                domain = args[i + 1]
            if arg == "--icp" and i + 1 < len(args):
                icp_name = args[i + 1]
        cmd_rescore(domain, icp_name)

    elif args[0] == "dashboard":
        from dashboard import run_dashboard
        run_dashboard()

    elif args[0] == "export":
        init_db()
        scores = get_latest_scores()
        if "--json" in args:
            from integrations import export_leads_json
            out = export_leads_json(scores)
            path = Path.cwd() / "scored_leads.json"
            path.write_text(out, encoding="utf-8")
            print(f"[EXPORT] JSON: {path.resolve().as_uri()} ({len(scores)} leads)")
        else:
            export_csv(scores)
        if not scores:
            print("[EXPORT] There are no scored leads yet, so the file is empty. "
                  "Score a CSV first, or run: python main.py seed")

    elif args[0] == "report":
        init_db()
        domain = args[1] if len(args) > 1 else None
        if not domain:
            print("Usage: python main.py report <domain>")
            return
        scores = get_latest_scores()
        score = next((s for s in scores if s.get("domain") == domain), None)
        if not score:
            print(f"No scores found for {domain}")
            return
        report = generate_explainability_report(score)
        path = Path.cwd() / f"report_{domain.replace('.', '_')}.txt"
        path.write_text(report, encoding="utf-8")
        print(report)
        print(f"\nSaved to: {path.resolve().as_uri()}")

    elif args[0] == "quality":
        init_db()
        scores = get_latest_scores()
        quality = check_bias_quality(scores)
        print(json.dumps(quality, indent=2))

    elif args[0] == "watchlist":
        init_db()
        if len(args) < 2:
            watchlists = get_watchlists()
            if not watchlists:
                print('No watchlists yet. Create one with: python main.py watchlist create "hot-leads"')
            for wl in watchlists:
                print(f"  {wl['name']}: {len(wl['domains'])} domains")
                for d in wl["domains"]:
                    print(f"    - {d}")
            return
        if args[1] == "create" and len(args) > 2:
            name = args[2]
            desc = args[3] if len(args) > 3 else ""
            if create_watchlist(name, desc) is None:
                print(f"A watchlist named '{name}' already exists.")
            else:
                print(f"Created watchlist: {name}")
        elif args[1] == "add" and len(args) > 3:
            name = args[2]
            domains = [d.strip() for d in args[3].split(",") if d.strip()]
            if add_to_watchlist(name, domains):
                print(f"Added {len(domains)} domains to {name}")
            else:
                print(f"No watchlist named '{name}'. Create it first: python main.py watchlist create \"{name}\"")
        else:
            print('Usage: python main.py watchlist [create "name" | add "name" domain1,domain2]')

    elif args[0] == "similar":
        init_db()
        domain = args[1] if len(args) > 1 else None
        if not domain:
            print("Usage: python main.py similar <domain>")
            return
        from intelligence import find_look_alikes
        results = find_look_alikes(domain)
        if results:
            print(f"\nCompanies similar to {domain}:")
            for r in results:
                print(f"  {r['company_name']} ({r['domain']}) - similarity: {r['similarity_score']}")
                if r.get("shared_tech"):
                    print(f"    Shared tech: {', '.join(r['shared_tech'])}")
        else:
            print("No similar companies found. Score more leads first.")

    elif args[0] == "tam":
        init_db()
        from intelligence import estimate_tam
        icp_name = args[1] if len(args) > 1 else "default"
        result = estimate_tam(icp_name)
        print(json.dumps(result, indent=2))

    elif args[0] == "icp-learn":
        init_db()
        from intelligence import auto_learn_icp
        icp_name = args[1] if len(args) > 1 else "default"
        result = auto_learn_icp(icp_name)
        print(json.dumps(result, indent=2))

    elif args[0] == "contacts":
        init_db()
        domain = args[1] if len(args) > 1 else None
        if not domain:
            print("Usage: python main.py contacts <domain>")
            return
        company = get_company(domain)
        if not company:
            print(f"Company not found: {domain}. Score it first.")
            return
        from contacts import find_decision_makers, infer_org_chart
        print(f"\nDecision makers for {company['company_name']}:")
        makers = find_decision_makers(
            company["company_name"],
            company.get("industry_classified") or company.get("industry") or "",
            company.get("employee_estimate") or "",
        )
        for m in makers:
            print(f"  {m['title']} ({m['role_category']})")

        print("\nOrg chart:")
        org = infer_org_chart(
            company["company_name"],
            company.get("industry_classified") or "",
            company.get("employee_estimate") or "",
        )
        print(json.dumps(org, indent=2))

    elif args[0] == "sheets":
        init_db()
        from integrations import sync_to_sheets, read_from_sheets
        if len(args) > 1 and args[1] == "read":
            leads = read_from_sheets()
            print(f"Read {len(leads)} leads from Google Sheets")
            for lead in leads[:5]:
                print(f"  {lead.get('company_name')} ({lead.get('domain')}): {lead.get('total_score')}")
        else:
            scores = get_latest_scores()
            if not scores:
                print("No scores to sync. Run scoring first.")
                return
            result = sync_to_sheets(scores)
            print(json.dumps(result, indent=2))

    elif args[0] == "setup-sheets":
        from integrations import setup_sheets
        result = setup_sheets()
        print(json.dumps(result, indent=2))

    elif args[0] == "schedule":
        if len(args) < 2 or args[1].startswith("--"):
            print("Usage: python main.py schedule <leads.csv> [--every HOURS] [--icp NAME]")
            sys.exit(1)
        every, icp_name = 24.0, "default"
        for i, arg in enumerate(args):
            if arg == "--every" and i + 1 < len(args):
                try:
                    every = float(args[i + 1])
                except ValueError:
                    print("[ERROR] --every needs a number of hours, for example --every 24")
                    sys.exit(1)
            if arg == "--icp" and i + 1 < len(args):
                icp_name = args[i + 1]
        init_db()
        if cmd_schedule(args[1], every, icp_name) == 0:
            sys.exit(1)

    elif args[0] == "backup":
        init_db()
        path = backup_db()
        print(f"Backup saved to: {path}")

    elif args[0] == "stats":
        init_db()
        stats = get_db_stats()
        print(json.dumps(stats, indent=2))

    elif args[0] == "demo":
        init_db()
        scores = get_latest_scores()
        demo = sanitize_for_demo(scores)
        path = Path.cwd() / "demo_data.json"
        path.write_text(json.dumps(demo, indent=2), encoding="utf-8")
        print(f"Demo data exported to: {path.resolve().as_uri()} ({len(demo)} leads)")

    elif args[0] == "case-study":
        init_db()
        domain = args[1] if len(args) > 1 else None
        if not domain:
            print("Usage: python main.py case-study <domain>")
            return
        scores = get_latest_scores()
        score = next((s for s in scores if s.get("domain") == domain), None)
        if not score:
            print(f"No scores found for {domain}")
            return
        study = generate_case_study(score)
        path = Path(__file__).parent / f"docs/case_study_{domain.replace('.', '_')}.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text(study, encoding="utf-8")
        print(study)
        print(f"\nSaved to: {path.resolve().as_uri()}")

    elif args[0] in ("help", "--help", "-h"):
        print(__doc__)

    else:
        print(f"Unknown command: {args[0]}\n")
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
