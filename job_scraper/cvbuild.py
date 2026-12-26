"""Tailored CV: read the user's LaTeX layout, typeset checked content and keep track of the result.

The user's own CV (the ignored `data/main.tex`, which holds contact details) is printed whole: its
bullets, projects and skills are copied from that file as LaTeX, never retyped. A Claude session
writes only additions and an order (`cv-v2` JSON, see `cvrules`), checked by `cvcheck`, which needs
no LaTeX. `layout()` gives the sanitized part of main.tex (titles, headings, the original lines with
ids, skills, the room left; no header or education) for the writer and the cloud check.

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
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel
from pypdf import PdfReader

from . import cvrules
from .cvcheck import (  # noqa: F401  (re-exported for callers of the old module)
    BULLET_CHARS,
    HEADING_LINES,
    MAX_NEW_BULLETS,
    MAX_NEW_SKILLS,
    SKILL_CHARS,
    Bullet,
    CVContent,
    CVError,
    Group,
    Project,
    Skills,
    assemble,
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
PAGES = 2  # as the user's own CV
# Bullet lines the additions may take (cvcheck.added_lines) on page 1 (main job) and page 2 (the rest).
# Measured on 2026-12-27: 8 and 8.5 together still fit, 8.5 and 9.5 only sometimes.
ROOM_LINES = {"1": 8, "2": 8}
# Space between bullets, loosest first: the first one that fits two pages is used. Page 2 starts at
# the older jobs; only when that cannot fit does the main job run on to page 2.
SPACING = (("1.5pt", True), ("0.8pt", True), ("0pt", True), ("0pt", False))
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
    original: dict  # the user's own lines as plain text with ids (cvcheck.assemble)
    raw: dict[str, str]  # id -> the exact LaTeX of that bullet or project
    older_jobs: str  # every job after the first, exactly as main.tex has it


def _plain(latex: str) -> str:
    return latex.replace("\\&", "&").replace("\\%", "%").replace("\\_", "_").strip()


def _argument(text: str, start: int) -> str:
    """The brace group that opens at `start`, without its braces."""
    depth = 0
    for index in range(start, len(text)):
        if text[index] in "{}" and text[index - 1] != "\\":
            depth += 1 if text[index] == "{" else -1
            if not depth:
                return text[start + 1 : index]
    raise CVError(["template_has_unbalanced_braces"])


def _text(latex: str) -> str:
    """An original line as plain text, keeping bold as **bold**."""
    text = re.sub(r"\\textbf\{([^{}]*)\}", r"**\1**", latex)
    for command, sign in ((r"\times", "×"), (r"\approx", "≈"), (r"\geq", "≥")):
        text = text.replace(command, sign)
    text = re.sub(r"\\[()]|(?<!\\)\$", "", text)
    text = re.sub(r"\\(?:emph|textit|small)\b\s*", "", text)
    return " ".join(re.sub(r"\\([&%$#_{}])", r"\1", re.sub(r"(?<!\\)[{}]", "", text)).split())


def _bullets(block: str) -> list[str]:
    """The LaTeX inside every \\resumeItem of a block."""
    return [_argument(block, m.end() - 1) for m in re.finditer(r"\\resumeItem\s*\{", block)]


def _original(experience: str, projects: str, skills: str) -> tuple[dict, dict[str, str], str]:
    """The user's own lines: as text with ids, as LaTeX by id, and the older jobs' LaTeX."""
    raw: dict[str, str] = {}

    def remember(latex: str) -> str:
        key = "E-" + hashlib.sha256(" ".join(latex.split()).encode()).hexdigest()[:8]
        if key in raw:
            raise CVError([f"template_repeats_a_line: '{_text(latex)[:60]}'"])
        raw[key] = latex
        return key

    jobs = [m.start() for m in re.finditer(r"\\resumeSubheading(?![A-Za-z])", experience)]
    end = experience.rindex("\\resumeSubHeadingListEnd")
    main = experience[jobs[0] : jobs[1] if len(jobs) > 1 else end]
    older = experience[jobs[1] : end].strip() if len(jobs) > 1 else ""
    pieces = re.split(r"\\textbf\{\\small ([^{}]+)\}", main)
    blocks = [("", pieces[0]), *zip(pieces[1::2], pieces[2::2], strict=True)]
    groups = [
        {
            "heading": _plain(heading),
            "bullets": [{"id": remember(b), "text": _text(b)} for b in _bullets(block)],
        }
        for heading, block in blocks
    ]
    shown = []
    for block in projects.split("\\resumeProjectHeading")[1:]:
        heading = _argument(block, block.index("{"))
        name, _, tech = _text(heading).replace("**", "").partition("|")
        bullets = _bullets(block)
        rows = "\n".join(f"    \\resumeItem{{{b}}}" for b in bullets)
        shown.append(
            {
                "id": remember(f"\\resumeProjectHeading\n{{{heading}}}{{}}\n%ITEMS%\n{rows}"),
                "name": name.strip(),
                "tech": tech.strip(),
                "bullets": [_text(b) for b in bullets],
            }
        )
    rows = [
        {"category": _plain(category), "items": re.split(r",\s+(?![^(]*\))", _text(items))}
        for category, items in re.findall(r"\\textbf\{([^{}]+)\}\{:\s*([^{}]+)\}", skills)
    ]
    original = {"groups": [g for g in groups if g["bullets"]], "projects": shown, "skills": rows}
    if not original["groups"] or not rows:
        raise CVError(["template_has_no_bullets_or_skills"])
    return original, raw, older


@lru_cache(maxsize=4)
def _layout_version(path: str, changed: int) -> str:
    return layout(read_template(Path(path)))["version"]


def layout_version(template_path: Path) -> str | None:
    """Changes when main.tex or the layout rules change; None without a readable main.tex."""
    try:
        return _layout_version(str(template_path), Path(template_path).stat().st_mtime_ns)
    except (OSError, CVError):
        return None


def _layout_now(folder: Path) -> str | None:
    return layout_version(Path(folder).parent.parent / TEMPLATE_FILE)


def read_template(path: Path) -> Template:
    text = Path(path).read_text(encoding="utf-8")
    try:
        preamble, body = text.split("\\begin{document}", 1)
        header = body[body.index("\\begin{center}") : body.index("\\end{center}")]
        education = body[body.index("\\section{Education}") : body.index("\\section{Experience}")]
        experience = body[body.index("\\section{Experience}") : body.index("\\section{Projects}")]
        projects = body[
            body.index("\\section{Projects}") : body.index("\\section{Technical Skills}")
        ]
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
    comments = re.compile(r"(?m)(?<!\\)%.*$")
    original, raw, older = _original(
        *(comments.sub("", part) for part in (experience, projects, skills))
    )
    return Template(
        preamble=preamble,
        header=header + "\\end{center}",
        education=re.sub(r"(?m)^%.*$", "", education).strip(),
        roles=roles,
        headings=[_plain(h) for h in re.findall(r"\\textbf\{\\small ([^{}]+)\}", experience)],
        skill_categories=[row["category"] for row in original["skills"]],
        original=original,
        raw=raw,
        older_jobs=older,
    )


def budget_guide() -> dict:
    """How much room the additions have, and how the checker counts it."""
    return {
        "room_lines": ROOM_LINES,
        "counting": (
            f"Only additions count. Page 1 (main job): a new bullet takes one line per {BULLET_CHARS} "
            f"characters, rounded up (bold text counts 10% wider), a heading the original does not "
            f"use {HEADING_LINES}. Page 2: new project bullets the same way, a new project's "
            f"heading {HEADING_LINES}, and each extra line a skills row grows by, at {SKILL_CHARS} "
            "characters of 'Category: item, item' a line."
        ),
        "limits": f"At most {MAX_NEW_BULLETS} new bullets and {MAX_NEW_SKILLS} new skills in all.",
        "plan": (
            "2 or 3 new bullets for the main job, one new project with 2 or 3 bullets (or 1 or 2 "
            "bullets added to an original project), and the skills the posting names."
        ),
    }


def layout(template: Template) -> dict:
    """The sanitized constraints the content check needs (no contact details, no LaTeX)."""
    data = {
        "schema": "cv-layout-v1",
        "titles": list(dict.fromkeys(title for title, _ in template.roles)),
        "headings": list(dict.fromkeys([*template.headings, *cvrules.HEADING_VARIANTS])),
        "skill_categories": template.skill_categories,
        "original": template.original,
        "room_lines": ROOM_LINES,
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


def _item(bullet: Bullet) -> str:
    return f"    \\resumeItem{{{_rich(bullet.text)}}}"


def _list(rows: list[str]) -> str:
    return "\\resumeItemListStart\n" + "\n".join(rows) + "\n\\resumeItemListEnd\n"


def latex(
    content: CVContent, template: Template, *, gap: str = "1.5pt", new_page: bool = True
) -> str:
    """The whole CV: the original's own LaTeX in the writer's order, with the additions."""
    whole = assemble(content, template.original)
    # The template's \resumeItem puts a space before its \vspace; when a bullet fills its last line
    # exactly, that space starts an empty line. Dropping the one space changes nothing else.
    preamble = template.preamble.replace("{#1 \\vspace{-2pt}}", "{#1\\vspace{-2pt}}")
    out = [
        preamble,
        TEXT_FONTS,
        "\\renewcommand{\\resumeItemListStart}{\\begin{itemize}"
        f"[topsep=1pt,partopsep=0pt,itemsep={gap},parsep=0pt]}}",
        "\\begin{document}",
        template.header,
        template.education,
        "\\section{Experience}\n\\resumeSubHeadingListStart",
        "\\resumeSubheading" + "".join(f"{{{a}}}" for a in template.roles[0][1]),
        "",
        "\\vspace{5pt}",
    ]
    for heading, bullets in whole.groups:
        if heading:
            # The blank line ends the paragraph before, or the two overprint.
            out.append(f"\n\\textbf{{\\small {escape(heading)}}}\\vspace{{-3pt}}")
        rows = [
            f"    \\resumeItem{{{template.raw[b]}}}" if isinstance(b, str) else _item(b)
            for b in bullets
        ]
        out.append(_list(rows) + "\\vspace{1pt}")
    if new_page and template.older_jobs:
        out.append("\\pagebreak")
    out += [
        template.older_jobs,
        "\\resumeSubHeadingListEnd\n\n\\section{Projects}\n\\resumeSubHeadingListStart",
    ]
    for kept, new, added in whole.projects:
        if kept:
            heading, rows = template.raw[kept["id"]].split("\n%ITEMS%\n")
            out += [heading, _list([rows, *map(_item, added)])]
        else:
            tech = escape(", ".join(new.tech))
            out += [
                "\\resumeProjectHeading\n"
                f"{{\\textbf{{{escape(new.name)}}} $|$ \\emph{{{tech}}}}}{{}}",
                _list([_item(b) for b in new.bullets]),
            ]
    rows = " \\\\[1.5pt]\n".join(
        f"\\textbf{{{escape(category)}}}{{: {escape(', '.join(items))}}}"
        for category, items in whole.skills
    )
    out.append(
        "\\resumeSubHeadingListEnd\n\n\\section{Technical Skills}\n"
        "\\begin{itemize}[leftmargin=0.15in, label={}]\n\\small{\\item{\n"
        f"{rows}\n}}}}\n\\end{{itemize}}\n\\end{{document}}\n"
    )
    return "\n".join(out)


def typeset(content: CVContent, template: Template, target: Path) -> int:
    """Compile with the loosest spacing that fits; returns the page count of the last try."""
    for gap, new_page in SPACING:
        pages = compile_pdf(latex(content, template, gap=gap, new_page=new_page), target)
        if pages <= PAGES:
            break
    return pages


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


def missing_text(pdf: Path, content: CVContent, template: Template) -> list[str]:
    """Lines of the finished CV that cannot be extracted from the PDF: every original bullet in
    full, every original project and skill, and the additions."""
    extracted = _letters(" ".join(page.extract_text() or "" for page in PdfReader(pdf).pages))
    own = template.original
    wanted = [b["text"] for g in own["groups"] for b in g["bullets"]]
    wanted += [_text(b) for b in _bullets(template.older_jobs)]
    wanted += [title for title, _ in template.roles]
    for project in own["projects"]:
        wanted += [project["name"], *project["bullets"]]
    for category, items in assemble(content, own).skills:
        wanted += [category, *items]
    for group in content.experience:
        wanted += [group.heading, *(b.text for b in group.bullets if isinstance(b, Bullet))]
    for project in content.projects:
        new = isinstance(project, Project)
        wanted += [project.name] if new else []
        wanted += [b.text for b in (project.bullets if new else project.add)]
    return [w for w in wanted if _letters(plain(w)) not in extracted]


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


def _layout_changed(folder: Path, status: dict) -> bool:
    """main.tex was edited since this CV was made (the CV prints its lines)."""
    now = _layout_now(folder)
    return bool(now and status.get("layout_version") and status["layout_version"] != now)


def failed_attempts(folder: Path, *, fingerprint: str, profile_hash: str) -> tuple[int, list]:
    """Failed renders of these exact inputs so far, and the last one's reasons."""
    status = read_status(folder) or {}
    if (
        status.get("state") != "failed"
        or status.get("job_fingerprint") != fingerprint
        or status.get("profile_hash") != profile_hash
        or status.get("rules_version") != cvrules.RULES_VERSION
        or _layout_changed(folder, status)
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
        or _layout_changed(folder, status)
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
            pages = typeset(content, template, draft)
            if pages > PAGES:
                raise CVError([f"too_long: {pages} pages, at most {PAGES}: add less"])
            lost = missing_text(draft, content, template)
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
            for k in ("job_fingerprint", "profile_hash", "rules_version", "layout_version")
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
        added_lines=report.added_lines,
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
