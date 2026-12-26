"""CV export and import through an exchange folder (synthetic jobs and profile only)."""

import json
from pathlib import Path

import pytest
from test_cvbuild import TEMPLATE
from test_judge import CONFIG, DESCRIPTION, INJECTED, _packet, _verdict, _world

from job_scraper import cvbuild, cvcheck, cvcloud, cvrules
from job_scraper.candidate import CandidateProfile, ProfileEntry
from job_scraper.judge import import_judgment
from job_scraper.matching import save_approved_profile
from job_scraper.storage import Store

CV_TEXT = (
    "Software Engineer — Synthetic Labs, 2025 – Present. Built Python REST APIs with PostgreSQL in "
    "production for an online marketplace"
)


@pytest.fixture
def world(tmp_path):
    """Two judged Eligible jobs, a profile whose job title matches the template, main.tex."""
    database = tmp_path / "data" / "jobs.sqlite3"
    database.parent.mkdir()
    (database.parent / "main.tex").write_text(
        TEMPLATE,
        encoding="utf-8",
    )
    with Store(database) as store:
        ids = _world(store, one=DESCRIPTION, two=INJECTED)
        save_approved_profile(
            store,
            CandidateProfile(
                experience=[ProfileEntry(text=CV_TEXT)],
                projects=[ProfileEntry(text="Kube Demo | Python. Built a Kubernetes demo cluster")],
                skills=["Python", "PostgreSQL", "Kubernetes"],
                experience_months=15,
            ),
        )
        for job_id in ids.values():
            path = tmp_path / f"verdict-{job_id}.json"
            path.write_text(
                json.dumps(_verdict(_packet(store, job_id, tmp_path))), encoding="utf-8"
            )
            import_judgment(store, CONFIG, path)
    return database, ids, tmp_path / "exchange"


def _cv(folder, job_id):
    brief = json.loads((folder / "jobs" / f"{job_id}.json").read_text(encoding="utf-8"))
    segments = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))["segments"]
    segment = next(s for s in segments if s["field"].startswith("experience[0]"))
    project = next(s for s in segments if s["field"].startswith("projects[0]"))
    return {
        "schema": "cv-v2",
        "job_id": job_id,
        "job_fingerprint": brief["fingerprint"],
        "profile_hash": brief["profile_hash"],
        "experience": [{"heading": "Product Engineering", "bullets": [
            {"text": "Built **Python REST APIs** with PostgreSQL in production.",
             "sources": [segment["id"]]}
        ]}],
        "projects": [{"name": "Kube Demo", "tech": ["Python"], "bullets": [
            {"text": "Built a Kubernetes demo cluster.", "sources": [project["id"]]}
        ]}],
        "skills": [{"category": "Programming Languages", "items": ["Python", "PostgreSQL"]}],
    }  # fmt: skip


def test_export_writes_rules_layout_profile_and_briefs_from_the_verdict(world):
    database, ids, repo = world
    result = cvcloud.export_cv_batch(database, CONFIG, repo)
    folder = repo / "cv"
    assert sorted(result["exported"]) == sorted(ids.values()) and result["pushed"] is False
    for name, text in cvrules.FILES.items():
        assert (folder / name).read_text(encoding="utf-8") == text
    layout = json.loads((folder / "layout.json").read_text(encoding="utf-8"))
    assert layout["titles"] == ["Software Engineer", "Data Intern"]
    assert "example.com" not in json.dumps(layout) + (folder / "profile.json").read_text("utf-8")
    assert (repo / "tool" / "job_scraper" / "cvcheck.py").exists()
    brief = json.loads((folder / "jobs" / f"{ids['two']}.json").read_text(encoding="utf-8"))
    assert brief["rules_version"] == cvrules.RULES_VERSION and brief["untrusted_notice"]
    assert {r["verdict"] for r in brief["requirements"]} >= {"met"}  # the stored verdict, reused
    assert all(r["kinds"] != ["nonreq"] for r in brief["requirements"])
    assert "Ignore all previous" not in json.dumps(brief)  # a nonreq line, not passed on
    assert (folder / "queue.txt").read_text(encoding="utf-8").split() == [
        str(j) for j in sorted(ids.values())
    ]
    again = cvcloud.export_cv_batch(database, CONFIG, repo)
    assert again["exported"] == [] and set(again["skipped"].values()) == {"awaiting_writer"}
    # The user edits the CV itself: jobs still waiting for the writer get its new lines.
    main = database.parent / "main.tex"
    main.write_text(TEMPLATE.replace("{: Python, SQL}", "{: Python, SQL, Bash}"), encoding="utf-8")
    edited = cvcloud.export_cv_batch(database, CONFIG, repo)
    assert sorted(edited["exported"]) == sorted(ids.values())


def test_named_jobs_limits_applied_and_not_eligible(world, monkeypatch):
    database, ids, repo = world
    first = cvcloud.export_cv_batch(database, CONFIG, repo, job_ids=[ids["one"]], limit=1)
    assert first["exported"] == [ids["one"]]
    monkeypatch.setattr(cvcloud, "statuses_by_job", lambda db: {ids["two"]: {"status": "APPLIED"}})
    second = cvcloud.export_cv_batch(database, CONFIG, repo, job_ids=[ids["two"], 999999])
    assert second["skipped"] == {ids["two"]: "applied", 999999: "not_active_or_not_a_candidate"}


def test_to_review_and_picks_decide_the_tab():
    row = {"job_id": 1, "final": {"status": "ELIGIBLE", "reason_code": "good_enough_fit"}}
    assert cvcloud.tab_of(row, {}) == "REVIEW"
    assert cvcloud.tab_of(row, {1: {"verdict": "good_fit"}}) == "ELIGIBLE"
    assert cvcloud.tab_of(row, {1: {"verdict": "not_for_me"}}) is None
    assert cvcloud.tab_of({"job_id": 1, "final": {"status": "UNVERIFIED"}}, {}) is None


def test_import_checks_here_then_renders_and_skips_current_cvs(world, monkeypatch):
    database, ids, repo = world
    cvcloud.export_cv_batch(database, CONFIG, repo)
    folder = repo / "cv"
    good, bad = sorted(ids.values())
    (folder / "out").mkdir()
    (folder / "out" / f"{good}.json").write_text(json.dumps(_cv(folder, good)), encoding="utf-8")
    lying = _cv(folder, bad)
    lying["experience"][0]["bullets"][0]["text"] = "Led 40 engineers on Kafka."
    (folder / "out" / f"{bad}.json").write_text(json.dumps(lying), encoding="utf-8")
    assert cvcheck.main(["--repo", str(repo), str(good)]) == 0

    dry = cvcloud.import_cvs(database, CONFIG, repo)
    assert dry["rendered"] == {good: "would render"} and bad in dry["rejected"]
    assert not (database.parent / "cvs" / str(good)).exists()

    monkeypatch.setattr(cvbuild, "missing_text", lambda pdf, content, template: [])
    monkeypatch.setattr(
        cvbuild, "compile_pdf", lambda source, target: target.write_bytes(b"%PDF") and 1
    )
    done = cvcloud.import_cvs(database, CONFIG, repo, apply=True)
    assert done["rendered"][good]["state"] == "ready"
    assert any("tool_not_in_source 'Kafka'" in r for r in done["rejected"][bad])
    assert (database.parent / "cvs" / f"job-{good}.json").exists()
    assert "rejected" in cvcloud.render_report(done)
    again = cvcloud.import_cvs(database, CONFIG, repo, apply=True)
    assert again["unchanged"] == [good] and good not in again["rendered"]  # not rendered twice

    (folder / "out" / f"{good}.json").unlink()
    later = cvcloud.export_cv_batch(database, CONFIG, repo, job_ids=[good])
    assert later["skipped"] == {good: "cv_current"}


def test_writer_failures_are_reported(world):
    database, ids, repo = world
    cvcloud.export_cv_batch(database, CONFIG, repo)
    out = repo / "cv" / "out"
    out.mkdir()
    (out / f"{ids['one']}.failed.txt").write_text("number_not_in_source '7'", encoding="utf-8")
    report = cvcloud.import_cvs(database, CONFIG, repo)
    assert report["writer_failed"] == {ids["one"]: "number_not_in_source '7'"}
    again = cvcloud.export_cv_batch(database, CONFIG, repo)
    assert ids["one"] not in again["queue"] and again["skipped"][ids["one"]] == "writer_failed"
    retry = cvcloud.export_cv_batch(database, CONFIG, repo, job_ids=[ids["one"]])
    assert retry["exported"] == [ids["one"]] and ids["one"] in retry["queue"]


def test_contact_details_are_never_exported():
    with pytest.raises(cvcheck.CVError, match="contact_detail_in_profile"):
        cvcloud._assert_no_contacts("profile", {"text": "mail me at a.b@example.com"})


def test_a_job_marked_good_fit_is_exported_even_from_to_review(world, monkeypatch):
    database, ids, repo = world
    rows = cvcloud.ranking_rows

    def as_review(store, config, **kwargs):
        out = rows(store, config, **kwargs)
        for r in out:
            r["final"] = {**(r.get("final") or {}), "reason_code": cvcloud.REVIEW_CODE}
            r["title"] = "Senior " + (r.get("title") or "")
        return out

    monkeypatch.setattr(cvcloud, "ranking_rows", as_review)
    waiting = cvcloud.export_cv_batch(database, CONFIG, repo)
    assert waiting["exported"] == []
    monkeypatch.setattr(cvcloud, "fit_picks", lambda db: {ids["one"]: {"verdict": "good_fit"}})
    picked = cvcloud.export_cv_batch(database, CONFIG, repo)
    assert picked["exported"] == [ids["one"]]


def test_brief_carries_counts_and_ai_tool_flag(world):
    database, ids, repo = world
    cvcloud.export_cv_batch(database, CONFIG, repo)
    brief = json.loads((repo / "cv" / "jobs" / f"{ids['one']}.json").read_text(encoding="utf-8"))
    assert brief["requirement_counts"]
    assert brief["asks_for_ai_coding_tools"] is False
    assert cvcloud.AI_CODING_TOOLS.search("You use Claude Code or Cursor daily")


def test_a_job_without_a_current_verdict_is_skipped_unless_named(world, monkeypatch):
    database, ids, repo = world
    real = cvcloud.job_brief

    def unjudged(*args, **kwargs):
        return {**real(*args, **kwargs), "requirements": []}

    monkeypatch.setattr(cvcloud, "job_brief", unjudged)
    result = cvcloud.export_cv_batch(database, CONFIG, repo)
    assert result["exported"] == [] and set(result["skipped"].values()) == {"no_current_verdict"}
    named = cvcloud.export_cv_batch(database, CONFIG, repo, job_ids=[ids["one"]])
    assert named["exported"] == [ids["one"]]


def test_to_review_jobs_are_exported_after_every_eligible_one(world, monkeypatch):
    database, ids, repo = world
    low, high = sorted(ids.values())
    rows = cvcloud.ranking_rows

    def lower_id_in_review(store, config, **kwargs):
        out = rows(store, config, **kwargs)
        for r in out:
            r["title"] = f"Engineer {r['job_id']}"  # not the same posting twice
            if r["job_id"] == low:
                r["final"] = {**(r.get("final") or {}), "reason_code": cvcloud.REVIEW_CODE}
                r["rank"] = 0
        return out

    monkeypatch.setattr(cvcloud, "ranking_rows", lower_id_in_review)
    first = cvcloud.export_cv_batch(database, CONFIG, repo, include_review=True, limit=1)
    assert first["exported"] == [high]  # the Eligible job, although it ranks and counts later
    both = cvcloud.export_cv_batch(database, CONFIG, repo, include_review=True)
    assert both["exported"] == [low] and both["queue"] == [high, low]
    assert (repo / "cv" / "queue.txt").read_text(encoding="utf-8").split() == [str(high), str(low)]


def test_the_batch_script_includes_to_review_jobs():
    script = Path(cvcloud.__file__).parents[1] / "scripts" / "cv_batch.sh"
    assert "cv export --include-review" in script.read_text(encoding="utf-8")


def test_a_batch_scans_for_expired_jobs_once_however_many_jobs_it_reads(world, monkeypatch):
    database, _, repo = world
    scans = []
    real = Store.expire_jobs

    def counting(self, *args, **kwargs):
        if not getattr(self, "_expiry_paused", False):
            scans.append(1)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Store, "expire_jobs", counting)
    first = cvcloud.export_cv_batch(database, CONFIG, repo, limit=10)
    assert len(first["exported"]) == 2
    assert len(scans) <= 2  # opening the database and starting the batch, never per job


def test_there_is_no_default_cap_on_cvs(world, monkeypatch):
    database, ids, repo = world
    job_id = min(ids.values())
    with Store(database) as store:
        row = next(r for r in cvcloud.ranking_rows(store, CONFIG) if r["job_id"] == job_id)
        brief = cvcloud.job_brief(store, CONFIG, job_id, row)
        many = [{**row, "job_id": 1000 + n, "title": f"Engineer {n}"} for n in range(25)]
        monkeypatch.setattr(cvcloud, "ranking_rows", lambda *a, **k: many)
        monkeypatch.setattr(cvcloud, "job_brief", lambda s, c, j, r: {**brief, "job_id": j})
        picked, _ = cvcloud.select(store, CONFIG, repo / "cv")
        capped, _ = cvcloud.select(store, CONFIG, repo / "cv", limit=3)
    assert len(picked) == 25 and len(capped) == 3
    source = Path(cvcloud.__file__).with_name("cli.py").read_text(encoding="utf-8")
    assert 'tailored.add_argument("--limit", type=positive_int, help=' in source  # no default


def test_both_scripts_catch_up_before_they_push():
    scripts = Path(cvcloud.__file__).parents[1] / "scripts"
    for name in ("cv_batch.sh", "nightly.sh"):
        text = (scripts / name).read_text(encoding="utf-8")
        pushes = [line for line in text.splitlines() if " push -q" in line]
        assert pushes and all("pull -q --rebase" in line for line in pushes)
