"""My Links: jobs added by hand (synthetic pages and a local bare repo only)."""

import json
import subprocess

import pytest
from test_judge import CONFIG, DESCRIPTION, _world

from job_scraper import judgesync, matching, mylinks
from job_scraper.dashboard import links
from job_scraper.http import Probe
from job_scraper.storage import Store

URL = "https://jobs.example.com/roles/7"


class Pages:
    def __init__(self, pages):
        self.pages = pages

    def probe(self, url, **kwargs):
        return self.pages.get(url, Probe(404))


def _ld(description=DESCRIPTION, **extra):
    data = {
        "@type": "JobPosting",
        "title": "Backend Developer",
        "hiringOrganization": {"name": "Acme"},
        "description": "".join(f"<p>{line}</p>" for line in description.split("\n")),
        **extra,
    }
    return f'<html><script type="application/ld+json">{json.dumps(data)}</script></html>'


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _setup(tmp_path):
    database = tmp_path / "data" / "jobs.sqlite3"
    database.parent.mkdir()
    with Store(database) as store:
        _world(store, one=DESCRIPTION)
    remote, repo = tmp_path / "remote.git", tmp_path / "work" / "judging-repo"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    _git(tmp_path, "clone", "-q", str(remote), str(repo))
    for key, value in (("user.name", "t"), ("user.email", "t@example.com")):
        _git(repo, "config", key, value)
    _git(repo, "commit", "-q", "--allow-empty", "-m", "start")
    _git(repo, "push", "-q", "origin", "HEAD:main")
    return database, repo, remote


def _add(database, text):
    with Store(database) as store:
        return mylinks.add_links(store, text)


def _rows(database, repo=None):
    with Store(database) as store:
        return mylinks.listing(store.db, repo)


def _run(database, repo, pages):
    return mylinks.process(database, CONFIG, repo, http=Pages(pages), guard=lambda url: None)


def test_structured_job_data_is_read():
    html = _ld(jobLocationType="TELECOMMUTE", applicantLocationRequirements={"name": "Worldwide"})
    posting = mylinks.read_posting(html, URL)
    assert (posting.title, posting.company) == ("Backend Developer", "Acme")
    assert posting.location == ["Worldwide"] and posting.workplace == "remote"


@pytest.mark.parametrize(
    "html",
    [
        "<html><title>Sign in</title><body>Please sign in to continue</body></html>",
        "<html><title>Job</title><body><main>"
        + "Please enable JavaScript to view this page. " * 20
        + "</main></body></html>",
    ],
)
def test_a_wall_is_never_taken_for_a_job(html):
    with pytest.raises(mylinks.Unreadable):
        mylinks.read_posting(html, URL)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x.test/a", "not-a-link"])
def test_only_web_links_are_accepted(url):
    with pytest.raises(ValueError):
        mylinks.check_url(url)


@pytest.mark.parametrize("url", ["http://127.0.0.1:8765/", "http://169.254.169.254/"])
def test_private_addresses_are_not_opened(url):
    with pytest.raises(mylinks.Unreadable):
        mylinks.fetch_page(url, Pages({}))


def test_a_redirect_to_a_private_address_is_refused():
    seen = []

    def guard(url):
        seen.append(url)
        if "internal" in url:
            raise mylinks.Unreadable("not public")

    with pytest.raises(mylinks.Unreadable):
        mylinks.fetch_page(URL, Pages({URL: Probe(302, "http://internal/x")}), guard=guard)
    assert seen == [URL, "http://internal/x"]


def test_a_link_is_saved_and_pushed_to_the_front_of_the_queue(tmp_path):
    database, repo, remote = _setup(tmp_path)
    _add(database, URL)
    assert _run(database, repo, {URL: Probe(200, text=_ld())})["sent"] == 1
    (row,) = _rows(database)
    assert (row["status"], row["title"], row["company"]) == ("sent", "Backend Developer", "Acme")
    (chunk,) = (repo / "chunks").iterdir()
    assert chunk.name.startswith("chunk-00link-") and chunk.name < "chunk-20"
    assert chunk.read_text().split() == [str(row["job_id"])]
    pushed = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "main"],
        cwd=remote,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert f"jobs/{row['job_id']}.job.json" in pushed


def test_a_link_job_skips_the_filters(tmp_path):
    database, repo, _ = _setup(tmp_path)
    _add(database, URL)
    page = _ld(title="Sales Manager")  # not a software title: collected jobs like it are dropped
    assert _run(database, repo, {URL: Probe(200, text=page)})["sent"] == 1
    job_id = _rows(database)[0]["job_id"]
    with Store(database) as store:
        assert job_id in {c["job_id"] for c in matching.candidates(store)}


def test_an_unreadable_link_takes_a_pasted_description(tmp_path):
    database, repo, _ = _setup(tmp_path)
    _add(database, URL)
    assert _run(database, repo, {})["sent"] == 0
    (row,) = _rows(database)
    assert row["status"] == "needs_text" and "404" in row["note"]
    with Store(database) as store:
        with pytest.raises(ValueError):
            mylinks.add_text(store, row["id"], "Developer", "Acme", "too short")
        mylinks.add_text(store, row["id"], "Developer", "Acme", DESCRIPTION * 3)
    assert _run(database, repo, {})["sent"] == 1
    assert _rows(database)[0]["status"] == "sent"


def test_a_failed_push_is_shown_and_can_be_retried(tmp_path):
    database, repo, remote = _setup(tmp_path)
    _add(database, URL)
    assert _run(database, None, {URL: Probe(200, text=_ld())})["sent"] == 0
    (row,) = _rows(database)
    assert row["status"] == "error"
    with Store(database) as store:
        mylinks.retry(store, row["id"])
    assert _run(database, repo, {})["sent"] == 1  # the saved job is reused, not fetched again


def test_the_same_link_is_listed_once_and_bad_input_saves_nothing(tmp_path):
    database, _, _ = _setup(tmp_path)
    assert _add(database, f"{URL} {URL}?utm_source=x") == {"added": 1, "repeated": 1}
    with pytest.raises(ValueError):
        _add(database, "https://ok.example.com/1 nonsense")
    assert len(_rows(database)) == 1


def test_a_skipped_job_says_why_and_the_page_escapes_text(tmp_path):
    database, repo, _ = _setup(tmp_path)
    _add(database, URL)
    _run(database, repo, {URL: Probe(200, text=_ld(title="<b>x</b> Developer"))})
    job_id = _rows(database)[0]["job_id"]
    (repo / "verdicts").mkdir(exist_ok=True)
    (repo / "verdicts" / f"{job_id}.skipped.txt").write_text("<script>no</script>", "utf-8")
    items = _rows(database, repo)
    assert items[0]["status"] == "skipped"
    html = links.page(items, "token", {}, False, "")
    assert "<script>" not in html and "Judge skipped it" in html


def test_checking_for_results_uses_the_verdict_import(tmp_path):
    database, repo, _ = _setup(tmp_path)
    assert judgesync.judging_repo(database) == repo


def _plain(body):
    return f"<html><title>Job Application for Developer at Acme</title><main>{body}</main></html>"


def test_plain_text_pages_are_read_unless_moved_or_closed():
    body = "<p>Build and maintain backend services in Python.</p>" * 20
    posting = mylinks.read_posting(_plain(body), URL)
    assert (posting.title, posting.company) == ("Developer", "Acme")
    with pytest.raises(mylinks.Unreadable):
        mylinks.read_posting(_plain(body), URL, moved=True)
    with pytest.raises(mylinks.Unreadable):
        gone = f"<p>{mylinks.COMMON_MARKERS[0]}</p>" + body
        mylinks.read_posting(_plain(gone), URL)


def test_a_list_of_jobs_is_not_one_job():
    html = "<html><title>100 Junior Developer Job Vacancies | Board</title><main>{}</main></html>"
    with pytest.raises(mylinks.Unreadable):
        mylinks.read_posting(html.format("<p>Developer wanted in Lahore today.</p>" * 40), URL)


def test_checking_results_imports_only_the_added_links(tmp_path, monkeypatch):
    database, repo, _ = _setup(tmp_path)
    _add(database, URL)
    _run(database, repo, {URL: Probe(200, text=_ld())})
    seen = {}

    def fake(database, config, repo, **kwargs):
        seen.update(kwargs)
        return {"accepted": [], "rejected": {}}

    monkeypatch.setattr(mylinks, "import_verdicts", fake)
    assert "0 new" in mylinks.check_results(database, CONFIG, repo)
    assert seen["only"] == [_rows(database)[0]["job_id"]] and seen["apply"]
