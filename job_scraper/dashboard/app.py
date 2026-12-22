"""Local WSGI application and server. Loopback only; no telemetry.

The one exception to "no network" is My Links (`mylinks`): it opens the pages the user submits
and pushes their packets to the private judging repo, only after the user presses a button.

Pages are read-only views over SQLite. The only writes are the user's own application
tracking (`tracking`) and appended manual eligibility reviews (`reviews`), both through the
existing writer lock. Nothing here starts a collector or an assessment.
"""

import hmac
import secrets
import socketserver
import sqlite3
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from .. import cvstatus, feedback, judgesync, mylinks, ranking, reviews, tracking
from ..config import MatchingConfig
from ..storage import Store
from ..syncstatus import SyncStatus
from . import data, focus, links, render

LOOPBACK = {"127.0.0.1", "localhost", "::1"}
MAX_BODY = 64 * 1024
STATUS_TEXT = {200: "200 OK", 303: "303 See Other", 400: "400 Bad Request", 403: "403 Forbidden"}
HEADERS = [
    ("Content-Type", "text/html; charset=utf-8"),
    ("Cache-Control", "no-store"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "same-origin"),
    ("X-Frame-Options", "DENY"),
    (
        "Content-Security-Policy",
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'none'",
    ),
]


class Dashboard:
    def __init__(
        self, database, matching: MatchingConfig | None = None, port=8765, public_hosts=()
    ):
        self.database = database
        self.matching = matching or MatchingConfig()
        self.port = port
        self.csrf = secrets.token_urlsafe(24)
        self.cache = data.Cache(database, self.matching)
        self.sync_note = ""
        self.sync = SyncStatus()
        self.links_note = ""
        self.links_worker = None
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
        # A reverse proxy on this machine (TLS + login) may forward its own Host:port.
        self.hosts |= {check_public_host(h) for h in public_hosts}

    # --- infrastructure ---------------------------------------------------------------

    def prepare(self) -> None:
        """Create the additive tracking tables if needed (backed up first), then warm the cache."""
        with Store(self.database) as store:
            tracking.ensure_schema(store)
            mylinks.ensure_schema(store)
        self.cache.warm()

    def __call__(self, environ, start_response):
        try:
            status, headers, body = self.dispatch(environ)
        except Exception as exc:  # never leak a traceback or data to the browser
            print(f"dashboard error: {type(exc).__name__}: {exc}", file=sys.stderr)
            status, headers, body = self.error_page(500, "Something went wrong. See the console.")
        start_response(status, headers)
        return [body]

    def respond(self, html, code=200, location=None):
        headers = list(HEADERS)
        if location:
            headers.append(("Location", location))
        status = STATUS_TEXT.get(code) or f"{code} Error"
        return status, headers, html.encode("utf-8")

    def error_page(self, code, message):
        body = render.layout("Error", "", f'<div class="notice err">{render.e(message)}</div>')
        return self.respond(body, code)

    def ro(self):
        return data.connect_readonly(self.database)

    def dispatch(self, environ):
        host = environ.get("HTTP_HOST", "")
        if host not in self.hosts:
            return self.error_page(403, "Unexpected Host header; this dashboard is local only.")
        method = environ["REQUEST_METHOD"]
        path = environ.get("PATH_INFO", "/")
        query = {
            k: v[-1]
            for k, v in parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True).items()
        }
        if method == "POST":
            return self.post(environ, path)
        if method not in {"GET", "HEAD"}:
            return self.error_page(400, "Method not allowed.")
        return self.get(path, query)

    # --- My Links (the one page that reaches the network) -----------------------------

    def links_busy(self) -> bool:
        return bool(self.links_worker and self.links_worker.is_alive())

    def start_links(self, check=False) -> None:
        """Open and send queued links (and with `check`, fetch verdicts) in the background."""
        if self.links_busy():
            return
        self.links_worker = threading.Thread(target=self.run_links, args=(check,), daemon=True)
        self.links_worker.start()

    def run_links(self, check) -> None:
        try:
            repo = judgesync.judging_repo(self.database)
            done = mylinks.process(self.database, self.matching, repo)
            note = done.get("problem") or (
                f"Sent {done['sent']} job(s) to the judges." if done["sent"] else ""
            )
            if check:
                note = mylinks.check_results(self.database, self.matching, repo)
            self.links_note = note
        except Exception as exc:  # shown on the page; the next action tries again
            print(f"my links error: {type(exc).__name__}: {exc}", file=sys.stderr)
            self.links_note = f"Something went wrong ({type(exc).__name__}). Try again."

    def links_page(self, db, query, snapshot, banner):
        items = mylinks.listing(db, judgesync.judging_repo(self.database))
        busy = self.links_busy()
        body = links.page(items, self.csrf, snapshot.by_id, busy, self.links_note)
        return self.page(
            "My Links", "links", body, query, banner, narrow=True, reload=5 if busy else None
        )

    def post_links(self, action, form):
        check = action == "check"
        try:
            with self.open_store() as store:
                message = ""
                if action == "add":
                    done = mylinks.add_links(store, form.get("links", ""))
                    message = f"Added {done['added']} link(s)."
                    if done["repeated"]:
                        message += f" {done['repeated']} were already in the list."
                elif action in {"text", "retry"}:
                    request_id = form.get("id", "")
                    if not request_id.isdigit():
                        raise ValueError("Unknown link.")
                    if action == "text":
                        mylinks.add_text(
                            store,
                            int(request_id),
                            form.get("title", ""),
                            form.get("company", ""),
                            form.get("description", ""),
                        )
                    else:
                        mylinks.retry(store, int(request_id))
                elif not check:
                    return self.error_page(404, "Unknown action.")
        except ValueError as exc:
            return self.respond("", 303, self.redirect("/links", error=str(exc)))
        except (OSError, sqlite3.OperationalError) as exc:
            error = f"Database is busy ({exc}); try again."
            return self.respond("", 303, self.redirect("/links", error=error))
        self.links_note = ""
        self.start_links(check)
        return self.respond("", 303, self.redirect("/links", notice=message))

    # --- GET ------------------------------------------------------------------------------

    def page(
        self, title, active, body, query, banner=None, narrow=False, refresh=None, reload=None
    ):
        state = self.sync.snapshot()
        return self.respond(
            render.layout(
                title,
                active,
                body,
                notice=query.get("notice"),
                error=query.get("error"),
                banner=banner,
                narrow=narrow,
                # The /sync page shows its own larger box, so the small one is left out there.
                status_html="" if refresh else render.sync_box(state),
                refresh=refresh or reload,
            )
        )

    def sync_page(self, query):
        state = self.sync.snapshot()
        if state["running"]:
            body = render.sync_box(state, link=False) + (
                '<p class="mute">This page reloads every 5 seconds. Other pages are unaffected; '
                "the dashboard stays usable while the sync runs.</p>"
            )
        else:
            note = render.e(self.sync_note or "No sync is running.")
            body = f'<div class="notice ok">{note}</div>'
        return self.page(
            "Sync status", "sync", body, query, narrow=True, refresh=5 if state["running"] else None
        )

    def get(self, path, query):
        if path == "/sync":
            return self.sync_page(query)
        snapshot, refreshing = self.cache.current()
        if snapshot is None:
            return self.error_page(
                503, self.cache.error or "The database is not available yet. Try again shortly."
            )
        banner = None
        if refreshing:
            banner = (
                "Stored data changed; counts and lists are refreshing and may be a few seconds old."
            )
        elif self.cache.error:
            banner = f"Showing the previous data. Last refresh problem: {self.cache.error}"
        elif self.sync_note:
            banner = self.sync_note
        db = self.ro()
        try:
            if path == "/":
                result = focus.build(
                    snapshot, tracking.statuses_by_job(db), query, feedback.latest(db)
                )
                for item in result["items"]:
                    item["cv"] = self.cv_view(data.ReadStore(db), item)
                result["freshness"] = focus.freshness(
                    db, Path(self.database).parent / "link_sync.log"
                )
                return self.page(
                    "Jobs for you",
                    "focus",
                    focus.focus_page(result, self.csrf),
                    query,
                    banner,
                    narrow=True,
                )
            if path == "/calibration":
                body = focus.calibration_page(feedback.report(db))
                return self.page("Calibration", "calibration", body, query, banner, narrow=True)
            if path == "/overview":
                body = render.overview(
                    snapshot,
                    tracking.counts(db),
                    data.approved_profile_summary(db),
                    tracking.orphans(db),
                )
                return self.page("Overview", "overview", body, query, banner)
            if path == "/jobs":
                result = data.explore(snapshot, tracking.statuses_by_job(db), query)
                sources = sorted({s for r in snapshot.rows for s in r["sources"]})
                return self.page(
                    "Job Explorer", "jobs", render.explorer(result, sources), query, banner
                )
            if path.startswith("/jobs/"):
                return self.job(path, snapshot, query, banner)
            if path == "/rankings":
                return self.rankings(snapshot, query, banner)
            if path == "/reviews":
                result = data.review_queue(self.database, snapshot, query)
                return self.page(
                    "Eligibility Review Queue",
                    "reviews",
                    render.review_queue_page(result),
                    query,
                    banner,
                )
            if path == "/links":
                return self.links_page(db, query, snapshot, banner)
            if path == "/applications":
                return self.applications(db, query, banner)
        finally:
            db.close()
        return self.error_page(404, "Page not found.")

    def cv_view(self, store, row) -> dict | None:
        """The job's tailored-CV state for a card; None when it cannot be worked out."""
        try:
            now = cvstatus.inputs(
                store,
                row["job_id"],
                eligibility=row["eligibility"],
                lifecycle=row["lifecycle"],
                database=self.database,
            )
        except (TypeError, KeyError, ValueError, sqlite3.Error):
            return None
        return cvstatus.view(cvstatus.cv_root(self.database), row["job_id"], **now)

    def cv_file(self, job_id, snapshot, which):
        """Send the current CV (`cv`) or the copy kept with the application (`applied`)."""
        root = cvstatus.cv_root(self.database)
        if which == "applied":
            pdf = cvstatus.latest_applied(root, job_id)
        else:
            row = snapshot.by_id.get(job_id)
            db = self.ro()
            try:
                now = (
                    cvstatus.inputs(
                        data.ReadStore(db),
                        job_id,
                        eligibility=row["eligibility"],
                        lifecycle=row["lifecycle"],
                        database=self.database,
                    )
                    if row
                    else None
                )
            finally:
                db.close()
            pdf = cvstatus.current_file(root, job_id, **now) if now else None
        if pdf is None:
            return self.error_page(404, "No current CV for this job.")
        headers = [h for h in HEADERS if h[0] != "Content-Type"] + [
            ("Content-Type", "application/pdf"),
            ("Content-Disposition", f'attachment; filename="{pdf.name}"'),
        ]
        return STATUS_TEXT[200], headers, pdf.read_bytes()

    def keep_cv(self, store, job_id, applied_on) -> str:
        """Freeze the CV sent with this application; a later regeneration never replaces it."""
        snapshot, _ = self.cache.current()
        row = snapshot.by_id.get(job_id) if snapshot else None
        if not row:
            return "No CV copy kept (job not loaded)."
        try:
            now = cvstatus.inputs(
                store,
                job_id,
                eligibility=row["eligibility"],
                lifecycle=row["lifecycle"],
                database=self.database,
            )
            kept = cvstatus.archive_for_application(
                cvstatus.cv_root(self.database), job_id, applied_on=applied_on, **now
            )
        except (OSError, KeyError, ValueError, sqlite3.Error) as exc:
            return f"The CV copy could not be kept ({type(exc).__name__})."
        return (
            "The current CV was kept with this application." if kept else "No current CV to keep."
        )

    def job(self, path, snapshot, query, banner):
        try:
            job_id = int(path.split("/")[2])
        except (IndexError, ValueError):
            return self.error_page(404, "Job not found.")
        parts = path.strip("/").split("/")
        if len(parts) >= 3 and parts[2] == "cv":
            return self.cv_file(job_id, snapshot, parts[3] if len(parts) > 3 else "cv")
        detail = data.job_detail(self.database, self.matching, snapshot, job_id)
        if detail is None:
            return self.error_page(404, f"No job with id {job_id}.")
        title = f"{detail['job']['title']}"
        body = render.job_page(detail, self.csrf, f"/jobs/{job_id}")
        return self.page(title, "jobs", body, query, banner)

    def rankings(self, snapshot, query, banner):
        db = self.ro()
        try:
            store = data.ReadStore(db)
            kwargs = {
                "eligibility": query.get("eligibility") or None,
                "confidence": query.get("confidence") or None,
                "final": query.get("final") or None,
            }
            if kwargs["eligibility"] not in {None, "ELIGIBLE", "UNVERIFIED"}:
                kwargs["eligibility"] = None
            if kwargs["final"] not in {None, "ELIGIBLE", "INELIGIBLE", "UNVERIFIED"}:
                kwargs["final"] = None
            if kwargs["confidence"] not in {None, "high", "medium", "low"}:
                kwargs["confidence"] = None
            ranked = ranking.rank(store, self.matching, population=snapshot.population, **kwargs)
            queue = ranking.queue(store, self.matching, population=snapshot.population)
        finally:
            db.close()
        body = render.rankings(ranked, queue, query, None)
        return self.page("CV Matches & Rankings", "rankings", body, query, banner)

    def applications(self, db, query, banner):
        params = {
            "q": (query.get("q") or "").strip(),
            "status": (query.get("status") or "").strip(),
        }
        try:
            page = max(1, int(query.get("page") or 1))
        except ValueError:
            page = 1
        try:
            listing = tracking.list_applications(
                db,
                status=params["status"] or None,
                query=params["q"],
                limit=data.PAGE_SIZE,
                offset=(page - 1) * data.PAGE_SIZE,
            )
        except ValueError as exc:
            return self.page(
                "My Applications", "applications", "", {**query, "error": str(exc)}, banner
            )
        pages = max(1, -(-listing["total"] // data.PAGE_SIZE))
        snapshot, _ = self.cache.current()
        finals = {
            a["job_id"]: snapshot.by_id[a["job_id"]].get("final_status")
            for a in listing["items"]
            if snapshot and a["job_id"] in snapshot.by_id
        }
        root = cvstatus.cv_root(self.database)
        cvs = {a["job_id"] for a in listing["items"] if cvstatus.latest_applied(root, a["job_id"])}
        body = render.applications_page(
            listing, tracking.counts(db), params, page, pages, finals=finals, cvs=cvs
        )
        return self.page("My Applications", "applications", body, query, banner)

    # --- POST -----------------------------------------------------------------------------

    def post(self, environ, path):
        origin = environ.get("HTTP_ORIGIN")
        if origin and urlsplit(origin).netloc not in self.hosts:
            return self.error_page(403, "Cross-site request refused.")
        try:
            size = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            size = MAX_BODY + 1
        if size > MAX_BODY:
            return self.error_page(400, "Request too large.")
        fields = parse_qs(environ["wsgi.input"].read(size).decode("utf-8", "replace"))
        form = {k: v[-1] for k, v in fields.items()}
        form["reason"] = ",".join(fields.get("reason", []))  # several checkboxes share a name
        if not hmac.compare_digest(form.get("csrf", ""), self.csrf):
            return self.error_page(403, "Invalid or missing form token. Reload the page and retry.")
        parts = path.strip("/").split("/")
        if len(parts) == 2 and parts[0] == "links":
            return self.post_links(parts[1], form)
        target = self.safe_next(form.get("next"), "/applications")
        if len(parts) != 3 or parts[0] != "jobs" or not parts[1].isdigit():
            return self.error_page(404, "Unknown action.")
        job_id, action = int(parts[1]), parts[2]
        try:
            message = self.write(job_id, action, form)
            return self.respond("", 303, self.redirect(target, notice=message))
        except ValueError as exc:
            return self.respond("", 303, self.redirect(target, error=str(exc)))
        except (OSError, sqlite3.OperationalError) as exc:
            return self.respond(
                "", 303, self.redirect(target, error=f"Database is busy ({exc}); try again.")
            )

    def open_store(self) -> Store:
        for attempt in range(40):  # a background refresh may hold the writer lock briefly
            try:
                return Store(self.database)
            except OSError:
                if attempt == 39:
                    raise
                time.sleep(0.25)

    def write(self, job_id, action, form) -> str:
        with self.open_store() as store:
            if action == "save":
                record = tracking.save_job(store, job_id)
                return "Saved." if record["created"] else "Already tracked; nothing changed."
            if action == "status":
                result = tracking.set_status(
                    store,
                    job_id,
                    form.get("status", ""),
                    applied_on=form.get("applied_on"),
                    note=form.get("note"),
                )
                message = f"Status is {result['status']}." if result["changed"] else "No change."
                if result["changed"] and result["status"] == "APPLIED":
                    message += " " + self.keep_cv(store, job_id, result.get("applied_on"))
                return message
            if action == "fit":
                snapshot, _ = self.cache.current()
                row = (snapshot.by_id.get(job_id) if snapshot else None) or {}
                entry = feedback.record(
                    store,
                    job_id,
                    form.get("verdict", ""),
                    note=form.get("note"),
                    reasons=[r for r in form.get("reason", "").split(",") if r],
                    final_status=row.get("final_status"),
                    final_code=row.get("final_code"),
                    assessment_id=row.get("assessment_id"),
                )
                label = feedback.LABELS.get(entry["verdict"])
                return f"Marked {label}." if label else "Pick cleared."
            if action == "details":
                result = tracking.update_details(
                    store,
                    job_id,
                    follow_up_on=form.get("follow_up_on", ""),
                    channel=form.get("channel", ""),
                    reference=form.get("reference", ""),
                    notes=form.get("notes", ""),
                )
                return "Details saved." if result["changed"] else "No change."
            if action == "review":
                entry = reviews.add_review(
                    store,
                    job_id,
                    form.get("status", ""),
                    form.get("explanation", ""),
                    form.get("evidence") or None,
                )
                return (
                    f"Review #{entry['id']} appended ({entry['status']}). Module 2 and the score "
                    "are unchanged."
                )
        raise ValueError("Unknown action")

    @staticmethod
    def safe_next(value, default):
        if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
            return value.split("#")[0]
        return default

    @staticmethod
    def redirect(target, **message) -> str:
        sep = "&" if "?" in target else "?"
        clean = {k: v[:300] for k, v in message.items() if v}
        return target + sep + urlencode(clean, quote_via=quote)


class _Server(socketserver.ThreadingMixIn, WSGIServer):
    daemon_threads = True


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):  # request lines can contain search text; keep them local
        return


def check_public_host(value) -> str:
    """Return a proxy's `host:port` as the browser sends it, refusing anything else."""
    value = str(value or "").strip().lower()
    name, sep, port = value.rpartition(":")
    if (
        not sep
        or not port.isdigit()
        or not name
        or any(c in value for c in "/\\@?# \t")
        or name.strip("[]") in LOOPBACK
    ):
        raise ValueError(f"Public host must look like name:port, got {value!r}")
    return value


def serve(
    database, matching, host="127.0.0.1", port=8765, ready=None, on_start=None, public_hosts=()
):
    if host not in LOOPBACK:
        raise ValueError("The dashboard only binds to a loopback address (127.0.0.1)")
    app = Dashboard(database, matching, port, public_hosts)
    print(f"Preparing the dashboard (reading {database}) ...", flush=True)
    app.prepare()
    server = make_server(
        "::1" if host == "::1" else host,
        port,
        app,
        server_class=_Server,
        handler_class=_QuietHandler,
    )
    print(f"Job Scraper dashboard: http://127.0.0.1:{port}/   (Ctrl+C to stop)", flush=True)
    if ready:
        ready(server, app)
    if on_start:
        on_start(app)
    stop = threading.Event()
    threading.Thread(target=app.cache.keep_fresh, args=(stop,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        stop.set()
        server.server_close()
