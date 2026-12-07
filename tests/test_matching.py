import hashlib
import json
from unittest.mock import MagicMock

import pytest
from assessing import assess

from job_scraper import candidate
from job_scraper.candidate import CandidateProfile, ProfileEntry, profile_hash, profile_json
from job_scraper.config import MatchingConfig
from job_scraper.matching import (
    _job_input,
    approve_profile,
    candidates,
    ensure_schema,
    export_profile,
    latest_profile,
)
from job_scraper.models import Job
from job_scraper.processing import process_jobs
from job_scraper.requirements import ClassifiedRequirements
from job_scraper.storage import Store


def _profile():
    return CandidateProfile(
        experience=[
            ProfileEntry(text="Software engineer using Python APIs", dates=["2023", "2025"])
        ],
        skills=["Python"],
        technologies=["Python"],
        experience_years=1.25,
    )


def _job(source_id="one", description=None):
    return Job(
        source="remotive",
        source_id=source_id,
        company="Synthetic Co",
        title="Python Software Engineer",
        description=description
        or (
            "Build Python APIs and deploy services. Required Python. "
            "1 year experience. Fully remote."
        ),
        workplace_type="remote",
        source_url=f"https://example.com/jobs/{source_id}",
        attribution="Synthetic",
        attribution_url="https://example.com",
    )


def _approve(store, tmp_path):
    ensure_schema(store)
    profile = _profile()
    with store.db:
        store.db.execute(
            "INSERT INTO candidate_profiles(created_at,approved,profile_hash,profile) VALUES (?,?,?,?)",
            ("2026-01-01", 0, profile_hash(profile), profile_json(profile)),
        )
    review = tmp_path / "review.json"
    export_profile(store, review)
    return approve_profile(store, review)


def test_pdf_extraction_is_local_sanitized_and_has_explicit_dates(monkeypatch, tmp_path):
    pdf = tmp_path / "cv.pdf"
    pdf.write_bytes(b"%PDF-1.4 synthetic")
    page = MagicMock()
    page.extract_text.return_value = """Jane Doe
    jane@example.com | +1 555 123 4567
    123 Main Street
    Experience
    Software engineer using Python, Jan 2023 - Present
    Skills
    Python, Django, SQL
    Projects
    Built API with Django in 2024
    Education
    BS Computer Science 2022
    """
    reader = MagicMock(is_encrypted=False, pages=[page])
    monkeypatch.setattr(candidate, "PdfReader", lambda _: reader)
    profile = candidate.extract_pdf(pdf)
    content = profile_json(profile)
    assert "Jane Doe" not in content
    assert "jane@example.com" not in content
    assert "555 123" not in content
    assert "Main Street" not in content
    assert "Jan 2023" in profile.experience[0].dates
    assert profile.experience_years is None
    assert "Python" in profile.technologies


def test_profile_approval_requires_review_and_rejects_pii(tmp_path):
    with Store(":memory:") as store:
        ensure_schema(store)
        review = tmp_path / "initial.json"
        review.write_text(profile_json(_profile()), encoding="utf-8")
        with pytest.raises(ValueError, match="Import and review"):
            approve_profile(store, review)
        _approve(store, tmp_path)
        assert latest_profile(store, approved_only=True)["approved"]
        malicious = tmp_path / "bad.json"
        data = _profile().model_dump()
        data["skills"].append("person@example.com")
        malicious.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError, match="contact or address"):
            approve_profile(store, malicious)


def test_weights_must_total_one_hundred():
    with pytest.raises(ValueError, match="total 100"):
        MatchingConfig(weights={"required_skills": 30})


def test_queue_separates_eligibility_and_lifecycle():
    with Store(":memory:") as store:
        store.upsert(_job())
        store.upsert(_job("us", "Must be based in the US. Build Python APIs."))
        process_jobs(store)
        queue = candidates(store)
        assert {r["job_id"] for r in queue} == {1}
        assert queue[0]["eligibility_status"] == "UNVERIFIED"
        store.db.execute("UPDATE job_sources SET lifecycle_state='unknown' WHERE source_id='one'")
        assert candidates(store) == []
        history = candidates(store, include_history=True)
        assert history[0]["lifecycle"] == "unknown"
        assert history[0]["historical"]
        hidden = _job("hidden")
        hidden.is_listed = False
        store.upsert(hidden)
        process_jobs(store)
        assert all(
            row["source_url"] != str(hidden.source_url)
            for row in candidates(store, include_history=True)
        )


def test_prefilter_keeps_plausible_role_without_module2_category():
    with Store(":memory:") as store:
        store.upsert(_job("generic", "Design and build data pipelines for analytics."))
        with store.db:
            store.db.execute(
                "UPDATE jobs SET payload=json_set(payload,'$.title','Member of Technical Staff')"
            )
        process_jobs(store)
        store.db.execute(
            "UPDATE job_classifications SET result=json_set(result,'$.categories',json('[]'),'$.status','UNVERIFIED')"
        )
        assert candidates(store)


def test_continued_experience_keeps_one_approved_duration():
    profile = CandidateProfile(
        experience=[
            ProfileEntry(
                text="Software engineer using Python APIs at Acme, 2025-Present",
                dates=["2025", "Present"],
            ),
            ProfileEntry(
                text="Software engineer using Python APIs at Acme, 2025-Present "
                "(continued responsibilities): built APIs",
                dates=["2025", "Present"],
            ),
        ],
        skills=["Python"],
        technologies=["Python"],
        experience_years=1.25,
    )
    with Store(":memory:") as store:
        store.upsert(_job())
        process_jobs(store)
        ensure_schema(store)
        with store.db:
            store.db.execute(
                "INSERT INTO candidate_profiles(created_at,approved,profile_hash,profile) VALUES (?,?,?,?)",
                ("2026-10-27", 1, profile_hash(profile), profile_json(profile)),
            )
        saved = assess(
            store,
            MatchingConfig(),
            lambda inventory: [
                {
                    "requirement_id": x.id,
                    "parts": [{"kind": "req"}, {"kind": "exp"}, {"kind": "duty"}]
                    if "Required Python" in x.text
                    else [{"kind": "nonreq"}],
                }
                for x in inventory
            ],
        )["result"]
        assert saved["score"] == 100
        assert saved["breakdown"]["experience"] == {
            "status": "scored",
            "matched": 1,
            "partial": 0,
            "unmatched": 0,
            "unverified": 0,
            "total": 1,
            "weight": 25,
            "points": 25.0,
        }


def test_job_only_pipeline_uses_the_skill_catalog_and_changes_no_job_data():
    profile = CandidateProfile(
        experience=[ProfileEntry(text="Built Python APIs professionally", dates=["2025"])],
        projects=[ProfileEntry(text="Created Rails APIs in a project", dates=["2024"])],
        skills=["Python", "Ruby on Rails"],
        experience_years=1.25,
    )
    description = (
        "Required Python and Docker.\nPreferred Rails.\n"
        "2+ years of professional software engineering.\nBuild Python APIs."
    )
    with Store(":memory:") as store:
        store.upsert(_job(description=description))
        process_jobs(store)
        ensure_schema(store)
        with store.db:
            store.db.execute(
                "INSERT INTO candidate_profiles(created_at,approved,profile_hash,profile) "
                "VALUES (?,?,?,?)",
                ("2026-10-27", 1, profile_hash(profile), profile_json(profile)),
            )
        tables = (
            "jobs",
            "job_sources",
            "job_classifications",
            "job_classification_history",
            "candidate_profiles",
        )
        before = {
            name: store.db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
            for name in tables
        }

        kinds = {
            "Required Python": "req",
            "Preferred Rails": "pref",
            "2+ years": "exp",
            "Build Python": "duty",
        }

        def label(inventory):
            return [
                {
                    "requirement_id": x.id,
                    "parts": [
                        {"kind": next((k for t, k in kinds.items() if t in x.text), "nonreq")}
                    ],
                }
                for x in inventory
            ]

        saved = assess(store, MatchingConfig(), label, job_id=1)["result"]
        assert all(
            store.db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall() == rows
            for name, rows in before.items()
        )
        assert saved["score"] == 55
        assert [x["match_state"] for x in saved["referenced_findings"]] == [
            "MATCHED",
            "UNMATCHED",
            "MATCHED",
            "UNMATCHED",
            "MATCHED",
        ]
        assert saved["referenced_findings"][2]["skill_support_level"] == "project"
        assert saved["signals"]["experience_requirements"][0]["matched"] is False


def test_classifications_reject_candidate_claims():
    item = {"requirement_id": "R001", "parts": [{"kind": "req"}], "candidate_skill_id": "S-x"}
    with pytest.raises(ValueError, match="candidate_skill_id"):
        ClassifiedRequirements.model_validate({"items": [item]})


def test_a_long_description_keeps_its_fingerprint_basis_and_is_read_whole():
    with Store(":memory:") as store:
        store.upsert(_job(description="Required Python. Build Python APIs. " * 400))
        process_jobs(store)
        queued = candidates(store)[0]
        payload = json.loads(store.db.execute("SELECT payload FROM jobs").fetchone()[0])
        fingerprint, _, content = _job_input(store, queued)
        assert content["description"] == payload["description"]
        assert len(content["description"]) > 12000
        # The formula saved verdicts were made with: shortened content plus the full text.
        basis = {
            "content": {**content, "description": payload["description"][:12000]},
            "full_description": payload["description"],
            "eligibility": queued["eligibility_status"],
            "lifecycle": queued["lifecycle"],
        }
        expected = hashlib.sha256(json.dumps(basis, sort_keys=True, default=str).encode())
        assert fingerprint == expected.hexdigest()
