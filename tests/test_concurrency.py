"""Several programs use one database: saves take turns, duplicate runs of a task are refused."""

import subprocess
import sys
import threading

import httpx
import pytest

from job_scraper import locking, processing
from job_scraper.config import Settings, SourceConfig
from job_scraper.locking import WriterLock
from job_scraper.models import Job
from job_scraper.runner import _lanes, collect
from job_scraper.storage import Store


def job(number, **changes):
    fields = {
        "source": "arbeitnow",
        "source_id": str(number),
        "title": f"Python Developer {number}",
        "company": "Example",
        "description": "Remote worldwide. Python.",
        "source_url": f"https://example.com/jobs/{number}",
        "attribution": "Example",
        "attribution_url": "https://example.com",
        "raw": {},
    }
    return Job(**{**fields, **changes})


def test_many_processes_save_at_once(tmp_path):
    path = tmp_path / "busy.sqlite3"
    Store(path).__exit__()
    code = (
        "import sys; from job_scraper.storage import Store\n"
        "with Store(sys.argv[1]) as s:\n"
        "    for n in range(30): s.defer_host(sys.argv[2] + str(n), 1)\n"
    )
    workers = [
        subprocess.Popen([sys.executable, "-c", code, str(path), name], stderr=subprocess.PIPE)
        for name in "abcd"
    ]
    for worker in workers:
        _, errors = worker.communicate(timeout=120)
        assert worker.returncode == 0, errors.decode()
    with Store(path) as store:
        assert store.db.execute("SELECT count(*) FROM host_cooldowns").fetchone()[0] == 120


def test_a_second_save_waits_for_the_first(tmp_path):
    path = tmp_path / "wait.sqlite3"
    with Store(path) as first:
        started, done = threading.Event(), threading.Event()

        def other():
            with Store(path) as second:
                started.set()
                second.defer_host("later", 1)
                done.set()

        with first.write():
            first.db.execute("INSERT INTO host_cooldowns VALUES ('first', 1)")
            thread = threading.Thread(target=other)
            thread.start()
            assert started.wait(10)
            assert not done.wait(0.3)
        thread.join(30)
        assert done.is_set()


def test_same_task_is_refused_and_other_tasks_are_not(tmp_path):
    path = tmp_path / "tasks.sqlite3"
    with Store(path) as store, store.task("collect"):
        with pytest.raises(OSError, match="Another collect run"):
            WriterLock(path, "collect").__enter__()
        with WriterLock(path, "process"):
            pass
    with WriterLock(path, "collect"):
        pass


def test_waiting_lock_gets_its_turn(tmp_path, monkeypatch):
    path = tmp_path / "turn.sqlite3"
    holder = WriterLock(path, "judging").__enter__()
    monkeypatch.setattr(locking.time, "sleep", lambda _: holder.__exit__())
    with WriterLock(path, "judging", wait=5):
        pass


def test_snapshot_keeps_one_view_while_another_program_saves(tmp_path):
    path = tmp_path / "view.sqlite3"
    with Store(path) as reader, Store(path) as writer:
        with reader.snapshot():
            assert reader.list_jobs() == []
            writer.upsert(job(1))
            assert reader.list_jobs() == []
        assert len(reader.list_jobs()) == 1


def test_processing_lets_others_save_between_batches(tmp_path, monkeypatch):
    path = tmp_path / "batch.sqlite3"
    monkeypatch.setattr(processing, "BATCH", 2)
    with Store(path) as store, Store(path) as other:
        for number in range(5):
            store.upsert(job(number))
        original, calls = processing._classify_job, []

        def classify(*args):
            calls.append(args[1])
            if len(calls) == 3:  # the first batch is saved; the second has not saved yet
                assert (
                    other.db.execute("SELECT count(*) FROM job_classifications").fetchone()[0] == 2
                )
            return original(*args)

        monkeypatch.setattr(processing, "_classify_job", classify)
        counts = processing.process_jobs(store)
        assert counts["processed"] == 5
        assert processing.process_jobs(store)["unchanged"] == 5


def test_parallel_lanes_split_the_slow_source_and_keep_other_sites_apart():
    names = ["greenhouse"] * 4 + ["ashby", "ashby", "lever", "arbeitnow"]
    configs = [
        SourceConfig(source=n, board=f"b{i}", company="C")
        if n != "arbeitnow"
        else SourceConfig(source=n)
        for i, n in enumerate(names)
    ]
    lanes = _lanes(configs, 4)
    first = [next(lane)[1] for lane in lanes]
    assert [c.source for c in first] == ["greenhouse", "greenhouse", "ashby", "lever"]
    seen = [c for c in first] + [c for lane in lanes for _, c in lane]
    assert sorted(c.board for c in seen) == sorted(c.board for c in configs)


def test_parallel_collection_saves_every_source_and_keeps_the_order(tmp_path, rows):
    settings = Settings(
        database=tmp_path / "parallel.sqlite3",
        sources=[
            SourceConfig(source="greenhouse", board="a", company="A", fetch_details=False),
            SourceConfig(source="greenhouse", board="b", company="B", fetch_details=False),
            SourceConfig(source="arbeitnow"),
        ],
    )

    def response(request):
        if "greenhouse" in request.url.host:
            number = 1 if "/a/" in request.url.path else 2
            row = {**rows["greenhouse"], "id": number, "absolute_url": f"https://x.test/{number}"}
            return httpx.Response(200, json={"jobs": [row]})
        return httpx.Response(200, json={"data": [rows["arbeitnow"]], "links": {}})

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        stats = collect(settings, client=client, sleep=lambda _: None)
    assert [(s.source, s.board, s.inserted) for s in stats] == [
        ("greenhouse", "a", 1),
        ("greenhouse", "b", 1),
        ("arbeitnow", "", 1),
    ]
    with Store(settings.database) as store:
        assert store.db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 3
