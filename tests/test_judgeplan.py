"""The judging plan: cheap filters first, in tiers, nothing judged or skipped is queued again."""

from test_language import ENGLISH_POSTING, GERMAN_POSTING
from test_storage import job

from job_scraper import judgeplan, matching
from job_scraper.processing import process_jobs
from job_scraper.storage import Store

BODY = (
    "Build and maintain Python web APIs for our product. "
    + ENGLISH_POSTING
    + " Remote role open to candidates worldwide."
)


def add(store, source_id, title, description=BODY, **kw):
    store.upsert(
        job(
            source="remotive",
            board="",
            source_id=source_id,
            source_url=f"https://example.test/jobs/{source_id}",
            title=title,
            company=f"Co {source_id}",
            description=description,
            workplace_type=kw.get("workplace_type", "remote"),
        )
    )


def ids_by_title(store):
    return {
        r[0]: r[1] for r in store.db.execute("SELECT json_extract(payload,'$.title'), id FROM jobs")
    }


def test_the_plan_applies_every_cheap_filter_and_orders_by_tier(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    with Store(path) as store:
        add(store, "1", "Backend Python Engineer")
        add(store, "2", "Senior Backend Engineer")
        add(store, "3", "Backend Entwickler (m/w/d)", description=GERMAN_POSTING)
        add(store, "4", "Python Developer", description=BODY + " More text." * 3000)
        add(store, "5", "Site Reliability Engineer")
        add(store, "6", "Platform Specialist")
        add(store, "7", "Backend Developer Python")
        process_jobs(store)
        matching.ensure_schema(store)
        titles = ids_by_title(store)
        plan = judgeplan.build_plan(store, skipped={titles["Backend Developer Python"]})
    queued = [j["title"] for j in plan["jobs"]]
    assert queued == [
        "Backend Python Engineer",
        "Python Developer",  # a very long description is judged like any other
        "Platform Specialist",
        "Site Reliability Engineer",
    ]
    assert [j["tier"] for j in plan["jobs"]] == [1, 1, 2, 3]
    counts = plan["counts"]
    assert counts["senior title"] == 1 and counts["not English"] == 1
    assert counts["logged as skipped"] == 1
    assert counts["to judge"] == 4 and plan["tiers"] == {1: 2, 2: 1, 3: 1}


def test_a_judged_job_is_not_queued_again(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    with Store(path) as store:
        add(store, "1", "Backend Python Engineer")
        process_jobs(store)
        matching.ensure_schema(store)
        job_id = ids_by_title(store)["Backend Python Engineer"]
        fingerprint = matching._job_input(store, matching.candidates(store)[0])[0]
        with store.db:
            store.db.execute(
                "INSERT INTO ai_assessments(job_id,job_identity,profile_version,profile_hash,"
                "job_fingerprint,model,rule_hash,created_at,eligibility_status,score,result,"
                "token_usage) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    job_id,
                    "{}",
                    1,
                    "h",
                    fingerprint,
                    "claude-session-test",
                    "r",
                    "2026-12-01",
                    "UNVERIFIED",
                    10,
                    "{}",
                    "{}",
                ),
            )
        plan = judgeplan.build_plan(store)
        assert plan["jobs"] == [] and plan["counts"]["already judged"] == 1
        # the employer edits the posting: the verdict is for other text, so the job is planned again
        # even when an old hand-made plan lists it
        add(store, "1", "Backend Python Engineer", description=BODY + " Now also Django.")
        process_jobs(store)
        plan = judgeplan.build_plan(store, elsewhere={job_id})
        assert [j["job_id"] for j in plan["jobs"]] == [job_id] and plan["jobs"][0]["outdated"]
        assert plan["counts"]["of these, judged before but changed since"] == 1
        assert judgeplan.build_plan(store, skipped={job_id})["jobs"] == []


def test_logged_skips_ignore_parser_false_positives(tmp_path):
    (tmp_path / "BATCH1_PROGRESS.md").write_text(
        "- 11 | A | SKIPPED | German-language posting\n"
        "- 12 | B | SKIPPED | parser false positive (25 years)\n"
        "- 13 | C | INELIGIBLE | reason\n",
        encoding="utf-8",
    )
    assert judgeplan.logged_skips(tmp_path) == {11}


def test_write_plan_creates_the_chunked_file(tmp_path):
    path = tmp_path / "data" / "jobs.sqlite3"
    path.parent.mkdir()
    folder = tmp_path / "judgments"
    folder.mkdir()
    with Store(path) as store:
        for number in range(12):
            add(store, str(number), f"Backend Python Engineer {number}")
        process_jobs(store)
        matching.ensure_schema(store)
    result = judgeplan.write_plan(path, folder, today="2026-12-01", attempts=1)
    text = (folder / "NEW_COLLECTION_PLAN.md").read_text(encoding="utf-8")
    assert result["counts"]["to judge"] == 12
    assert "## Batch 201" in text and "- Chunk 1:" in text and "- Chunk 2:" in text
    assert text.count("tier 1") >= 12
