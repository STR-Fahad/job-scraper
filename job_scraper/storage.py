"""Transactional SQLite persistence with separate job, source, and URL identities."""

import json
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import tracking
from .locking import WriterLock
from .migrations import migrate_v2
from .models import Job
from .normalization import keep_known_footer, keep_visa_mark

# Sources whose feed lists every open job of one company. Only there does "missing" mean "closed".
FULL_LIST_SOURCES = frozenset({"greenhouse", "ashby", "lever"})
UNSEEN_DAYS = 45  # an aggregator job that nothing has confirmed for this long is closed

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS job_sources (
    source TEXT NOT NULL,
    board TEXT NOT NULL,
    source_id TEXT NOT NULL,
    job_id INTEGER NOT NULL REFERENCES jobs(id),
    payload TEXT NOT NULL CHECK(json_valid(payload)),
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    PRIMARY KEY (source, board, source_id)
);
CREATE INDEX IF NOT EXISTS sources_job ON job_sources(job_id);
CREATE TABLE IF NOT EXISTS job_urls (
    canonical_url TEXT PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id)
);
CREATE TABLE IF NOT EXISTS source_runs (
    source TEXT NOT NULL,
    board TEXT NOT NULL,
    attempted_at REAL NOT NULL,
    PRIMARY KEY (source, board)
);
CREATE TABLE IF NOT EXISTS collection_runs (
    id INTEGER PRIMARY KEY,
    finished_at TEXT NOT NULL,
    statistics TEXT NOT NULL CHECK(json_valid(statistics))
);
CREATE VIEW IF NOT EXISTS job_details AS
SELECT id, first_seen, last_seen,
    json_extract(payload, '$.company') AS company,
    json_extract(payload, '$.title') AS title,
    json_extract(payload, '$.description') AS description,
    json_extract(payload, '$.location') AS location,
    json_extract(payload, '$.restrictions') AS restrictions,
    json_extract(payload, '$.employment_type') AS employment_type,
    json_extract(payload, '$.salary') AS salary,
    json_extract(payload, '$.posted_at') AS posted_at,
    json_extract(payload, '$.updated_at') AS updated_at,
    json_extract(payload, '$.source_url') AS source_url,
    json_extract(payload, '$.application_url') AS application_url
FROM jobs;
"""


@dataclass(frozen=True)
class UpsertResult:
    action: str
    duplicate: bool = False
    merged: int = 0
    expired: bool = False


BUSY_SECONDS = 60  # how long a save waits for another program's transaction
SETUP_SECONDS = 120  # how long opening waits for another program's setup or migration


class Store:
    """One connection. Several programs may hold a Store at once; their saves take turns."""

    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._reading = False
        self._expiry_paused = False
        try:
            with WriterLock(path, wait=SETUP_SECONDS):
                self._open(path)
        except BaseException:
            if hasattr(self, "db"):
                self.db.close()
            raise

    @contextmanager
    def write(self):
        """Read and then save as one step: take SQLite's write lock before reading."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield

    @contextmanager
    def snapshot(self):
        """Several reads that see the same data, while other programs keep saving."""
        if self.db.in_transaction:
            yield
            return
        from . import matching, processing

        self.expire_jobs()
        processing.ensure_schema(self)  # creating a table is not possible inside the read
        matching.ensure_schema(self)
        self._reading = True
        self.db.execute("BEGIN")
        try:
            yield
        finally:
            self._reading = False
            self.db.commit()

    @contextmanager
    def expiry_checked(self):
        """Expire due jobs once, then skip the scan (2 s on the 4 GB database) until the block
        ends. For a long run of many small reads and saves, such as a verdict import."""
        self.expire_jobs()
        self._expiry_paused = True
        try:
            yield
        finally:
            self._expiry_paused = False

    def task(self, name: str, wait: float = 0.0) -> WriterLock:
        """Keep a second run of the same task out for as long as this one works."""
        return WriterLock(self.path, name, wait)

    def _open(self, path):
        self.db = sqlite3.connect(path, timeout=BUSY_SECONDS)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2):
            self.db.close()
            raise ValueError(f"Unsupported database schema version {version}")
        if version == 0:
            self.db.executescript(SCHEMA)
        if version < 2:
            migrate_v2(self.db)
            with self.db:
                for row in self.db.execute("SELECT id FROM jobs").fetchall():
                    self._refresh_job(row[0])
        self.expire_jobs()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    def claim_run(self, source: str, board: str, cooldown: float, now=None) -> bool:
        """Persist attempt reservation so repeated CLI runs respect feed cooldowns."""
        now = time.time() if now is None else now
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute(
                "SELECT attempted_at FROM source_runs WHERE source=? AND board=?", (source, board)
            ).fetchone()
            if row and now - row[0] < cooldown:
                return False
            self.db.execute(
                "INSERT INTO source_runs VALUES (?, ?, ?) ON CONFLICT(source, board) "
                "DO UPDATE SET attempted_at=excluded.attempted_at",
                (source, board, now),
            )
        return True

    def upsert(self, job: Job, scan_id=None, checked_at=None) -> UpsertResult:
        now = checked_at or datetime.now(UTC).isoformat()
        payload = job.model_dump_json()
        key = (job.source, job.board, job.source_id)
        urls = sorted(job.identity_urls)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            old = self.db.execute(
                "SELECT * FROM job_sources WHERE source=? AND board=? AND source_id=?", key
            ).fetchone()
            candidates = {old["job_id"]} if old else set()
            for url in urls:
                row = self.db.execute(
                    "SELECT job_id FROM job_urls WHERE canonical_url=?", (url,)
                ).fetchone()
                if row:
                    candidates.add(row[0])
            duplicate = old is None and bool(candidates)
            action = "updated" if old else "inserted"
            if old:
                # Page-level metadata can change independently of a job; retain it
                # but don't report the job as changed solely because of a cursor.
                before = json.loads(old["payload"])
                after = json.loads(payload)
                if job.source == "arbeitnow":
                    keep_known_footer(before, after)
                    keep_visa_mark(before, after)
                    payload = json.dumps(after, ensure_ascii=False, separators=(",", ":"))
                before.pop("response_metadata", None)
                after.pop("response_metadata", None)
                if before == after:
                    action = "unchanged"
            if candidates:
                target = min(candidates)
                if duplicate:
                    action = "updated"
                for other in candidates - {target}:
                    self.db.execute(
                        "UPDATE jobs SET first_seen=min(first_seen, "
                        "(SELECT first_seen FROM jobs WHERE id=?)) WHERE id=?",
                        (other, target),
                    )
                    self.db.execute(
                        "UPDATE job_sources SET job_id=? WHERE job_id=?", (target, other)
                    )
                    self.db.execute("UPDATE job_urls SET job_id=? WHERE job_id=?", (target, other))
                    tracking.repoint_after_merge(self.db, target, other)
                    self.db.execute("DELETE FROM jobs WHERE id=?", (other,))
            else:
                target = self.db.execute(
                    "INSERT INTO jobs(payload, first_seen, last_seen) VALUES (?,?,?)",
                    (payload, now, now),
                ).lastrowid
            self.db.execute(
                """INSERT INTO job_sources(source,board,source_id,job_id,payload,first_seen,last_seen) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, board, source_id) DO UPDATE SET
                job_id=excluded.job_id, payload=excluded.payload, last_seen=excluded.last_seen""",
                (*key, target, payload, now, now),
            )
            for url in urls:
                self.db.execute(
                    "INSERT INTO job_urls VALUES (?, ?) ON CONFLICT(canonical_url) "
                    "DO UPDATE SET job_id=excluded.job_id",
                    (url, target),
                )
            state = (
                "expired"
                if job.expires_at and job.expires_at <= datetime.fromisoformat(now)
                else "active"
            )
            evidence = (
                {"reason": "explicit_expiry", "expires_at": str(job.expires_at)}
                if state == "expired"
                else {}
            )
            self.db.execute(
                "UPDATE job_sources SET lifecycle_state=?, last_checked_at=?, closure_evidence=?, seen_scan=? WHERE source=? AND board=? AND source_id=?",
                (state, now, json.dumps(evidence), scan_id, *key),
            )
            self._event(
                key,
                old["lifecycle_state"] if old else None,
                state,
                now,
                evidence or {"reason": "observed_in_feed"},
                scan_id,
            )
            self._refresh_job(target)
        return UpsertResult(
            action,
            duplicate,
            max(0, len(candidates) - 1),
            state == "expired" and (old is None or old["lifecycle_state"] != "expired"),
        )

    def _refresh_job(self, job_id):
        rows = self.db.execute(
            "SELECT payload,lifecycle_state,last_seen FROM job_sources WHERE job_id=? ORDER BY source,board,source_id",
            (job_id,),
        ).fetchall()
        if not rows:
            return

        def rank(row):
            p = json.loads(row[0])
            visible = p.get("is_listed", True)
            return (
                row[1] == "active" and visible,
                row[1] == "active",
                visible,
                bool(p.get("description")),
                bool(p.get("salary")),
                len(p.get("description", "")),
            )

        representative = max(rows, key=rank)
        self.db.execute(
            "UPDATE jobs SET payload=?,last_seen=? WHERE id=?",
            (representative[0], max(r[2] for r in rows), job_id),
        )

    def _event(self, key, old, new, checked, evidence, scan_id=None):
        if old != new:
            self.db.execute(
                "INSERT INTO lifecycle_events(source,board,source_id,from_state,to_state,checked_at,evidence,scan_id) VALUES (?,?,?,?,?,?,?,?)",
                (*key, old, new, checked, json.dumps(evidence), scan_id),
            )

    def begin_scan(self, source, board, now=None):
        with self.db:
            return self.db.execute(
                "INSERT INTO scans(source,board,started_at) VALUES (?,?,?)",
                (source, board, time.time() if now is None else now),
            ).lastrowid

    def finish_scan(self, scan_id, stats, *, now=None, empty_confirmation_seconds=3600):
        stamp = time.time() if now is None else now
        checked = datetime.fromtimestamp(stamp, UTC).isoformat()
        with self.write():
            scan = self.db.execute("SELECT * FROM scans WHERE id=?", (scan_id,)).fetchone()
            complete = not (stats.errors or stats.invalid or stats.truncated or stats.skipped)
            stats.exhaustive = complete
            # Only a company board lists every open job. An aggregator feed is a rolling window (the
            # newest 100, the last 7 days), so a job missing from it has only become older.
            full_list = scan["source"] in FULL_LIST_SOURCES
            can_close = complete and full_list
            if complete and full_list and stats.fetched == 0:
                previous = self.db.execute(
                    "SELECT * FROM scans WHERE source=? AND board=? AND id<? ORDER BY id DESC LIMIT 1",
                    (scan["source"], scan["board"], scan_id),
                ).fetchone()
                can_close = bool(
                    previous
                    and previous["exhaustive"]
                    and previous["fetched"] == 0
                    and stamp - previous["started_at"] >= empty_confirmation_seconds
                )
                stats.empty_confirmation_pending = not can_close
            if can_close:
                evidence = json.dumps(
                    {
                        "reason": "absent_from_exhaustive_scan",
                        "scan_id": scan_id,
                        "checked_at": checked,
                        "empty_feed_confirmed": stats.fetched == 0,
                    }
                )
                for row in self.db.execute(
                    "SELECT source,board,source_id,lifecycle_state FROM job_sources WHERE source=? AND board=? AND (seen_scan IS NULL OR seen_scan!=?) AND lifecycle_state IN ('active','unknown')",
                    (scan["source"], scan["board"], scan_id),
                ).fetchall():
                    self._event(
                        tuple(row[:3]), row[3], "closed", checked, json.loads(evidence), scan_id
                    )
                cursor = self.db.execute(
                    "UPDATE job_sources SET lifecycle_state='closed',last_checked_at=?,closure_evidence=? WHERE source=? AND board=? AND (seen_scan IS NULL OR seen_scan!=?) AND lifecycle_state IN ('active','unknown')",
                    (checked, evidence, scan["source"], scan["board"], scan_id),
                )
                stats.closed = cursor.rowcount
            elif not full_list and stats.fetched and not (stats.errors or stats.skipped):
                stats.closed = self._close_unseen(scan, checked, stamp)
            if complete and full_list:
                self.db.execute(
                    "UPDATE job_sources SET last_checked_at=? WHERE source=? AND board=?",
                    (checked, scan["source"], scan["board"]),
                )
            self.db.execute(
                "UPDATE scans SET finished_at=?,result=?,exhaustive=?,fetched=? WHERE id=?",
                (
                    stamp,
                    "complete" if complete else "partial",
                    int(complete),
                    stats.fetched,
                    scan_id,
                ),
            )
            for row in self.db.execute(
                "SELECT DISTINCT job_id FROM job_sources WHERE source=? AND board=?",
                (scan["source"], scan["board"]),
            ).fetchall():
                self._refresh_job(row[0])

    def _close_unseen(self, scan, checked, stamp) -> int:
        """Close this feed's jobs that nothing has confirmed for `UNSEEN_DAYS`.

        Confirmed means seen in the feed or found live by the link check. Dead postings are closed
        earlier by the link check; this only stops a feed's old jobs from staying active forever.
        """
        cutoff = (datetime.fromtimestamp(stamp, UTC) - timedelta(days=UNSEEN_DAYS)).isoformat()
        rows = self.db.execute(
            "SELECT source,board,source_id,lifecycle_state FROM job_sources s "
            "WHERE source=? AND board=? AND lifecycle_state IN ('active','unknown') "
            "AND last_seen<? AND (seen_scan IS NULL OR seen_scan!=?) AND NOT EXISTS ("
            "SELECT 1 FROM lifecycle_events e WHERE e.source=s.source AND e.board=s.board "
            "AND e.source_id=s.source_id AND e.checked_at>=? "
            "AND json_extract(e.evidence,'$.kind')='link_check' "
            "AND json_extract(e.evidence,'$.verdict')='live')",
            (scan["source"], scan["board"], cutoff, scan["id"], cutoff),
        ).fetchall()
        evidence = {
            "reason": "not_confirmed_for_days",
            "days": UNSEEN_DAYS,
            "scan_id": scan["id"],
            "checked_at": checked,
        }
        for row in rows:
            key = tuple(row[:3])
            self._event(key, row[3], "closed", checked, evidence, scan["id"])
            self.db.execute(
                "UPDATE job_sources SET lifecycle_state='closed',last_checked_at=?,"
                "closure_evidence=? WHERE source=? AND board=? AND source_id=?",
                (checked, json.dumps(evidence), *key),
            )
        return len(rows)

    def expire_jobs(self, now=None):
        if self._reading or self._expiry_paused:  # done on entry: `snapshot`, `expiry_checked`
            return 0
        checked = (now or datetime.now(UTC)).isoformat()
        due = self.db.execute(
            "SELECT source,board,source_id,lifecycle_state FROM job_sources WHERE lifecycle_state IN ('active','unknown') AND julianday(json_extract(payload,'$.expires_at')) <= julianday(?)",
            (checked,),
        ).fetchall()
        if not due:  # the usual case: nothing to expire, so skip the writes and the extra scans
            self.db.commit()  # as before, finish any transaction the caller left open
            return 0
        self.db.commit()
        with self.write():
            due = self.db.execute(
                "SELECT source,board,source_id,lifecycle_state FROM job_sources WHERE lifecycle_state IN ('active','unknown') AND julianday(json_extract(payload,'$.expires_at')) <= julianday(?)",
                (checked,),
            ).fetchall()  # again: another program may have expired some meanwhile
            for row in due:
                self._event(
                    tuple(row[:3]), row[3], "expired", checked, {"reason": "explicit_expiry"}
                )
            affected = self.db.execute(
                "SELECT DISTINCT job_id FROM job_sources WHERE lifecycle_state IN ('active','unknown') AND julianday(json_extract(payload,'$.expires_at')) <= julianday(?)",
                (checked,),
            ).fetchall()
            cursor = self.db.execute(
                "UPDATE job_sources SET lifecycle_state='expired',closure_evidence=? WHERE lifecycle_state IN ('active','unknown') AND julianday(json_extract(payload,'$.expires_at')) <= julianday(?)",
                (json.dumps({"reason": "explicit_expiry", "evaluated_at": checked}), checked),
            )
            for row in affected:
                self._refresh_job(row[0])
            return cursor.rowcount

    def list_jobs(self, include_history=False, job_id=None, brief=False):
        """`brief` leaves the description out: only its first visible character is returned, so a
        caller can still tell an empty one. The full texts of all jobs take gigabytes."""
        self.expire_jobs()
        table = "job_details" if include_history else "discovery_jobs"
        if brief:
            blank = "' '||char(9,10,11,12,13,160)"
            names = [r[1] for r in self.db.execute(f"PRAGMA table_info({table})")]
            columns = ",".join(
                f"substr(ltrim(description,{blank}),1,1) AS description"
                if name == "description"
                else f'"{name}"'
                for name in names
            )
            query = f"SELECT {columns} FROM {table}"
            if job_id is not None:
                return [dict(r) for r in self.db.execute(query + " WHERE id=?", (job_id,))]
            return [dict(r) for r in self.db.execute(query + " ORDER BY id")]
        if job_id is not None:
            rows = self.db.execute(f"SELECT * FROM {table} WHERE id=?", (job_id,))
        else:
            rows = self.db.execute(f"SELECT * FROM {table} ORDER BY id")
        return [dict(r) for r in rows]

    def host_deadline(self, host):
        row = self.db.execute(
            "SELECT not_before FROM host_cooldowns WHERE host=?", (host,)
        ).fetchone()
        return row[0] if row else 0

    def defer_host(self, host, deadline):
        with self.db:
            self.db.execute(
                "INSERT INTO host_cooldowns VALUES (?,?) ON CONFLICT(host) DO UPDATE SET not_before=max(not_before,excluded.not_before)",
                (host, deadline),
            )

    def save_statistics(self, statistics):
        with self.db:
            self.db.execute(
                "INSERT INTO collection_runs(finished_at, statistics) VALUES (?, ?)",
                (datetime.now(UTC).isoformat(), statistics.model_dump_json()),
            )
