"""Import cloud results soon after they are pushed (the server runs this every 10 minutes).

It fetches the private judging repo. When the cloud judges or the CV Writer pushed something
new, it pulls and imports only what changed: the verdicts of the changed job ids (seconds, not
the full re-check of the nightly sync) and, when CV files changed, the CV batch
(`scripts/cv_batch.sh`, which renders the PDFs and queues the next CVs). When the cloud link
checker pushed new results to the links repo, it runs the link sync. With nothing new it only
fetches. The running dashboard notices the changed database by itself.

Best-effort like the other syncs: a failed step is recorded in `data/result_watch.log` and the
next run tries again.
"""

import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from . import judgesync, linksync
from .judgecloud import import_verdicts

LOG_NAME = "result_watch.log"
CV_BATCH_TIMEOUT = 1800
VERDICT_FILE = re.compile(r"^verdicts/(\d+)(?:\.json|\.skipped\.txt)$")


def incoming(repo, *, git=judgesync._git) -> list[str]:
    """Fetch `origin/main` and list the files it changed that this clone has not pulled yet."""
    done = git(repo, "fetch", "-q", "origin", "main")
    if done.returncode:
        lines = (done.stderr or done.stdout).strip().splitlines()
        raise RuntimeError(lines[-1] if lines else "git fetch failed")
    done = git(repo, "diff", "--name-only", "HEAD...origin/main")
    if done.returncode:
        raise RuntimeError((done.stderr or "git diff failed").strip()[:160])
    return [line for line in done.stdout.splitlines() if line.strip()]


def classify(names) -> tuple[list[int], bool]:
    """Job ids whose verdict files changed, and whether any CV Writer output changed."""
    ids = sorted({int(m.group(1)) for n in names if (m := VERDICT_FILE.match(n))})
    cv = any(n.startswith("cv/out/") for n in names)
    return ids, cv


def _verdicts(settings, repo, ids) -> dict:
    report = import_verdicts(
        settings.database,
        settings.matching,
        repo,
        apply=True,
        attempts=judgesync.LOCK_ATTEMPTS,
        wait=judgesync.LOCK_WAIT,
        only=ids,
        cache_path=Path(settings.database).parent / judgesync.CACHE_NAME,
    )
    result = {"accepted": len(report["accepted"]), "already_saved": len(report["skipped"])}
    if report["rejected"]:
        result["rejected"] = {str(job): why for job, why in report["rejected"].items()}
    return result


def _cv_batch(project) -> str:
    done = subprocess.run(
        ["bash", "scripts/cv_batch.sh"],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=CV_BATCH_TIMEOUT,
        check=False,
    )
    lines = (done.stdout + done.stderr).strip().splitlines()
    if done.returncode:
        raise RuntimeError(lines[-1] if lines else "cv_batch.sh failed")
    return lines[-1] if lines else "done"


def watch(settings, *, cv_batch=_cv_batch, link_sync=None, git=judgesync._git) -> dict:
    """One check. Returns what was done; an empty `did` means nothing new was pushed."""
    report = {"at": datetime.now(UTC).isoformat(), "did": []}
    project = Path(settings.database).resolve().parent.parent
    repo = judgesync.judging_repo(settings.database)
    if repo is not None:
        try:
            ids, cv = classify(incoming(repo, git=git))
            if ids or cv:
                report["pull"] = judgesync._pull(repo)
            if ids:
                report["verdicts"] = _verdicts(settings, repo, ids)
                report["did"].append("verdicts")
            if cv:
                report["cv_batch"] = cv_batch(project)
                report["did"].append("cv_batch")
        except Exception as exc:  # best-effort: the next run tries again
            report["judging_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            report["did"].append("judging_error")
    links = linksync.links_repo(settings.database)
    if links is not None:
        try:
            if any(n.startswith("results/") for n in incoming(links, git=git)):
                sync = link_sync or (lambda: linksync.run_and_log(settings, say=lambda _: None))
                report["links"] = sync()
                report["did"].append("links")
        except Exception as exc:
            report["links_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            report["did"].append("links_error")
    return report


def run_and_log(settings) -> dict:
    """Run one check; log a line only when something was pushed (or failed)."""
    report = watch(settings)
    if report["did"]:
        log = Path(settings.database).parent / LOG_NAME
        try:
            with log.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(report, default=str) + "\n")
        except OSError:
            pass
        print(json.dumps(report, default=str))
    return report
