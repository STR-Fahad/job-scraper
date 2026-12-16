"""What the dashboard shows about a job's CV, and the copy kept with an application."""

import json

from job_scraper import cvbuild, cvrules, cvstatus

NOW = {"fingerprint": "f", "profile_hash": "p"}


def status(root, job_id=1, **fields):
    folder = root / str(job_id)
    folder.mkdir(parents=True, exist_ok=True)
    base = {
        "state": "ready",
        "job_fingerprint": "f",
        "profile_hash": "p",
        "rules_version": cvrules.RULES_VERSION,
        "pdf": "CV_Acme.pdf",
    }
    (folder / "status.json").write_text(json.dumps({**base, **fields}), encoding="utf-8")
    if fields.get("state", "ready") in cvbuild.CURRENT_STATES:
        (folder / "CV_Acme.pdf").write_bytes(b"%PDF first")
    return folder


def test_states(tmp_path):
    assert cvstatus.view(tmp_path, 1, **NOW)["state"] == "none"
    status(tmp_path)
    ready = cvstatus.view(tmp_path, 1, **NOW)
    assert ready["state"] == "ready" and ready["pdf"] == "CV_Acme.pdf"
    stale = cvstatus.view(tmp_path, 1, fingerprint="new", profile_hash="p")
    assert stale["state"] == "stale" and stale["why"] == ["the posting changed"]
    status(tmp_path, 2, state="writer_confirmed", writer_confirmed_warnings={"x": {"warning": "w"}})
    kept = cvstatus.view(tmp_path, 2, **NOW)
    assert kept["state"] == "writer_confirmed" and kept["writer_confirmed"]
    status(tmp_path, 3, state="failed", errors=["too_long: 2 pages"])
    failed = cvstatus.view(tmp_path, 3, **NOW)
    assert failed["state"] == "failed" and failed["errors"] == ["too_long: 2 pages"]
    assert "pdf" not in failed


def test_applied_copy_is_frozen_and_never_replaced(tmp_path):
    folder = status(tmp_path)
    (tmp_path / "job-1.json").write_text("{}", encoding="utf-8")
    first = cvstatus.archive_for_application(tmp_path, 1, applied_on="2026-12-16", **NOW)
    assert first.read_bytes() == b"%PDF first"
    assert (first.parent / "content.json").exists() and (first.parent / "status.json").exists()
    (folder / "CV_Acme.pdf").write_bytes(b"%PDF regenerated")  # a later regeneration
    second = cvstatus.archive_for_application(tmp_path, 1, applied_on="2026-12-16", **NOW)
    assert first.read_bytes() == b"%PDF first" and second.parent.name == "2026-12-16-2"
    assert cvstatus.latest_applied(tmp_path, 1) == second
    assert cvstatus.view(tmp_path, 1, **NOW)["applied_copies"]


def test_no_copy_without_a_current_cv(tmp_path):
    status(tmp_path, state="failed", errors=["x"])
    assert cvstatus.archive_for_application(tmp_path, 1, **NOW) is None
    status(tmp_path, 4)
    assert (
        cvstatus.archive_for_application(tmp_path, 4, fingerprint="new", profile_hash="p") is None
    )
