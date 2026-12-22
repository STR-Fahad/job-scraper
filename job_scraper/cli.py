import argparse
import json
import logging
import sqlite3
import sys
from pathlib import Path

import httpx
from pydantic import ValidationError

from . import feedback as fit_feedback
from . import overrides as blocker_overrides
from .backups import DEFAULT_KEEP_DAYS, DEFAULT_KEEP_NEWEST
from .backups import prune as prune_backups
from .backups import render as render_backups
from .collectors import COLLECTORS
from .config import load_settings
from .discovery import discover
from .duplicates import examples as duplicate_examples
from .duplicates import find_links as find_duplicate_links
from .duplicates import link_duplicates
from .http import CollectionError, HttpClient
from .judge import JudgmentError, export_packet, import_judgment
from .judgecloud import export_batch, import_verdicts
from .judgecloud import render_import as render_cloud_import
from .judgeplan import write_plan
from .linkcheck import bundle_tool, check_links, export_links, import_results, render_import
from .linkcheck import render as render_link_check
from .matching import (
    approve_profile,
    candidates,
    export_profile,
    import_profile,
    latest_profile,
)
from .processing import CATEGORIES, inspect_results, process_jobs
from .ranking import explain, render_explain, render_queue, render_rank, render_reviews
from .ranking import queue as rank_queue
from .ranking import rank as rank_jobs
from .registry import approve_board, effective_sources, set_enabled
from .reviews import STATUSES as REVIEW_STATUSES
from .reviews import add_review
from .reviews import history as review_history
from .runner import collect
from .storage import Store


def positive_int(value):
    parsed = int(value)
    if not 1 <= parsed <= 10000:
        raise argparse.ArgumentTypeError("must be between 1 and 10000")
    return parsed


def score_value(value):
    parsed = int(value)
    if not 0 <= parsed <= 100:
        raise argparse.ArgumentTypeError("must be between 0 and 100")
    return parsed


def main(argv=None):
    parser = argparse.ArgumentParser(description="Collect public job APIs into SQLite")
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("collect")
    choice = command.add_mutually_exclusive_group(required=True)
    choice.add_argument("--source", choices=sorted(COLLECTORS))
    choice.add_argument("--all", action="store_true", help="Run all enabled registry entries")
    command.add_argument("--board", help="Limit to one configured employer board")
    command.add_argument("--config", type=Path, default=Path("config.toml"))
    command.add_argument("--max-pages", type=positive_int)
    command.add_argument("--json", action="store_true", help="Print machine-readable statistics")
    discovery = sub.add_parser(
        "discover", help="Verify boards from a supplied ATS or permitted careers URL"
    )
    discovery.add_argument("--url", required=True)
    discovery.add_argument("--company", required=True)
    discovery.add_argument("--allow-careers-fetch", action="store_true")
    discovery.add_argument("--approve-verified", action="store_true")
    sources = sub.add_parser("sources", help="Inspect and manage registry entries")
    sources.add_argument("action", choices=["list", "enable", "disable", "approve"])
    sources.add_argument("--source", choices=sorted(COLLECTORS))
    sources.add_argument("--board", default="")
    sources.add_argument("--region", choices=["global", "eu"], default="global")
    jobs = sub.add_parser("jobs", help="List active, listed jobs; history is opt-in")
    jobs.add_argument("--include-history", action="store_true")
    migration = sub.add_parser("migrate", help="Back up and safely migrate the configured database")
    processing = sub.add_parser(
        "process", help="Classify stored jobs for a Pakistan-based 0–4-year profile"
    )
    duplicates = sub.add_parser(
        "duplicates",
        help="Find the same job listed by different sources (dry run unless --apply; "
        "`process` already applies it)",
    )
    duplicates.add_argument("--apply", action="store_true")
    duplicates.add_argument("--show", type=int, default=15, help="examples to print")
    results = sub.add_parser(
        "results", help="Filter classifications with evidence; stale results stay unverified"
    )
    results.add_argument("--status", choices=["ELIGIBLE", "INELIGIBLE", "UNVERIFIED"])
    results.add_argument("--category", choices=list(CATEGORIES))
    results.add_argument("--job-id", type=int)
    results.add_argument("--include-history", action="store_true")
    profile = sub.add_parser("profile", help="Import and review a local PDF CV")
    profile.add_argument("action", choices=["import", "preview", "export", "approve"])
    profile.add_argument("--file", type=Path, help="PDF for import; reviewed JSON for approve")
    profile.add_argument("--output", type=Path, default=Path("data/candidate-profile-review.json"))
    matching = sub.add_parser("match", help="Candidate jobs and session judgments")
    matching.add_argument(
        "action",
        choices=["candidates", "judge-export", "judge-import"],
    )
    matching.add_argument("--file", type=Path, help="judge-import: the verdict JSON to validate")
    matching.add_argument("--output", type=Path, help="judge-export: packet path")
    matching.add_argument(
        "--no-profile",
        action="store_true",
        help="judge-export: leave the CV out of the packet (written once to a profile file)",
    )
    matching.add_argument(
        "--carry-over",
        action="store_true",
        help="judge-import: accept a verdict made under an earlier approved profile and label it",
    )
    matching.add_argument("--limit", type=positive_int)
    matching.add_argument("--job-id", type=int)
    matching.add_argument("--include-history", action="store_true")
    tailored = sub.add_parser("cv", help="Tailored CVs: export jobs, import, render, prompt")
    tailored.add_argument("action", choices=["export", "import", "render", "prompt"])
    tailored.add_argument("--file", type=Path, help="render: the cv-v1 JSON to check and typeset")
    tailored.add_argument(
        "--repo",
        type=Path,
        default=Path("work/judging-repo"),
        help="export/import: the exchange folder (the judging repo, or a local folder)",
    )
    tailored.add_argument("--jobs", default="", help="export: comma-separated job ids")
    tailored.add_argument(
        "--include-review", action="store_true", help="export: also To review jobs"
    )
    tailored.add_argument("--limit", type=positive_int, help="export: at most N (default: all)")
    tailored.add_argument("--apply", action="store_true", help="import: render accepted CVs")
    ranking = sub.add_parser("rank", help="Rank current assessments locally; no API requests")
    ranking.add_argument("action", choices=["list", "explain", "queue"])
    ranking.add_argument("--job-id", type=int)
    ranking.add_argument("--eligibility", choices=["ELIGIBLE", "UNVERIFIED"])
    ranking.add_argument("--confidence", choices=["high", "medium", "low"])
    ranking.add_argument(
        "--final",
        choices=["ELIGIBLE", "INELIGIBLE", "UNVERIFIED"],
        help="Filter by the final Module 3 suitability decision",
    )
    ranking.add_argument("--min-score", type=score_value)
    ranking.add_argument("--source", choices=sorted(COLLECTORS))
    ranking.add_argument("--assessment-status", choices=["stale", "missing"])
    shown = ranking.add_mutually_exclusive_group()
    shown.add_argument(
        "--hide-restricted", action="store_true", help="Omit the manually restricted section"
    )
    shown.add_argument(
        "--only-restricted", action="store_true", help="Show only manually restricted jobs"
    )
    ranking.add_argument("--include-history", action="store_true")
    ranking.add_argument("--limit", type=positive_int)
    ranking.add_argument("--model", help="Only count assessments made with this model")
    ranking.add_argument("--json", action="store_true", help="Print machine-readable output")
    override = sub.add_parser(
        "override",
        help="Propose, approve or reject lifting one hard blocker for one job (never automatic)",
    )
    override.add_argument("action", choices=["propose", "approve", "reject", "list"])
    override.add_argument("--job-id", type=int)
    override.add_argument("--override-id", type=int)
    override.add_argument("--blocker", choices=list(blocker_overrides.BLOCKERS))
    override.add_argument("--quote", help="A line copied verbatim from the job text")
    override.add_argument("--reason", help="Why the blocker is a misreading of the posting")
    override.add_argument(
        "--proposed-by", choices=list(blocker_overrides.PROPOSERS), default="user"
    )
    override.add_argument("--note", help="approve/reject: your note")
    override.add_argument("--json", action="store_true", help="Print machine-readable output")
    feedback_cmd = sub.add_parser(
        "feedback",
        help="Your Good fit / Not for me answers compared with the tool's tags (calibration)",
    )
    feedback_cmd.add_argument("action", choices=["report", "list"])
    feedback_cmd.add_argument("--job-id", type=int)
    feedback_cmd.add_argument("--json", action="store_true", help="Print machine-readable output")
    dash = sub.add_parser(
        "dashboard",
        help="Run the local dashboard (127.0.0.1 only). On start it syncs "
        "dead-link checks in the background unless --no-sync",
    )
    dash.add_argument("--host", default="127.0.0.1", help="loopback address only")
    dash.add_argument("--port", type=int, default=8765)
    dash.add_argument(
        "--public-host",
        action="append",
        default=[],
        metavar="NAME:PORT",
        help="Also accept this Host header from a reverse proxy on the same machine "
        "(it must add TLS and a login); the dashboard still binds to loopback only",
    )
    dash.add_argument(
        "--no-sync", action="store_true", help="Do not sync dead-link checks on start"
    )
    review = sub.add_parser("review", help="View or record manual eligibility reviews")
    review.add_argument("action", choices=["list", "show", "add"])
    review.add_argument("--job-id", type=int)
    review.add_argument("--status", choices=list(REVIEW_STATUSES))
    review.add_argument("--explanation")
    review.add_argument(
        "--evidence",
        help="Your evidence reference (URL or quotation; not fetched or verified)",
    )
    review.add_argument(
        "--outdated", action="store_true", help="list: only reviews needing reverification"
    )
    review.add_argument("--json", action="store_true", help="Print machine-readable output")
    links = sub.add_parser(
        "check-links",
        help="Check job posting pages for removed postings (dry run unless --apply)",
    )
    links.add_argument(
        "--apply",
        action="store_true",
        help="Record the results and close sources with two removed checks on different days",
    )
    links.add_argument("--limit", type=positive_int, default=100, help="Most sources per run")
    links.add_argument(
        "--include-ineligible",
        action="store_true",
        help="Also check jobs tagged Ineligible or outside the judging pool",
    )
    links.add_argument("--source", choices=sorted(COLLECTORS))
    links.add_argument(
        "--interval", type=float, default=2.0, help="Seconds between requests per host"
    )
    links.add_argument("--json", action="store_true", help="Print machine-readable output")
    link_out = sub.add_parser(
        "link-export",
        help="Write the open posting links to a JSON file for a cloud link checker (no database)",
    )
    link_out.add_argument("--out", type=Path, required=True, help="Export file to write")
    link_out.add_argument(
        "--bundle-dir", type=Path, help="Also copy the cloud checker's code into this folder"
    )
    link_out.add_argument("--source", choices=sorted(COLLECTORS))
    link_out.add_argument("--include-ineligible", action="store_true")
    prune_cmd = sub.add_parser(
        "backups-prune",
        help="List (dry run) or delete old database backups; keeps the newest and recent ones",
    )
    prune_cmd.add_argument("--keep-days", type=int, default=DEFAULT_KEEP_DAYS)
    prune_cmd.add_argument("--keep-newest", type=int, default=DEFAULT_KEEP_NEWEST)
    prune_cmd.add_argument("--apply", action="store_true", help="Delete the listed files")
    plan_cmd = sub.add_parser(
        "judging-plan",
        help="Write work/judgments/NEW_COLLECTION_PLAN.md: unjudged jobs that pass the cheap filters",
    )
    plan_cmd.add_argument("--dir", type=Path, default=Path("work/judgments"))
    cloud_out = sub.add_parser(
        "judging-export",
        help="Export the next unjudged jobs, the CV profile and the checker into a private repo folder",
    )
    cloud_out.add_argument(
        "--repo", type=Path, required=True, help="Local clone of the private repo"
    )
    cloud_out.add_argument("--count", type=positive_int, default=10)
    cloud_out.add_argument(
        "--chunks", type=positive_int, default=2, help="One chunk per cloud judge"
    )
    cloud_out.add_argument("--judgments-dir", type=Path, default=Path("work/judgments"))
    cloud_out.add_argument(
        "--jobs", default="", help="Comma-separated job ids to (re-)export first, even if judged"
    )
    cloud_out.add_argument(
        "--queue",
        type=Path,
        default=None,
        help="Re-judge queue file (one id per line): up to --count ids go ahead of new jobs",
    )
    cloud_out.add_argument(
        "--chunk-size",
        type=positive_int,
        default=None,
        help="Jobs per chunk (overrides --chunks; the chunk count follows from the job count)",
    )
    cloud_in = sub.add_parser(
        "judging-import", help="Validate (and with --apply save) verdicts pushed by cloud judges"
    )
    cloud_in.add_argument("--repo", type=Path, required=True)
    cloud_in.add_argument("--apply", action="store_true")
    cloud_in.add_argument(
        "--replace",
        default="",
        help="Comma-separated job ids whose saved verdict a re-judge replaces",
    )
    link_in = sub.add_parser(
        "link-import",
        help="Record link-check results from a cloud runner (dry run unless --apply)",
    )
    link_in.add_argument("paths", nargs="+", type=Path, help="Results files or folders")
    link_in.add_argument("--apply", action="store_true")
    link_in.add_argument("--json", action="store_true", help="Print machine-readable output")
    for item in (
        discovery,
        links,
        link_out,
        link_in,
        prune_cmd,
        plan_cmd,
        cloud_out,
        cloud_in,
        sources,
        jobs,
        migration,
        processing,
        duplicates,
        results,
        profile,
        matching,
        ranking,
        tailored,
        review,
        override,
        feedback_cmd,
        dash,
    ):
        item.add_argument("--config", type=Path, default=Path("config.toml"))
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        settings = load_settings(args.config)
        if args.command == "dashboard":
            from .dashboard.app import serve

            on_start = None
            if not args.no_sync:
                import threading

                from . import judgesync, linksync

                def on_start(app):
                    notes = []

                    def note(line):
                        notes.append(line)
                        app.sync_note = " ".join(notes)

                    def both():
                        # One thread, verdicts first: two writers would fight over the database.
                        try:
                            judgesync.run_and_log(settings, say=note, progress=app.sync.update)
                            app.sync_note = " ".join(notes) + " Link sync is running."
                            linksync.run_and_log(settings, say=note, progress=app.sync.update)
                        finally:
                            app.sync.finish()

                    app.sync_note = "Verdict and link sync are running in the background."
                    threading.Thread(target=both, daemon=True).start()

            serve(
                settings.database,
                settings.matching,
                args.host,
                args.port,
                on_start=on_start,
                public_hosts=args.public_host,
            )
            return 0
        if args.command == "link-export":
            data = export_links(
                settings, source=args.source, include_ineligible=args.include_ineligible
            )
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(data, indent=1), encoding="utf-8")
            note = f"Exported {len(data['items'])} links to {args.out}"
            if args.bundle_dir:
                note += (
                    f"; bundled {', '.join(bundle_tool(args.bundle_dir))} into {args.bundle_dir}"
                )
            print(note)
            return 0
        if args.command == "judging-export":
            result = export_batch(
                settings.database,
                settings.matching,
                args.repo,
                count=args.count,
                chunks=args.chunks,
                judgments_dir=args.judgments_dir,
                job_ids=[int(x) for x in args.jobs.split(",") if x.strip()],
                queue=args.queue,
                chunk_size=args.chunk_size,
            )
            print(json.dumps(result, indent=2, default=str))
            return 0
        if args.command == "cv" and args.action != "render":
            from . import cvcloud, cvrules

            if args.action == "prompt":
                print(cvrules.ROUTINE_PROMPT)
            elif args.action == "export":
                result = cvcloud.export_cv_batch(
                    settings.database,
                    settings.matching,
                    args.repo,
                    job_ids=[int(x) for x in args.jobs.split(",") if x.strip()],
                    include_review=args.include_review,
                    limit=args.limit,
                )
                print(json.dumps(result, indent=2, default=str))
            else:
                report = cvcloud.import_cvs(
                    settings.database, settings.matching, args.repo, apply=args.apply
                )
                print(cvcloud.render_report(report))
            return 0
        if args.command == "judging-import":
            report = import_verdicts(
                settings.database,
                settings.matching,
                args.repo,
                apply=args.apply,
                replace=[int(x) for x in args.replace.split(",") if x.strip()],
            )
            print(render_cloud_import(report))
            return 0
        if args.command == "judging-plan":
            from datetime import date

            result = write_plan(settings.database, args.dir, today=date.today().isoformat())
            print(f"Wrote {result['file']}")
            print(json.dumps({"counts": result["counts"], "tiers": result["tiers"]}, indent=2))
            return 0
        if args.command == "backups-prune":
            report = prune_backups(
                settings.database.parent / "backups",
                apply=args.apply,
                keep_days=args.keep_days,
                keep_newest=args.keep_newest,
            )
            print(render_backups(report))
            return 0
        if args.command == "link-import":
            report = import_results(settings, args.paths, apply=args.apply)
            print(json.dumps(report, indent=2, default=str) if args.json else render_import(report))
            return 0
        if args.command == "check-links":
            report = check_links(
                settings,
                apply=args.apply,
                limit=args.limit,
                source=args.source,
                interval=max(1.0, args.interval),
                include_ineligible=args.include_ineligible,
            )
            print(
                json.dumps(report, indent=2, default=str)
                if args.json
                else render_link_check(report)
            )
            return 0
        if args.command != "collect":
            with Store(settings.database) as store:
                if args.command == "jobs":
                    output = store.list_jobs(args.include_history)
                elif args.command == "process":
                    output = process_jobs(store)
                    # Module 2 also links jobs that copy another source's posting, so they are
                    # not judged twice and the dashboard folds them.
                    output["duplicates"] = link_duplicates(store, apply=True)
                elif args.command == "duplicates":
                    links, stats = find_duplicate_links(store.db)
                    stats["applied"] = False
                    if args.apply:
                        stats = link_duplicates(store, apply=True)
                    output = {
                        **stats,
                        "examples": duplicate_examples(store.db, links, args.show),
                    }
                elif args.command == "results":
                    output = inspect_results(
                        store,
                        status=args.status,
                        category=args.category,
                        job_id=args.job_id,
                        include_history=args.include_history,
                    )
                elif args.command == "migrate":
                    output = {
                        "schema_version": store.db.execute("PRAGMA user_version").fetchone()[0],
                        "jobs": store.db.execute("SELECT count(*) FROM jobs").fetchone()[0],
                        "integrity": store.db.execute("PRAGMA integrity_check").fetchone()[0],
                    }
                elif args.command == "profile":
                    if args.action == "import":
                        if not args.file:
                            raise ValueError("profile import requires --file PDF")
                        output = import_profile(store, args.file)
                    elif args.action == "preview":
                        output = latest_profile(store)
                    elif args.action == "export":
                        output = export_profile(store, args.output)
                    else:
                        if not args.file:
                            raise ValueError("profile approve requires --file reviewed JSON")
                        output = approve_profile(store, args.file)
                elif args.command == "match":
                    if args.action == "candidates":
                        queue = candidates(
                            store, include_history=args.include_history, job_id=args.job_id
                        )
                        output = {
                            "count": len(queue),
                            "candidates": queue[: args.limit or 20],
                            "live_requests": 0,
                        }
                    elif args.action == "judge-export":
                        if args.job_id is None:
                            raise ValueError("match judge-export requires --job-id")
                        output = export_packet(
                            store,
                            settings.matching,
                            args.job_id,
                            args.output,
                            include_profile=not args.no_profile,
                        )
                    elif args.action == "judge-import":
                        if args.file is None:
                            raise ValueError("match judge-import requires --file")
                        try:
                            output = import_judgment(
                                store, settings.matching, args.file, carry_over=args.carry_over
                            )
                        except JudgmentError as exc:
                            print(
                                json.dumps({"saved": False, "reasons": exc.reasons}, indent=2),
                                file=sys.stderr,
                            )
                            return 1
                elif args.command == "cv":
                    from .cvbuild import render_job

                    if args.file is None:
                        raise ValueError("cv render requires --file")
                    output = render_job(store, settings.matching, args.file)
                elif args.command == "rank":
                    if args.action == "explain":
                        if args.job_id is None:
                            raise ValueError("rank explain requires --job-id")
                        data = explain(store, settings.matching, args.job_id, model=args.model)
                        output = data if args.json else render_explain(data)
                    elif args.action == "queue":
                        data = rank_queue(
                            store,
                            settings.matching,
                            include_history=args.include_history,
                            model=args.model,
                            status=args.assessment_status,
                            source=args.source,
                            limit=args.limit,
                        )
                        output = data if args.json else render_queue(data)
                    else:
                        data = rank_jobs(
                            store,
                            settings.matching,
                            include_history=args.include_history,
                            model=args.model,
                            eligibility=args.eligibility,
                            confidence=args.confidence,
                            min_score=args.min_score,
                            source=args.source,
                            final=args.final,
                            restricted="hide"
                            if args.hide_restricted
                            else "only"
                            if args.only_restricted
                            else "show",
                            limit=args.limit,
                        )
                        output = data if args.json else render_rank(data)
                elif args.command == "feedback":
                    if args.action == "report":
                        data = fit_feedback.report(store.db)
                        output = data if args.json else fit_feedback.render_report(data)
                    else:
                        entries = fit_feedback.history(store.db, args.job_id)
                        output = (
                            entries
                            if args.json
                            else "\n".join(
                                f"#{e['id']} job {e['job_id']} {e['verdict']} "
                                f"(tool said {e['final_status'] or 'no tag'})"
                                for e in entries
                            )
                            or "No Good fit / Not for me picks yet."
                        )
                elif args.command == "override":
                    if args.action == "propose":
                        if not (args.job_id and args.blocker and args.quote and args.reason):
                            raise ValueError(
                                "override propose requires --job-id --blocker --quote --reason"
                            )
                        data = explain(store, settings.matching, args.job_id)
                        final = data.get("final") or {}
                        needed = blocker_overrides.BLOCKERS[args.blocker]
                        if final.get("reason_code") != needed:
                            raise ValueError(
                                f"job {args.job_id} is not currently decided by {args.blocker}; "
                                "there is nothing to override"
                            )
                        entries = [
                            blocker_overrides.propose(
                                store,
                                args.job_id,
                                args.blocker,
                                args.quote,
                                args.reason,
                                args.proposed_by,
                                data["assessment_id"],
                            )
                        ]
                    elif args.action in {"approve", "reject"}:
                        if args.override_id is None:
                            raise ValueError(f"override {args.action} requires --override-id")
                        status = "approved" if args.action == "approve" else "rejected"
                        entries = [
                            blocker_overrides.decide(store, args.override_id, status, args.note)
                        ]
                    else:
                        entries = blocker_overrides.history(store, args.job_id)
                    output = entries if args.json else blocker_overrides.render(entries)
                elif args.command == "review":
                    if args.action == "add":
                        if args.job_id is None or not args.status:
                            raise ValueError("review add requires --job-id and --status")
                        entry = add_review(
                            store, args.job_id, args.status, args.explanation, args.evidence
                        )
                        output = entry if args.json else render_reviews([entry])
                    else:
                        if args.action == "show" and args.job_id is None:
                            raise ValueError("review show requires --job-id")
                        entries = review_history(store, args.job_id)
                        if args.action == "list":
                            newest = {e["job_id"]: e for e in entries}
                            entries = sorted(newest.values(), key=lambda e: e["job_id"])
                            if args.outdated:
                                entries = [e for e in entries if e["currency"] != "current"]
                        output = entries if args.json else render_reviews(entries)
                elif args.command == "sources":
                    if args.action == "list":
                        output = {
                            "effective": [
                                c.model_dump(mode="json")
                                for c in effective_sources(store, settings.sources)
                            ],
                            "discovered": [
                                dict(r) for r in store.db.execute("SELECT * FROM company_boards")
                            ],
                        }
                    else:
                        if not args.source:
                            raise ValueError("--source is required for registry changes")
                        if args.action == "approve":
                            approve_board(store, args.source, args.board, args.region)
                        else:
                            set_enabled(
                                store,
                                settings.sources,
                                args.source,
                                args.board,
                                args.action == "enable",
                                args.region,
                            )
                        output = {"action": args.action, "source": args.source, "board": args.board}
                else:
                    with httpx.Client(
                        timeout=settings.timeout_seconds,
                        follow_redirects=False,
                        headers={"User-Agent": "personal-job-scraper/0.1"},
                    ) as client:
                        http = HttpClient(
                            client,
                            retries=settings.retries,
                            max_retry_delay=settings.max_retry_delay,
                            cooldown_store=store,
                        )
                        output = discover(
                            store,
                            http,
                            args.url,
                            args.company,
                            allow_careers_fetch=args.allow_careers_fetch,
                            approve_verified=args.approve_verified,
                        )
                text = (
                    output if isinstance(output, str) else json.dumps(output, indent=2, default=str)
                )
                try:
                    print(text)
                except UnicodeEncodeError:  # a console that cannot show every job-title character
                    print(text.encode("ascii", "replace").decode("ascii"))
                return 0
        stats = collect(settings, source=args.source, board=args.board, max_pages=args.max_pages)
    except (OSError, ValueError, ValidationError, sqlite3.Error, CollectionError) as exc:
        print(f"Configuration/storage error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted; already saved jobs are retained.", file=sys.stderr)
        return 130
    if args.json:
        print(json.dumps([{**s.model_dump(), "rejected": s.rejected} for s in stats], indent=2))
    else:
        for stat in stats:
            print(" ".join(f"{k}={v}" for k, v in stat.model_dump().items()))
        print(
            f"Total: fetched={sum(s.fetched for s in stats)} "
            f"inserted={sum(s.inserted for s in stats)} updated={sum(s.updated for s in stats)} "
            f"unchanged={sum(s.unchanged for s in stats)} errors={sum(s.errors for s in stats)}"
        )
    return 1 if any(s.errors or s.invalid for s in stats) else 0
