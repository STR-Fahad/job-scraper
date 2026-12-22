"""Tailored CV: read the user's LaTeX layout, typeset checked content and keep track of the result.

Content is written by a Claude session (`cv-v1` JSON, see `cvrules`) and checked by `cvcheck`,
which needs no LaTeX. This module stays on the user's computer: the layout, header, education and
job headings come from the ignored `data/main.tex`, which holds contact details. `layout()` gives
the sanitized part of it (titles, headings, skill categories, line budget) for the cloud check.

Each job's folder `data/cvs/<id>/` holds at most one PDF at its top level, and `status.json` says
whether it is current. A failed render never leaves an older PDF looking current: the older file
moves to `history/` first.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel
from pypdf import PdfReader

from . import cvrules
from .cvcheck import (  # noqa: F401  (re-exported for callers of the old module)
    BULLET_CHARS,
    HEADING_LINES,
    OLDER_JOB_HEADING_LINES,
    SKILL_CHARS,
    Bullet,
    CVContent,
    CVError,
    Group,
    Project,
    Role,
    Skills,
    check,
    plain,
    read_content,
)

# The template's default fonts draw "_" as a line, so an address copies out of the PDF without it.
TEXT_FONTS = "\\usepackage[T1]{fontenc}\n\\usepackage{lmodern}"
TEMPLATE_FILE = "main.tex"  # next to the database, ignored: it holds contact details
CV_FOLDER = "cvs"
STATUS_FILE = "status.json"
CURRENT_STATES = {"ready", "writer_confirmed", "needs_review"}
# Estimated bullet lines (see cvcheck.estimate_lines) that fit after the fixed header and education.
# Calibrated on three rendered samples on 2026-12-16: estimates of 35.6 fitted one page and 36.6
# did not (the skills block moves to the next page whole). The real page count is still checked.
BUDGET_LINES = {"1": 36, "2": 84}
MAX_RENDER_FAILURES = 2  # failed renders of the same inputs before export stops offering the job
LATEX_TIMEOUT = 300


class Template(BaseModel):
    preamble: str
    header: str
    education: str
    # title, then the four \resumeSubheading arguments, in the template's order
    roles: list[tuple[str, tuple[str, str, str, str]]]
    headings: list[str]  # the functional headings under a job, e.g. "Backend & Systems Engineering"
    skill_categories: list[str]


def _plain(latex: str) -> str:
    return latex.replace("\\&", "&").replace("\\%", "%").replace("\\_", "_").strip()


def read_template(path: Path) -> Template:
    text = Path(path).read_text(encoding="utf-8")
    try:
        preamble, body = text.split("\\begin{document}", 1)
        header = body[body.index("\\begin{center}") : body.index("\\end{center}")]
        education = body[body.index("\\section{Education}") : body.index("\\section{Experience}")]
        experience = body[body.index("\\section{Experience}") : body.index("\\section{Projects}")]
        skills = body[body.index("\\section{Technical Skills}") :]
    except ValueError:
        raise CVError([f"template_not_recognised: {Path(path).name}"]) from None
    arg = r"\{([^{}]*)\}"
    roles = [
        (_plain(match.group(1)), match.groups())
        for match in re.finditer(rf"\\resumeSubheading\s*{arg}{arg}\s*{arg}{arg}", experience)
    ]
    if not roles:
        raise CVError(["template_has_no_job_headings"])
    return Template(
        preamble=preamble,
        header=header + "\\end{center}",
        education=re.sub(r"(?m)^%.*$", "", education).strip(),
        roles=roles,
        headings=[_plain(h) for h in re.findall(r"\\textbf\{\\small ([^{}]+)\}", experience)],
        skill_categories=[_plain(c) for c in re.findall(r"\\textbf\{([^{}]+)\}\{:", skills)],
    )


def budget_guide() -> dict:
    """How the checker counts lines, and a one-page plan that fitted in real renders."""
    return {
        "lines_per_page_count": BUDGET_LINES,
        "counting": (
            f"Each job adds 2 lines for its title and company rows (fixed). A functional heading "
            f"adds {HEADING_LINES} ({OLDER_JOB_HEADING_LINES} over an older job on a one-page CV: leave "
            f"it out there), a project heading {HEADING_LINES}. A bullet adds one line per "
            f"{BULLET_CHARS} characters, rounded up (bold text counts 10% wider). A skills row adds "
            f"one line per {SKILL_CHARS} characters of 'Category: item, item'. Header and "
            "education are fixed and not counted."
        ),
        "one_page_plan": (
            "About 34 lines: main job 6 or 7 bullets of 1 or 2 lines under 2 headings (the one-line "
            "overview first); each older job 1 bullet of one line (under 100 characters); 2 "
            "projects with 3 bullets in total; 4 skill rows of one line each."
        ),
        "two_page_plan": (
            "About 70 to 78 lines: main job 13 to 18 bullets of 1 or 2 lines under 3 or 4 headings "
            "(the one-line overview first); each older job 2 or 3 one-line bullets; 4 or 5 projects "
            "with 2 or 3 bullets each; 6 to 8 skill rows. At least 60 lines (the checker's minimum), "
            "or page 2 is nearly empty: then use 1 page."
        ),
    }


def layout(template: Template) -> dict:
    """The sanitized constraints the content check needs (no contact details, no LaTeX)."""
    data = {
        "schema": "cv-layout-v1",
        "titles": list(dict.fromkeys(title for title, _ in template.roles)),
        "headings": list(dict.fromkeys([*template.headings, *cvrules.HEADING_VARIANTS])),
        "skill_categories": template.skill_categories,
        "budget_lines": BUDGET_LINES,
        "budget": budget_guide(),
        "rules_version": cvrules.RULES_VERSION,
    }
    data["version"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:12]
    return data


def template_mismatches(template: Template, profile: dict) -> list[str]:
    """Facts the template prints that the approved profile does not show (reported, never fixed)."""
    data = profile["profile"]
    problems = []
    for title, args in template.roles:
        entries = [e["text"] for e in data.get("experience", []) if e["text"].startswith(title)]
        if not entries:
            problems.append(f"job '{title}' is in main.tex but not in the profile")
            continue
        first = " ".join(e.split("\n")[0] for e in entries)
        for value in map(_plain, args[1:]):
            for year in re.findall(r"\b(?:19|20)\d\d\b", value):
                if year not in first:
                    problems.append(f"job '{title}': year {year} in main.tex, not in the profile")
    education = " ".join(e["text"] for e in data.get("education", []))
    for name in re.findall(r"\\resumeSubheading\s*\{([^{}]*)\}", template.education):
        if _plain(name) not in education:
            problems.append(f"education '{_plain(name)}' is in main.tex but not in the profile")
    return problems


# --- LaTeX ---------------------------------------------------------------------------------

_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "×": r"$\times$",
    "≈": r"$\approx$",
    "≥": r"$\geq$",
    "→": r"$\rightarrow$",
    "—": "---",
    "–": "--",
    "’": "'",
    "“": "``",
    "”": "''",
}


def escape(text: str) -> str:
    return "".join(_ESCAPES.get(char, char) for char in text)


def _rich(text: str) -> str:
    """Escape, keeping **bold**."""
    parts = text.split("**")
    if len(parts) % 2 == 0:
        return escape(text.replace("**", ""))
    return "".join(f"\\textbf{{{escape(p)}}}" if i % 2 else escape(p) for i, p in enumerate(parts))


def _items(bullets: list[Bullet]) -> str:
    rows = "\n".join(f"    \\resumeItem{{{_rich(b.text)}}}" for b in bullets)
    return f"\\resumeItemListStart\n{rows}\n\\resumeItemListEnd\n"


def latex(content: CVContent, template: Template) -> str:
    roles = {role.title: role for role in content.experience}
    # The template's \resumeItem puts a space before its \vspace; when a bullet fills its last line
    # exactly, that space starts an empty line. Dropping the one space changes nothing else.
    preamble = template.preamble.replace("{#1 \\vspace{-2pt}}", "{#1\\vspace{-2pt}}")
    out = [
        preamble,
        TEXT_FONTS,
        "\\begin{document}",
        template.header,
        template.education,
        "\\section{Experience}\n\\resumeSubHeadingListStart",
    ]
    for title, args in template.roles:
        out.append("\\resumeSubheading" + "".join(f"{{{a}}}" for a in args))
        groups = roles[title].groups
        for index, group in enumerate(groups):
            if group.heading:
                # The blank line ends the heading's paragraph, or the two overprint.
                gap = "\n\\vspace{10pt}\n" if index == 0 else "\n\\vspace{-2pt}\n"
                out.append(f"{gap}\\textbf{{\\small {escape(group.heading)}}}\n\\vspace{{-2pt}}")
            out.append(_items(group.bullets))
    out.append("\\resumeSubHeadingListEnd\n\n\\section{Projects}\n\\resumeSubHeadingListStart")
    for project in content.projects:
        tech = escape(", ".join(project.tech))
        out.append(
            "\\resumeProjectHeading\n"
            f"{{\\textbf{{{escape(project.name)}}} $|$ \\emph{{{tech}}}}}{{}}"
        )
        out.append(_items(project.bullets))
    rows = " \\\\[3.5pt]\n".join(
        f"\\textbf{{{escape(g.category)}}}{{: {escape(', '.join(g.items))}}}"
        for g in content.skills
    )
    out.append(
        "\\resumeSubHeadingListEnd\n\n\\section{Technical Skills}\n"
        "\\begin{itemize}[leftmargin=0.15in, label={}]\n\\small{\\item{\n"
        f"{rows}\n}}}}\n\\end{{itemize}}\n\\end{{document}}\n"
    )
    return "\n".join(out)


def find_pdflatex() -> str:
    found = shutil.which("pdflatex")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    path = Path(local) / "Programs/MiKTeX/miktex/bin/x64/pdflatex.exe"
    if local and path.exists():
        return str(path)
    raise CVError(["pdflatex_not_found: install MiKTeX"])


def compile_pdf(source: str, target: Path) -> int:
    """Typeset `source` to `target`; returns the page count."""
    with tempfile.TemporaryDirectory(prefix="job-scraper-cv-") as folder:
        work = Path(folder)
        (work / "cv.tex").write_text(source, encoding="utf-8")
        command = [
            find_pdflatex(),
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-no-shell-escape",
            "cv.tex",
        ]
        try:
            done = subprocess.run(
                command,
                cwd=work,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=LATEX_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            raise CVError([f"latex_timeout: no PDF after {LATEX_TIMEOUT} seconds"]) from None
        if done.returncode or not (work / "cv.pdf").exists():
            errors = [line for line in done.stdout.splitlines() if line.startswith("!")]
            raise CVError([f"latex_failed: {' '.join(errors[:3]) or done.stderr[-300:]}"])
        pages = len(PdfReader(work / "cv.pdf").pages)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(work / "cv.pdf", target)
        return pages


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def missing_text(pdf: Path, content: CVContent) -> list[str]:
    """Bullets, project names and skill categories whose text cannot be extracted from the PDF."""
    extracted = _letters(" ".join(page.extract_text() or "" for page in PdfReader(pdf).pages))
    wanted = [b.text for r in content.experience for g in r.groups for b in g.bullets]
    wanted += [b.text for p in content.projects for b in p.bullets]
    wanted += [p.name for p in content.projects] + [s.category for s in content.skills]
    return [w for w in wanted if _letters(plain(w))[:40] not in extracted]


def pdf_name(template: Template, company: str) -> str:
    """The file name an employer sees: the candidate's name and the company."""
    match = re.search(r"\\Huge\s*\\scshape\s+([^{}]+)\}", template.header)
    parts = [match.group(1) if match else "CV", company]
    return "_".join(filter(None, (re.sub(r"\W+", "_", p).strip("_") for p in parts))) + ".pdf"


# --- status and history --------------------------------------------------------------------


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _retire(folder: Path, why: str) -> None:
    """Move every top-level PDF into history/ so it cannot pass for the current CV."""
    for old in folder.glob("*.pdf"):
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        target = folder / "history" / f"{stamp}-{why}-{old.name}"
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(old, target)


def read_status(folder: Path) -> dict | None:
    try:
        return json.loads((Path(folder) / STATUS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def failed_attempts(folder: Path, *, fingerprint: str, profile_hash: str) -> tuple[int, list]:
    """Failed renders of these exact inputs so far, and the last one's reasons."""
    status = read_status(folder) or {}
    if (
        status.get("state") != "failed"
        or status.get("job_fingerprint") != fingerprint
        or status.get("profile_hash") != profile_hash
        or status.get("rules_version") != cvrules.RULES_VERSION
    ):
        return 0, []
    return status.get("failures", 1), status.get("errors", [])


def current_pdf(folder: Path, *, fingerprint: str, profile_hash: str) -> Path | None:
    """The job's PDF only if it rendered, passed every check and matches today's inputs."""
    status = read_status(folder)
    if not status or status.get("state") not in CURRENT_STATES:
        return None
    if (
        status.get("job_fingerprint") != fingerprint
        or status.get("profile_hash") != profile_hash
        or status.get("rules_version") != cvrules.RULES_VERSION
    ):
        return None
    pdf = Path(folder) / status["pdf"]
    return pdf if pdf.exists() else None


def render(
    content_path: Path,
    profile: dict,
    template_path: Path,
    folder: Path,
    *,
    company: str = "",
    brief: dict | None = None,
) -> dict:
    """Check and typeset one CV into `folder`. Any failure leaves no current PDF there."""
    folder = Path(folder)
    status = {"state": "failed", "at": datetime.now(UTC).isoformat()}
    try:
        content = read_content(content_path)
        template = read_template(template_path)
        constraints = layout(template)
        status.update(
            job_id=content.job_id,
            job_fingerprint=content.job_fingerprint,
            profile_hash=content.profile_hash,
            rules_version=cvrules.RULES_VERSION,
            layout_version=constraints["version"],
        )
        report = check(content, profile, constraints, brief)
        if report.errors:
            raise CVError(report.errors)
        with tempfile.TemporaryDirectory(prefix="job-scraper-cv-") as work:
            draft = Path(work) / "draft.pdf"
            pages = compile_pdf(latex(content, template), draft)
            if pages > content.pages:
                raise CVError([f"too_long: {pages} pages, this CV asks for {content.pages}"])
            lost = missing_text(draft, content)
            if lost:
                raise CVError([f"text_not_extractable: '{plain(w)[:60]}'" for w in lost])
            name = pdf_name(template, company)
            _retire(folder, "replaced")
            staged = folder / (name + ".tmp")
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(draft, staged)
            os.replace(staged, folder / name)
    except CVError as error:
        _retire(folder, "failed")
        previous = read_status(folder) or {}
        same = previous.get("state") == "failed" and all(
            previous.get(k) == status.get(k)
            for k in ("job_fingerprint", "profile_hash", "rules_version")
        )
        failures = (previous.get("failures", 0) if same else 0) + 1
        _write_json(folder / STATUS_FILE, {**status, "errors": error.reasons, "failures": failures})
        raise
    open_ = report.open_warnings()
    status.update(
        # ready: no REVIEW line at all; writer_confirmed: every one kept with a quote by the writer
        # (its own reading, not a verification); needs_review: some were neither fixed nor kept.
        state="needs_review" if open_ else "writer_confirmed" if report.confirmed else "ready",
        pdf=name,
        pages=pages,
        estimated_lines=report.estimated_lines,
        writer_confirmed_warnings=report.confirmed,
        open_warnings=open_,
    )
    _write_json(folder / STATUS_FILE, status)
    return {"pdf": str(folder / name), "state": status["state"], "pages": pages}


def render_job(store, config, content_path: Path) -> dict:
    """`render` for a job in the database, with its current posting, profile and brief."""
    from .cvcloud import job_brief
    from .judge import profile_data

    content = read_content(content_path)
    brief = job_brief(store, config, content.job_id)
    root = Path(store.path).parent
    return render(
        content_path,
        profile_data(store),
        root / TEMPLATE_FILE,
        root / CV_FOLDER / str(content.job_id),
        company=brief["company"],
        brief=brief,
    )
