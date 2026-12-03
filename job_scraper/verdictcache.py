"""Remembers what the verdict import already decided about each verdict file.

The dashboard's start-up sync used to re-validate every verdict in the judging repo on each
start, although most are old and unchanged. This cache lets it skip a verdict whose own file,
job text, approved profile and judgment rules are all unchanged since it was last checked.

It is only a speed-up kept in a JSON file next to the database (`data/`, ignored by Git): delete
the file and the next sync checks everything again. A saved verdict is never skipped on the
cache's word alone (the importer also confirms the saved assessment still exists), and entries
expire after `MAX_AGE_DAYS` so a changed Module 2 state is eventually re-checked. The manual
`judging-import` command does not use the cache.
"""

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

CACHE_VERSION = 1
MAX_AGE_DAYS = 7
SAVE_EVERY = 25


def sha256_text(value) -> str:
    return hashlib.sha256(
        value if isinstance(value, bytes) else str(value).encode("utf-8")
    ).hexdigest()


class VerdictCache:
    def __init__(self, path, rules: str, profile: str, now: datetime | None = None):
        self.path = Path(path)
        self.rules = rules
        self.profile = profile
        self.now = now or datetime.now(UTC)
        self.entries: dict[str, dict] = {}
        self.pending = 0
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if (
            not isinstance(data, dict)
            or data.get("version") != CACHE_VERSION
            or data.get("rules") != self.rules
            or data.get("profile") != self.profile
            or not isinstance(data.get("entries"), dict)
        ):
            return  # a different rule set or profile: nothing here can be trusted
        self.entries = data["entries"]

    def get(self, job_id: int, file_sha: str, job_sha: str) -> dict | None:
        entry = self.entries.get(str(job_id))
        if not isinstance(entry, dict):
            return None
        if entry.get("file") != file_sha or entry.get("job") != job_sha:
            return None
        if entry.get("outcome") not in {"skipped", "rejected"}:
            return None
        try:
            when = datetime.fromisoformat(entry["at"])
        except (KeyError, TypeError, ValueError):
            return None
        if when.tzinfo is None or self.now - when > timedelta(days=MAX_AGE_DAYS):
            return None
        return entry

    def put(self, job_id: int, file_sha: str, job_sha: str, outcome: str, **extra) -> None:
        self.entries[str(job_id)] = {
            "file": file_sha,
            "job": job_sha,
            "outcome": outcome,
            "at": self.now.isoformat(),
            **extra,
        }
        self.pending += 1
        if self.pending >= SAVE_EVERY:
            self.save()

    def save(self) -> None:
        """Best-effort atomic write; a failure only means the next sync re-checks more."""
        self.pending = 0
        document = {
            "version": CACHE_VERSION,
            "rules": self.rules,
            "profile": self.profile,
            "entries": self.entries,
        }
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_text(json.dumps(document), encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:
            pass
