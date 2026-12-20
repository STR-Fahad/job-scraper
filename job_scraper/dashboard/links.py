"""The My Links page. Everything typed, fetched or stored goes through `e()`."""

from .render import badge, e, final_badge, link_url

STATE = {
    "queued": ("info", "Opening"),
    "sent": ("info", "Waiting for a judge"),
    "needs_text": ("warn", "Needs text"),
    "skipped": ("warn", "Judge skipped it"),
    "error": ("bad", "Not sent"),
}


def _token(csrf, request_id=None) -> str:
    extra = f'<input type="hidden" name="id" value="{int(request_id)}">' if request_id else ""
    return f'<input type="hidden" name="csrf" value="{e(csrf)}">{extra}'


def _paste(item, csrf) -> str:
    return (
        "<details><summary>Paste the description</summary>"
        f'<form method="post" action="/links/text">{_token(csrf, item["id"])}'
        '<p><input name="title" placeholder="Job title" required maxlength="200"> '
        '<input name="company" placeholder="Company" required maxlength="100"></p>'
        '<textarea name="description" rows="10" style="width:100%" required '
        'placeholder="The full job description"></textarea>'
        "<p><button>Save and send</button></p></form></details>"
    )


def _status(item, row) -> str:
    if row and row.get("final_status") and item["status"] in {"sent", "skipped"}:
        return final_badge(row["final_status"], row.get("final_code"), row.get("final_detail"))
    return badge(*STATE[item["status"]])


def _row(item, csrf, row) -> str:
    title = (
        f'<a href="/jobs/{item["job_id"]}">{e(item["title"])}</a>'
        f'<div class="small mute">{e(item["company"])}</div>'
        if item["title"]
        else ""
    )
    extra = f'<div class="small mute">{e(item["note"])}</div>' if item["note"] else ""
    if row and row.get("final_detail"):
        extra += f'<div class="small">{e(row["final_detail"])}</div>'
    if item["status"] == "needs_text":
        extra += _paste(item, csrf)
    if item["status"] in {"error", "needs_text"}:
        extra += (
            f'<form method="post" action="/links/retry">{_token(csrf, item["id"])}'
            '<button class="secondary">Try again</button></form>'
        )
    return (
        f"<tr><td>{e(item['added_at'][:10])}</td>"
        f'<td>{title}<div class="small">{link_url(item["url"], item["url"][:70])}</div></td>'
        f"<td>{_status(item, row)}{extra}</td></tr>"
    )


def page(items, csrf, by_id, busy, note) -> str:
    working = (
        '<div class="notice warn">Working on your links. This page reloads by itself.</div>'
        if busy
        else (f'<div class="notice ok">{e(note)}</div>' if note else "")
    )
    rows = "".join(_row(item, csrf, by_id.get(item["job_id"])) for item in items)
    table = (
        f"<table><tr><th>Added</th><th>Job</th><th>Status</th></tr>{rows}</table>"
        if rows
        else '<div class="empty">No links yet.</div>'
    )
    return (
        '<p class="sub">Jobs you found yourself. They skip the filters and go to the judges '
        "first.</p>"
        f"{working}"
        f'<form method="post" action="/links/add">{_token(csrf)}'
        '<textarea name="links" rows="3" style="width:100%" required '
        'placeholder="Paste job links, one per line" aria-label="Job links"></textarea>'
        "<p><button>Send to judges</button></p></form>"
        f'<form method="post" action="/links/check">{_token(csrf)}'
        '<button class="secondary">Check for results</button></form>'
        f"{table}"
    )
