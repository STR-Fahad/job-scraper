"""Cross-source duplicate jobs: the same posting listed by two or more sources.

Two jobs are linked as copies when they have the same normalized company and title, come from
different sources (a repeat inside one source is a separate posting, usually another office) and
their descriptions overlap strongly. One exception (2026-12-16): an aggregator that lists the same
posting twice within an hour, with identical text and location (seen on Remote First Jobs, 16
seconds apart), is a re-listing and is linked. A repeat on a company board (Greenhouse, Ashby,
Lever), or one posted later (possibly the role advertised again), stays separate. The copy is *linked*, never merged or deleted: it keeps its
own row, assessments, answers and history, and the table `job_duplicates` records which job it
folds under.

Which job a copy folds under (the canonical job), in order: one you answered or applied on (such
a job is never folded away), a company board (Greenhouse, Ashby, Lever: the employer's own
posting, so its location and apply link are authoritative), one already judged, the longer
description, the lower id. Two aggregator-only copies that disagree on "worldwide" stay separate:
neither location is trustworthy enough to pick.

`link_duplicates` runs as part of `process` (Module 2) after each collection, so a new job that
copies a known one is linked at once, is left out of the judging plan and is folded on the
dashboard. The table is derived data, rewritten on every applied run.
"""

import json
import re
from collections import defaultdict
from datetime import UTC, datetime

from .countries import country_code

TABLE = "job_duplicates"
MIN_SIMILARITY = 0.7
ATS_SOURCES = frozenset({"greenhouse", "ashby", "lever"})
SAFE_CODES = frozenset({"UK", "US", "USA", "UAE"})

_COMPANY_SUFFIX = re.compile(
    r"\b(inc|incorporated|ltd|limited|llc|gmbh|ag|sa|bv|plc|corp|corporation|co|company|"
    r"s\.?r\.?l|pty|pte)\b\.?",
    re.I,
)
_TITLE_NOISE = re.compile(
    r"\((?:remote|m/?f/?[dx]|f/?m/?[dx]|all genders|w/?m/?[dx]|m/w/d|h/f|f/h)[^)]*\)", re.I
)
_WORLDWIDE = re.compile(r"worldwide|anywhere|global|world", re.I)


def normalize_company(value) -> str:
    text = re.sub(r"[^a-z0-9 ]", " ", (value or "").lower())
    return re.sub(r"\s+", " ", _COMPANY_SUFFIX.sub(" ", text)).strip()


def normalize_title(value) -> str:
    text = _TITLE_NOISE.sub(" ", (value or "").lower())
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+#. ]", " ", text)).strip()


def similarity(left: set, right: set) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def has_table(db) -> bool:
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone()
    )


def ensure_schema(store) -> bool:
    """Create the link table (additive only)."""
    if has_table(store.db):
        return False
    with store.db:
        store.db.execute(
            f"""CREATE TABLE IF NOT EXISTS {TABLE} (
            job_id INTEGER PRIMARY KEY,
            canonical_id INTEGER NOT NULL,
            similarity REAL NOT NULL,
            reason TEXT NOT NULL,
            linked_at TEXT NOT NULL
        )"""
        )
        store.db.execute(f"CREATE INDEX IF NOT EXISTS {TABLE}_canonical ON {TABLE}(canonical_id)")
    return True


def read_links(db) -> dict[int, int]:
    """job id -> the job it folds under (empty when nothing is linked yet).

    Only links whose kept job still has an active posting count. The table is rewritten by
    `process`; if the kept posting closes in between (a link check closes it), its copy must not
    stay hidden, so such a link is ignored until the next `process` re-elects a kept job.
    """
    if not has_table(db):
        return {}
    return {
        row[0]: row[1]
        for row in db.execute(
            f"SELECT d.job_id, d.canonical_id FROM {TABLE} d WHERE EXISTS "
            "(SELECT 1 FROM job_sources s WHERE s.job_id=d.canonical_id "
            "AND s.lifecycle_state='active')"
        )
    }


def _ids(db, table) -> set[int]:
    exists = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return {r[0] for r in db.execute(f"SELECT DISTINCT job_id FROM {table}")} if exists else set()


def _members(db) -> list[dict]:
    protected = _ids(db, "fit_feedback") | _ids(db, "job_applications")
    judged = _ids(db, "ai_assessments")
    rows = db.execute(
        "SELECT j.id, j.payload, group_concat(DISTINCT s.source) FROM jobs j "
        "JOIN job_sources s ON s.job_id=j.id WHERE s.lifecycle_state='active' GROUP BY j.id"
    ).fetchall()
    members = []
    for job_id, payload, sources in rows:
        data = json.loads(payload)
        if data.get("is_listed", True) is False:
            continue
        company, title = normalize_company(data.get("company")), normalize_title(data.get("title"))
        if not company or not title:
            continue
        description = data.get("description") or ""
        source_set = frozenset((sources or "").split(","))
        members.append(
            {
                "id": job_id,
                "key": (company, title),
                "sources": source_set,
                "ats": bool(source_set & ATS_SOURCES),
                "protected": job_id in protected,
                "judged": job_id in judged,
                "length": len(description),
                "words": frozenset(re.findall(r"\w+", description.lower())),
                "location": [str(x) for x in (data.get("location") or [])],
                "text": " ".join(description.split()),
                "posted": _when(data.get("posted_at")),
            }
        )
    return members


def _rank(member) -> tuple:
    return (
        not member["protected"],
        not member["ats"],
        not member["judged"],
        -member["length"],
        member["id"],
    )


def _location_conflict(a, b) -> bool:
    """Both name a place and exactly one of them says worldwide/anywhere."""
    if not a["location"] or not b["location"]:
        return False
    return bool(_WORLDWIDE.search(" ".join(a["location"]))) != bool(
        _WORLDWIDE.search(" ".join(b["location"]))
    )


def _countries(location) -> set[str] | None:
    """Countries a location names exactly, or None when it says worldwide or names none.

    Only exact country names or codes count (no city or fuzzy guesses); "Remote, Poland" names PL.
    """
    text = " ".join(location)
    if not text.strip() or _WORLDWIDE.search(text):
        return None
    found = set()
    for part in re.split(r"[,;/|()\n]| - | – ", text):
        part = part.strip()
        # Two- and three-letter codes are often states or regions ("CA", "DE" in "Remote, CA, US");
        # only a few unmistakable ones are read as countries.
        if not part or (len(part) <= 3 and part.upper() not in SAFE_CODES):
            continue
        code = country_code(part)
        if code:
            found.add(code)
    return found or None


def _country_conflict(a, b) -> bool:
    """Both name countries and none is shared: the same title posted for two countries."""
    left, right = _countries(a["location"]), _countries(b["location"])
    return bool(left and right and not left & right)


RELISTED_WITHIN = 3600  # seconds between two listings of one posting on one aggregator


def _when(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def _relisted(a, b) -> bool:
    """One aggregator listing one posting twice within an hour: same text and location, no board."""
    return (
        not (a["ats"] or b["ats"])
        and bool(a["text"])
        and a["text"] == b["text"]
        and a["location"] == b["location"]
        and a["posted"] is not None
        and b["posted"] is not None
        and abs((a["posted"] - b["posted"]).total_seconds()) <= RELISTED_WITHIN
    )


def find_links(db) -> tuple[list[dict], dict]:
    """(links, stats) for the active jobs in `db`. Pure: reads only."""
    groups = defaultdict(list)
    for member in _members(db):
        groups[member["key"]].append(member)
    links = []
    stats = {"groups": 0, "linked": 0, "kept_apart_locations": 0, "kept_apart_countries": 0}
    for members in groups.values():
        if len(members) < 2:
            continue
        stats["groups"] += 1
        canonical = []
        for member in sorted(members, key=_rank):
            target = None
            if not member["protected"]:
                for chosen in canonical:
                    if member["sources"] & chosen["sources"] and not _relisted(member, chosen):
                        continue  # same source: another posting, not a copy
                    score = similarity(member["words"], chosen["words"])
                    if score < MIN_SIMILARITY:
                        continue
                    if not (member["ats"] or chosen["ats"]) and _location_conflict(member, chosen):
                        stats["kept_apart_locations"] += 1
                        continue
                    if _country_conflict(member, chosen):  # also against a company board
                        stats["kept_apart_countries"] += 1
                        continue
                    target = (chosen, score)
                    break
            if target is None:
                canonical.append(member)
                continue
            chosen, score = target
            links.append(
                {
                    "job_id": member["id"],
                    "canonical_id": chosen["id"],
                    "similarity": round(score, 3),
                    "reason": f"same company and title; descriptions {score:.0%} alike",
                }
            )
    stats["linked"] = len(links)
    return links, stats


def link_duplicates(store, *, apply=False) -> dict:
    """Find copies; with `apply`, rewrite the link table."""
    links, stats = find_links(store.db)
    stats["applied"] = bool(apply)
    if apply:
        ensure_schema(store)
        now = datetime.now(UTC).isoformat()
        with store.db:
            store.db.execute("BEGIN IMMEDIATE")
            store.db.execute(f"DELETE FROM {TABLE}")
            store.db.executemany(
                f"INSERT INTO {TABLE} VALUES (?,?,?,?,?)",
                [
                    (x["job_id"], x["canonical_id"], x["similarity"], x["reason"], now)
                    for x in links
                ],
            )
    return stats


def examples(db, links, limit=15) -> list[dict]:
    """A few of the links with both jobs' company, title and sources, for a human to check."""
    out = []
    for link in links[: max(0, limit)]:
        pair = {}
        for role, job_id in (("copy", link["job_id"]), ("keeps", link["canonical_id"])):
            row = db.execute(
                "SELECT json_extract(j.payload,'$.company'), json_extract(j.payload,'$.title'), "
                "group_concat(DISTINCT s.source) FROM jobs j JOIN job_sources s ON s.job_id=j.id "
                "WHERE j.id=? GROUP BY j.id",
                (job_id,),
            ).fetchone()
            pair[role] = {"id": job_id, "company": row[0], "title": row[1], "sources": row[2]}
        out.append({**pair, "similarity": link["similarity"]})
    return out
