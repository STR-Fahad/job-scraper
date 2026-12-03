import json
from pathlib import Path
from types import SimpleNamespace

from job_scraper import judgesync


def _settings(tmp_path):
    (tmp_path / "data").mkdir()
    return SimpleNamespace(database=tmp_path / "data" / "jobs.sqlite3", matching=object())


def test_skips_when_there_is_no_judging_repo(tmp_path):
    report = judgesync.sync_verdicts(_settings(tmp_path))
    assert "skipped" in report
    assert judgesync.summary(report).startswith("Verdict sync skipped")


def test_pulls_then_imports_and_summarises(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    repo = tmp_path / "work" / "judging-repo"
    (repo / ".git").mkdir(parents=True)
    calls = []
    monkeypatch.setattr(judgesync, "_pull", lambda r: calls.append(("pull", r)) or "pulled")

    def fake_import(database, config, path, **kwargs):
        calls.append(("import", kwargs["apply"]))
        return {"accepted": [1, 2], "rejected": {3: "bad"}, "skipped": [4]}

    monkeypatch.setattr(judgesync, "import_verdicts", fake_import)
    report = judgesync.sync_verdicts(settings)
    assert calls == [("pull", repo.resolve()), ("import", True)]
    assert report["import"] == {"accepted": 2, "rejected": {"3": "bad"}, "already_saved": 1}
    line = judgesync.summary(report)
    assert "2 new verdicts saved" in line and "1 rejected" in line


def test_a_failed_pull_does_not_stop_the_import(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    (tmp_path / "work" / "judging-repo" / ".git").mkdir(parents=True)

    def boom(repo):
        raise RuntimeError("no network")

    monkeypatch.setattr(judgesync, "_pull", boom)
    monkeypatch.setattr(
        judgesync,
        "import_verdicts",
        lambda *a, **k: {"accepted": [], "rejected": {}, "skipped": []},
    )
    report = judgesync.sync_verdicts(settings)
    assert report["pull"].startswith("failed: RuntimeError")
    assert report["import"]["accepted"] == 0
    assert "Problems: pull: failed" in judgesync.summary(report)


def test_run_and_log_writes_one_json_line(tmp_path):
    settings = _settings(tmp_path)
    said = []
    judgesync.run_and_log(settings, say=said.append)
    log = Path(settings.database).parent / judgesync.LOG_NAME
    assert json.loads(log.read_text(encoding="utf-8").splitlines()[-1])["skipped"]
    assert said and said[0].startswith("Verdict sync skipped")


def test_the_sync_uses_the_cache_next_to_the_database_and_logs_what_it_skipped(
    tmp_path, monkeypatch
):
    settings = _settings(tmp_path)
    (tmp_path / "work" / "judging-repo" / ".git").mkdir(parents=True)
    monkeypatch.setattr(judgesync, "_pull", lambda r: "up to date")
    seen = {}

    def fake_import(database, config, path, **kwargs):
        seen.update(kwargs)
        return {"accepted": [5], "rejected": {}, "skipped": [1, 2, 3], "cached": 3}

    monkeypatch.setattr(judgesync, "import_verdicts", fake_import)
    report = judgesync.sync_verdicts(settings)
    assert seen["cache_path"] == tmp_path / "data" / "verdict_sync_cache.json"
    assert report["import"] == {
        "accepted": 1,
        "rejected": {},
        "already_saved": 3,
        "not_rechecked": 3,
    }
