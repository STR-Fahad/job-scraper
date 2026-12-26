import httpx
import pytest

from job_scraper.http import CollectionError


@pytest.mark.parametrize(
    "source",
    [
        "himalayas",
        "greenhouse",
        "ashby",
        "lever",
        "remotive",
        "arbeitnow",
        "jobicy",
        "remoteok",
        "workingnomads",
        "weworkremotely",
        "fourdayweek",
        "remotejobs",
        "pythonjobs",
        "djangojobs",
        "remoteyeah",
    ],
)
def test_normalization(source, rows, make_collector):
    collector, _, _ = make_collector(source)
    job = collector.normalize(rows[source])
    assert job.company == "Acme"
    assert job.title == "Engineer"
    assert "Full description" in job.description
    assert job.raw == rows[source]
    assert job.location
    assert str(job.source_url).startswith("https://")
    if source in {"greenhouse", "himalayas", "lever"}:
        assert job.posted_at is None
    if source == "himalayas":
        assert job.salary.period == "hourly"
        assert job.restrictions["timezoneRestrictions"] == ["UTC+5"]
        assert job.updated_at.tzinfo is not None
    if source == "lever":
        assert "Python" in job.description and "Closing section" in job.description
        assert job.location == ["London", "Paris"]
    if source == "ashby":
        assert job.source_id == rows[source]["jobUrl"]
        assert job.salary.text == "$50K-$60K"
    if source == "remotive":
        assert job.application_url is None
        assert job.posted_at.utcoffset().total_seconds() == 0


def test_himalayas_cursor_not_total_count(rows, make_collector):
    collector, calls, stats = make_collector(
        "himalayas",
        [
            {"jobs": [rows["himalayas"]], "nextCursor": "opaque+/=", "totalCount": 0},
            {"jobs": [rows["himalayas"]], "totalCount": 99999},
        ],
    )
    assert len(list(collector.collect())) == 2
    assert "cursor" not in calls[0].url.params
    assert calls[1].url.params["cursor"] == "opaque+/="
    assert stats.pages == 2 and not stats.truncated


def test_himalayas_limit_and_cycle(rows, make_collector):
    payload = {"jobs": [rows["himalayas"]], "nextCursor": "same"}
    collector, calls, stats = make_collector("himalayas", [payload], max_pages=1)
    assert len(list(collector.collect())) == 1
    assert stats.truncated and len(calls) == 1
    collector, _, _ = make_collector("himalayas", [payload, payload])
    with pytest.raises(CollectionError, match="repeated"):
        list(collector.collect())


def test_himalayas_key_is_header_only(rows, make_collector, monkeypatch):
    monkeypatch.setenv("HIMALAYAS_API_KEY", "test-secret")
    collector, calls, _ = make_collector("himalayas", [{"jobs": [rows["himalayas"]]}])
    list(collector.collect())
    assert calls[0].headers["authorization"] == "Bearer test-secret"
    assert "test-secret" not in str(calls[0].url)


def test_lever_pagination_and_region(rows, make_collector):
    row = rows["lever"]
    second = {**row, "id": "two"}
    collector, calls, stats = make_collector(
        "lever", [[row], [second], []], page_size=1, region="eu"
    )
    assert len(list(collector.collect())) == 2
    assert [r.url.params["skip"] for r in calls] == ["0", "1", "2"]
    assert calls[0].url.host == "api.eu.lever.co"
    assert stats.pages == 3 and not stats.truncated


def test_lever_repeated_page(rows, make_collector):
    collector, _, _ = make_collector("lever", [[rows["lever"]], [rows["lever"]]], page_size=1)
    with pytest.raises(CollectionError, match="repeated"):
        list(collector.collect())


def test_arbeitnow_next_links(rows, make_collector):
    collector, calls, stats = make_collector(
        "arbeitnow",
        [
            {
                "data": [rows["arbeitnow"]],
                "links": {"next": "?page=2"},
                "meta": {"terms": "credit"},
            },
            {"data": [], "links": {"next": None}},
        ],
    )
    jobs = list(collector.collect())
    assert len(jobs) == 1 and stats.pages == 2
    assert calls[1].url.params["page"] == "2"
    assert jobs[0].response_metadata["meta"]["terms"] == "credit"


@pytest.mark.parametrize(
    "next_link",
    [
        "https://evil.example/",
        "http://www.arbeitnow.com/api/job-board-api",
        "https://www.arbeitnow.com/private",
    ],
)
def test_arbeitnow_refuses_untrusted_next(next_link, make_collector):
    collector, calls, _ = make_collector("arbeitnow", [{"data": [], "links": {"next": next_link}}])
    with pytest.raises(CollectionError, match="outside"):
        list(collector.collect())
    assert len(calls) == 1


def test_arbeitnow_cycle(make_collector):
    url = "https://www.arbeitnow.com/api/job-board-api"
    collector, _, _ = make_collector("arbeitnow", [{"data": [], "links": {"next": url}}])
    with pytest.raises(CollectionError, match="repeated"):
        list(collector.collect())


@pytest.mark.parametrize("source", ["ashby", "greenhouse", "remotive"])
def test_nonpaginated_sources(source, rows, make_collector):
    collector, calls, stats = make_collector(source, [{"jobs": [rows[source]]}])
    assert len(list(collector.collect())) == 1
    assert len(calls) == 1 and not stats.truncated
    assert "page" not in calls[0].url.params
    if source == "ashby":
        assert calls[0].url.params["includeCompensation"] == "true"
    if source == "greenhouse":
        assert calls[0].url.params["content"] == "true"
    if source == "remotive":
        assert "limit" not in calls[0].url.params


def test_greenhouse_detail_and_fallback(rows, make_collector):
    raw = rows["greenhouse"]
    detail = {
        **raw,
        "pay_input_ranges": [{"min_cents": 10000, "max_cents": 20000, "currency_type": "USD"}],
    }
    collector, calls, stats = make_collector(
        "greenhouse", [{"jobs": [raw]}, detail], fetch_details=True
    )
    job = list(collector.collect())[0]
    assert job.salary.details["pay_input_ranges"]
    assert calls[1].url.params["pay_transparency"] == "true" and stats.errors == 0
    collector, _, stats = make_collector(
        "greenhouse", [{"jobs": [raw]}, httpx.Response(404)], fetch_details=True
    )
    assert list(collector.collect())[0].description
    assert stats.errors == 1


def test_invalid_record_does_not_discard_neighbors(rows, make_collector):
    collector, _, stats = make_collector("remotive", [{"jobs": [{}, rows["remotive"], None]}])
    assert len(list(collector.collect())) == 1
    assert stats.invalid == 2 and stats.fetched == 3


@pytest.mark.parametrize("payload", [{}, {"jobs": None}, {"jobs": "not an array"}, []])
def test_bad_envelope_is_error(payload, make_collector):
    collector, _, _ = make_collector("remotive", [payload])
    with pytest.raises(CollectionError):
        list(collector.collect())


@pytest.mark.parametrize("source", ["lever", "arbeitnow"])
def test_other_paginated_sources_respect_cap(source, rows, make_collector):
    payload = (
        [rows[source]]
        if source == "lever"
        else {"data": [rows[source]], "links": {"next": "?page=2"}}
    )
    collector, calls, stats = make_collector(source, [payload], max_pages=1, page_size=1)
    assert len(list(collector.collect())) == 1
    assert len(calls) == 1 and stats.truncated


def test_optional_nulls_and_html_fallback(rows, make_collector):
    collector, _, _ = make_collector("greenhouse")
    assert collector.normalize({**rows["greenhouse"], "location": None}).location == []
    collector, _, _ = make_collector("ashby")
    result = collector.normalize(
        {**rows["ashby"], "descriptionPlain": "", "secondaryLocations": [None, {}]}
    )
    assert result.description == "Full description"
    assert result.location == ["London"]


def test_greenhouse_stops_details_after_denial(rows, make_collector):
    collector, calls, stats = make_collector(
        "greenhouse",
        [
            {"jobs": [rows["greenhouse"], {**rows["greenhouse"], "id": 2}]},
            httpx.Response(403),
        ],
        fetch_details=True,
    )
    assert len(list(collector.collect())) == 2
    assert len(calls) == 2 and stats.errors == 1


def test_missing_source_identifier_is_invalid(rows, make_collector):
    collector, _, stats = make_collector("remotive", [{"jobs": [{**rows["remotive"], "id": None}]}])
    assert list(collector.collect()) == []
    assert stats.invalid == 1


def test_jobicy_geo_is_split_and_level_kept(rows, make_collector):
    collector, _, _ = make_collector("jobicy")
    job = collector.normalize(rows["jobicy"])
    assert job.location == ["Poland", "Portugal"]
    assert job.restrictions == {"jobLevel": "Junior"}
    assert job.attribution == "Jobicy" and str(job.attribution_url) == "https://jobicy.com/"
    assert job.workplace_type == "remote"


def test_remoteok_skips_the_legal_notice_and_credits_the_source(rows, make_collector):
    legal = {"last_updated": 1, "legal": "API Terms of Service: link back"}
    collector, _, stats = make_collector("remoteok", [[legal, rows["remoteok"]]])
    jobs = list(collector.collect())
    assert [j.source_id for j in jobs] == ["1"] and stats.fetched == 1
    assert jobs[0].attribution == "Remote OK"


def test_workingnomads_source_id_is_the_numeric_job_id(rows, make_collector):
    collector, _, _ = make_collector("workingnomads")
    assert collector.normalize(rows["workingnomads"]).source_id == "2027058"
    rows["workingnomads"]["url"] = "https://www.workingnomads.com/job/go/abc"
    assert collector.normalize(rows["workingnomads"]).source_id.endswith("/abc")


RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>t</title>
<item><title>Acme: Python Engineer</title><region>Latin America Only</region><country></country>
<state></state><skills>Python</skills><category>Back-End</category><type>Full-Time</type>
<description>&lt;p&gt;Full description&lt;/p&gt;</description>
<link>https://weworkremotely.com/remote-jobs/acme-python</link>
<guid>https://weworkremotely.com/remote-jobs/acme-python</guid>
<pubDate>Mon, 16 Nov 2026 11:56:02 +0000</pubDate></item>
<item><title>No company separator</title><link>https://weworkremotely.com/x</link></item>
</channel></rss>"""


def test_weworkremotely_parses_rss_and_counts_bad_items(make_collector):
    def handler(request):
        return httpx.Response(200, text=RSS)

    collector, _, stats = make_collector("weworkremotely", handler=handler)
    jobs = list(collector.collect())
    # one valid item per feed; the item without "Company: Title" is counted invalid
    assert {j.company for j in jobs} == {"Acme"}
    assert jobs[0].location == ["Latin America Only"] and jobs[0].title == "Python Engineer"
    assert stats.invalid >= 1


def test_weworkremotely_refuses_dtd_feeds(make_collector):
    bad = '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "b">]><rss><channel/></rss>'
    collector, _, _ = make_collector(
        "weworkremotely", handler=lambda request: httpx.Response(200, text=bad)
    )
    with pytest.raises(CollectionError, match="DTD"):
        list(collector.collect())


@pytest.mark.parametrize(
    "source",
    [
        "jobicy",
        "remoteok",
        "workingnomads",
        "weworkremotely",
        "fourdayweek",
        "remotefirstjobs",
        "realworkfromanywhere",
        "remotejobs",
        "railsjobs",
        "pythonjobs",
        "djangojobs",
        "remoteyeah",
    ],
)
def test_new_aggregates_are_paced_politely(source):
    from job_scraper.config import SourceConfig

    config = SourceConfig(source=source, interval_seconds=0.1, cooldown_seconds=0)
    assert config.interval_seconds >= 5 and config.cooldown_seconds >= 21600


def test_fourdayweek_maps_salary_cents_and_remote_workplace(rows, make_collector):
    collector, _, _ = make_collector("fourdayweek")
    job = collector.normalize(rows["fourdayweek"])
    assert job.workplace_type == "remote"
    assert job.location == ["Madrid, Spain"]
    assert (job.salary.minimum, job.salary.maximum, job.salary.period) == (80000, 120000, "annual")
    assert job.attribution == "4dayweek.io" and job.application_url is None
    assert job.restrictions["timezones"] == ["CET"]


def test_fourdayweek_pages_until_has_more_is_false(rows, make_collector):
    page = {"data": [rows["fourdayweek"]], "page": 1, "limit": 100, "total": 2, "has_more": True}
    last = {"data": [rows["fourdayweek"]], "page": 2, "limit": 100, "total": 2, "has_more": False}
    collector, calls, stats = make_collector("fourdayweek", [page, last], page_size=100)
    assert len(list(collector.collect())) == 2
    assert calls[0].url.params["work_arrangement"] == "remote"
    assert calls[0].url.params["category"] == "engineering"
    assert calls[1].url.params["page"] == "2" and stats.pages == 2 and not stats.truncated


def test_fourdayweek_marks_truncated_when_pages_run_out(rows, make_collector):
    page = {"data": [rows["fourdayweek"]], "has_more": True}
    collector, _, stats = make_collector("fourdayweek", [page, page], max_pages=2)
    list(collector.collect())
    assert stats.truncated


def test_fourdayweek_refuses_an_empty_page_that_claims_more(make_collector):
    collector, _, _ = make_collector("fourdayweek", [{"data": [], "has_more": True}])
    with pytest.raises(CollectionError, match="empty page"):
        list(collector.collect())


FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>t</title>
<item><title><![CDATA[Python Engineer at Acme]]></title>
<description>&lt;p&gt;Full description&lt;/p&gt;</description>
<link>https://example.test/jobs/1</link><guid>1</guid>
<pubDate>Thu, 03 Dec 2026 09:34:20 +0000</pubDate><author>Acme</author></item>
<item><title>No company</title><link>https://example.test/jobs/2</link><guid>2</guid></item>
</channel></rss>"""


def test_realworkfromanywhere_parses_feed_and_counts_bad_items(make_collector):
    collector, _, stats = make_collector(
        "realworkfromanywhere", handler=lambda request: httpx.Response(200, text=FEED)
    )
    # the item without an author or " at " is invalid; the other keeps its HTML description
    jobs = list(collector.collect())
    assert [(j.company, j.title) for j in jobs] == [("Acme", "Python Engineer")]
    assert jobs[0].workplace_type == "remote" and "Full description" in jobs[0].description
    assert stats.invalid == 1 and stats.pages == 1


def test_railsjobs_reads_the_feed_and_leaves_the_workplace_unknown(make_collector):
    collector, calls, stats = make_collector(
        "railsjobs", handler=lambda request: httpx.Response(200, text=FEED)
    )
    jobs = list(collector.collect())
    assert [(j.company, j.title) for j in jobs] == [("Acme", "Python Engineer")]
    # the board also lists hybrid and office jobs, so remote is never assumed
    assert jobs[0].workplace_type == "unknown" and jobs[0].attribution == "Rails Job Board"
    assert stats.invalid == 1 and stats.pages == 1
    assert str(calls[0].url) == "https://jobs.rubyonrails.org/jobs.rss"


def test_pythonjobs_splits_title_and_location_line(rows, make_collector):
    collector, _, _ = make_collector("pythonjobs")
    job = collector.normalize(rows["pythonjobs"])
    assert job.location == ["Remote, Worldwide"] and job.workplace_type == "remote"
    assert job.restrictions == {"candidate_required_location": "Remote, Worldwide"}
    assert job.description == "Full description" and job.posted_at is None
    row = {
        **rows["pythonjobs"],
        "title": "Engineer (C, C++), Acme, Inc.",
        "description": "Berlin, Germany\n<p>Full description</p>",
    }
    job = collector.normalize(row)
    assert (job.title, job.company) == ("Engineer (C, C++)", "Acme, Inc.")
    # an office location is never turned into a remote job or a hiring restriction
    assert job.workplace_type == "unknown" and job.restrictions == {}
    row["description"] = "Remote / Hybrid, North Carolina, USA\n<p>Text</p>"
    assert collector.normalize(row).workplace_type == "unknown"
    row["description"] = "<p>No location line</p>\n<p>More</p>"
    job = collector.normalize(row)
    assert job.location == [] and "No location line" in job.description
    with pytest.raises(ValueError):
        collector.normalize({**row, "title": "No company"})


def test_djangojobs_reads_its_own_fields_and_distrusts_work_mode(make_collector):
    feed = """<?xml version="1.0"?>
<rss version="2.0" xmlns:job="https://djangojobs.net/ns/jobs/1.0"><channel><item>
<title>Python Developer at Acme</title><link>https://djangojobs.net/jobs/a</link><guid>1</guid>
<pubDate>Sun, 13 Dec 2026 08:05:30 GMT</pubDate><description>Remote, worldwide</description>
<job:company>Acme</job:company><job:location>Location not specified</job:location>
<job:work_mode>hybrid</job:work_mode><job:employment_type>Full-time</job:employment_type>
</item></channel></rss>"""
    collector, _, stats = make_collector(
        "djangojobs", handler=lambda request: httpx.Response(200, text=feed)
    )
    job = next(iter(collector.collect()))
    assert (job.company, job.title, job.location) == ("Acme", "Python Developer", [])
    assert job.workplace_type == "unknown" and job.employment_type == ["full_time"]
    assert job.raw["work_mode"] == "hybrid" and stats.invalid == 0


def test_remoteyeah_keeps_the_hiring_region(rows, make_collector):
    collector, _, _ = make_collector("remoteyeah")
    job = collector.normalize(rows["remoteyeah"])
    assert job.title == "Engineer" and job.workplace_type == "remote"
    assert job.restrictions == {"candidate_required_location": "Worldwide"}
    job = collector.normalize({**rows["remoteyeah"], "location": ""})
    assert job.location == [] and job.restrictions == {}


def test_remotefirstjobs_reads_each_feed_and_dedupes_jobs(make_collector):
    collector, calls, stats = make_collector(
        "remotefirstjobs", handler=lambda request: httpx.Response(200, text=FEED)
    )
    jobs = list(collector.collect())
    # the same job is in every skill feed; it is yielded once and the bad item once per feed
    assert [(j.company, j.title, j.source_id) for j in jobs] == [("Acme", "Python Engineer", "1")]
    assert len(calls) == stats.pages and all("/rss/jobs/" in str(c.url) for c in calls)
    assert jobs[0].attribution == "Remote First Jobs"


@pytest.mark.parametrize(
    "source",
    [
        "realworkfromanywhere",
        "remotefirstjobs",
        "railsjobs",
        "pythonjobs",
        "djangojobs",
        "remoteyeah",
    ],
)
def test_new_rss_collectors_refuse_dtd_feeds(source, make_collector):
    bad = '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "b">]><rss><channel/></rss>'
    collector, _, _ = make_collector(source, handler=lambda request: httpx.Response(200, text=bad))
    with pytest.raises(CollectionError, match="DTD"):
        list(collector.collect())


def test_rss_feeds_with_a_bare_ampersand_still_parse(make_collector):
    feed = FEED.replace(
        "<author>Acme</author>",
        '<author>Acme</author><enclosure url="https://img.test/a?s=200&v=4" length="0"/>',
    )
    collector, _, _ = make_collector(
        "realworkfromanywhere", handler=lambda request: httpx.Response(200, text=feed)
    )
    assert [j.title for j in collector.collect()] == ["Python Engineer"]


def test_remotejobs_reads_each_category_once_per_job(rows, make_collector):
    one = {**rows["remotejobs"], "search_facts": {"version": "1"}}
    two = {**rows["remotejobs"], "id": "second", "location": "Remote - Hybrid, Berlin"}
    pages = [
        {"data": [one], "pagination": {"has_more": True}},
        {"data": [two], "pagination": {"has_more": False}},
    ] + [{"data": [one], "pagination": {"has_more": False}}] * 3
    collector, calls, stats = make_collector("remotejobs", pages)
    jobs = list(collector.collect())
    assert [j.source_id for j in jobs] == [one["id"], "second"] and len(calls) == 5
    assert "search_facts" not in jobs[0].raw
    assert [j.workplace_type for j in jobs] == ["remote", "hybrid"]
    assert jobs[0].restrictions == {"candidate_required_location": "Anywhere in the World"}


def test_himalayas_has_no_wait_between_runs():
    from job_scraper.config import SourceConfig

    config = SourceConfig(source="himalayas", page_size=50)
    assert config.cooldown_seconds == 0 and config.page_size == 20
    assert SourceConfig(source="himalayas", cooldown_seconds=60).cooldown_seconds == 60
