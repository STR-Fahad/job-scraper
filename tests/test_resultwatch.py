import subprocess
from types import SimpleNamespace

import pytest

from job_scraper import resultwatch


def git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.fixture
def repos(tmp_path):
    """A bare origin, the server clone under work/judging-repo, and a cloud clone that pushes."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    cloud = tmp_path / "cloud"
    git(tmp_path, "clone", "-q", str(origin), str(cloud))
    (cloud / "README.md").write_text("x\n")
    git(cloud, "add", ".")
    git(cloud, "commit", "-q", "-m", "init")
    git(cloud, "push", "-q", "origin", "HEAD:main")
    project = tmp_path / "project"
    (project / "data").mkdir(parents=True)
    server = project / "work" / "judging-repo"
    git(tmp_path, "clone", "-q", str(origin), str(server))
    return SimpleNamespace(cloud=cloud, server=server, project=project)


def push(cloud, files):
    for name, text in files.items():
        path = cloud / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(cloud, "add", ".")
    git(cloud, "commit", "-q", "-m", "results")
    git(cloud, "push", "-q", "origin", "HEAD:main")


def test_classify_picks_verdict_ids_and_cv_output_only():
    names = [
        "verdicts/12.json",
        "verdicts/7.skipped.txt",
        "verdicts/notes.md",
        "claims/chunk-1",
        "cv/out/5.json",
        "cv/queue.txt",
    ]
    assert resultwatch.classify(names) == ([7, 12], True)
    assert resultwatch.classify(["claims/chunk-1", "cv/queue.txt"]) == ([], False)


def test_incoming_lists_only_what_was_pushed_since_the_last_pull(repos):
    assert resultwatch.incoming(repos.server) == []
    push(repos.cloud, {"verdicts/3.json": "{}", "claims/c1": "t"})
    assert sorted(resultwatch.incoming(repos.server)) == ["claims/c1", "verdicts/3.json"]
    git(repos.server, "pull", "-q", "origin", "main")
    assert resultwatch.incoming(repos.server) == []


def test_watch_imports_only_the_changed_verdicts_then_the_cv_batch(repos, monkeypatch):
    settings = SimpleNamespace(database=repos.project / "data" / "jobs.sqlite3", matching=None)
    calls = {}

    def fake_import(database, config, repo, **kw):
        calls["only"] = kw["only"]
        calls["pulled"] = (repo / "verdicts" / "9.json").exists()
        return {"accepted": [9], "skipped": [4], "rejected": {}}

    monkeypatch.setattr(resultwatch, "import_verdicts", fake_import)
    batches = []
    report = resultwatch.watch(settings, cv_batch=lambda project: batches.append(project) or "ok")
    assert report["did"] == [] and not batches  # nothing pushed: fetch only

    push(repos.cloud, {"verdicts/9.json": "{}", "verdicts/4.skipped.txt": "x"})
    report = resultwatch.watch(settings, cv_batch=lambda project: batches.append(project) or "ok")
    assert report["did"] == ["verdicts"] and calls == {"only": [4, 9], "pulled": True}
    assert report["verdicts"] == {"accepted": 1, "already_saved": 1} and not batches

    push(repos.cloud, {"cv/out/9.json": "{}"})
    report = resultwatch.watch(settings, cv_batch=lambda project: batches.append(project) or "ok")
    assert report["did"] == ["cv_batch"] and batches == [repos.project.resolve()]


def test_a_failing_step_is_recorded_not_raised(repos, monkeypatch):
    settings = SimpleNamespace(database=repos.project / "data" / "jobs.sqlite3", matching=None)

    def broken(*args, **kw):
        raise OSError("database is locked")

    monkeypatch.setattr(resultwatch, "import_verdicts", broken)
    push(repos.cloud, {"verdicts/1.json": "{}"})
    report = resultwatch.run_and_log(settings)
    assert report["did"] == ["judging_error"] and "locked" in report["judging_error"]
    log = (repos.project / "data" / resultwatch.LOG_NAME).read_text()
    assert "judging_error" in log
