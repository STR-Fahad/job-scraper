"""Module 4 dashboard: read model, safety rules, tracking actions and review append."""

import io
import json
import re
import socket
import sqlite3
import threading
import time
from urllib.parse import urlencode

import pytest
from assessing import assess
from test_requirement_inventory import JOB22, _classifications
from test_storage import job

from job_scraper import tracking
from job_scraper.candidate import CandidateProfile, ProfileEntry
from job_scraper.config import MatchingConfig
from job_scraper.dashboard import data, render
from job_scraper.dashboard.app import Dashboard
from job_scraper.matching import ensure_schema, save_approved_profile
from job_scraper.processing import process_jobs
from job_scraper.storage import Store

PORT = 8765
DESCRIPTION = JOB22.read_text(encoding="utf-8")


def call(app, method, path, form=None, *, host=f"127.0.0.1:{PORT}", origin=None):
    path, _, query = path.partition("?")
    body = urlencode(form or {}).encode()
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "HTTP_HOST": host,
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": io.BytesIO(body),
    }
    if origin:
        environ["HTTP_ORIGIN"] = origin
    captured = {}

    def start(status, headers):
        captured["status"], captured["headers"] = status, dict(headers)

    text = b"".join(app(environ, start)).decode()
    return int(captured["status"].split()[0]), captured["headers"], text


def post(app, path, form, **kwargs):
    return call(app, "POST", path, {"csrf": app.csrf, **form}, **kwargs)


def seed(store, count=0):
    """Job 1 has a current mocked assessment; others vary in relevance and eligibility."""
    store.upsert(
        job(
            source="remotive",
            source_id="assessed",
            source_url="https://example.test/jobs/assessed",
            company="Askable",
            title="Software Engineer, AI Coding Tasks",
            description=DESCRIPTION,
            workplace_type="remote",
        )
    )
    store.upsert(
        job(
            source="remotive",
            source_id="plain",
            source_url="https://example.test/jobs/plain",
            company="Plainco",
            title="Backend Python Engineer",
            description="Build Python APIs. Work from anywhere. Experience with Django helps.",
            workplace_type="remote",
        )
    )
    store.upsert(
        job(
            source="arbeitnow",
            source_id="senior",
            source_url="https://example.test/jobs/senior",
            company="Bigco",
            title="Senior Backend Engineer",
            description="8+ years of software engineering experience required.",
            workplace_type="remote",
        )
    )
    store.upsert(
        job(
            source="arbeitnow",
            source_id="sales",
            source_url="https://example.test/jobs/sales",
            company="Salesco",
            title="Sales Manager",
            description="Sell things to customers.",
            workplace_type="onsite",
        )
    )
    for n in range(count):
        store.upsert(
            job(
                source="remotive",
                source_id=f"bulk{n}",
                source_url=f"https://example.test/jobs/bulk{n}",
                company=f"Bulk {n:02d}",
                title=f"Python Developer {n:02d}",
                description="Python developer role. Work from anywhere.",
                workplace_type="remote",
            )
        )
    process_jobs(store)
    ensure_schema(store)
    profile = CandidateProfile(
        experience=[ProfileEntry(text="Built Python model training pipeline in a project")],
        skills=["Docker", "Git"],
        experience_years=1.25,
    )
    save_approved_profile(store, profile)
    first = store.db.execute(
        "SELECT id FROM jobs WHERE json_extract(payload,'$.source_id')='assessed'"
    ).fetchone()[0]
    assess(store, MatchingConfig(), _classifications, job_id=first)
    return first


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "jobs.sqlite3"
    with Store(path) as store:
        assessed = seed(store)
    app = Dashboard(path, MatchingConfig(), PORT)
    app.prepare()
    return app, path, assessed


def open_store(app, path):
    app.cache.wait()  # a background refresh holds the writer lock
    return Store(path)


def ids(app, path):
    app.cache.wait()
    with Store(path) as store:
        rows = store.db.execute(
            "SELECT id, json_extract(payload,'$.source_id') FROM jobs"
        ).fetchall()
    return {r[1]: r[0] for r in rows}


def assessments(path, app=None):
    if app:
        app.cache.wait()
    with Store(path) as store:
        return [tuple(r) for r in store.db.execute("SELECT * FROM ai_assessments ORDER BY id")]


def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("page rendering must not open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def test_overview_counts_come_from_the_database(env):
    app, path, assessed = env
    status, _, body = call(app, "GET", "/overview")
    assert status == 200
    stats = dict(
        (label, int(value)) for value, label in re.findall(r"<b>(\d+)</b><span>(.*?)</span>", body)
    )
    assert stats["Total discovered jobs"] == 4
    assert stats["Active and listed"] == 4
    assert stats["Current CV assessments"] == 1
    assert stats["Awaiting assessment"] == stats["Matching population"] - 1
    assert stats["Saved jobs"] == 0
    for heading in ("source state", "Module 2 eligibility", "technical match", "My applications"):
        assert heading.lower() in body.lower()


def test_explorer_defaults_filters_and_never_hides_unverified(env):
    app, path, assessed = env
    _, _, body = call(app, "GET", "/jobs")
    assert "Software Engineer, AI Coding Tasks" in body and "Backend Python Engineer" in body
    assert "Sales Manager" not in body  # not engineering-relevant by default
    assert "Senior Backend Engineer" not in body  # INELIGIBLE hidden by the default Module 2 filter
    _, _, everything = call(app, "GET", "/jobs?relevance=&listing=&eligibility=")
    for title in ("Sales Manager", "Senior Backend Engineer", "Backend Python Engineer"):
        assert title in everything
    _, _, only_unverified = call(app, "GET", "/jobs?eligibility=UNVERIFIED&relevance=")
    assert (
        "Backend Python Engineer" in only_unverified
        and "Senior Backend Engineer" not in only_unverified
    )
    _, _, ineligible = call(app, "GET", "/jobs?eligibility=INELIGIBLE&relevance=")
    assert "Senior Backend Engineer" in ineligible and "Backend Python Engineer" not in ineligible
    _, _, by_source = call(app, "GET", "/jobs?source=arbeitnow&relevance=&eligibility=")
    assert "Bigco" in by_source and "Plainco" not in by_source
    _, _, searched = call(app, "GET", "/jobs?q=plainco&relevance=&eligibility=")
    assert "Plainco" in searched and "Bigco" not in searched
    _, _, remote = call(app, "GET", "/jobs?workplace=onsite&relevance=&eligibility=")
    assert "Salesco" in remote and "Plainco" not in remote


def test_missing_score_is_not_zero_and_match_sort_lists_only_current(env):
    app, path, assessed = env
    _, _, body = call(app, "GET", "/jobs?q=plainco")
    assert "Not assessed" in body and "/100" not in body
    _, _, ranked = call(app, "GET", "/jobs?sort=match&relevance=&eligibility=&listing=")
    assert "Software Engineer, AI Coding Tasks" in ranked and "Plainco" not in ranked
    assert "only jobs with a current assessment" in ranked


def test_score_is_always_shown_with_confidence_coverage_and_ceiling(env):
    app, path, assessed = env
    _, _, body = call(app, "GET", f"/jobs/{assessed}")
    assert re.search(r"\d+/100", body)
    for needle in (
        "confidence",
        "Evidence coverage",
        "Score ceiling",
        "Applicable weight",
        "UNMATCHED",
        "UNVERIFIED",
    ):
        assert needle in body
    assert "evidence-limited" in body and "not an employment-eligibility decision" in body
    _, _, listing = call(app, "GET", "/jobs?assessment=current")
    assert re.search(r"coverage \d+%", listing) and "ceiling" in listing


def test_low_confidence_zero_score_is_not_a_hard_exclusion(env):
    app, path, assessed = env
    with open_store(app, path) as store:
        row = store.db.execute("SELECT score, result FROM ai_assessments").fetchone()
    assert json.loads(row[1])["confidence"]["level"] == "low"
    _, _, body = call(app, "GET", "/jobs")
    assert "Software Engineer, AI Coding Tasks" in body  # still listed by default
    _, _, detail = call(app, "GET", f"/jobs/{assessed}")
    assert "Save job" in detail and "Add a manual review" in detail and "Plan to apply" in detail
    _, _, ranking = call(app, "GET", "/rankings")
    assert "Software Engineer, AI Coding Tasks" in ranking
    assert "ranking among assessed jobs only" in ranking
    assert "Awaiting assessment" in ranking and "judge-export" in ranking


def test_stale_assessment_is_not_presented_as_current(env):
    app, path, assessed = env
    with open_store(app, path) as store:
        store.upsert(
            job(
                source="remotive",
                source_id="assessed",
                source_url="https://example.test/jobs/assessed",
                company="Askable",
                title="Software Engineer, AI Coding Tasks",
                description=DESCRIPTION + "\nA new requirement was added.",
                workplace_type="remote",
            )
        )
        process_jobs(store)
    status, _, body = call(app, "GET", f"/jobs/{assessed}")  # may serve the previous snapshot
    app.cache.warm()
    _, _, body = call(app, "GET", f"/jobs/{assessed}")
    assert "stale" in body.lower() and "historical and are not shown as current" in body
    assert not re.search(r"<b style='font-size:1.6rem'>\d+/100", body)
    _, _, current_only = call(app, "GET", "/jobs?assessment=current")
    assert "Askable" not in current_only
    _, _, stale_only = call(app, "GET", "/jobs?assessment=stale")
    assert "Askable" in stale_only
    assert len(assessments(path, app)) == 1  # the historical row is untouched


def test_job_detail_shows_every_module2_dimension_with_evidence(env):
    app, path, assessed = env
    jid = ids(app, path)["plain"]
    _, _, body = call(app, "GET", f"/jobs/{jid}")
    for label in (
        "Engineering relevance",
        "Experience",
        "Geography",
        "Employment restrictions",
        "Workplace",
    ):
        assert label in body
    assert "UNVERIFIED is not INELIGIBLE" in body
    assert "ELIGIBLE</span>" not in body.split("Module 2 screening")[0].replace("INELIGIBLE", "")


def test_review_queue_and_append_only_manual_reviews(env):
    app, path, assessed = env
    jid = ids(app, path)["plain"]
    _, _, queue = call(app, "GET", "/reviews")
    assert "Plainco" not in queue or "Backend Python Engineer" in queue
    assert "never shown as independently verified" in queue
    status, headers, _ = post(
        app,
        f"/jobs/{jid}/review",
        {
            "status": "evidence_supported",
            "explanation": "Posting says hires worldwide",
            "evidence": "https://example.test/careers",
            "next": f"/jobs/{jid}",
        },
    )
    assert status == 303 and "appended" in headers["Location"]
    post(
        app,
        f"/jobs/{jid}/review",
        {"status": "unresolved", "explanation": "Second look", "next": f"/jobs/{jid}"},
    )
    _, _, detail = call(app, "GET", f"/jobs/{jid}")
    assert "#1" in detail and "#2" in detail and "did not verify" in detail
    assert "UNVERIFIED" in detail
    with open_store(app, path) as store:
        assert store.db.execute("SELECT count(*) FROM eligibility_reviews").fetchone()[0] == 2
        status = json.loads(
            store.db.execute(
                "SELECT result FROM job_classifications WHERE job_id=?", (jid,)
            ).fetchone()[0]
        )["status"]
    assert status == "UNVERIFIED"  # a manual claim never upgrades Module 2
    bad, headers, _ = post(
        app,
        f"/jobs/{jid}/review",
        {"status": "evidence_supported", "explanation": "x", "next": f"/jobs/{jid}"},
    )
    assert "error=" in headers["Location"]  # evidence is required for an assertion


def test_application_tracking_flow_and_validation(env):
    app, path, assessed = env
    jid = ids(app, path)["plain"]
    _, headers, _ = post(app, f"/jobs/{jid}/save", {"next": f"/jobs/{jid}"})
    assert "notice=Saved" in headers["Location"]
    _, headers, _ = post(app, f"/jobs/{jid}/save", {"next": f"/jobs/{jid}"})
    assert "Already+tracked" in headers["Location"] or "Already%20tracked" in headers["Location"]
    _, headers, _ = post(
        app,
        f"/jobs/{jid}/status",
        {"status": "APPLIED", "applied_on": "2026-02-31", "next": f"/jobs/{jid}"},
    )
    assert "error=" in headers["Location"]
    post(
        app,
        f"/jobs/{jid}/status",
        {
            "status": "APPLIED",
            "applied_on": "2026-11-01",
            "note": "via site",
            "next": f"/jobs/{jid}",
        },
    )
    post(
        app,
        f"/jobs/{jid}/details",
        {
            "follow_up_on": "2026-11-20",
            "channel": "site",
            "reference": "https://example.test/apply",
            "notes": "<script>alert(1)</script> private",
            "next": f"/jobs/{jid}",
        },
    )
    _, _, detail = call(app, "GET", f"/jobs/{jid}")
    assert (
        "&lt;script&gt;alert(1)&lt;/script&gt; private" in detail and "<script>alert" not in detail
    )
    _, _, listing = call(app, "GET", "/applications")
    assert "Plainco" in listing and "APPLIED" in listing and "2026-11-20" in listing
    _, _, filtered = call(app, "GET", "/applications?status=OFFER")
    assert "No application matches" in filtered
    _, _, explorer = call(app, "GET", "/jobs?tracked=APPLIED&relevance=&eligibility=")
    assert "Plainco" in explorer and "Backend Python" in explorer
    _, headers, _ = post(
        app, f"/jobs/{jid}/details", {"reference": "javascript:alert(1)", "next": f"/jobs/{jid}"}
    )
    assert "error=" in headers["Location"]
    _, headers, _ = post(app, "/jobs/99999/save", {"next": "/"})
    assert "error=" in headers["Location"]


def test_applications_survive_restart_and_a_closed_job(env):
    app, path, assessed = env
    jid = ids(app, path)["plain"]
    post(
        app, f"/jobs/{jid}/status", {"status": "INTERVIEW", "applied_on": "2026-10-30", "next": "/"}
    )
    with open_store(app, path) as store:
        store.db.execute("UPDATE job_sources SET lifecycle_state='closed' WHERE job_id=?", (jid,))
        store.db.commit()
        store._refresh_job(jid)
    fresh = Dashboard(path, MatchingConfig(), PORT)
    fresh.prepare()
    _, _, body = call(fresh, "GET", "/applications")
    assert "INTERVIEW" in body and "Plainco" in body and "closed" in body
    assert "independent of your status" in body
    with open_store(app, path) as store:
        assert tracking.get(store.db, jid)["status"] == "INTERVIEW"


def test_empty_applications_page_points_to_saving_jobs(env):
    app, path, assessed = env
    _, _, body = call(app, "GET", "/applications")
    assert "No applications yet" in body and "/jobs" in body


def test_requests_are_local_and_forms_need_the_token(env):
    app, path, assessed = env
    jid = ids(app, path)["plain"]
    assert call(app, "GET", "/", host="evil.example:8765")[0] == 403
    assert call(app, "GET", "/", host="127.0.0.1:9999")[0] == 403
    assert call(app, "POST", f"/jobs/{jid}/save", {})[0] == 403  # no token
    assert call(app, "POST", f"/jobs/{jid}/save", {"csrf": "wrong"})[0] == 403
    assert post(app, f"/jobs/{jid}/save", {}, origin="https://evil.example")[0] == 403
    status, headers, _ = post(
        app, f"/jobs/{jid}/save", {"next": "//evil.example/x"}, origin=f"http://127.0.0.1:{PORT}"
    )
    assert status == 303 and headers["Location"].startswith("/applications")
    _, h, _ = call(app, "GET", "/")
    assert (
        "frame-ancestors 'none'" in h["Content-Security-Policy"]
        and h["Cache-Control"] == "no-store"
    )
    assert call(app, "DELETE", "/jobs/1")[0] == 400


def test_pages_never_call_collectors_or_the_network(env, monkeypatch):
    app, path, assessed = env
    before = assessments(path)
    no_network(monkeypatch)
    jid = ids(app, path)["plain"]
    for target in (
        "/",
        "/?d=UNVERIFIED&q=x",
        "/?d=APPLIED",
        "/overview",
        "/jobs",
        "/jobs?q=x",
        "/jobs?sort=match",
        f"/jobs/{jid}",
        f"/jobs/{assessed}",
        "/rankings",
        "/rankings?eligibility=UNVERIFIED&confidence=low",
        "/reviews",
        "/reviews?dimension=geography",
        "/applications",
    ):
        assert call(app, "GET", target)[0] == 200, target
    post(app, f"/jobs/{jid}/save", {"next": "/"})
    assert assessments(path, app) == before


def test_untrusted_text_and_links_are_escaped_or_refused():
    assert render.e("<img src=x onerror=1>") == "&lt;img src=x onerror=1&gt;"
    assert render.link_url("javascript:alert(1)") == '<span class="mute">—</span>'
    assert render.link_url("https://example.com/a").startswith(
        '<a href="https://example.com/a" target="_blank" rel="noopener noreferrer nofollow">'
    )
    assert render.eligibility_badge("UNVERIFIED").count(
        "b-warn"
    ) == 1 and "b-bad" not in render.eligibility_badge("UNVERIFIED")
    assert "b-ok" not in render.eligibility_badge("UNVERIFIED")


def test_pagination_is_server_side(tmp_path, monkeypatch):
    path = tmp_path / "jobs.sqlite3"
    with Store(path) as store:
        seed(store, count=30)
    app = Dashboard(path, MatchingConfig(), PORT)
    app.prepare()
    _, _, first = call(app, "GET", "/jobs?q=bulk&sort=company")
    _, _, second = call(app, "GET", "/jobs?q=bulk&sort=company&page=2")
    assert first.count("<tr><td><a href") == data.PAGE_SIZE and second.count("<tr><td><a href") == 5
    assert "Page 1 of 2" in first and "Page 2 of 2" in second
    _, _, beyond = call(app, "GET", "/jobs?q=bulk&page=99")
    assert "Page 2 of 2" in beyond
    _, _, junk = call(app, "GET", "/jobs?page=abc&sort=nope")
    assert "Job Explorer" in junk


def test_dashboard_refuses_non_loopback_binding(tmp_path):
    from job_scraper.dashboard.app import serve

    with pytest.raises(ValueError, match="loopback"):
        serve(tmp_path / "x.sqlite3", MatchingConfig(), host="0.0.0.0")


def test_a_named_proxy_host_is_accepted_and_nothing_else(env):
    app, path, assessed = env
    proxied = Dashboard(path, MatchingConfig(), PORT, ["Jobs.Example.org:8443"])
    proxied.prepare()
    jid = ids(app, path)["plain"]
    assert call(proxied, "GET", "/", host="jobs.example.org:8443")[0] == 200
    assert call(proxied, "GET", "/", host="jobs.example.org")[0] == 403
    assert call(proxied, "GET", "/", host="evil.example:8443")[0] == 403
    status, _, _ = call(
        proxied,
        "POST",
        f"/jobs/{jid}/save",
        {"csrf": proxied.csrf},
        host="jobs.example.org:8443",
        origin="https://jobs.example.org:8443",
    )
    assert status == 303
    refused = call(
        proxied,
        "POST",
        f"/jobs/{jid}/save",
        {"csrf": proxied.csrf},
        host="jobs.example.org:8443",
        origin="https://evil.example:8443",
    )
    assert refused[0] == 403
    assert call(app, "GET", "/", host="jobs.example.org:8443")[0] == 403  # off by default


@pytest.mark.parametrize(
    "bad", ["", "jobs.example.org", "https://x:1", "x:1/a", "user@x:1", "x:port", "localhost:1"]
)
def test_public_host_must_be_a_plain_name_and_port(bad):
    from job_scraper.dashboard.app import check_public_host

    with pytest.raises(ValueError, match="name:port"):
        check_public_host(bad)


def test_public_host_does_not_widen_the_binding(tmp_path):
    from job_scraper.dashboard.app import serve

    with pytest.raises(ValueError, match="loopback"):
        serve(tmp_path / "x.sqlite3", MatchingConfig(), host="0.0.0.0", public_hosts=["a.b:8443"])


def test_final_decision_is_shown_filtered_and_kept_apart_from_pakistan_hiring(env):
    app, path, assessed = env
    _, _, overview = call(app, "GET", "/overview")
    assert "final suitability decision" in overview and "Not judged yet" in overview
    assert "never confirmed by this decision" in overview
    # The seeded low-confidence job has a current assessment and stays undecided, not rejected.
    _, _, detail = call(app, "GET", f"/jobs/{assessed}")
    assert "Pakistan hiring (Module 2)" in detail and "Suitability (Module 3)" in detail
    status, _, decided = call(app, "GET", "/jobs?final=UNVERIFIED&relevance=&eligibility=")
    assert status == 200 and "Software Engineer, AI Coding Tasks" in decided
    assert "Plainco" not in decided
    _, _, ineligible = call(app, "GET", "/jobs?final=INELIGIBLE&relevance=&eligibility=")
    assert "Software Engineer, AI Coding Tasks" not in ineligible
    _, _, waiting = call(app, "GET", "/jobs?final=none&q=plainco")
    assert "Plainco" in waiting and "Not judged" in waiting
    _, _, ranked = call(app, "GET", "/rankings?final=INELIGIBLE")
    assert "Software Engineer, AI Coding Tasks" not in ranked
    _, _, bad = call(app, "GET", "/rankings?final=bogus")
    assert "Software Engineer, AI Coding Tasks" in bad  # an unknown value is ignored


def test_applications_page_shows_the_final_decision_column(env):
    app, path, assessed = env
    post(app, f"/jobs/{assessed}/save", {"next": f"/jobs/{assessed}"})
    _, _, body = call(app, "GET", "/applications")
    assert "Final (M3)" in body and "UNVERIFIED" in body


def test_session_judgment_is_shown_with_provenance_and_quotes(tmp_path, monkeypatch):
    from test_judge import DESCRIPTION, _packet, _verdict, _world, _write

    from job_scraper.judge import import_judgment

    path = tmp_path / "jobs.sqlite3"
    with Store(path) as store:
        job_ids = _world(store, a=DESCRIPTION)
        packet = _packet(store, job_ids["a"], tmp_path)
        import_judgment(store, MatchingConfig(), _write(tmp_path, _verdict(packet)))
    app = Dashboard(path, MatchingConfig(), PORT)
    app.prepare()
    _, _, body = call(app, "GET", f"/jobs/{job_ids['a']}")
    assert "Claude&#x27;s CV comparison" in body or "Claude's CV comparison" in body
    assert "Claude session judgment" in body
    assert "met" in body and "Python REST APIs" in body  # a cited CV quote is shown
    assert "<blockquote>" in body and "&lt;blockquote" not in body
    assert "not employer-confirmed hiring in Pakistan" in body
    _, _, listing = call(app, "GET", "/jobs?final=ELIGIBLE&relevance=&eligibility=")
    assert "Backend Python Engineer" in listing and "Claude session judgment" in listing


def test_focus_page_lists_judged_jobs_by_filter_and_hides_applied_ones(env):
    app, path, assessed = env
    status, _, eligible = call(app, "GET", "/")
    assert status == 200 and "Jobs for you" in eligible and 'class="tab on"' in eligible
    assert "Software Engineer, AI Coding Tasks" not in eligible  # it is UNVERIFIED, not Eligible
    _, _, unverified = call(app, "GET", "/?d=UNVERIFIED")
    assert "Software Engineer, AI Coding Tasks" in unverified
    assert "Plainco" not in unverified  # never judged: only reachable through Job Explorer
    assert "have not been judged yet" in unverified and "/jobs?final=none" in unverified
    assert "Pakistan hiring (Module 2)" in unverified and "never employer-confirmed" in unverified
    # marking it applied removes it from the filter and lists it under Applied
    status, headers, _ = post(
        app,
        f"/jobs/{assessed}/status",
        {"status": "APPLIED", "next": "/?d=UNVERIFIED"},
    )
    assert status == 303 and headers["Location"].startswith("/?d=UNVERIFIED")
    app.cache.wait()
    _, _, after = call(app, "GET", "/?d=UNVERIFIED")
    assert "Software Engineer, AI Coding Tasks" not in after
    _, _, applied = call(app, "GET", "/?d=APPLIED")
    assert "Software Engineer, AI Coding Tasks" in applied
    assert "Moved forward</button>" in applied and ">Rejected</button>" in applied
    assert "Undo</button>" not in applied
    assert "1 applied in total" in applied and "1 in the last 7 days" in applied
    # setting it back to Saved (from the details page) makes the filter show it again
    post(app, f"/jobs/{assessed}/status", {"status": "SAVED", "next": "/?d=APPLIED"})
    app.cache.wait()
    _, _, back = call(app, "GET", "/?d=UNVERIFIED")
    assert "Software Engineer, AI Coding Tasks" in back
    with Store(path) as store:
        events = [h["to_status"] for h in tracking.history(store.db, assessed)]
    assert events == ["APPLIED", "SAVED"]


def test_focus_page_search_source_and_bad_parameters(env):
    app, path, assessed = env
    _, _, hit = call(app, "GET", "/?d=UNVERIFIED&q=askable")
    assert "Software Engineer, AI Coding Tasks" in hit
    _, _, miss = call(app, "GET", "/?d=UNVERIFIED&q=nothing-matches")
    assert "No jobs match this search." in miss
    _, _, other = call(app, "GET", "/?d=UNVERIFIED&source=arbeitnow")
    assert "Software Engineer, AI Coding Tasks" not in other
    status, _, junk = call(app, "GET", "/?d=bogus&page=abc&source=<script>")
    assert status == 200 and "<script>" not in junk and 'class="tab on"' in junk


def test_focus_page_shows_session_judgment_evidence_and_escapes_text(tmp_path, monkeypatch):
    from test_judge import DESCRIPTION, _packet, _verdict, _world, _write

    from job_scraper.judge import import_judgment

    path = tmp_path / "jobs.sqlite3"
    with Store(path) as store:
        job_ids = _world(store, a=DESCRIPTION)
        packet = _packet(store, job_ids["a"], tmp_path)
        import_judgment(store, MatchingConfig(), _write(tmp_path, _verdict(packet)))
    app = Dashboard(path, MatchingConfig(), PORT)
    app.prepare()
    _, _, body = call(app, "GET", "/")
    assert "Backend Python Engineer a" in body and "Evidence in your CV" in body
    assert "Python REST APIs" in body and "claude-session" in body
    assert "<details>" in body and "Mark applied" in body and 'name="csrf"' in body
    assert "fit score" in body


def test_navigation_keeps_other_pages_under_more(env):
    app, path, assessed = env
    _, _, body = call(app, "GET", "/applications")
    assert "More ▾" in body and 'href="/overview"' in body and 'href="/jobs"' in body


def test_the_applied_tally_counts_submitted_jobs_by_status_and_recent_window():
    from datetime import date

    from job_scraper.dashboard.focus import tally, tally_line

    today = date(2026, 11, 24)
    apps = {
        1: {"status": "APPLIED", "applied_on": "2026-11-24"},
        2: {"status": "REJECTED", "applied_on": "2026-11-20"},
        3: {"status": "INTERVIEW", "applied_on": "2026-11-01"},
        4: {"status": "APPLIED", "applied_on": "2026-09-01"},
        5: {"status": "APPLIED", "applied_on": None},
        6: {"status": "SAVED", "applied_on": None},
        7: {"status": "WITHDRAWN", "applied_on": "2026-11-18"},
    }
    t = tally(apps, today)
    assert t["total"] == 6 and t["saved"] == 1  # a saved job is not an application
    assert t["last_7_days"] == 3 and t["last_30_days"] == 4  # an undated one counts only in total
    assert t["by_status"] == {
        "APPLIED": 3,
        "SCREENING": 0,
        "INTERVIEW": 1,
        "OFFER": 0,
        "REJECTED": 1,
        "WITHDRAWN": 1,
    }
    line = tally_line(t)
    assert line.startswith("6 applied in total · 3 in the last 7 days · 4 in the last 30 days")
    assert "Applied 3" in line and "Rejected 1" in line and "1 saved" in line
    assert tally({}, today)["total"] == 0 and tally_line(tally({}, today)).startswith("0 applied")


# ---- senior titles in Unverified are set apart --------------------------------------------------


def _fake_snapshot(rows):
    from types import SimpleNamespace

    return SimpleNamespace(
        rows=rows,
        by_id={r["job_id"]: r for r in rows},
        population_by_id={},
        counts={"final": {"not_judged": 0}},
    )


def _row(job_id, title, status, code=None):
    return {
        "job_id": job_id,
        "title": title,
        "company": "Co",
        "sources": ["arbeitnow"],
        "lifecycle": "active",
        "listed": True,
        "final_status": status,
        "final_code": code,
        "score": 10,
        "eligibility": "UNVERIFIED",
        "classification_stale": False,
        "experience": "none stated",
        "source_url": "https://example.test/x",
        "application_url": None,
    }


def test_senior_titled_unverified_jobs_get_their_own_tab_and_nothing_else_moves():
    from job_scraper.dashboard import focus

    rows = [
        _row(1, "Senior Backend Engineer", "UNVERIFIED"),
        _row(2, "Engineering Manager", "UNVERIFIED"),
        _row(3, "Staff AI Engineer", "UNVERIFIED"),
        _row(4, "Junior Python Developer", "UNVERIFIED"),
        _row(5, "Senior Site Engineer", "ELIGIBLE"),  # only Unverified jobs move
        _row(6, "Senior Data Engineer", "INELIGIBLE"),
        _row(7, "Software Engineer", "UNVERIFIED"),
    ]
    snapshot = _fake_snapshot(rows)
    result = focus.build(snapshot, {}, {"d": "TOO_SENIOR"}, {})
    assert result["counts"]["TOO_SENIOR"] == 3 and result["counts"]["UNVERIFIED"] == 2
    assert {i["job_id"] for i in result["items"]} == {1, 2, 3}
    assert result["counts"]["ELIGIBLE"] == 1 and result["counts"]["INELIGIBLE"] == 1
    assert "Too senior" in focus.focus_page(result, "token")


def test_a_good_fit_pick_still_lifts_a_senior_titled_job_out_of_the_senior_tab():
    from job_scraper.dashboard import focus

    snapshot = _fake_snapshot([_row(1, "Lead Python Engineer", "UNVERIFIED")])
    fit = {1: {"verdict": "good_fit"}}
    result = focus.build(snapshot, {}, {"d": "ELIGIBLE"}, fit)
    assert result["counts"]["ELIGIBLE"] == 1 and result["counts"]["TOO_SENIOR"] == 0


def test_newest_jobs_come_first_and_the_best_fit_first_within_a_day():
    from job_scraper.dashboard import focus

    found = {
        1: ("2026-12-28T21:40:00+00:00", 90),  # 29 Dec in Pakistan
        2: ("2026-12-29T21:35:00+00:00", 40),  # 30 Dec
        3: ("2026-12-29T22:10:00+00:00", 70),  # 30 Dec, found later the same night
        4: (None, 99),  # no date: last
        5: ("2026-12-29T18:00:00+00:00", 95),  # still 29 Dec in Pakistan
    }
    for tab, code in (("ELIGIBLE", "suitable_fit"), ("REVIEW", focus.REVIEW_CODE)):
        rows = [
            {**_row(i, "Engineer", "ELIGIBLE"), "final_code": code, "first_seen": at, "score": n}
            for i, (at, n) in found.items()
        ]
        result = focus.build(_fake_snapshot(rows), {}, {"d": tab}, {})
        assert [r["job_id"] for r in result["items"]] == [3, 2, 5, 1, 4]
        page = focus.focus_page(result, "token")
        assert page.count("found 2026-12-30") == 2 and page.count("found 2026-12-29") == 2


def test_unjudged_senior_titled_jobs_are_reported_as_set_aside_not_as_waiting():
    from job_scraper.dashboard import focus

    snapshot = _fake_snapshot([_row(1, "Software Engineer", "ELIGIBLE")])
    snapshot.counts = {"final": {"not_judged": 10, "not_judged_senior": 4}}
    result = focus.build(snapshot, {}, {"d": "ELIGIBLE"}, {})
    assert result["not_judged"] == 6 and result["set_aside_senior"] == 4
    page = focus.focus_page(result, "token")
    assert "6 relevant jobs have not been judged yet" in page
    assert "4 senior-titled jobs were set aside without judging" in page


def test_the_overview_counts_split_unjudged_jobs_by_senior_title(env):
    app, path, assessed = env
    final = app.cache.current()[0].counts["final"]
    assert 0 <= final["not_judged_senior"] <= final["not_judged"]


def test_the_freshness_line_shows_dates_and_warns_about_an_old_collection(tmp_path):
    from datetime import UTC, datetime

    from job_scraper.dashboard import focus

    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    info = {
        "collected": "2026-11-24T15:32:00+00:00",
        "oldest_source": "arbeitnow",
        "oldest_collected": "2026-11-04T12:46:00+00:00",
        "judged": "2026-12-01T09:00:00+00:00",
        "link_sync": None,
        "now": now.isoformat(),
    }
    line, stale = focus.freshness_line(info)
    assert "Last collection: 2026-11-24 (6 days ago)" in line and stale
    assert "oldest source (arbeitnow): 2026-11-04 (26 days ago)" in line
    assert "last judged: 2026-12-01 (today)" in line and "last link sync: never" in line
    fresh, old = focus.freshness_line({**info, "oldest_collected": "2026-11-30T10:00:00+00:00"})
    assert not old
    snapshot = _fake_snapshot([_row(1, "Software Engineer", "ELIGIBLE")])
    result = focus.build(snapshot, {}, {"d": "ELIGIBLE"}, {})
    result["freshness"] = info
    assert "Collection is old" in focus.focus_page(result, "token")


def test_freshness_reads_the_database_and_the_link_log(env, tmp_path):
    from job_scraper.dashboard import focus

    app, path, assessed = env
    log = tmp_path / "link_sync.log"
    log.write_text('{"at": "2026-11-30T10:00:00+00:00"}\n', encoding="utf-8")
    info = focus.freshness(app.ro(), log)
    assert info["link_sync"] == "2026-11-30T10:00:00+00:00"
    assert info["judged"] is None or isinstance(info["judged"], str)
    assert focus.freshness(app.ro(), tmp_path / "missing.log")["link_sync"] is None


@pytest.mark.parametrize(
    ("current", "forward", "rejected"),
    [
        ("APPLIED", "SCREENING", True),
        ("SCREENING", "INTERVIEW", True),
        ("INTERVIEW", "OFFER", True),
        ("OFFER", None, True),
        ("REJECTED", None, False),
        ("WITHDRAWN", None, False),
    ],
)
def test_applied_cards_offer_the_next_stage_and_rejected(current, forward, rejected):
    from job_scraper.dashboard import focus

    item = {"job_id": 1, "application": {"status": current}}
    html = focus._action(item, "token", "/?d=APPLIED", "APPLIED")
    assert ("Moved forward" in html) is (forward is not None)
    if forward:
        assert f'value="{forward}"' in html
    assert ('value="REJECTED"' in html) is rejected


def test_cv_download_status_and_the_copy_kept_on_applied(env):
    from job_scraper import cvrules, cvstatus

    app, path, assessed = env
    snapshot, _ = app.cache.current()
    row = snapshot.by_id[assessed]
    with Store(path) as store:
        now = cvstatus.inputs(
            store, assessed, eligibility=row["eligibility"], lifecycle=row["lifecycle"]
        )
    folder = path.parent / "cvs" / str(assessed)
    folder.mkdir(parents=True)
    (folder / "CV_Askable.pdf").write_bytes(b"%PDF sent")
    (folder / "status.json").write_text(
        json.dumps(
            {
                "state": "needs_review",
                "job_fingerprint": now["fingerprint"],
                "profile_hash": now["profile_hash"],
                "rules_version": cvrules.RULES_VERSION,
                "pdf": "CV_Askable.pdf",
                "open_warnings": {"Software Engineer 1.1:strong_verb:led": "'led' is stronger"},
            }
        ),
        encoding="utf-8",
    )
    _, _, page = call(app, "GET", "/?d=UNVERIFIED")
    assert "CV needs your review" in page and f'href="/jobs/{assessed}/cv"' in page
    assert "strong_verb:led" in page  # the claim to check is listed, never printed in the PDF
    status, headers, body = call(app, "GET", f"/jobs/{assessed}/cv")
    assert status == 200 and headers["Content-Type"] == "application/pdf" and body == "%PDF sent"
    assert "CV_Askable.pdf" in headers["Content-Disposition"]
    _, headers, _ = post(app, f"/jobs/{assessed}/status", {"status": "APPLIED", "next": "/"})
    assert "kept" in headers["Location"]
    (folder / "CV_Askable.pdf").write_bytes(b"%PDF regenerated later")
    _, _, sent = call(app, "GET", f"/jobs/{assessed}/cv/applied")
    assert sent == "%PDF sent"
    listing = call(app, "GET", "/applications")[2]
    assert f"/jobs/{assessed}/cv/applied" in listing  # the kept copy, linked from My Applications
    assert call(app, "GET", "/jobs/999999/cv")[0] == 404


def test_the_snapshot_reads_the_source_records_once(env, monkeypatch):
    from job_scraper import processing, reviews

    app, path, _ = env
    passes = []
    real = processing.snapshots

    def counted(store, job_id=None):
        passes.append(job_id)
        return real(store, job_id)

    monkeypatch.setattr(processing, "snapshots", counted)
    monkeypatch.setattr(reviews, "snapshots", counted)
    snap = data.build_snapshot(path, app.matching)
    assert snap.rows and passes == [None]  # hashing every record is the slow part


def test_brief_job_lists_leave_the_text_out_but_show_an_empty_one(env):
    with Store(env[1]) as store:
        full, brief = store.list_jobs(True), store.list_jobs(True, brief=True)
    assert [j["id"] for j in full] == [j["id"] for j in brief]
    for a, b in zip(full, brief, strict=True):
        assert bool((a["description"] or "").strip()) == bool(b["description"])
        assert len(b["description"] or "") <= 1
        assert {k: v for k, v in a.items() if k != "description"} == {
            k: v for k, v in b.items() if k != "description"
        }


def test_the_snapshot_refreshes_by_itself_once_the_data_has_settled(env):
    app, path, _ = env
    app.cache.warm()
    before = app.cache._snapshot
    with sqlite3.connect(path) as db:
        db.execute("UPDATE job_sources SET last_seen='2099-01-01T00:00:00+00:00'")
    db.close()
    stop = threading.Event()
    worker = threading.Thread(target=app.cache.keep_fresh, args=(stop, 0.05), daemon=True)
    worker.start()
    deadline = time.time() + 20
    while app.cache._snapshot is before and time.time() < deadline:
        time.sleep(0.05)
    stop.set()
    worker.join(5)
    app.cache.wait()
    assert app.cache._snapshot is not before  # nobody opened a page
