"""Prune old database backups in `data/backups`. Dry run unless `apply` is set.

Only database backup files (`jobs-*.sqlite3` and their `-wal`/`-shm` leftovers) are ever listed;
anything else in the folder (profiles, notes) is never touched. A backup is kept when it is among
the newest few or recent enough, so a recent change can always be rolled back.
"""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

BACKUP_FILE = re.compile(r"^jobs-.*\.sqlite3(?:-wal|-shm)?$")
DEFAULT_KEEP_DAYS = 14
DEFAULT_KEEP_NEWEST = 3


def _family(path: Path) -> str:
    """The database file a -wal/-shm leftover belongs to."""
    return re.sub(r"-(?:wal|shm)$", "", path.name)


def plan_prune(folder, *, keep_days=DEFAULT_KEEP_DAYS, keep_newest=DEFAULT_KEEP_NEWEST, now=None):
    """Split the backups into `keep` and `delete` lists of (path, size, modified)."""
    now = now or datetime.now(UTC)
    files = []
    for path in Path(folder).iterdir() if Path(folder).is_dir() else []:
        if path.is_file() and BACKUP_FILE.match(path.name):
            stat = path.stat()
            files.append((path, stat.st_size, datetime.fromtimestamp(stat.st_mtime, UTC)))
    databases = sorted(
        (f for f in files if f[0].suffix == ".sqlite3"), key=lambda f: (f[2], f[0].name)
    )
    protected = {f[0].name for f in databases[-keep_newest:]} if keep_newest > 0 else set()
    cutoff = now - timedelta(days=keep_days)
    keep_names = {f[0].name for f in databases if f[0].name in protected or f[2] >= cutoff}
    keep, delete = [], []
    for item in sorted(files, key=lambda f: (f[2], f[0].name)):
        (keep if _family(item[0]) in keep_names else delete).append(item)
    return keep, delete


def prune(folder, *, apply=False, **options) -> dict:
    keep, delete = plan_prune(folder, **options)
    removed = 0
    if apply:
        for path, _, _ in delete:
            path.unlink(missing_ok=True)
            removed += 1
    return {
        "mode": "apply" if apply else "dry-run",
        "kept": [p.name for p, _, _ in keep],
        "to_delete": [
            {"name": p.name, "megabytes": round(size / 1e6), "modified": when.date().isoformat()}
            for p, size, when in delete
        ],
        "megabytes_freed": round(sum(size for _, size, _ in delete) / 1e6),
        "deleted": removed,
    }


def render(report) -> str:
    lines = [
        f"Backup prune ({report['mode']}): {len(report['to_delete'])} to delete "
        f"({report['megabytes_freed']:,} MB), {len(report['kept'])} kept."
    ]
    lines += [
        f"  delete {d['name']}  {d['megabytes']} MB  {d['modified']}" for d in report["to_delete"]
    ]
    lines.append(
        f"Deleted {report['deleted']} file(s)."
        if report["mode"] == "apply"
        else "Dry run: nothing was deleted. Add --apply to delete the files listed above."
    )
    return "\n".join(lines)
