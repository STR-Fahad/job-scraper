"""Local CV profile review, the matching population and deterministic evidence scoring."""

import hashlib
import json
import re
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .candidate import (
    CandidateProfile,
    experience_summary,
    extract_pdf,
    profile_hash,
    profile_json,
)
from .config import MatchingConfig
from .evidence import EVIDENCE_VERSION, EvidenceError, atomic_skill, canonical_skill
from .experience import minimum_months
from .processing import inspect_results
from .requirements import VERSION as REQUIREMENT_VERSION
from .requirements import resolve_classifications

# Judgments depend on Module 2 only through each job's eligibility status, which is part of the job
# fingerprint, so a change to Module 2's rules must NOT make every saved judgment stale. This basis is
# part of the verdict cache key and stays fixed; change it only when judgments must be redone.
SCREENING_VERSION = "pakistan-0-3-v3.9"

PROMPT_VERSION = "match-v9"
ANALYSIS_SCHEMA_VERSION = "analysis-v7"
SCORING_VERSION = "score-v7"
# Only part of the job fingerprint, never a limit on what a judge reads. Changing it would make the
# saved verdicts of long postings stale.
FINGERPRINT_CHARS = 12000
COMPONENT_KINDS = {
    "required_skills": "req",
    "experience": "exp",
    "role_alignment": "duty",
    "preferred_projects": "pref",
}
CREDIT = {
    "MATCHED": Decimal(1),
    "PARTIAL": Decimal("0.5"),
    "UNMATCHED": Decimal(0),
    "UNVERIFIED": Decimal(0),
}
# Score at or above this value is reported as a high technical score. Uniform
# PARTIAL support scores 50, so "high" requires more than half credit throughout.
HIGH_SCORE = 60
SCORE_SEMANTICS = (
    "score: earned points / applicable category weight x 100 (technical evidence fit). "
    "evidence_coverage: weighted share of scored findings with a determined state "
    "(MATCHED, PARTIAL or UNMATCHED). score_ceiling: score if every UNVERIFIED finding "
    "were later confirmed. Neither is a hiring probability or employment eligibility."
)
ENGINEERING_TITLE = re.compile(
    r"\b(?:engineer|engineering|developer|programmer|software|backend|back.end|full.stack|"
    r"frontend|front.end|data|machine learning|ml|ai|llm|devops|sre|platform|"
    r"infrastructure|cloud|rails|python|architect|technical staff|tech lead|"
    r"java|javascript|typescript|react|node\.js|golang|ruby|php|django|fullstack|swe|"
    # not "business dev" (sales) or "medical/clinical coding" (records work)
    r"(?<!business )(?<!biz )dev|(?<!medical )(?<!clinical )coding)\b",
    re.I,
)
# Engineering disciplines that are not software: the title has "engineer" but the work is not.
NON_SOFTWARE_TITLE = re.compile(
    r"\b(?:mechanical|electrical|electronics?|civil|chemical|structural|hardware|manufacturing|"
    r"mechatronics?|semiconductor|halbleiter|process engineer|battery|high.voltage|field engineer|"
    r"field application|sales engineer|pre.?sales|presales|instruments?|thermo.mechanical|"
    r"signal processing|rf|optical|photonic|"
    # Checked on 2,041 judged jobs (2026-12-11): 52 of the 53 titles these words matched were
    # judged not software engineering. Marketing and go-to-market titles are left in on purpose
    # (e.g. "Software Engineer - Core Marketing Platforms").
    r"sales|strategist|community|audit|auditor|avionics|propulsion|flight control|microwave|"
    r"annotation|labell?ing|revenue operations|interior|stylist|business developer|bdr)\b",
    re.I,
)

# Job-board furniture and bare headings a judge sometimes labels as a skill: "Find more",
# "Jobs in United Kingdom on Arbeitnow", "Originally posted on Himalayas", "What we offer".
# They are never a qualification, so they leave the score instead of counting as unmet.
BOARD_OR_HEADING_TEXT = re.compile(
    r"\W*(?:find(?: more)?|about us|what we offer|preferred|requirements?|qualifications?"
    r"|himalayas|originally posted on\b.{0,60}"
    r"|(?:english speaking )?jobs in [\w .,'-]{2,40} on [\w.-]{2,30})\W*",
    re.I,
)


class Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)
    job_excerpt: str = Field(min_length=1)
    matched: bool
    profile_excerpt: str | None


class EvidencePair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str = Field(min_length=1)
    job_excerpt: str = Field(min_length=1)
    profile_excerpt: str = Field(min_length=1)


class JobEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str = Field(min_length=1)
    job_excerpt: str = Field(min_length=1)


class AnalysisSignals(BaseModel):
    model_config = ConfigDict(extra="forbid")
    required_skills: list[Requirement]
    preferred_skills_projects: list[Requirement]
    experience_requirements: list[Requirement]
    responsibilities: list[Requirement]
    matching_qualifications: list[EvidencePair]
    transferable_experience: list[EvidencePair]
    missing_qualifications: list[JobEvidence]
    eligibility_evidence: list[JobEvidence]
    unresolved_requirements: list[JobEvidence]


def _signals_from_resolved(items: list[dict]) -> AnalysisSignals:
    buckets = {name: [] for name in AnalysisSignals.model_fields}
    names = {
        "req": "required_skills",
        "pref": "preferred_skills_projects",
        "exp": "experience_requirements",
        "duty": "responsibilities",
        "match": "matching_qualifications",
        "transfer": "transferable_experience",
        "missing": "missing_qualifications",
        "eligibility": "eligibility_evidence",
        "unresolved": "unresolved_requirements",
    }
    for item in items:
        if item["kind"] in {"match", "transfer"} and not item["matched"]:
            continue
        if item["kind"] in {"req", "pref", "exp", "duty"}:
            value = Requirement(
                text=item["text"],
                job_excerpt=item["job_excerpt"],
                matched=item["matched"],
                profile_excerpt=item["profile_excerpt"],
            )
        elif item["kind"] in {"match", "transfer"}:
            value = EvidencePair(
                claim=item["text"],
                job_excerpt=item["job_excerpt"],
                profile_excerpt=item["profile_excerpt"],
            )
        else:
            value = JobEvidence(claim=item["text"], job_excerpt=item["job_excerpt"])
        buckets[names[item["kind"]]].append(value)
    return AnalysisSignals(**buckets)


def _percent(value: Decimal) -> int:
    return int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _comparison(item: dict) -> dict:
    return item.get("experience_comparison") or {}


def _numeric_experience(item: dict) -> bool:
    """A numeric experience finding. The quote alone ("18 months") has lost the wording
    that identifies a month quantity, so the recorded comparison decides; rows saved before
    comparisons existed fall back to reading the text."""
    return bool(_comparison(item)) or minimum_months(item["text"]) is not None


def _scored_items(items: list[dict], inventory) -> tuple[dict[str, list[dict]], list[dict]]:
    """Select the findings that enter each component; report every exclusion."""
    components = {name: [] for name in COMPONENT_KINDS}
    excluded = []
    sections = {item.id: item.section for item in inventory or []}
    general_years = any(
        x["kind"] == "exp" and "experience_state_from_approved_years" in x["derived_fields"]
        for x in items
    )
    strictest = {}
    for index, item in enumerate(items):
        if item["kind"] in {"req", "pref"} and "alternative_options" not in item:
            key = (item["kind"], canonical_skill(item["text"]))
            if atomic_skill(item["text"]):
                kept = strictest.get(key)
                if kept is None or CREDIT[item["match_state"]] < CREDIT[items[kept]["match_state"]]:
                    strictest[key] = index
    for index, item in enumerate(items):
        reason = None
        component = next((n for n, k in COMPONENT_KINDS.items() if k == item["kind"]), None)
        if item["kind"] in {"req", "pref"} and (
            not re.search(r"\w", item["text"]) or BOARD_OR_HEADING_TEXT.fullmatch(item["text"])
        ):
            reason = "job_board_or_heading_text"
        elif item["kind"] in {"req", "pref"} and "alternative_options" not in item:
            key = (item["kind"], canonical_skill(item["text"]))
            if key in strictest and strictest[key] != index:
                reason = "duplicate_skill_requirement"
        elif item["kind"] == "exp" and _comparison(item).get("requirement_kind") in {
            "preferred",
            "maximum",
        }:
            # A preferred level or an upper bound is not a minimum to satisfy or miss.
            reason = "experience_level_is_not_a_minimum"
        elif (
            item["kind"] == "exp"
            and _comparison(item).get("requirement_kind") == "employer_history"
        ):
            # "For over 30 years we've been making games": the employer's years, not a minimum.
            reason = "years_not_asked_of_candidate"
        elif item["kind"] == "exp" and general_years and not _numeric_experience(item):
            reason = "subsumed_by_numeric_experience_minimum"
        elif item["kind"] == "unresolved":
            # An unresolved line under an explicit heading is still a qualification:
            # it stays UNVERIFIED and counts against the score instead of vanishing.
            section = sections.get(item["job_evidence_id"])
            same_item = any(
                x["job_evidence_id"] == item["job_evidence_id"] and x["kind"] in {"req", "pref"}
                for x in items
            )
            if section in {"requirements", "preferred"} and not same_item:
                component = "required_skills" if section == "requirements" else "preferred_projects"
                item = {
                    **item,
                    "derived_fields": [*item["derived_fields"], "unresolved_item_scored"],
                }
        if component is None:
            continue
        if reason:
            excluded.append(
                {
                    "index": index,
                    "kind": item["kind"],
                    "job_evidence_id": item["job_evidence_id"],
                    "text": item["text"],
                    "reason": reason,
                }
            )
            continue
        components[component].append(item)
    return components, excluded


def score_resolved(
    items: list[dict], config: MatchingConfig, inventory=None, *, allow_unscored: bool = False
) -> dict:
    """Deterministic technical-evidence fit, normalized over applicable categories.

    `score` is earned points divided by the weight of applicable categories. A
    category is applicable when it has scored findings, or when the posting has a
    preferred section whose items were not extracted as preferences. Categories the
    posting never states are excluded, neither rewarded nor penalized. `raw_score`
    keeps the earlier fixed-100 formula for comparison. Confidence is reported
    separately: UNVERIFIED and UNMATCHED both earn zero points, but only UNMATCHED
    is determined evidence. Nothing here is a hiring probability or eligibility.
    """
    components, excluded = _scored_items(items, inventory)
    # The resolver checks direct job quotations, required skill and duty presence,
    # and every explicit numerical experience segment. Candidate gaps are scores,
    # not missing extraction. A posting need not specify years or preferences.
    # Since score-v7 a posting is scored from whichever of skills and duties it states (the
    # missing category is simply not applicable); only a posting with neither is unscored.
    has_skills = any(x["kind"] == "req" for x in components["required_skills"])
    has_duties = bool(components["role_alignment"])
    unscored = not has_skills and not has_duties
    if not allow_unscored and not (has_skills and has_duties):
        raise EvidenceError("coverage_validation", "findings", "incomplete_job_requirements")
    preferred_stated = any(
        item.section == "preferred" and not item.heading for item in inventory or []
    )
    weights = config.weights.model_dump()
    breakdown = {}
    raw = earned = applicable = determined = possible = Decimal(0)
    for name, group in components.items():
        weight = Decimal(weights[name])
        counts = {state: sum(item["match_state"] == state for item in group) for state in CREDIT}
        if group:
            status = "scored"
            points = weight * sum((CREDIT[x["match_state"]] for x in group), Decimal(0))
            points /= Decimal(len(group))
            known = weight * (len(group) - counts["UNVERIFIED"]) / Decimal(len(group))
            open_points = weight * counts["UNVERIFIED"] / Decimal(len(group))
        elif name == "preferred_projects" and preferred_stated:
            status, points, known, open_points = "stated_not_extracted", Decimal(0), 0, weight
        else:
            status, points, known, open_points = "not_stated", Decimal(0), 0, 0
        raw += points
        if status != "not_stated":
            applicable += weight
            earned += points
            determined += known
            possible += points + open_points
        breakdown[name] = {
            "status": status,
            "matched": counts["MATCHED"],
            "partial": counts["PARTIAL"],
            "unmatched": counts["UNMATCHED"],
            "unverified": counts["UNVERIFIED"],
            "total": len(group),
            "weight": weights[name],
            "points": float(points),
        }
    if applicable == 0 and not unscored:
        raise EvidenceError("coverage_validation", "weights", "no_applicable_weight")
    if unscored:
        # The posting states no scorable requirements or duties: there is nothing to score, so
        # the job gets no fit score and can never be Eligible on a score (see decision.py).
        score, coverage, ceiling = 0, 0, 100
    else:
        score = _percent(earned / applicable)
        coverage = _percent(determined / applicable)
        ceiling = _percent(possible / applicable)
    level = "high" if coverage >= 75 else "medium" if coverage >= 50 else "low"
    if unscored:
        interpretation = "unscored_no_stated_requirements"
    elif score >= HIGH_SCORE:
        interpretation = (
            "high_score_strong_evidence" if coverage >= 75 else "high_score_limited_evidence"
        )
    else:
        interpretation = (
            "low_score_confirmed_gaps" if coverage >= 75 else "low_score_unresolved_evidence"
        )
    return {
        "unscored": unscored,
        "score": score,
        "raw_score": int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
        "applicable_weight": int(applicable),
        "breakdown": breakdown,
        "scoring_coverage_weight": sum(weights[n] for n, g in components.items() if g),
        "confidence": {
            "evidence_coverage": coverage,
            "level": level,
            "score_ceiling": ceiling,
            "confirmed_shortfall": 100 - ceiling,
            "interpretation": interpretation,
            "counts": {
                state: sum(b[state.lower()] for b in breakdown.values()) for state in CREDIT
            },
        },
        "excluded_findings": excluded,
        "semantics": SCORE_SEMANTICS,
    }


def ensure_schema(store) -> None:
    if store.db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_assessments'"
    ).fetchone():
        return
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        store.db.execute("""CREATE TABLE IF NOT EXISTS ai_assessments (
            id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL, job_identity TEXT NOT NULL CHECK(json_valid(job_identity)),
            profile_version INTEGER NOT NULL, profile_hash TEXT NOT NULL,
            job_fingerprint TEXT NOT NULL, model TEXT NOT NULL, rule_hash TEXT NOT NULL,
            created_at TEXT NOT NULL, eligibility_status TEXT NOT NULL,
            score INTEGER NOT NULL CHECK(score BETWEEN 0 AND 100),
            result TEXT NOT NULL CHECK(json_valid(result)),
            token_usage TEXT NOT NULL CHECK(json_valid(token_usage)),
            UNIQUE(job_id,profile_hash,job_fingerprint,model,rule_hash))""")
        store.db.execute(
            "CREATE INDEX IF NOT EXISTS ai_assessments_job ON ai_assessments(job_id,created_at)"
        )


# The approved CV profile lives in one private JSON file next to the database (2026-12-11, user
# decision): it is static, so the database no longer stores it. `data/` and
# `candidate-profile*.json` are git-ignored. Fields: version, approved_at, previous_hashes
# (earlier approved profiles, for verdict carry-over) and profile. The hash is always recomputed.
PROFILE_FILE = "candidate-profile.json"
DRAFT_FILE = "candidate-profile-draft.json"


def profile_file(store_or_path) -> Path:
    raw = str(getattr(store_or_path, "path", store_or_path))
    if raw == ":memory:" or raw.startswith("file::memory:"):
        # An in-memory store (tests) keeps its profile in its own temporary folder.
        folder = getattr(store_or_path, "_profile_dir", None)
        if folder is None:
            import tempfile

            folder = tempfile.mkdtemp(prefix="job-scraper-profile-")
            store_or_path._profile_dir = folder
        return Path(folder) / PROFILE_FILE
    return Path(raw).parent / PROFILE_FILE


def _draft_file(store) -> Path:
    return profile_file(store).with_name(DRAFT_FILE)


def read_profile_file(path: Path) -> dict | None:
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    profile = CandidateProfile.model_validate(data["profile"])
    return {
        "version": data["version"],
        "approved": True,
        "approved_at": data.get("approved_at"),
        "profile_hash": profile_hash(profile),
        "previous_hashes": list(data.get("previous_hashes") or []),
        "experience": experience_summary(data["profile"]),
        "profile": data["profile"],
    }


def save_approved_profile(store, profile: CandidateProfile | dict) -> dict:
    """Write `profile` as the new approved version (the old hash is kept for carry-over)."""
    if not isinstance(profile, CandidateProfile):
        profile = CandidateProfile.model_validate(profile)
    path = profile_file(store)
    current = read_profile_file(path)
    previous = current["previous_hashes"] if current else []
    if current and current["profile_hash"] not in previous:
        previous = [*previous, current["profile_hash"]]
    data = {
        "version": (current["version"] if current else 0) + 1,
        "approved_at": datetime.now(UTC).isoformat(),
        "previous_hashes": previous,
        "profile": json.loads(profile_json(profile)),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return read_profile_file(path)


def approved_hashes(store) -> set[str]:
    """Hashes of the approved profile and every earlier approved one."""
    current = read_profile_file(profile_file(store))
    return {current["profile_hash"], *current["previous_hashes"]} if current else set()


def import_profile(store, path: Path) -> dict:
    try:
        profile = extract_pdf(path)
    except ValidationError:
        raise ValueError("CV extraction produced invalid or overly long content") from None
    draft = _draft_file(store)
    draft.parent.mkdir(parents=True, exist_ok=True)
    draft.write_text(profile_json(profile), encoding="utf-8")
    return {
        "draft": str(draft),
        "approved": False,
        "experience": profile.experience_summary(),
        "profile": profile.model_dump(),
    }


def latest_profile(store, *, approved_only=False) -> dict | None:
    draft = _draft_file(store)
    if not approved_only and draft.exists():
        data = json.loads(draft.read_text(encoding="utf-8"))
        return {
            "version": None,
            "approved": False,
            "profile_hash": profile_hash(CandidateProfile.model_validate(data)),
            "experience": experience_summary(data),
            "profile": data,
        }
    return read_profile_file(profile_file(store))


def approve_profile(store, path: Path) -> dict:
    if path.stat().st_size > 100_000:
        raise ValueError("Reviewed profile JSON exceeds 100 KB")
    try:
        profile = CandidateProfile.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError:
        raise ValueError("Reviewed profile JSON is invalid") from None
    saved = save_approved_profile(store, profile)
    _draft_file(store).unlink(missing_ok=True)
    return {
        "version": saved["version"],
        "approved": True,
        "profile_hash": saved["profile_hash"],
        "experience": saved["experience"],
        "file": str(profile_file(store)),
    }


def export_profile(store, path: Path) -> dict:
    row = latest_profile(store)
    if not row:
        raise ValueError("No profile has been imported")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise ValueError("Review file already exists; choose another path")
    reviewed = CandidateProfile.model_validate(row["profile"]).model_dump()
    path.write_text(json.dumps(reviewed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"path": str(path), "version": row["version"], "experience": row["experience"]}


def _relevant(job: dict, classification: dict) -> bool:
    """A software-engineering title. A description alone (for example "build services" in a
    sales, finance or design posting) does not make a job engineering-relevant."""
    title = job.get("title") or ""
    if NON_SOFTWARE_TITLE.search(title):
        return False
    return bool(classification.get("categories")) or bool(ENGINEERING_TITLE.search(title))


def picked_jobs(db) -> set[int]:
    """Jobs the user added by link (`mylinks`); empty before the first one."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='link_requests'").fetchone():
        return set()
    query = "SELECT job_id FROM link_requests WHERE job_id IS NOT NULL"
    return {row[0] for row in db.execute(query)}


def candidates(
    store, *, include_history=False, job_id=None, screened=None, jobs=None
) -> list[dict]:
    """The jobs worth judging. `screened` (id -> `inspect_results` entry) and `jobs` (a brief
    `list_jobs`) may be passed by a caller that has already read them."""
    if screened is None:
        screened = {
            row["job_id"]: row
            for row in inspect_results(store, include_history=include_history, job_id=job_id)
        }
    if jobs is None:
        jobs = store.list_jobs(include_history, job_id=job_id, brief=True)
    picked = picked_jobs(store.db)
    output = []
    for job in jobs:
        if job.get("is_listed") != 1:
            continue
        if job_id is not None and job["id"] != job_id:
            continue
        screening = screened.get(job["id"], {})
        status = screening.get("status", "UNVERIFIED")
        chosen = job["id"] in picked  # added by hand: the filters do not apply
        if status == "INELIGIBLE" and not chosen:
            continue
        classification = screening.get("classification") or {}
        if not (chosen or _relevant(job, classification)):
            continue
        if not (job.get("description") or "").strip():
            continue
        output.append(
            {
                "job_id": job["id"],
                "title": job["title"],
                "company": job["company"],
                "lifecycle": job["status"],
                "historical": job["status"] != "active",
                "eligibility_status": status,
                "classification_stale": screening.get("stale", True),
                "source_url": job["source_url"],
            }
        )
    return output


def _job_input(store, candidate: dict) -> tuple[str, str, dict]:
    row = store.db.execute("SELECT payload FROM jobs WHERE id=?", (candidate["job_id"],)).fetchone()
    payload = json.loads(row[0])
    content = {
        "title": payload["title"],
        "company": payload["company"],
        "description": payload.get("description", ""),
        "location": payload.get("location", []),
        "restrictions": payload.get("restrictions", {}),
        "workplace_type": payload.get("workplace_type", "unknown"),
    }
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "content": {**content, "description": content["description"][:FINGERPRINT_CHARS]},
                "full_description": payload.get("description", ""),
                "eligibility": candidate["eligibility_status"],
                "lifecycle": candidate["lifecycle"],
            },
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()
    # Non-description metadata can contain eligibility evidence, so it is part of the quote source.
    return fingerprint, json.dumps(content, ensure_ascii=False), content


def _rule_hash(config: MatchingConfig, *, scoring=None, evidence=None) -> str:
    """Cache rule identity; scoring/evidence overrides reproduce an older row's hash."""
    return hashlib.sha256(
        json.dumps(
            {
                "prompt": PROMPT_VERSION,
                "schema": ANALYSIS_SCHEMA_VERSION,
                "scoring": scoring or SCORING_VERSION,
                "evidence": evidence or EVIDENCE_VERSION,
                "requirements": REQUIREMENT_VERSION,
                "screening": SCREENING_VERSION,
                "weights": config.weights.model_dump(),
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()


def _assessment(
    classifications, inventory, profile_segments, profile, catalog, config, *, allow_unscored=False
) -> dict:
    """Production evidence resolution and scoring for validated item classifications."""
    normalizations: list[dict] = []
    resolved = resolve_classifications(
        classifications,
        inventory,
        profile_segments,
        None,
        catalog,
        experience_months=profile.experience_months,
        notes=normalizations,
        allow_unscored=allow_unscored,
    )
    return {
        **score_resolved(resolved, config, inventory, allow_unscored=allow_unscored),
        "signals": _signals_from_resolved(resolved).model_dump(),
        "referenced_findings": resolved,
        "requirement_classifications": [item.model_dump() for item in classifications.items],
        "classification_normalizations": normalizations,
        "prompt_version": PROMPT_VERSION,
        "schema_version": ANALYSIS_SCHEMA_VERSION,
        "scoring_version": SCORING_VERSION,
        "evidence_version": EVIDENCE_VERSION,
    }


def _save(store, candidate, approved, fingerprint, model, rules, result, usage) -> int:
    with store.db:
        return store.db.execute(
            """INSERT INTO ai_assessments
            (job_id,job_identity,profile_version,profile_hash,job_fingerprint,model,
             rule_hash,created_at,eligibility_status,score,result,token_usage)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                candidate["job_id"],
                json.dumps(candidate),
                approved["version"],
                approved["profile_hash"],
                fingerprint,
                model,
                rules,
                datetime.now(UTC).isoformat(),
                candidate["eligibility_status"],
                result["score"],
                json.dumps(result),
                json.dumps(usage),
            ),
        ).lastrowid


def _approved_profile(store) -> dict:
    approved = latest_profile(store, approved_only=True)
    if not approved:
        raise ValueError(f"Approve a reviewed profile first (expected {profile_file(store)})")
    return approved
