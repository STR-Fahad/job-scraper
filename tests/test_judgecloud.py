"""Cloud judging: export to a repo folder, check offline, import here (synthetic data only)."""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from test_judge import CONFIG, DESCRIPTION, _verdict, _world

from job_scraper import cli, judgecloud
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


def test_rejudge_queue_goes_first_and_leaves_the_file_as_it_is_exported(tmp_path):
    database, ids, repo, judgments = _setup(tmp_path)
    one, two = ids["one"], ids["two"]
    judgecloud.export_batch(database, CONFIG, repo, count=2, chunks=1, judgments_dir=judgments)
    (repo / "verdicts").mkdir()
    (repo / "verdicts" / f"{one}.json").write_text("{}", encoding="utf-8")
    queue = tmp_path / "rejudge_queue.txt"
    queue.write_text(f"{one}\n{two}\n{one}\n999999\n", encoding="utf-8")

    # count=1: only the first queued job goes, even though it was exported and judged before
    first = judgecloud.export_batch(
        database, CONFIG, repo, count=1, chunks=1, judgments_dir=judgments, queue=queue
    )
    assert first["exported"] == [one] and first["queue"] == {"exported": 1, "left": 2}
    assert queue.read_text(encoding="utf-8").split() == [str(two), "999999"]
    assert not (repo / "verdicts" / f"{one}.json").exists()  # sent back as unjudged

    second = judgecloud.export_batch(
        database, CONFIG, repo, count=5, chunks=1, judgments_dir=judgments, queue=queue
    )
    assert second["exported"] == [two] and list(second["refused"]) == [999999]
    assert second["queue"] == {"exported": 1, "left": 0}  # a refused id leaves too
    assert queue.read_text(encoding="utf-8") == ""

    # an empty or missing queue changes nothing
    queue.unlink()
    third = judgecloud.export_batch(
        database, CONFIG, repo, count=5, chunks=1, judgments_dir=judgments, queue=queue
    )
    assert third["exported"] == [] and "queue" not in third


def test_chunk_size_sets_jobs_per_chunk_and_the_chunk_count_follows(tmp_path):
    database, ids, repo, judgments = _setup(tmp_path)
    result = judgecloud.export_batch(
        database, CONFIG, repo, count=100000, chunks=20, judgments_dir=judgments, chunk_size=1
    )
    assert sorted(result["exported"]) == sorted(ids.values())
    assert len(result["chunks"]) == 2  # one job per chunk, not 20 chunks
    for name in result["chunks"]:
        assert len((repo / "chunks" / name).read_text(encoding="utf-8").split()) == 1


def test_export_scans_for_expired_jobs_once_not_per_job(tmp_path, monkeypatch):
    database, ids, repo, judgments = _setup(tmp_path)
    scans = []
    real = Store.expire_jobs

    def counted(self, now=None):
        if not self._reading:  # inside a snapshot the scan is skipped
            scans.append(1)
        return real(self, now)

    monkeypatch.setattr(Store, "expire_jobs", counted)
    judgecloud.export_batch(database, CONFIG, repo, count=2, chunks=1, judgments_dir=judgments)
    assert len(scans) == 2  # on opening the database and on entering the snapshot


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


def test_import_reports_progress_before_each_verdict_and_once_at_the_end(tmp_path):
    database, ids, repo, judgments = _setup(tmp_path)
    judgecloud.export_batch(database, CONFIG, repo, count=2, chunks=1, judgments_dir=judgments)
    job_id = ids["one"]
    (repo / "verdicts").mkdir()
    verdict = _verdict(_full_packet(repo, job_id))
    verdict["job_id"] = job_id
    (repo / "verdicts" / f"{job_id}.json").write_text(json.dumps(verdict), encoding="utf-8")
    seen = []
    judgecloud.import_verdicts(
        database, CONFIG, repo, apply=True, progress=lambda done, total: seen.append((done, total))
    )
    assert seen == [(0, 1), (1, 1)]
    seen.clear()  # with no verdict files there is only the final call
    (repo / "verdicts" / f"{job_id}.json").unlink()
    judgecloud.import_verdicts(
        database, CONFIG, repo, progress=lambda done, total: seen.append((done, total))
    )
    assert seen == [(0, 0)]


def _good_and_bad(tmp_path):
    """A repo with a good verdict (job `one`) and a bad one (job `two`), plus the cache file."""
    database, ids, repo, judgments = _setup(tmp_path)
    judgecloud.export_batch(database, CONFIG, repo, count=2, chunks=1, judgments_dir=judgments)
    (repo / "verdicts").mkdir()
    good_id, bad_id = ids["one"], ids["two"]
    good = _verdict(_full_packet(repo, good_id))
    good["job_id"] = good_id
    (repo / "verdicts" / f"{good_id}.json").write_text(json.dumps(good), encoding="utf-8")
    bad = _verdict(_full_packet(repo, bad_id))
    bad["job_id"] = bad_id
    bad["requirements"][0]["verdict"] = "met"
    bad["requirements"][0]["job_quote"] = "words that are not in the posting"
    (repo / "verdicts" / f"{bad_id}.json").write_text(json.dumps(bad), encoding="utf-8")
    return database, repo, good_id, bad_id, tmp_path / "data" / "verdict_sync_cache.json"


def _spy(monkeypatch):
    """Count how often the importer does the expensive per-job check."""
    calls = []
    original = judgecloud.judge._context

    def counting(store, config, job_id):
        calls.append(job_id)
        return original(store, config, job_id)

    monkeypatch.setattr(judgecloud.judge, "_context", counting)
    return calls


def test_unchanged_verdicts_are_not_rechecked_on_the_next_sync(tmp_path, monkeypatch):
    database, repo, good_id, bad_id, cache = _good_and_bad(tmp_path)
    first = judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    assert first["accepted"] == [good_id] and list(first["rejected"]) == [bad_id]
    assert "cached" not in first and cache.exists()
    calls = _spy(monkeypatch)
    second = judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    assert calls == [] and second["cached"] == 2
    assert second["skipped"] == [good_id] and second["accepted"] == []
    assert second["rejected"] == first["rejected"]  # a cached rejection is still reported


def test_without_a_cache_every_verdict_is_checked_every_time(tmp_path, monkeypatch):
    database, repo, good_id, bad_id, _ = _good_and_bad(tmp_path)
    judgecloud.import_verdicts(database, CONFIG, repo, apply=True)
    calls = _spy(monkeypatch)
    again = judgecloud.import_verdicts(database, CONFIG, repo, apply=True)
    assert set(calls) == {good_id, bad_id} and "cached" not in again


def test_a_changed_job_text_is_rechecked(tmp_path, monkeypatch):
    database, repo, good_id, bad_id, cache = _good_and_bad(tmp_path)
    judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    with closing(sqlite3.connect(database)) as db:
        payload = json.loads(
            db.execute("SELECT payload FROM jobs WHERE id=?", (good_id,)).fetchone()[0]
        )
        payload["description"] += "\nA new line the judge never saw."
        db.execute("UPDATE jobs SET payload=? WHERE id=?", (json.dumps(payload), good_id))
        db.commit()
    calls = _spy(monkeypatch)
    second = judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    assert set(calls) == {good_id} and second["cached"] == 1  # only the bad one stayed cached
    assert good_id in second["rejected"]  # the verdict no longer matches the changed text


def test_a_changed_verdict_file_is_rechecked(tmp_path, monkeypatch):
    database, repo, good_id, bad_id, cache = _good_and_bad(tmp_path)
    judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    path = repo / "verdicts" / f"{bad_id}.json"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    calls = _spy(monkeypatch)
    judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    assert set(calls) == {bad_id}


def test_a_cache_made_for_other_rules_or_profile_is_ignored(tmp_path, monkeypatch):
    database, repo, good_id, bad_id, cache = _good_and_bad(tmp_path)
    judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    for field in ("rules", "profile"):
        saved = json.loads(cache.read_text(encoding="utf-8"))
        saved[field] = "something else"
        cache.write_text(json.dumps(saved), encoding="utf-8")
        calls = _spy(monkeypatch)
        again = judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
        assert set(calls) == {good_id, bad_id} and "cached" not in again
        monkeypatch.undo()


def test_a_cached_skip_is_not_trusted_when_the_saved_assessment_is_gone(tmp_path):
    database, repo, good_id, bad_id, cache = _good_and_bad(tmp_path)
    judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    with closing(sqlite3.connect(database)) as db:
        db.execute("DELETE FROM ai_assessments WHERE job_id=?", (good_id,))
        db.commit()
    again = judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    assert again["accepted"] == [good_id]  # saved again, not skipped on the cache's word


def test_replace_and_dry_run_do_not_use_or_fill_the_cache_for_accepted_verdicts(tmp_path):
    database, repo, good_id, bad_id, cache = _good_and_bad(tmp_path)
    dry = judgecloud.import_verdicts(database, CONFIG, repo, cache_path=cache)
    assert dry["accepted"] == [good_id]
    assert str(good_id) not in json.loads(cache.read_text(encoding="utf-8"))["entries"]
    real = judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    assert real["accepted"] == [good_id]  # the dry run left nothing cached to skip it
    redo = judgecloud.import_verdicts(
        database, CONFIG, repo, apply=True, cache_path=cache, replace=[good_id]
    )
    assert redo["accepted"] == [good_id]  # a re-judge always goes through the full check


def test_cache_entries_expire_after_a_week(tmp_path):
    from datetime import UTC, datetime, timedelta

    from job_scraper.verdictcache import VerdictCache

    path = tmp_path / "cache.json"
    start = datetime(2026, 12, 1, tzinfo=UTC)
    cache = VerdictCache(path, "rules", "profile", now=start)
    cache.put(7, "f", "j", "skipped", fingerprint="x")
    cache.save()
    soon = VerdictCache(path, "rules", "profile", now=start + timedelta(days=6))
    assert soon.get(7, "f", "j")["outcome"] == "skipped"
    assert soon.get(7, "f", "other job text") is None and soon.get(7, "other file", "j") is None
    late = VerdictCache(path, "rules", "profile", now=start + timedelta(days=8))
    assert late.get(7, "f", "j") is None
    assert VerdictCache(path, "new rules", "profile", now=start).get(7, "f", "j") is None


def test_a_damaged_cache_file_is_ignored_not_fatal(tmp_path):
    database, repo, good_id, bad_id, cache = _good_and_bad(tmp_path)
    cache.write_text("{not json", encoding="utf-8")
    done = judgecloud.import_verdicts(database, CONFIG, repo, apply=True, cache_path=cache)
    assert done["accepted"] == [good_id]


def test_a_job_that_changed_after_its_verdict_is_exported_again_once(tmp_path):
    database, ids, repo, judgments = _setup(tmp_path)
    judgecloud.export_batch(database, CONFIG, repo, count=2, chunks=1, judgments_dir=judgments)
    (repo / "verdicts").mkdir()
    job_id = ids["one"]
    path = repo / "verdicts" / f"{job_id}.json"

    def judge_it():
        verdict = _verdict(_full_packet(repo, job_id))
        verdict["job_id"] = job_id
        path.write_text(json.dumps(verdict), encoding="utf-8")
        return judgecloud.import_verdicts(database, CONFIG, repo, apply=True)

    def export():
        return judgecloud.export_batch(
            database, CONFIG, repo, count=5, chunks=1, judgments_dir=judgments
        )["exported"]

    assert judge_it()["accepted"] == [job_id]
    assert export() == [] and path.exists()
    with closing(sqlite3.connect(database)) as db:
        for table, column in (("jobs", "id"), ("job_sources", "job_id")):
            payload = json.loads(
                db.execute(f"SELECT payload FROM {table} WHERE {column}=?", (job_id,)).fetchone()[0]
            )
            payload["company"] = "Acme Renamed"
            db.execute(
                f"UPDATE {table} SET payload=? WHERE {column}=?", (json.dumps(payload), job_id)
            )
        db.commit()
    assert export() == [job_id] and not path.exists()  # the outdated verdict makes way
    assert export() == []  # waiting for the judge: the same text is not sent twice
    for old in (repo / "packets").glob(f"*/{job_id}.packet.json"):
        if json.loads(old.read_text(encoding="utf-8"))["verdict_template"]["job_fingerprint"] != (
            judgecloud._exported_text(repo, job_id)
        ):
            old.unlink()
    final = judge_it()
    assert final["accepted"] == [job_id], final[
        "rejected"
    ]  # no `replace` needed: it is a verdict of new text
    assert export() == []


def test_the_nightly_export_count_is_one_the_command_accepts():
    script = (Path(__file__).parents[1] / "scripts" / "nightly.sh").read_text(encoding="utf-8")
    default = re.search(r"JUDGE_EXPORT_COUNT:-(\d+)", script)[1]
    assert cli.positive_int(default) == int(default)


def test_the_nightly_push_includes_removed_verdicts():
    script = (Path(__file__).parents[1] / "scripts" / "nightly.sh").read_text(encoding="utf-8")
    (added,) = re.findall(r'^\s*git -C "\$repo" add -A (.+)$', script, re.M)
    assert {"jobs", "packets", "chunks", "verdicts", "profile.json"} <= set(added.split())


def test_an_import_scans_for_expired_jobs_once(tmp_path, monkeypatch):
    database, ids, repo, judgments = _setup(tmp_path)
    judgecloud.export_batch(database, CONFIG, repo, count=2, chunks=1, judgments_dir=judgments)
    for job_id in ids.values():
        packet = _full_packet(repo, job_id)
        (repo / "verdicts").mkdir(exist_ok=True)
        (repo / "verdicts" / f"{job_id}.json").write_text(json.dumps(_verdict(packet)), "utf-8")
    scans = []
    real = Store.expire_jobs

    def counted(self, now=None):
        if not (self._reading or self._expiry_paused):
            scans.append(1)
        return real(self, now)

    monkeypatch.setattr(Store, "expire_jobs", counted)
    report = judgecloud.import_verdicts(database, CONFIG, repo, apply=True)
    assert len(report["accepted"]) == 1 and len(report["rejected"]) == 1  # as in the tests above
    assert len(scans) <= 2  # opening the database and the one scan before the verdicts


def test_a_verdict_for_an_older_profile_does_not_block_an_unsaved_job(tmp_path):
    database, ids, repo, judgments = _setup(tmp_path)

    def export():
        return judgecloud.export_batch(
            database, CONFIG, repo, count=10, chunks=1, judgments_dir=judgments
        )["exported"]

    assert sorted(export()) == sorted(ids.values())
    current = json.loads((repo / "profile.json").read_text(encoding="utf-8"))["profile_hash"]
    (repo / "verdicts").mkdir(exist_ok=True)
    old, waiting = (repo / "verdicts" / f"{ids[name]}.json" for name in ("one", "two"))
    old.write_text(json.dumps({"profile_hash": "older"}), encoding="utf-8")
    waiting.write_text(json.dumps({"profile_hash": current}), encoding="utf-8")

    assert export() == [ids["one"]] and not old.exists()  # sent back as unjudged
    assert waiting.exists()  # made for this profile: it only waits for the import
    assert export() == []  # once, not every night
