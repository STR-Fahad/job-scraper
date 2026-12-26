"""A job's tailored CV as the dashboard shows it: current, stale, failed or missing, and the
frozen copy kept when the job is marked applied.

Read-only except `archive_for_application`, which copies the current PDF and its content file into
`data/cvs/<id>/applied/<date>[-n]/` and never overwrites an earlier copy, so a later regeneration
cannot change what was sent.
"""

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

from . import cvbuild, cvrules
from .matching import _job_input, profile_file, read_profile_file

APPLIED = "applied"
LABELS = {
    "ready": "CV ready",
    "writer_confirmed": "CV ready; the writer kept claims you should check",
    "needs_review": "CV needs your review",
    "failed": "CV generation failed",
    "stale": "CV out of date",
    "none": "No CV yet",
}


def cv_root(database) -> Path:
    return Path(database).parent / cvbuild.CV_FOLDER


def inputs(store, job_id: int, *, eligibility: str, lifecycle: str, database=None) -> dict:
    """The job's current fingerprint and the approved profile hash, as a CV records them.

    `database` names the database file when `store` is a bare read connection without a path."""
    fingerprint, _, _ = _job_input(
        store, {"job_id": job_id, "eligibility_status": eligibility, "lifecycle": lifecycle}
    )
    approved = read_profile_file(profile_file(database or store)) or {}
    return {"fingerprint": fingerprint, "profile_hash": approved.get("profile_hash", "")}


def view(root: Path, job_id: int, *, fingerprint: str, profile_hash: str) -> dict:
    folder = Path(root) / str(job_id)
    status = cvbuild.read_status(folder)
    copies = sorted((folder / APPLIED).glob("*/*.pdf")) if (folder / APPLIED).exists() else []
    result = {"job_id": job_id, "applied_copies": [str(p.relative_to(folder)) for p in copies]}
    if not status:
        return {**result, "state": "none", "label": LABELS["none"]}
    if status.get("state") == "failed":
        same = status.get("job_fingerprint") == fingerprint and (
            status.get("profile_hash") == profile_hash
        )
        state = "failed" if same else "stale"
        return {**result, "state": state, "label": LABELS[state], "errors": status.get("errors")}
    pdf = cvbuild.current_pdf(folder, fingerprint=fingerprint, profile_hash=profile_hash)
    if pdf is None:
        why = [
            name
            for name, key, now in (
                ("the posting changed", "job_fingerprint", fingerprint),
                ("the profile changed", "profile_hash", profile_hash),
                ("the writing rules changed", "rules_version", cvrules.RULES_VERSION),
            )
            if status.get(key) != now
        ] or ["your own CV (main.tex) changed"]
        return {**result, "state": "stale", "label": LABELS["stale"], "why": why}
    state = status["state"]
    return {
        **result,
        "state": state,
        "label": LABELS[state],
        "pdf": pdf.name,
        "open_warnings": status.get("open_warnings", {}),
        "writer_confirmed": status.get("writer_confirmed_warnings", {}),
        "pages": status.get("pages"),
    }


def current_file(root: Path, job_id: int, *, fingerprint: str, profile_hash: str) -> Path | None:
    return cvbuild.current_pdf(
        Path(root) / str(job_id), fingerprint=fingerprint, profile_hash=profile_hash
    )


def latest_applied(root: Path, job_id: int) -> Path | None:
    folder = Path(root) / str(job_id) / APPLIED
    copies = sorted(folder.glob("*/*.pdf")) if folder.exists() else []
    return copies[-1] if copies else None


def archive_for_application(
    root: Path, job_id: int, *, fingerprint: str, profile_hash: str, applied_on: str | None = None
) -> Path | None:
    """Freeze the current CV with the application. None when there is no current CV."""
    folder = Path(root) / str(job_id)
    pdf = cvbuild.current_pdf(folder, fingerprint=fingerprint, profile_hash=profile_hash)
    if pdf is None:
        return None
    day = applied_on or datetime.now(UTC).date().isoformat()
    target = folder / APPLIED / day
    number = 2
    while target.exists():  # never replace an earlier copy
        target = folder / APPLIED / f"{day}-{number}"
        number += 1
    target.mkdir(parents=True)
    shutil.copyfile(pdf, target / pdf.name)
    content = Path(root) / f"job-{job_id}.json"
    if content.exists():
        shutil.copyfile(content, target / "content.json")
    status = cvbuild.read_status(folder) or {}
    record = {**status, "archived_at": datetime.now(UTC).isoformat(), "applied_on": day}
    (target / "status.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return target / pdf.name
