"""Refresh the one weekly copy of the database: `data/backups/weekly-backup.sqlite3`.

The new copy is written beside the old one and replaces it only after an integrity check,
so a failed run leaves the previous backup in place. Run by a Windows scheduled task.
"""

import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def backup(database: Path, target: Path) -> None:
    if not database.is_file():
        raise FileNotFoundError(f"no database at {database}")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(database, timeout=60)) as source:
            with closing(sqlite3.connect(partial)) as copy:
                source.backup(copy)
                copy.execute("PRAGMA journal_mode=DELETE")  # one file, no -wal beside it
                result = copy.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise ValueError(f"integrity check failed: {result}")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def main() -> int:
    target = DATA / "backups" / "weekly-backup.sqlite3"
    try:
        backup(DATA / "jobs.sqlite3", target)
        line, code = f"ok, {target.stat().st_size / 1e9:.2f} GB", 0
    except Exception as exc:  # the log is the only place a scheduled run can report
        line, code = f"failed: {type(exc).__name__}: {exc}", 1
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}"
    if DATA.is_dir():
        with (DATA / "backup.log").open("a", encoding="utf-8") as log:
            log.write(line + "\n")
    if sys.stdout:  # pythonw.exe has no console
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
