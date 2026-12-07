"""Save a synthetic assessment through the production resolve, score and store path."""

from pathlib import Path

from job_scraper import matching
from job_scraper.candidate import CandidateProfile
from job_scraper.evidence import build_segments, build_skill_catalog
from job_scraper.models import Job
from job_scraper.requirements import ClassifiedRequirements, extract_requirements

JOB22 = Path(__file__).parent / "fixtures" / "job22_description.txt"
MODEL = "synthetic-model"


def job22():
    return Job(
        source="remotive",
        source_id="job22-fixture",
        company="Askable",
        title="Software Engineer, AI Coding Tasks",
        description=JOB22.read_text(encoding="utf-8"),
        workplace_type="remote",
        source_url="https://example.com/job22-fixture",
        attribution="Synthetic",
        attribution_url="https://example.com",
    )


def assess(store, config, label, job_id=None) -> dict:
    """`label(inventory)` returns the item classifications a labeler would give."""
    approved = matching._approved_profile(store)
    profile = CandidateProfile.model_validate(approved["profile"])
    candidate = matching.candidates(store, job_id=job_id)[0]
    fingerprint, _, content = matching._job_input(store, candidate)
    inventory = extract_requirements(content["description"])
    _, segments = build_segments(content, approved["profile"])
    result = matching._assessment(
        ClassifiedRequirements.model_validate({"items": label(inventory)}),
        inventory,
        segments,
        profile,
        build_skill_catalog(segments),
        config,
    )
    result["assessment_mode"] = "live"
    rules = matching._rule_hash(config)
    matching._save(store, candidate, approved, fingerprint, MODEL, rules, result, {})
    return {
        "result": result,
        "score": result["score"],
        "confidence": result["confidence"],
        "eligibility_status": candidate["eligibility_status"],
    }
