"""Cloud judging: export to a repo folder, check offline, import here (synthetic data only)."""

import json
import sqlite3
from contextlib import closing

from test_judge import CONFIG, DESCRIPTION, _verdict, _world

from job_scraper import judgecloud
from job_scraper.storage import Store


def _setup(tmp_path):
    database = tmp_path / "data" / "jobs.sqlite3"
    database.parent.mkdir()
    with Store(database) as store:
        ids = _world(store, one=DESCRIPTION, two=DESCRIPTION.replace("Python", "Python 3"))
    repo = tmp_path / "repo"
    judgments = tmp_path / "judgments"
    judgments.mkdir()
    (judgments / "JUDGING_RULES.md").write_text("rules", encoding="utf-8")
    return database, ids, repo, judgments


def _full_packet(repo, job_id):
    """The lean packet plus the CV file the judge reads once (what `_verdict` expects)."""
    path = next((repo / "packets").glob(f"*/{job_id}.packet.json"))
    packet = json.loads(path.read_text(encoding="utf-8"))
    cv = next(path.parent.glob("profile-*.json"))
    packet["profile"] = {**packet["profile"], **json.loads(cv.read_text(encoding="utf-8"))}
    return packet


def test_export_writes_jobs_packets_chunks_profile_and_the_checker(tmp_path):
    database, ids, repo, judgments = _setup(tmp_path)
    result = judgecloud.export_batch(
        database, CONFIG, repo, count=2, chunks=2, judgments_dir=judgments
    )
    assert sorted(result["exported"]) == sorted(ids.values()) and not result["refused"]
    assert len(result["chunks"]) == 2 and result["code_files"] > 10
    for job_id in ids.values():
        assert (repo / "jobs" / f"{job_id}.job.json").exists()
        assert list((repo / "packets").glob(f"chunk-*/{job_id}.packet.json"))
    assert (repo / "profile.json").exists() and (repo / "README.md").exists()
    assert (repo / "JUDGING_RULES.md").read_text(encoding="utf-8") == judgecloud.CLOUD_RULES
    assert (
        "Fixing checker problems" in judgecloud.CLOUD_RULES
        and "get_usage" not in judgecloud.CLOUD_RULES
    )
    assert (repo / ".gitignore").read_text(encoding="utf-8").startswith("__pycache__")
    assert "cffi" in (repo / "tool" / "requirements.txt").read_text(encoding="utf-8")
    # each chunk has its own packet folder holding only its jobs
    for name in result["chunks"]:
        ids = (repo / "chunks" / name).read_text(encoding="utf-8").split()
        folder = repo / "packets" / name.removesuffix(".txt")
        assert sorted(p.name.split(".")[0] for p in folder.glob("*.packet.json")) == sorted(ids)
    assert (repo / "tool" / "job_scraper" / "judgecheck.py").exists()
    assert (repo / "tool" / "requirements.txt").exists()
    packet = json.loads(
        next((repo / "packets").glob("*/*.packet.json")).read_text(encoding="utf-8")
    )
    assert packet["save_verdict_to"].startswith("verdicts") and "judgecheck" in packet["then_run"]
    assert "segments" not in packet["profile"]
    # a second export does not repeat jobs that are already in the repo
    again = judgecloud.export_batch(
        database, CONFIG, repo, count=2, chunks=1, judgments_dir=judgments
    )
    assert again["exported"] == []


def test_the_offline_check_and_the_import_agree_on_a_good_and_a_bad_verdict(tmp_path, capsys):
    database, ids, repo, judgments = _setup(tmp_path)
    judgecloud.export_batch(database, CONFIG, repo, count=2, chunks=1, judgments_dir=judgments)
    good_id, bad_id = ids["one"], ids["two"]
    (repo / "verdicts").mkdir()
    good = _verdict(_full_packet(repo, good_id))
    good["job_id"] = good_id
    (repo / "verdicts" / f"{good_id}.json").write_text(json.dumps(good), encoding="utf-8")
    bad = _verdict(_full_packet(repo, bad_id))
    bad["job_id"] = bad_id
    bad["requirements"][0]["verdict"] = "met"
    bad["requirements"][0]["job_quote"] = "words that are not in the posting"
    (repo / "verdicts" / f"{bad_id}.json").write_text(json.dumps(bad), encoding="utf-8")

    assert judgecloud.check_main(["--repo", str(repo), str(good_id)]) == 0
    assert "OK" in capsys.readouterr().out
    assert judgecloud.check_main(["--repo", str(repo), str(bad_id)]) == 1
    assert "PROBLEMS" in capsys.readouterr().out

    dry = judgecloud.import_verdicts(database, CONFIG, repo)
    assert dry["accepted"] == [good_id] and list(dry["rejected"]) == [bad_id]
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT count(*) FROM ai_assessments").fetchone()[0] == 0  # dry run
    done = judgecloud.import_verdicts(database, CONFIG, repo, apply=True)
    assert done["accepted"] == [good_id]
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT count(*) FROM ai_assessments").fetchone()[0] == 1
    # importing again saves nothing twice
    again = judgecloud.import_verdicts(database, CONFIG, repo, apply=True)
    assert again["accepted"] == [] and again["skipped"] == [good_id]
    assert "already saved" in judgecloud.render_import(again)


def test_the_bundled_checker_runs_on_its_own_from_the_repo_folder(tmp_path):
    """What a cloud judge does: PYTHONPATH=tool python -m job_scraper.judgecheck from the repo."""
    import os
    import subprocess
    import sys

    database, ids, repo, judgments = _setup(tmp_path)
    judgecloud.export_batch(database, CONFIG, repo, count=1, chunks=1, judgments_dir=judgments)
    job_id = ids["one"]
    (repo / "verdicts").mkdir()
    verdict = _verdict(_full_packet(repo, job_id))
    verdict["job_id"] = job_id
    (repo / "verdicts" / f"{job_id}.json").write_text(json.dumps(verdict), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(repo / "tool")}
    done = subprocess.run(
        [sys.executable, "-m", "job_scraper.judgecheck", "--repo", ".", str(job_id)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0 and f"{job_id}: OK" in done.stdout, done.stdout + done.stderr
    where = subprocess.run(
        [sys.executable, "-c", "import job_scraper, sys; print(job_scraper.__file__)"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert str(repo / "tool") in where.stdout  # it used the bundled copy, not the project


def test_a_rejudge_export_names_jobs_and_clears_their_old_verdict_files(tmp_path):
    database, ids, repo, judgments = _setup(tmp_path)
    judgecloud.export_batch(database, CONFIG, repo, count=2, chunks=1, judgments_dir=judgments)
    one, two = ids["one"], ids["two"]
    (repo / "verdicts").mkdir()
    (repo / "verdicts" / f"{one}.json").write_text("{}", encoding="utf-8")
    (repo / "verdicts" / f"{two}.skipped.txt").write_text("why", encoding="utf-8")
    again = judgecloud.export_batch(
        database, CONFIG, repo, count=0, chunks=1, judgments_dir=judgments, job_ids=[one, two]
    )
    assert sorted(again["exported"]) == sorted([one, two])
    assert not (repo / "verdicts" / f"{one}.json").exists()
    assert not (repo / "verdicts" / f"{two}.skipped.txt").exists()


def test_import_replace_saves_a_new_revision_only_for_the_named_jobs(tmp_path):
    database, ids, repo, judgments = _setup(tmp_path)
    judgecloud.export_batch(database, CONFIG, repo, count=2, chunks=1, judgments_dir=judgments)
    job_id = ids["one"]
    (repo / "verdicts").mkdir()
    verdict = _verdict(_full_packet(repo, job_id))
    verdict["job_id"] = job_id
    (repo / "verdicts" / f"{job_id}.json").write_text(json.dumps(verdict), encoding="utf-8")
    judgecloud.import_verdicts(database, CONFIG, repo, apply=True)
    plain = judgecloud.import_verdicts(database, CONFIG, repo, apply=True)
    assert plain["accepted"] == [] and plain["skipped"] == [job_id]
    redo = judgecloud.import_verdicts(database, CONFIG, repo, apply=True, replace=[job_id])
    assert redo["accepted"] == [job_id]
    with closing(sqlite3.connect(database)) as db:
        models = [r[0] for r in db.execute("SELECT model FROM ai_assessments ORDER BY id")]
    assert len(models) == 2 and models[1].endswith("-2")  # the old row stays
