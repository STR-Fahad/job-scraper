"""Template reading, LaTeX output and the current/failed state of rendered CVs."""

import json

import pytest

from job_scraper import cvbuild, cvcheck, cvrules

TEMPLATE = r"""\documentclass[letterpaper,11pt]{article}
\usepackage[hidelinks]{hyperref}
\usepackage{enumitem}
\newcommand{\resumeItem}[1]{\item\small{#1 \vspace{-2pt}}}
\newcommand{\resumeSubheading}[4]{\item \textbf{#1} #2 \\ \textit{#3} #4}
\newcommand{\resumeProjectHeading}[2]{\item #1 #2}
\newcommand{\resumeSubHeadingListStart}{\begin{itemize}[label={}]}
\newcommand{\resumeSubHeadingListEnd}{\end{itemize}}
\newcommand{\resumeItemListStart}{\begin{itemize}}
\newcommand{\resumeItemListEnd}{\end{itemize}}
\begin{document}
\begin{center}
    \textbf{\Huge \scshape Test Person} \\ \small test\_person@example.com
\end{center}
\section{Education}
A degree, 2021 -- 2025
%==================================================
\section{Experience}
\resumeSubHeadingListStart
\resumeSubheading
{Software Engineer}{2025 -- Present}
{Acme \& Co}{Lahore}
\textbf{\small Product Engineering}
\resumeSubheading
{Data Intern}{Lahore}
{Beta}{2023}
\resumeSubHeadingListEnd
\section{Projects}
\section{Technical Skills}
\textbf{Programming Languages}{: Python} \\
\textbf{Cloud, DevOps \& Tools}{: Docker}
\end{document}
"""

PROFILE = {
    "schema_version": "candidate-v1",
    "experience": [
        {"text": "Software Engineer — Acme, 2025 – Present. Built 12 REST APIs.", "dates": []},
        {"text": "Data Intern — Beta, 2023. Scraped data using Python.", "dates": []},
    ],
    "projects": [{"text": "Chat Bot | Go, Docker. Built a chat bot in Go.", "dates": []}],
    "education": [{"text": "A degree, 2021-2025", "dates": []}],
    "certifications": [],
    "skills": ["Python", "Go", "Docker"],
    "technologies": [],
    "experience_months": 24,
}


@pytest.fixture
def template_path(tmp_path):
    path = tmp_path / "main.tex"
    path.write_text(TEMPLATE, encoding="utf-8")
    return path


@pytest.fixture
def profile():
    from job_scraper.candidate import CandidateProfile, profile_hash

    return {
        "profile": PROFILE,
        "profile_hash": profile_hash(CandidateProfile.model_validate(PROFILE)),
    }


def content(profile, **extra):
    from job_scraper.evidence import build_segments

    ids = {s.field: s.id for s in build_segments({"description": ""}, PROFILE)[1]}
    return {
        "schema": "cv-v1",
        "job_id": 1,
        "job_fingerprint": "f",
        "profile_hash": profile["profile_hash"],
        "experience": [
            {
                "title": "Software Engineer",
                "groups": [
                    {
                        "heading": "Product Engineering",
                        "bullets": [
                            {"text": "Built 12 **REST APIs**.", "sources": [ids["experience[0].text[0]"]]}
                        ],
                    }
                ],
            },
            {
                "title": "Data Intern",
                "groups": [
                    {"bullets": [{"text": "Scraped data using Python.", "sources": [ids["experience[1].text[0]"]]}]}
                ],
            },
        ],
        "projects": [
            {
                "name": "Chat Bot",
                "tech": ["Go", "Docker"],
                "bullets": [{"text": "Built a chat bot in Go.", "sources": [ids["projects[0].text[0]"]]}],
            }
        ],
        "skills": [{"category": "Programming Languages", "items": ["Python", "Go"]}],
        **extra,
    }  # fmt: skip


def write(tmp_path, data, name="cv.json"):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_template_gives_layout_without_contact_details(template_path, profile):
    template = cvbuild.read_template(template_path)
    assert [t for t, _ in template.roles] == ["Software Engineer", "Data Intern"]
    assert template.headings == ["Product Engineering"]
    assert template.skill_categories == ["Programming Languages", "Cloud, DevOps & Tools"]
    layout = cvbuild.layout(template)
    text = json.dumps(layout)
    assert "example.com" not in text and "Test Person" not in text
    assert layout["titles"] == ["Software Engineer", "Data Intern"]
    assert set(cvrules.HEADING_VARIANTS) <= set(layout["headings"])
    assert layout["rules_version"] == cvrules.RULES_VERSION
    assert cvbuild.template_mismatches(template, profile) == []
    changed = {**profile, "profile": {**PROFILE, "education": []}}
    assert cvbuild.template_mismatches(template, changed) == []  # no \resumeSubheading in education


def test_latex_keeps_the_template_and_escapes_text(template_path, profile):
    template = cvbuild.read_template(template_path)
    source = cvbuild.latex(cvbuild.CVContent.model_validate(content(profile)), template)
    assert "Test Person" in source and "A degree" in source
    assert cvbuild.TEXT_FONTS in source.split("\\begin{document}")[0]
    assert "{#1\\vspace{-2pt}}" in source and "{#1 \\vspace" not in source
    assert r"{Acme \& Co}{Lahore}" in source and r"\textbf{REST APIs}" in source
    assert "{Lahore}\n\n\\vspace{10pt}" in source  # a heading must not overprint the job line
    assert cvbuild.pdf_name(template, "Some Co. Ltd") == "Test_Person_Some_Co_Ltd.pdf"
    assert cvbuild.escape(r"A & 5× 30% C# a_b \input{x}") == (
        r"A \& 5$\times$ 30\% C\# a\_b \textbackslash{}input\{x\}"
    )


def fake_compile(pages):
    def compile_pdf(source, target):
        target.write_bytes(b"%PDF fake")
        return pages

    return compile_pdf


def test_render_records_state_and_retires_old_pdfs(tmp_path, template_path, profile, monkeypatch):
    monkeypatch.setattr(cvbuild, "missing_text", lambda pdf, content: [])
    monkeypatch.setattr(cvbuild, "compile_pdf", fake_compile(1))
    folder = tmp_path / "cvs" / "1"
    done = cvbuild.render(
        write(tmp_path, content(profile)), profile, template_path, folder, company="X"
    )
    assert done["state"] == "ready" and (folder / "Test_Person_X.pdf").exists()
    status = cvbuild.read_status(folder)
    assert status["rules_version"] == cvrules.RULES_VERSION and status["open_warnings"] == {}
    current = cvbuild.current_pdf(folder, fingerprint="f", profile_hash=profile["profile_hash"])
    assert current == folder / "Test_Person_X.pdf"
    assert (
        cvbuild.current_pdf(folder, fingerprint="new", profile_hash=profile["profile_hash"]) is None
    )

    # A later render that fails leaves no PDF that could pass for the current CV.
    monkeypatch.setattr(cvbuild, "compile_pdf", fake_compile(2))
    with pytest.raises(cvbuild.CVError, match="too_long"):
        cvbuild.render(
            write(tmp_path, content(profile)), profile, template_path, folder, company="X"
        )
    assert list(folder.glob("*.pdf")) == []
    assert len(list((folder / "history").glob("*-failed-Test_Person_X.pdf"))) == 1
    assert cvbuild.read_status(folder)["state"] == "failed"
    assert (
        cvbuild.current_pdf(folder, fingerprint="f", profile_hash=profile["profile_hash"]) is None
    )


def test_render_refuses_invalid_content_and_two_pages_when_one_was_asked(
    tmp_path, template_path, profile, monkeypatch
):
    monkeypatch.setattr(cvbuild, "missing_text", lambda pdf, content: [])
    monkeypatch.setattr(cvbuild, "compile_pdf", fake_compile(2))
    folder = tmp_path / "cvs" / "1"
    bad = content(profile)
    bad["experience"][0]["groups"][0]["bullets"][0]["text"] = "Built 99 REST APIs."
    with pytest.raises(cvbuild.CVError, match="number_not_in_source"):
        cvbuild.render(write(tmp_path, bad), profile, template_path, folder)
    assert cvbuild.read_status(folder)["errors"]
    with pytest.raises(cvbuild.CVError, match="too_short_for_2_pages"):
        cvbuild.render(write(tmp_path, content(profile, pages=2)), profile, template_path, folder)
    monkeypatch.setattr(cvcheck, "TWO_PAGE_MINIMUM", 0)  # a short synthetic CV
    done = cvbuild.render(
        write(tmp_path, content(profile, pages=2)), profile, template_path, folder
    )
    assert done["pages"] == 2


def test_review_lines_render_as_needs_review_until_kept_with_a_quote(
    tmp_path, template_path, profile, monkeypatch
):
    monkeypatch.setattr(cvbuild, "missing_text", lambda pdf, content: [])
    monkeypatch.setattr(cvbuild, "compile_pdf", fake_compile(1))
    data = content(profile)
    data["experience"][0]["groups"][0]["bullets"][0]["text"] = "Led work on **12 REST APIs**."
    folder = tmp_path / "cvs" / "1"
    assert cvbuild.render(write(tmp_path, data), profile, template_path, folder)["state"] == (
        "needs_review"
    )
    data["reviewed_warnings"] = [
        {"id": key, "evidence": "Built 12 REST APIs"}
        for key in cvbuild.read_status(folder)["open_warnings"]
    ]
    done = cvbuild.render(write(tmp_path, data), profile, template_path, folder)
    assert done["state"] == "writer_confirmed"  # never "ready": the writer is not a verifier
    status = cvbuild.read_status(folder)
    assert status["open_warnings"] == {} and status["writer_confirmed_warnings"]
    assert cvbuild.current_pdf(folder, fingerprint="f", profile_hash=profile["profile_hash"])


def test_latex_timeout_is_a_cv_error(monkeypatch, tmp_path):
    import subprocess

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("pdflatex", 1)

    monkeypatch.setattr(cvbuild, "find_pdflatex", lambda: "pdflatex")
    monkeypatch.setattr(cvbuild.subprocess, "run", slow)
    with pytest.raises(cvbuild.CVError, match="latex_timeout"):
        cvbuild.compile_pdf("x", tmp_path / "out.pdf")


def _has_latex():
    try:
        cvbuild.find_pdflatex()
    except cvbuild.CVError:
        return False
    return True


@pytest.mark.skipif(not _has_latex(), reason="no pdflatex on this computer")
def test_real_render_keeps_text_extractable(tmp_path, template_path, profile):
    folder = tmp_path / "cvs" / "1"
    done = cvbuild.render(write(tmp_path, content(profile)), profile, template_path, folder)
    assert done["state"] == "ready" and done["pages"] == 1
    from pypdf import PdfReader

    text = PdfReader(folder / "Test_Person.pdf").pages[0].extract_text()
    assert "test_person@example.com" in text and cvbuild._letters(
        "Built 12 REST APIs"
    ) in cvbuild._letters(text)


def test_failed_renders_are_counted_per_input(tmp_path, template_path, profile, monkeypatch):
    monkeypatch.setattr(cvbuild, "missing_text", lambda pdf, content: [])
    monkeypatch.setattr(cvbuild, "compile_pdf", fake_compile(2))
    folder = tmp_path / "cvs" / "1"
    inputs = {"fingerprint": "f", "profile_hash": profile["profile_hash"]}
    for expected in (1, 2):
        with pytest.raises(cvbuild.CVError):
            cvbuild.render(write(tmp_path, content(profile)), profile, template_path, folder)
        failures, reasons = cvbuild.failed_attempts(folder, **inputs)
        assert failures == expected and "too_long" in reasons[0]
    assert cvbuild.failed_attempts(folder, fingerprint="other", profile_hash="x") == (0, [])
