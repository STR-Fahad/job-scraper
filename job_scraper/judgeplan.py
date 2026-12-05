"""Build the list of jobs worth judging after a collection (no network, no Gemini).

The judge reads the full posting, which is slow, so the cheap filters run first. A job is left out
of the plan when it:
  * already has a session judgment of its current text, or was logged as skipped (a job whose
    text or status changed after it was judged has no valid verdict, so it is planned again),
  * is a copy of another source's posting (`duplicates`: linked by `process`, folded under the
    job it copies, which is judged instead),
  * has a senior-type title (staff, lead, manager, architect, ...), see `decision.SENIOR_TITLE`,
  * is clearly not written in English (`language.foreign_language`),
  * has a description over `MAX_DESCRIPTION` characters (too long for one judging packet),
  * is not active and listed, or is not in the matching population (Module 2 Ineligible, not
    engineering-relevant, no description).
The rest are ordered in three tiers: titles matching the profile, other titles, then profile-gap
titles (SRE, DevOps, embedded, mobile, ...). Remote-labelled jobs come first within a tier.
"""

import json
import re
import time
from collections import Counter
from pathlib import Path

from . import matching
from .decision import PROFILE_GAP_TITLE, SENIOR_TITLE
from .duplicates import read_links
from .judge import MODEL_PREFIX
from .language import foreign_language
from .storage import Store

MAX_DESCRIPTION = 12000
CHUNK = 10
CHUNKS_PER_BATCH = 5
FIRST_BATCH = 201
PROFILE_TITLE = re.compile(
    r"python|backend|back-end|full[- ]?stack|software (?:engineer|developer)|web developer|junior|"
    r"entry|graduate|associate|ai engineer|ml engineer|machine learning|data engineer|\bapi\b|"
    r"platform engineer|application engineer|developer",
    re.I,
)
PLAN_FILES = ("NEW_POOL_PLAN.md", "OFFICE87_PLAN.md", "MASTER_PLAN.md", "LOCATION_REJUDGE_PLAN.md")


def logged_skips(folder) -> set[int]:
    """Job ids a judging progress file recorded as skipped (a parser false positive is retried)."""
    skipped = set()
    for path in Path(folder).glob("BATCH*_PROGRESS.md"):
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r"- (\d+) \|", line)
            lowered = line.lower()
            if match and "skip" in lowered and "parser false positive" not in lowered:
                skipped.add(int(match.group(1)))
    return skipped


def planned_elsewhere(folder) -> set[int]:
    """Job ids already listed in the older hand-made plan files (left where they are)."""
    ids = set()
    for name in PLAN_FILES:
        path = Path(folder) / name
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("- Chunk"):
                ids |= {int(x) for x in re.findall(r"\d+", line.split(":", 1)[1])}
    return ids


def tier(title) -> int:
    if PROFILE_GAP_TITLE.search(title or ""):
        return 3
    return 1 if PROFILE_TITLE.search(title or "") else 2


def build_plan(store, *, skipped=frozenset(), elsewhere=frozenset()) -> dict:
    """The jobs to judge, in order, and how many each filter removed."""
    judged: dict[int, set[str]] = {}
    for job_id, fingerprint in store.db.execute(
        "SELECT DISTINCT job_id, job_fingerprint FROM ai_assessments WHERE model LIKE ?",
        (MODEL_PREFIX + "%",),
    ):
        judged.setdefault(job_id, set()).add(fingerprint)
    copies = read_links(store.db)
    left_out, rows = Counter(), []
    for job in matching.candidates(store):
        left_out["population"] += 1
        job_id = job["job_id"]
        fingerprint = matching._job_input(store, job)[0] if job_id in judged else None
        outdated = fingerprint is not None and fingerprint not in judged[job_id]
        if job_id in judged and not outdated:
            left_out["already judged"] += 1
        elif job_id in skipped:
            left_out["logged as skipped"] += 1
        elif job_id in elsewhere and not outdated:  # an old plan covers the old text only
            left_out["already in an older plan"] += 1
        elif job_id in copies:
            left_out["copy of another source's job"] += 1
        elif job["lifecycle"] != "active":
            left_out["not active"] += 1
        elif SENIOR_TITLE.search(job["title"] or ""):
            left_out["senior title"] += 1
        else:
            payload = json.loads(
                store.db.execute("SELECT payload FROM jobs WHERE id=?", (job_id,)).fetchone()[0]
            )
            description = payload.get("description") or ""
            if len(description) > MAX_DESCRIPTION:
                left_out["description too long"] += 1
            elif foreign_language(f"{job['title']} {description}"):
                left_out["not English"] += 1
            else:
                rows.append(
                    {
                        "job_id": job_id,
                        "outdated": fingerprint if outdated else None,
                        "title": job["title"],
                        "company": job["company"],
                        "workplace": payload.get("workplace_type", "unknown"),
                        "tier": tier(job["title"]),
                    }
                )
    rows.sort(key=lambda r: (r["tier"], r["workplace"] != "remote", r["job_id"]))
    left_out["to judge"] = len(rows)
    left_out["of these, judged before but changed since"] = sum(bool(r["outdated"]) for r in rows)
    return {"jobs": rows, "counts": dict(left_out), "tiers": dict(Counter(r["tier"] for r in rows))}


def render_plan(plan, today) -> str:
    lines = [
        f"# New collection plan ({today})",
        "",
        "Made by `judging-plan` after a collection. Jobs that passed the cheap filters (see",
        "`job_scraper/judgeplan.py`): engineering-relevant, Module 2 not Ineligible, active, English,",
        f"description of {MAX_DESCRIPTION:,} characters or fewer, no senior-type title. Tier 1 first",
        "(titles that match the profile), then tier 2, then tier 3 (profile-gap titles).",
        "`next_jobs.py` reads this file after NEW_POOL_PLAN.md.",
    ]
    jobs = plan["jobs"]
    for number, start in enumerate(range(0, len(jobs), CHUNK)):
        if number % CHUNKS_PER_BATCH == 0:
            lines += ["", f"## Batch {FIRST_BATCH + number // CHUNKS_PER_BATCH}"]
        ids = ", ".join(str(j["job_id"]) for j in jobs[start : start + CHUNK])
        lines.append(f"- Chunk {number % CHUNKS_PER_BATCH + 1}: {ids}")
    lines += ["", "## Titles (orientation)", ""]
    lines += [
        f"- {j['job_id']} | tier {j['tier']} | {j['title']} | {j['company']} | {j['workplace']}"
        for j in jobs
    ]
    return "\n".join(lines) + "\n"


def write_plan(database, folder, *, today, attempts=40, wait=15) -> dict:
    """Build and write `NEW_COLLECTION_PLAN.md` in `folder`; waits while another program writes."""
    folder = Path(folder)
    for attempt in range(attempts):
        try:
            with Store(database) as store:
                plan = build_plan(
                    store, skipped=logged_skips(folder), elsewhere=planned_elsewhere(folder)
                )
            break
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(wait)
    target = folder / "NEW_COLLECTION_PLAN.md"
    target.write_text(render_plan(plan, today), encoding="utf-8")
    return {**plan, "file": str(target)}
