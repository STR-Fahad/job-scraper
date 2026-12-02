"""Backup pruning: only database backups, keep the newest and recent ones, dry run by default."""

import os
from datetime import UTC, datetime, timedelta

from job_scraper import backups

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def make(folder, name, days_old, size=10):
    path = folder / name
    path.write_bytes(b"x" * size)
    stamp = (NOW - timedelta(days=days_old)).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def test_old_backups_are_listed_and_recent_and_newest_are_kept(tmp_path):
    make(tmp_path, "jobs-pre-a-1.sqlite3", 40)
    make(tmp_path, "jobs-pre-b-2.sqlite3", 30)
    make(tmp_path, "jobs-pre-c-3.sqlite3", 20)
    make(tmp_path, "jobs-pre-d-4.sqlite3", 5)
    keep, delete = backups.plan_prune(tmp_path, keep_days=14, keep_newest=2, now=NOW)
    assert [p.name for p, _, _ in delete] == [
        "jobs-pre-a-1.sqlite3",
        "jobs-pre-b-2.sqlite3",
    ]
    # the newest two are kept even though one is older than the day limit
    assert {p.name for p, _, _ in keep} == {"jobs-pre-c-3.sqlite3", "jobs-pre-d-4.sqlite3"}


def test_a_dry_run_deletes_nothing_and_apply_deletes_only_the_listed_files(tmp_path):
    old = make(tmp_path, "jobs-pre-a-1.sqlite3", 60)
    new = make(tmp_path, "jobs-pre-z-9.sqlite3", 1)
    report = backups.prune(tmp_path, keep_days=14, keep_newest=1, now=NOW)
    assert report["mode"] == "dry-run" and old.exists() and report["deleted"] == 0
    assert "Dry run" in backups.render(report)
    done = backups.prune(tmp_path, apply=True, keep_days=14, keep_newest=1, now=NOW)
    assert done["deleted"] == 1 and not old.exists() and new.exists()


def test_other_files_and_wal_leftovers_are_handled_safely(tmp_path):
    profile = make(tmp_path, "candidate-profile-from-overleaf-pre-fix-1.json", 90)
    notes = make(tmp_path, "notes.txt", 90)
    db = make(tmp_path, "jobs-pre-a-1.sqlite3", 60)
    wal = make(tmp_path, "jobs-pre-a-1.sqlite3-wal", 60)
    make(tmp_path, "jobs-pre-z-9.sqlite3", 1)
    done = backups.prune(tmp_path, apply=True, keep_days=14, keep_newest=1, now=NOW)
    assert not db.exists() and not wal.exists()  # the database and its leftover go together
    assert profile.exists() and notes.exists()  # never touched
    assert done["deleted"] == 2


def test_a_missing_folder_is_not_an_error(tmp_path):
    assert backups.plan_prune(tmp_path / "nope", now=NOW) == ([], [])
