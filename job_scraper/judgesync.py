"""Start-up verdict sync: pull the cloud judges' verdicts and save the accepted ones.

Runs in the background when the dashboard starts, before the link sync. Nothing here calls
Gemini or any paid API, and nothing is pushed: the cloud judges own the private judging repo
(`work/judging-repo`); this only pulls it and runs the same validated import as
`judging-import --apply`. Rejected verdicts stay in the repo and are listed in the log.

Every step is best-effort: a failure is logged and the next start tries again.
"""

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from .judgecloud import import_verdicts

GIT_TIMEOUT = 180
LOG_NAME = "judge_sync.log"
CACHE_NAME = "verdict_sync_cache.json"
LOCK_ATTEMPTS = 8
LOCK_WAIT = 15


def judging_repo(database) -> Path | None:
    """The private judging repo next to the database's project, or None when it is not set up."""
    repo = Path(database).resolve().parent.parent / "work" / "judging-repo"
    return repo if (repo / ".git").exists() else None


def _git(repo, *args) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT,
        check=False,
    )


def _pull(repo) -> str:
    done = _git(repo, "pull", "--rebase", "--autostash", "origin", "main")
    if done.returncode:
        lines = (done.stderr or done.stdout).strip().splitlines()
        raise RuntimeError(lines[-1] if lines else "git pull failed")
    return "up to date" if "Already up to date" in done.stdout else "pulled"


def _import(settings, repo, progress=None) -> dict:
    report = import_verdicts(
        settings.database,
        settings.matching,
        repo,
        apply=True,
        attempts=LOCK_ATTEMPTS,
        wait=LOCK_WAIT,
        progress=(lambda done, total: progress("Verdict sync: checking verdicts", done, total))
        if progress
        else None,
        cache_path=Path(settings.database).parent / CACHE_NAME,
    )
    result = {
        "accepted": len(report["accepted"]),
        "rejected": {str(job): why for job, why in report["rejected"].items()},
        "already_saved": len(report["skipped"]),
    }
    if report.get("cached"):
        result["not_rechecked"] = report["cached"]  # unchanged since the last sync
    return result


def _step(report, name, action):
    """Run one step; record its outcome or its error and carry on."""
    try:
        report[name] = action()
    except Exception as exc:  # best-effort: never stop the dashboard or the next step
        report[name] = f"failed: {type(exc).__name__}: {str(exc)[:160]}"


def sync_verdicts(settings, *, repo=None, now=None, progress=None) -> dict:
    """Pull the judging repo and save its accepted verdicts. Returns what each step did."""
    now = now or datetime.now(UTC)
    repo = repo or judging_repo(settings.database)
    if repo is None:
        return {"skipped": "no judging repo (work/judging-repo)", "at": now.isoformat()}
    report = {"at": now.isoformat()}
    if progress:
        progress("Verdict sync: pulling the judging repo")
    _step(report, "pull", lambda: _pull(repo))
    _step(report, "import", lambda: _import(settings, repo, progress))
    return report


def summary(report) -> str:
    """One line for the dashboard and the log."""
    if "skipped" in report:
        return f"Verdict sync skipped: {report['skipped']}."
    failed = [f"{k}: {v}" for k, v in report.items() if isinstance(v, str) and "failed" in v]
    imported = report.get("import")
    saved = rejected = 0
    if isinstance(imported, dict):
        saved, rejected = imported["accepted"], len(imported["rejected"])
    line = f"Verdict sync done: {saved} new verdict{'s' if saved != 1 else ''} saved"
    if rejected:
        line += f", {rejected} rejected (see judge_sync.log)"
    return line + "." + (" Problems: " + "; ".join(failed) if failed else "")


def run_and_log(settings, *, repo=None, say=print, progress=None) -> dict:
    """Run the sync, write one log line and tell `say` the one-line result."""
    report = sync_verdicts(settings, repo=repo, progress=progress)
    line = summary(report)
    log = Path(settings.database).parent / LOG_NAME
    try:
        with log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(report, default=str) + "\n")
    except OSError:
        pass
    say(line)
    return report
