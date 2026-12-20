"""My Links: jobs the user adds by hand, sent to the cloud judges ahead of the queue.

This machine (the one holding the database) opens each link, saves the posting as a `link` job
and pushes its packet to the private judging repo. The judges never open a web page. A page that
cannot be read is left as `needs_text` for the user to paste the description; nothing is guessed.
"""

import ipaddress
import json
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from .http import HttpClient
from .judge import MODEL_PREFIX, JudgmentError
from .judgecloud import export_batch, import_verdicts
from .linkcheck import COMMON_MARKERS
from .models import Job, canonical_url
from .storage import Store

SCHEMA = """CREATE TABLE IF NOT EXISTS link_requests (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    job_id INTEGER,
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    added_at TEXT NOT NULL,
    sent_at TEXT)"""

MAX_LINKS = 20  # per submission
MAX_PAGE = 3_000_000
MAX_REDIRECTS = 5
MIN_TEXT = 600  # below this a page without job data is treated as unreadable
MIN_PASTED = 200
GIT_TIMEOUT = 180
LABEL = "00link"  # chunk names are claimed in name order, so these go first
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; job-scraper)", "Accept": "text/html"}
# a title like "100 Junior Developer Job Vacancies" names a list of jobs, not one job
LISTING_TITLE = re.compile(r"(^\s*\d[\d,+]*\s.*\bjobs?\b)|job vacancies|\bjobs,? employment", re.I)
WALL_WORDS = ("sign in to", "log in to", "enable javascript", "verify you are human", "captcha")


class Unreadable(Exception):
    """The page gave no posting text; the message says why, in words for the user."""


@dataclass
class Posting:
    title: str
    company: str
    description: str
    location: list
    workplace: str = "unknown"


def ensure_schema(store) -> None:
    with store.db:
        store.db.execute(SCHEMA)


def _now() -> str:
    return datetime.now(UTC).isoformat()


# --- reading a page ---------------------------------------------------------------------


def check_url(value: str) -> str:
    """An http(s) address on the public internet, or ValueError."""
    value = str(value or "").strip()
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"Not a web link: {value[:80]}")
    return value


def _public_host(url: str) -> None:
    host = urlsplit(url).hostname or ""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError as exc:
        raise Unreadable(f"The site {host} could not be found") from exc
    if not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise Unreadable(f"{host} is not a public website")


def fetch_page(url: str, http: HttpClient, *, guard=_public_host) -> tuple[str, bool]:
    """The page's HTML and whether it moved, following redirects one checked step at a time."""
    asked = urlsplit(url).path.rstrip("/")
    for _ in range(MAX_REDIRECTS + 1):
        guard(url)
        probe = http.probe(url, headers=HEADERS, max_chars=MAX_PAGE)
        if probe.status is None:
            raise Unreadable(f"The page did not answer ({probe.error})")
        if 300 <= probe.status < 400 and probe.location:
            url = check_url(urljoin(url, probe.location))
            continue
        if probe.status >= 400:
            raise Unreadable(f"The site refused the page (HTTP {probe.status})")
        if not probe.text:
            raise Unreadable("The page had no readable text")
        return probe.text, urlsplit(url).path.rstrip("/") != asked
    raise Unreadable("The link redirected too many times")


def _text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "header", "footer", "form"]):
        tag.decompose()
    for tag in soup.find_all(["br", "p", "li", "h1", "h2", "h3", "h4", "div", "tr"]):
        tag.append("\n")
    lines = (" ".join(line.split()) for line in soup.get_text().split("\n"))
    return "\n".join(line for line in lines if line)


def _job_posting(value):
    """The first schema.org JobPosting inside a decoded JSON-LD value."""
    if isinstance(value, list):
        return next((found for item in value if (found := _job_posting(item))), None)
    if not isinstance(value, dict):
        return None
    kind = value.get("@type")
    if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
        return value
    return _job_posting(value.get("@graph"))


def _places(value) -> list[str]:
    output = []
    for item in value if isinstance(value, list) else [value]:
        if not isinstance(item, dict):
            continue
        address = item.get("address", item)
        if isinstance(address, str):
            output.append(address)
            continue
        parts = []
        for key in ("addressLocality", "addressRegion", "addressCountry", "name"):
            part = address.get(key) if isinstance(address, dict) else None
            part = part.get("name") if isinstance(part, dict) else part
            if isinstance(part, str) and part.strip():
                parts.append(part.strip())
        if parts:
            output.append(", ".join(dict.fromkeys(parts)))
    return output


def read_posting(html: str, url: str, *, moved=False) -> Posting:
    """Structured job data when the page publishes it, otherwise the page's main text.

    Main text is refused when the link redirected elsewhere or the page says the job is gone:
    a closed posting often lands on a search page, which must never be judged as the job."""
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = _job_posting(json.loads(script.string or "", strict=False))
        except ValueError:
            continue
        if not data:
            continue
        description = str(data.get("description") or "")
        if "<" not in description and "&lt;" in description:
            description = BeautifulSoup(description, "html.parser").get_text()
        description = _text(description)
        organisation = data.get("hiringOrganization")
        company = organisation.get("name") if isinstance(organisation, dict) else organisation
        title = str(data.get("title") or "").strip()
        if title and str(company or "").strip() and len(description) >= MIN_PASTED:
            location = _places(data.get("jobLocation"))
            location += _places(data.get("applicantLocationRequirements"))
            remote = str(data.get("jobLocationType") or "").upper() == "TELECOMMUTE"
            return Posting(
                title,
                str(company).strip(),
                description,
                list(dict.fromkeys(location)),
                "remote" if remote else "unknown",
            )

    def meta(name):
        tag = soup.find("meta", property=name)
        return str(tag.get("content") or "").strip() if tag else ""

    if moved:
        raise Unreadable("The link now leads to another page; the job may be closed")
    page_title = soup.title.get_text().strip() if soup.title else ""
    title = meta("og:title") or page_title
    main = soup.find("main") or soup.find("article") or soup.body
    description = _text(str(main)) if main else ""
    if not title or len(description) < MIN_TEXT:
        raise Unreadable("No job description found on the page")
    if len(description) < 3000 and any(word in description.lower() for word in WALL_WORDS):
        raise Unreadable("The page asks for a sign-in or blocks automatic reading")
    if LISTING_TITLE.search(page_title):
        raise Unreadable("This is a list of jobs; give the link of one job")
    if any(marker in description.lower() for marker in COMMON_MARKERS):
        raise Unreadable("The page says this job is no longer open")
    company = meta("og:site_name") or (urlsplit(url).hostname or "").removeprefix("www.")
    named = re.fullmatch(r"Job Application for (.+) at (.+)", page_title)  # Greenhouse
    if named:
        title, company = named[1], named[2]
    return Posting(title[:200], company[:100], description, [])


# --- saving -----------------------------------------------------------------------------


def known_job(db, url: str) -> int | None:
    row = db.execute(
        "SELECT job_id FROM job_urls WHERE canonical_url=?", (canonical_url(url),)
    ).fetchone()
    return row[0] if row else None


def save_posting(store, url: str, posting: Posting) -> int:
    source_id = canonical_url(url)
    store.upsert(
        Job(
            source="link",
            source_id=source_id,
            company=posting.company,
            title=posting.title,
            description=posting.description,
            location=posting.location,
            workplace_type=posting.workplace,
            source_url=url,
            application_url=url,
            attribution="Added by hand",
            attribution_url=url,
        )
    )
    return known_job(store.db, url)


def add_links(store, text: str) -> dict:
    """Queue every link in `text` (one per line or space-separated)."""
    values = list(dict.fromkeys(str(text or "").split()))
    if not values:
        raise ValueError("Paste at least one link.")
    if len(values) > MAX_LINKS:
        raise ValueError(f"Add at most {MAX_LINKS} links at a time.")
    urls = [check_url(value) for value in values]
    for url in urls:
        canonical_url(url)  # refuse the whole submission before saving any of it
    added = repeated = 0
    ensure_schema(store)
    with store.db:
        for url in urls:
            done = store.db.execute(
                "INSERT OR IGNORE INTO link_requests(url, status, added_at) VALUES (?, 'queued', ?)",
                (canonical_url(url), _now()),
            ).rowcount
            added += done
            repeated += 1 - done
    return {"added": added, "repeated": repeated}


def _set(store, request_id, status, note="", job_id=None, sent=False) -> None:
    with store.db:
        store.db.execute(
            "UPDATE link_requests SET status=?, note=?, job_id=coalesce(?, job_id), "
            "sent_at=coalesce(?, sent_at) WHERE id=?",
            (status, note[:300], job_id, _now() if sent else None, request_id),
        )


def add_text(store, request_id: int, title: str, company: str, description: str) -> None:
    """Save the description the user pasted for a link whose page could not be read."""
    ensure_schema(store)
    row = store.db.execute("SELECT * FROM link_requests WHERE id=?", (request_id,)).fetchone()
    if row is None or row["status"] != "needs_text":
        raise ValueError("That link is not waiting for a description.")
    title, company = str(title or "").strip(), str(company or "").strip()
    description = str(description or "").replace("\r\n", "\n").strip()
    if not title or not company or len(description) < MIN_PASTED:
        raise ValueError(
            f"Give the job title, the company and the full description ({MIN_PASTED}+ characters)."
        )
    posting = Posting(title[:200], company[:100], description, [])
    job_id = save_posting(store, row["url"], posting)
    _set(store, request_id, "queued", job_id=job_id)


def retry(store, request_id: int) -> None:
    ensure_schema(store)
    with store.db:
        store.db.execute(
            "UPDATE link_requests SET status='queued', note='' WHERE id=? AND status IN "
            "('error','needs_text')",
            (request_id,),
        )


# --- opening and sending ----------------------------------------------------------------


def _judged(db, job_id) -> bool:
    return bool(
        db.execute(
            "SELECT 1 FROM ai_assessments WHERE job_id=? AND model LIKE ? LIMIT 1",
            (job_id, MODEL_PREFIX + "%"),
        ).fetchone()
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='ai_assessments'").fetchone()
        else None
    )


def open_queued(database, *, http=None, guard=_public_host) -> list[tuple[int, int]]:
    """Read and save every queued link; returns the (request id, job id) pairs still to send."""
    ready = []
    client = None
    if http is None:
        client = httpx.Client(timeout=30)
        http = HttpClient(client, retries=1)
    try:
        with Store(database) as store:
            ensure_schema(store)
            rows = store.db.execute(
                "SELECT * FROM link_requests WHERE status='queued' ORDER BY id"
            ).fetchall()
            for row in rows:
                try:
                    job_id = row["job_id"] or known_job(store.db, row["url"])
                    if job_id is None:
                        html, moved = fetch_page(row["url"], http, guard=guard)
                        posting = read_posting(html, row["url"], moved=moved)
                        job_id = save_posting(store, row["url"], posting)
                except Unreadable as exc:
                    _set(store, row["id"], "needs_text", str(exc))
                    continue
                except Exception as exc:  # one bad page never stops the others
                    _set(
                        store, row["id"], "needs_text", f"Could not read it ({type(exc).__name__})"
                    )
                    continue
                if _judged(store.db, job_id):
                    _set(store, row["id"], "sent", "Already judged before", job_id=job_id)
                else:
                    _set(store, row["id"], "queued", job_id=job_id)
                    ready.append((row["id"], job_id))
    finally:
        if client is not None:
            client.close()
    return ready


def _git(repo, *args) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, timeout=GIT_TIMEOUT, check=False
    )


def _must(repo, *args) -> None:
    done = _git(repo, *args)
    if done.returncode:
        lines = (done.stderr or done.stdout).strip().splitlines()
        raise RuntimeError(f"git {args[0]} failed: {lines[-1] if lines else 'no message'}")


def publish(database, config, repo, job_ids) -> dict:
    """Export these jobs as their own first-in-line chunk and push it to the judging repo."""
    _must(repo, "pull", "-q", "--rebase", "--autostash", "origin", "main")
    result = export_batch(
        database,
        config,
        repo,
        count=0,
        chunks=1,
        job_ids=job_ids,
        label=LABEL,
        judgments_dir=Path(database).resolve().parent.parent / "work" / "judgments",
    )
    if result["exported"]:
        written = ("jobs", "packets", "chunks", "verdicts", "profile.json", "tool")
        written += ("README.md", "JUDGING_RULES.md", ".gitignore")
        _must(repo, "add", "-A", "--", *[name for name in written if (Path(repo) / name).exists()])
        if _git(repo, "diff", "--cached", "--quiet").returncode:
            _must(repo, "commit", "-q", "-m", f"My Links: {len(result['exported'])} job(s)")
        for attempt in range(3):  # a judge may push between our pull and push
            if not _git(repo, "push", "-q", "origin", "HEAD:main").returncode:
                break
            if attempt == 2:
                raise RuntimeError("git push failed")
            time.sleep(2)
            _must(repo, "pull", "-q", "--rebase", "--autostash", "origin", "main")
    return result


def process(database, config, repo, *, http=None, guard=_public_host) -> dict:
    """Open the queued links and send the new jobs to the judges."""
    ready = open_queued(database, http=http, guard=guard)
    if not ready:
        return {"sent": 0}
    failure, result = "", {"exported": [], "refused": {}}
    if repo is None:
        failure = "No judging repo on this machine (work/judging-repo)"
    else:
        try:
            result = publish(database, config, repo, [job_id for _, job_id in ready])
        except (OSError, RuntimeError, JudgmentError, subprocess.TimeoutExpired) as exc:
            failure = f"Could not send: {exc}"
    with Store(database) as store:
        for request_id, job_id in ready:
            if failure:
                _set(store, request_id, "error", failure)
            elif job_id in result["refused"]:
                _set(store, request_id, "error", result["refused"][job_id])
            else:
                _set(store, request_id, "sent", sent=True)
    return {"sent": 0 if failure else len(result["exported"]), "problem": failure}


# --- results ----------------------------------------------------------------------------


def check_results(database, config, repo) -> str:
    """Pull the judging repo and import the verdicts for added links only (takes seconds; the
    nightly sync still imports everything)."""
    if repo is None:
        return "No judging repo on this machine (work/judging-repo)"
    with Store(database) as store:
        ensure_schema(store)
        query = "SELECT job_id FROM link_requests WHERE status='sent' AND job_id IS NOT NULL"
        wanted = [row[0] for row in store.db.execute(query)]
    _must(repo, "pull", "-q", "--rebase", "--autostash", "origin", "main")
    report = import_verdicts(database, config, repo, apply=True, only=wanted)
    note = f"Checked: {len(report['accepted'])} new verdict(s) for your links."
    if report["rejected"]:
        note += f" {len(report['rejected'])} failed the checker."
    return note


# --- listing ----------------------------------------------------------------------------


def listing(db, repo=None) -> list[dict]:
    """Every added link, newest first (read-only)."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='link_requests'").fetchone():
        return []
    rows = db.execute(
        "SELECT r.*, j.payload FROM link_requests r LEFT JOIN jobs j ON j.id=r.job_id "
        "ORDER BY r.id DESC LIMIT 200"
    ).fetchall()
    output = []
    for row in rows:
        item = {k: row[k] for k in ("id", "url", "job_id", "status", "note", "added_at")}
        payload = json.loads(row["payload"]) if row["payload"] else {}
        item["title"], item["company"] = payload.get("title"), payload.get("company")
        if repo is not None and item["status"] == "sent" and item["job_id"]:
            skipped = Path(repo) / "verdicts" / f"{item['job_id']}.skipped.txt"
            if skipped.exists():
                item["note"] = skipped.read_text(encoding="utf-8", errors="replace")[:300]
                item["status"] = "skipped"
        output.append(item)
    return output
