"""Live progress of the dashboard's start-up syncs: tracker, box, /sync page, sync hooks."""

from types import SimpleNamespace

from test_dashboard import call, env  # noqa: F401  (env is a fixture)

from job_scraper import judgesync, linksync
from job_scraper.dashboard import render
from job_scraper.syncstatus import SyncStatus


def test_the_tracker_follows_a_sync_from_start_to_finish():
    now = [100.0]
    status = SyncStatus(clock=lambda: now[0])
    assert status.snapshot()["running"] is False and status.snapshot()["elapsed"] is None
    status.update("Verdict sync: checking verdicts", 3, 10)
    now[0] = 165.0
    state = status.snapshot()
    assert (state["running"], state["done"], state["total"], state["elapsed"]) == (True, 3, 10, 65)
    status.update("Link sync: pulling the links repo")  # a step without a count
    assert status.snapshot()["done"] is None and status.snapshot()["running"] is True
    status.finish()
    state = status.snapshot()
    assert state["running"] is False and state["elapsed"] is None and state["finished"] == 165.0


def test_the_box_is_empty_when_idle_and_escapes_its_text_when_running():
    assert render.sync_box(SyncStatus().snapshot()) == ""
    status = SyncStatus()
    status.update("<b>Verdict</b> sync", 5, 20)
    html = render.sync_box(status.snapshot())
    assert "&lt;b&gt;Verdict&lt;/b&gt; sync" in html and "<b>Verdict</b>" not in html
    assert "5 of 20" in html and '<progress value="5" max="20">' in html
    assert 'href="/sync"' in html and 'href="/sync"' not in render.sync_box(
        status.snapshot(), link=False
    )


def test_a_step_without_a_count_shows_no_bar():
    status = SyncStatus()
    status.update("Link sync: publishing the export")
    html = render.sync_box(status.snapshot())
    assert "<progress" not in html and "publishing the export" in html


def test_every_page_shows_the_box_while_syncing_and_not_after(env):  # noqa: F811
    app, _, _ = env
    code, _, text = call(app, "GET", "/")
    assert code == 200 and "Syncing in the background" not in text
    app.sync.update("Verdict sync: checking verdicts", 40, 223)
    code, _, text = call(app, "GET", "/overview")
    assert code == 200 and "40 of 223" in text
    app.sync.finish()
    assert "Syncing in the background" not in call(app, "GET", "/overview")[2]


def test_the_sync_page_reloads_itself_only_while_running(env):  # noqa: F811
    app, _, _ = env
    code, _, idle = call(app, "GET", "/sync")
    assert code == 200 and "No sync is running" in idle and "http-equiv=refresh" not in idle
    app.sync.update("Link sync: re-checking unknown links", 12, 300)
    code, headers, running = call(app, "GET", "/sync")
    assert code == 200 and "12 of 300" in running
    assert 'http-equiv=refresh content="5"' in running
    # the box on the page itself has no link back to the page
    assert 'href="/sync"' not in running
    # the policy has no script and a refresh meta tag needs none
    assert "script-src" not in headers["Content-Security-Policy"] and "<script" not in running


def test_the_verdict_sync_reports_each_step(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    settings = SimpleNamespace(database=tmp_path / "data" / "jobs.sqlite3", matching=object())
    (tmp_path / "work" / "judging-repo" / ".git").mkdir(parents=True)
    monkeypatch.setattr(judgesync, "_pull", lambda repo: "pulled")

    def fake_import(database, config, path, progress=None, **kwargs):
        progress(0, 2)
        progress(2, 2)
        return {"accepted": [], "rejected": {}, "skipped": []}

    monkeypatch.setattr(judgesync, "import_verdicts", fake_import)
    seen = []
    judgesync.sync_verdicts(settings, progress=lambda *step: seen.append(step))
    assert seen[0] == ("Verdict sync: pulling the judging repo",)
    assert seen[1:] == [
        ("Verdict sync: checking verdicts", 0, 2),
        ("Verdict sync: checking verdicts", 2, 2),
    ]


def test_the_link_sync_reports_each_step(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    settings = SimpleNamespace(database=tmp_path / "data" / "jobs.sqlite3", matching=object())
    (tmp_path / "work" / "links-repo" / ".git").mkdir(parents=True)
    monkeypatch.setattr(linksync, "_pull", lambda repo: "pulled")
    monkeypatch.setattr(linksync, "_import", lambda s, repo: "no results folder")
    monkeypatch.setattr(linksync, "_publish", lambda s, repo: "export unchanged")

    def fake_check(settings, progress=None, **kwargs):
        progress(1, 3)
        return {"totals": {}}

    monkeypatch.setattr(linksync, "check_links", fake_check)
    seen = []
    linksync.sync_links(settings, progress=lambda *step: seen.append(step))
    assert [s[0] for s in seen] == [
        "Link sync: pulling the links repo",
        "Link sync: importing the cloud checker's results",
        "Link sync: re-checking unknown links",
        "Link sync: re-confirming old open jobs",
        "Link sync: publishing the export",
    ]
    assert seen[2] == ("Link sync: re-checking unknown links", 1, 3)


def test_a_sync_without_a_progress_hook_still_works(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    settings = SimpleNamespace(database=tmp_path / "data" / "jobs.sqlite3", matching=object())
    (tmp_path / "work" / "judging-repo" / ".git").mkdir(parents=True)
    monkeypatch.setattr(judgesync, "_pull", lambda repo: "up to date")
    monkeypatch.setattr(
        judgesync,
        "import_verdicts",
        lambda *a, **k: {"accepted": [], "rejected": {}, "skipped": []},
    )
    assert "import" in judgesync.sync_verdicts(settings)
