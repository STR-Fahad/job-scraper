"""Cross-source duplicate jobs: linked, never merged; judged once; folded on the dashboard."""

import json
import sqlite3
from contextlib import closing

from test_dashboard import PORT, call, env, open_store  # noqa: F401  (env is a fixture)
from test_language import ENGLISH_POSTING
from test_storage import job

from job_scraper import duplicates, judgeplan, matching
from job_scraper.dashboard import data
from job_scraper.processing import process_jobs
from job_scraper.storage import Store

BODY = (
    "Build and maintain Python web APIs for our product. "
    + ENGLISH_POSTING
    + " Remote role open to candidates worldwide."
)


def add(store, source, source_id, *, company="Acme Inc", title="Backend Python Engineer", **kw):
    store.upsert(
        job(
            source=source,
            board="acme" if source in {"greenhouse", "ashby", "lever"} else "",
            source_id=source_id,
            source_url=f"https://{source}.example.test/{source_id}",
            company=company,
            title=title,
            description=kw.pop("description", BODY),
            workplace_type="remote",
            **kw,
        )
    )
    return store.db.execute(
        "SELECT job_id FROM job_sources WHERE source=? AND source_id=?", (source, source_id)
    ).fetchone()[0]


def links(store):
    found, stats = duplicates.find_links(store.db)
    return {x["job_id"]: x["canonical_id"] for x in found}, stats


def test_the_same_posting_on_two_sources_links_to_the_company_board_copy(tmp_path):
    with Store(tmp_path / "jobs.sqlite3") as store:
        board = add(store, "greenhouse", "g1")
        aggregator = add(
            store, "jobicy", "j1", company="ACME", title="Backend Python Engineer (m/f/d)"
        )
        found, stats = links(store)
    assert found == {aggregator: board} and stats["linked"] == 1


def test_a_repeat_inside_one_source_or_a_different_role_is_not_a_copy(tmp_path):
    with Store(tmp_path / "jobs.sqlite3") as store:
        add(store, "greenhouse", "g1")
        add(store, "greenhouse", "g2")  # another posting from the same source: another office
        add(
            store,
            "jobicy",
            "j2",
            title="Backend Python Engineer",
            description="Something else " * 50,
        )
        add(store, "jobicy", "j3", title="Frontend Engineer")
        found, _ = links(store)
    assert found == {}


def test_an_aggregator_listing_the_same_posting_twice_is_linked(tmp_path):
    with Store(tmp_path / "jobs.sqlite3") as store:
        at = "2026-12-06T09:01:37Z"
        first = add(store, "remotefirstjobs", "r1", posted_at=at)
        again = add(store, "remotefirstjobs", "r2", posted_at="2026-12-06T09:01:53Z")
        add(store, "remotefirstjobs", "r3", location=["Berlin"], posted_at=at)  # another place
        add(store, "remotefirstjobs", "r4", description=BODY + " Second team.", posted_at=at)
        add(store, "remotefirstjobs", "r5", posted_at="2026-12-20T09:00:00Z")  # weeks later
        add(store, "remotefirstjobs", "r6")  # no date: cannot tell
        found, _ = links(store)
    assert found == {again: first}


def test_a_job_you_answered_or_applied_on_is_never_folded_away(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    with Store(path) as store:
        board = add(store, "greenhouse", "g1")
        mine = add(store, "jobicy", "j1")
        store.db.execute(
            "CREATE TABLE fit_feedback (id INTEGER PRIMARY KEY, job_id INTEGER, verdict TEXT)"
        )
        store.db.execute(
            "INSERT INTO fit_feedback(job_id, verdict) VALUES (?, 'good_fit')", (mine,)
        )
        found, _ = links(store)
    # your job outranks the company board copy, which folds under it
    assert found == {board: mine}


def test_aggregator_copies_that_disagree_on_worldwide_stay_apart_but_a_board_wins(tmp_path):
    with Store(tmp_path / "jobs.sqlite3") as store:
        a = add(store, "jobicy", "j1", location=["Anywhere"])
        b = add(store, "himalayas", "h1", location=["United States"])
        found, stats = links(store)
        assert found == {} and stats["kept_apart_locations"] == 1
        board = add(store, "greenhouse", "g1", location=["Berlin"])
        found, _ = links(store)
    # the employer's own posting is authoritative, so both aggregator copies fold under it
    assert found == {a: board, b: board}


def test_an_empty_location_is_not_a_conflict_and_an_empty_description_is_not_a_copy(tmp_path):
    with Store(tmp_path / "jobs.sqlite3") as store:
        a = add(store, "jobicy", "j1", location=["Anywhere in the World"])
        b = add(store, "remotefirstjobs", "r1", location=[])
        c = add(store, "himalayas", "h1", description="")
        found, _ = links(store)
    assert set(found) | set(found.values()) == {a, b} and c not in found


def test_a_judged_aggregator_copy_beats_an_unjudged_aggregator_copy(tmp_path):
    with Store(tmp_path / "jobs.sqlite3") as store:
        first = add(store, "jobicy", "j1")
        second = add(store, "himalayas", "h1")
        store.db.execute("CREATE TABLE ai_assessments (id INTEGER PRIMARY KEY, job_id INTEGER)")
        store.db.execute("INSERT INTO ai_assessments(job_id) VALUES (?)", (second,))
        found, _ = links(store)
    assert found == {first: second}


def test_apply_rewrites_the_table_and_is_repeatable(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    with Store(path) as store:
        board = add(store, "greenhouse", "g1")
        copy = add(store, "jobicy", "j1")
        dry = duplicates.link_duplicates(store)
        assert dry["applied"] is False and duplicates.read_links(store.db) == {}
        done = duplicates.link_duplicates(store, apply=True)
        assert done["linked"] == 1 and duplicates.read_links(store.db) == {copy: board}
        again = duplicates.link_duplicates(store, apply=True)
        assert again["linked"] == 1 and duplicates.read_links(store.db) == {copy: board}
        # both job rows are still there: a copy is linked, not merged
        assert store.db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 2


def test_a_closed_copy_drops_out_and_the_link_is_rebuilt(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    with Store(path) as store:
        add(store, "greenhouse", "g1")
        copy = add(store, "jobicy", "j1")
        duplicates.link_duplicates(store, apply=True)
        with store.db:
            store.db.execute(
                "UPDATE job_sources SET lifecycle_state='closed' WHERE source='jobicy'"
            )
        assert duplicates.link_duplicates(store, apply=True)["linked"] == 0
        assert copy not in duplicates.read_links(store.db)


def test_the_judging_plan_leaves_copies_out_and_counts_them(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    with Store(path) as store:
        board = add(store, "greenhouse", "g1")
        copy = add(store, "jobicy", "j1")
        process_jobs(store)
        matching.ensure_schema(store)
        before = judgeplan.build_plan(store)
        duplicates.link_duplicates(store, apply=True)
        after = judgeplan.build_plan(store)
    assert {j["job_id"] for j in before["jobs"]} == {board, copy}
    assert [j["job_id"] for j in after["jobs"]] == [board]
    assert after["counts"]["copy of another source's job"] == 1


def test_process_command_links_new_copies(tmp_path, monkeypatch, capsys):
    from job_scraper import cli

    path = tmp_path / "jobs.sqlite3"
    config = tmp_path / "config.toml"
    config.write_text(f'database = "{path.as_posix()}"\n[[sources]]\nsource = "jobicy"\n')
    with Store(path) as store:
        add(store, "greenhouse", "g1")
        add(store, "jobicy", "j1")
    assert cli.main(["process", "--config", str(config)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["duplicates"]["linked"] == 1 and output["duplicates"]["applied"] is True


def test_the_dashboard_folds_copies_under_one_card_and_refreshes_on_a_new_link(env):  # noqa: F811
    app, path, _ = env
    with open_store(app, path) as store:
        board = add(store, "greenhouse", "dup-g", company="Dupco", title="Backend Python Engineer")
        copy = add(store, "jobicy", "dup-j", company="Dupco", title="Backend Python Engineer")
        process_jobs(store)
    app.cache.wait()
    before = call(app, "GET", "/?d=UNVERIFIED")[2] + call(app, "GET", "/?d=INELIGIBLE")[2]
    with closing(sqlite3.connect(path)) as db:
        old_mark = data.signature(db)
    with open_store(app, path) as store:
        duplicates.link_duplicates(store, apply=True)
    with closing(sqlite3.connect(path)) as db:
        assert data.signature(db) != old_mark  # the cache notices the new links
    app.cache.wait()
    app.cache.current()
    app.cache.wait()
    snapshot, _ = app.cache.current()
    assert snapshot.duplicate_of == {copy: board}
    assert [c["job_id"] for c in snapshot.copies[board]] == [copy]
    assert before is not None


def _fake(rows, duplicate_of, copies):
    from types import SimpleNamespace

    return SimpleNamespace(
        rows=rows,
        by_id={r["job_id"]: r for r in rows},
        population_by_id={},
        counts={"final": {"not_judged": 0}},
        duplicate_of=duplicate_of,
        copies=copies,
    )


def _card_row(job_id, sources):
    return {
        "job_id": job_id,
        "title": "Backend Python Engineer",
        "company": "Dupco",
        "sources": sources,
        "lifecycle": "active",
        "listed": True,
        "final_status": "UNVERIFIED",
        "final_code": None,
        "score": 10,
        "eligibility": "UNVERIFIED",
        "classification_stale": False,
        "experience": "none stated",
        "source_url": f"https://example.test/{job_id}",
        "application_url": None,
    }


def test_the_focus_page_lists_the_kept_job_once_and_names_where_else_it_is_listed():
    from job_scraper.dashboard import focus

    rows = [_card_row(1, ["greenhouse"]), _card_row(2, ["jobicy"])]
    copies = {
        1: [{"job_id": 2, "sources": ["jobicy"], "source_url": "https://jobicy.example.test/2"}]
    }
    snapshot = _fake(rows, {2: 1}, copies)
    result = focus.build(snapshot, {}, {"d": "UNVERIFIED"}, {})
    assert [i["job_id"] for i in result["items"]] == [1] and result["counts"]["UNVERIFIED"] == 1
    page = focus.focus_page(result, "token")
    assert "also on Jobicy" in page and "https://jobicy.example.test/2" in page
    assert "#2" in page  # the copy is named, but not listed as its own card
    assert page.count('<article class="job') == 1
    # without links nothing is folded, as before
    plain = focus.build(_fake(rows, {}, {}), {}, {"d": "UNVERIFIED"}, {})
    assert plain["counts"]["UNVERIFIED"] == 2


def test_the_duplicates_command_is_a_dry_run_unless_asked(tmp_path, capsys):
    from job_scraper import cli

    path = tmp_path / "jobs.sqlite3"
    config = tmp_path / "config.toml"
    config.write_text(f'database = "{path.as_posix()}"' + '\n[[sources]]\nsource = "jobicy"\n')
    with Store(path) as store:
        board = add(store, "greenhouse", "g1")
        copy = add(store, "jobicy", "j1")
    assert cli.main(["duplicates", "--config", str(config)]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["linked"] == 1 and dry["applied"] is False
    assert dry["examples"][0]["copy"]["id"] == copy and dry["examples"][0]["keeps"]["id"] == board
    with Store(path) as store:
        assert duplicates.read_links(store.db) == {}
    assert cli.main(["duplicates", "--apply", "--config", str(config)]) == 0
    assert json.loads(capsys.readouterr().out)["applied"] is True
    with Store(path) as store:
        assert duplicates.read_links(store.db) == {copy: board}


def test_a_copy_is_not_hidden_while_its_kept_job_has_no_active_posting(tmp_path):
    with Store(tmp_path / "jobs.sqlite3") as store:
        board = add(store, "greenhouse", "g1")
        copy = add(store, "jobicy", "j1")
        duplicates.link_duplicates(store, apply=True)
        assert duplicates.read_links(store.db) == {copy: board}
        # the kept posting closes between two `process` runs (the link check can do that)
        with store.db:
            store.db.execute(
                "UPDATE job_sources SET lifecycle_state='closed' WHERE source='greenhouse'"
            )
        assert duplicates.read_links(store.db) == {}  # the still-open copy shows again
        process_jobs(store)
        matching.ensure_schema(store)
        assert [j["job_id"] for j in judgeplan.build_plan(store)["jobs"]] == [copy]


def test_the_same_title_posted_for_two_countries_is_not_a_copy(tmp_path):
    with Store(tmp_path / "jobs.sqlite3") as store:
        board = add(store, "greenhouse", "g1", location=["Remote, Germany"])
        other = add(store, "jobicy", "j1", location=["United States"])
        found, stats = links(store)
        assert found == {} and stats["kept_apart_countries"] == 1
        same = add(store, "himalayas", "h1", location=["Germany", "Austria"])
        city = add(store, "remotive", "r1", location=["Berlin"])  # a city alone proves nothing
        anywhere = add(store, "remoteok", "o1", location=["Worldwide"])
        found, _ = links(store)
    assert found == {same: board, city: board, anywhere: board}
    assert other not in found


def test_country_reading_is_exact():
    countries = duplicates._countries
    assert countries(["Remote, Poland"]) == {"PL"}
    assert countries(["Home Based - Americas; Home based - EMEA"]) is None
    assert countries(["Anywhere in the World", "United States"]) is None
    assert countries(["Remote - UK"]) == {"GB"}
    assert countries([]) is None and countries(["Berlin"]) is None
    # "CA" is California here, not Canada
    assert countries(["Remote, Bay Area, CA, US"]) == {"US"}
