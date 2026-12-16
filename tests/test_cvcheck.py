"""The cloud-safe CV content check (synthetic profile; no LaTeX, no template file)."""

import json

import pytest

from job_scraper import cvcheck
from job_scraper.candidate import CandidateProfile, profile_hash
from job_scraper.evidence import build_segments

PROFILE = {
    "schema_version": "candidate-v1",
    "experience": [
        {
            "text": "Software Engineer — Acme, July 2025 – Present.\n"
            "Designed and developed 100+ REST API endpoints using Ruby on Rails.\n"
            "Optimized database access across datasets containing millions of records.\n"
            "Used Elasticsearch 7.x to modernize legacy systems, improving report response "
            "times by 5×+.\n"
            "Supported Staff Engineers on production issues.\n"
            "Mentored up to 2 junior engineers concurrently (4 total).",
            "dates": [],
        },
        {"text": "Data Intern — Beta, 2023. Scraped data using Python.", "dates": []},
    ],
    "projects": [
        {
            "text": "Chat App - mobile app and API (team repo, 3 contributors) | Go, Docker. "
            "Built the Go HTTP API.\nMy GitHub activity: 41 commits. (Source: GitHub repo chat-backend)",
            "dates": [],
        },
        {
            "text": "Vision Thesis | Python, PyTorch. Achieved ROC-AUC ≈ 0.88 on 8,000+ frames.",
            "dates": [],
        },
    ],
    "education": [],
    "certifications": [],
    "skills": ["Python", "Ruby on Rails", "Go", "Docker", "PyTorch", "System Design", "Webhooks"],
    "technologies": ["Elasticsearch 7.x"],
    "experience_months": 24,
}
LAYOUT = {
    "titles": ["Software Engineer", "Data Intern"],
    "headings": ["Backend & Systems Engineering", "Product Engineering"],
    "skill_categories": ["Programming Languages", "Backend Engineering"],
    "budget_lines": {"1": 36, "2": 90},
}


def ids():
    _, people = build_segments({"description": ""}, PROFILE)
    return {segment.field: segment.id for segment in people}


def profile():
    return {
        "profile": PROFILE,
        "profile_hash": profile_hash(CandidateProfile.model_validate(PROFILE)),
    }


def brief(**extra):
    return {"job_id": 1, "fingerprint": "f", "posting_technologies": [], **extra}


def bullet(text, field):
    return {"text": text, "sources": [ids()[field]]}


def content():
    return {
        "schema": "cv-v1",
        "job_id": 1,
        "job_fingerprint": "f",
        "profile_hash": profile()["profile_hash"],
        "experience": [
            {
                "title": "Software Engineer",
                "groups": [
                    {
                        "heading": "Backend & Systems Engineering",
                        "bullets": [
                            bullet(
                                "Designed and developed **100+ REST API endpoints** using "
                                "**Ruby on Rails**.",
                                "experience[0].text[1]",
                            ),
                            bullet(
                                "Modernized legacy systems with **Elasticsearch 7.x**, making "
                                "report response times at least **5 times faster**.",
                                "experience[0].text[3]",
                            ),
                        ],
                    }
                ],
            },
            {
                "title": "Data Intern",
                "groups": [
                    {"bullets": [bullet("Scraped data with Python.", "experience[1].text[0]")]}
                ],
            },
        ],
        "projects": [
            {
                "name": "Chat App",
                "tech": ["Go", "Docker"],
                "bullets": [bullet("Built the Go HTTP API (team project).", "projects[0].text[0]")],
            }
        ],
        "skills": [{"category": "Programming Languages", "items": ["Python", "Go"]}],
    }


def run(data, job=None):
    return cvcheck.check(cvcheck.CVContent.model_validate(data), profile(), LAYOUT, job or brief())


def errors(data, job=None):
    return " | ".join(run(data, job).errors)


def with_text(text, role=0, number=0):
    data = content()
    data["experience"][role]["groups"][0]["bullets"][number]["text"] = text
    return data


def test_honest_cv_passes_cleanly():
    report = run(content())
    assert report.errors == [] and report.warnings == {}
    assert 0 < report.estimated_lines < 36


# The audit's probes (2026-12-16): each was accepted by the old check.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Designed and developed 100 REST API endpoints using Ruby on Rails.", "qualifier_dropped"),
        ("Designed 100+ REST API endpoints serving ten million users.", "number_not_in_source"),
        ("Designed 100+ REST API endpoints using Ruby on Rails and kafka.", "tool_not_in_source 'Kafka'"),
        ("Designed 100+ REST API endpoints on Kubernetes.", "tool_not_in_source 'Kubernetes'"),
        ("Designed 100+ REST API endpoints, sharply reducing outages and costs.", "outcome_not_in_source"),
        ("Improved API throughput by 100% using Ruby on Rails.", "number_measure_changed"),
        ("Designed 100+ REST API endpoints using Java and Spring Boot.", "tool_not_in_source 'Java'"),
    ],
)  # fmt: skip
def test_unsupported_claims_are_errors(text, expected):
    assert expected in errors(with_text(text))


def test_magnitude_and_approximation_are_kept():
    data = with_text("Optimized database access across datasets with billions of records.")
    data["experience"][0]["groups"][0]["bullets"][0]["sources"] = [ids()["experience[0].text[2]"]]
    assert "magnitude_not_in_source 'billions'" in errors(data)
    data = content()
    data["projects"][0] = {
        "name": "Vision Thesis",
        "tech": ["PyTorch"],
        "bullets": [bullet("Reached ROC-AUC 0.88 on 8,000+ frames.", "projects[1].text[0]")],
    }
    assert "qualifier_dropped '0.88'" in errors(data)
    data["projects"][0]["bullets"][0]["text"] = (
        "Reached ROC-AUC of approximately 0.88 on 8,000+ frames."
    )
    assert errors(data) == ""


@pytest.mark.parametrize("verb", ["Architected and led", "Spearheaded"])
def test_strong_verbs_need_review_not_rejection(verb):
    report = run(with_text(f"{verb} **100+ REST API endpoints** using Ruby on Rails."))
    assert report.errors == []
    assert any(":strong_verb:" in key for key in report.warnings)


def test_strong_verb_over_a_supporting_role_is_an_error():
    data = with_text("Led Staff Engineers on production issues.")
    data["experience"][0]["groups"][0]["bullets"][0]["sources"] = [ids()["experience[0].text[4]"]]
    assert "ownership_raised 'led'" in errors(data)


def test_kept_review_lines_need_a_quote_from_the_cited_text():
    data = with_text("Spearheaded **100+ REST API endpoints** using Ruby on Rails.")
    (key,) = [k for k in run(data).warnings if ":strong_verb:" in k]
    data["reviewed_warnings"] = [{"id": key, "evidence": "I am sure this is right"}]
    assert "confirmation_evidence_not_in_cited_text" in errors(data)
    data["reviewed_warnings"] = [
        {"id": k, "evidence": "Designed and developed 100+ REST API"} for k in run(data).warnings
    ]
    report = run(data)
    assert report.open_warnings() == {} and key in report.confirmed
    assert report.confirmed[key]["evidence"].startswith("Designed")


def test_errors_cannot_be_confirmed_away():
    data = with_text("Designed and developed 100 REST API endpoints using Ruby on Rails.")
    data["reviewed_warnings"] = [
        {"id": "Software Engineer 1.1: qualifier_dropped", "evidence": "Designed and developed"}
    ]
    report = run(data)
    assert any("qualifier_dropped" in e for e in report.errors) and report.confirmed == {}


@pytest.mark.parametrize(
    "text",
    [
        "Developed **100+ REST API endpoints** in **Ruby on Rails**.",
        "Built at least 100 REST API endpoints using Ruby on Rails.",
        "Created 100 or more REST API endpoints with Ruby on Rails.",
    ],
)
def test_honest_paraphrases_pass(text):
    assert errors(with_text(text)) == ""


@pytest.mark.parametrize(
    "text",
    [
        "Built more than 100 REST API endpoints using Ruby on Rails.",
        "Built over 100 REST API endpoints using Ruby on Rails.",
        "Built 100 REST API endpoints using Ruby on Rails.",
    ],
)
def test_100_plus_is_not_more_than_100_or_exactly_100(text):
    # 100+ means 100 or more; "more than 100" claims a strictly higher lower bound.
    found = errors(with_text(text))
    assert "qualifier_changed '100'" in found or "qualifier_dropped '100'" in found


def test_up_to_and_totals_keep_their_meaning():
    def mentoring(text):
        data = with_text(text)
        data["experience"][0]["groups"][0]["bullets"][0]["sources"] = [
            ids()["experience[0].text[5]"]
        ]
        return errors(data)

    assert mentoring("Mentored up to 2 junior engineers at a time (4 total).") == ""
    assert "qualifier_dropped '2'" in mentoring("Mentored 2 junior engineers concurrently.")
    assert "qualifier_changed '2'" in mentoring("Mentored under 2 junior engineers at a time.")


def test_headings_and_skill_categories_come_from_the_approved_lists():
    data = content()
    data["experience"][0]["groups"][0]["heading"] = "Kubernetes Leadership"
    data["skills"][0]["category"] = "Expert Java Skills"
    found = errors(data)
    assert "heading_not_allowed 'Kubernetes Leadership'" in found
    assert "skill_category_not_allowed 'Expert Java Skills'" in found


def test_skills_are_from_the_profile_once_and_without_ratings():
    data = content()
    data["skills"].append({"category": "Backend Engineering", "items": ["Go", "Kafka"]})
    found = errors(data)
    assert "skill_listed_twice 'Go'" in found and "skill_not_in_profile 'Kafka'" in found


def test_evidence_boundaries():
    data = content()
    data["experience"][1]["groups"][0]["bullets"][0]["sources"] = [ids()["experience[0].text[1]"]]
    assert "cites_a_different_job" in errors(data)
    data = content()
    data["experience"][1]["groups"][0]["bullets"][0]["sources"] = [ids()["projects[0].text[0]"]]
    assert "is not from experience" in errors(data)
    data = content()
    data["projects"][0]["bullets"].append(bullet("Used Python.", "projects[1].text[0]"))
    assert "bullets_must_come_from_one_project" in errors(data)
    data = content()
    data["projects"][0]["tech"].append("PyTorch")
    data["experience"].pop()
    found = errors(data)
    assert "tech_not_in_project 'PyTorch'" in found and "job_left_out 'Data Intern'" in found


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Built the Go HTTP API with 41 commits.", "internal_note"),
        ("Built the Go HTTP API (Source: GitHub repo chat).", "internal_note"),
        ("I built the Go HTTP API.", "first_person"),
        ("Built the **Go HTTP API.", "unbalanced_bold"),
        ("**Built the Go HTTP API.**", "whole_bullet_bold"),
        ("Built the `Go` HTTP API.", "unsupported_markup"),
        ("Built the Go HTTP API, see https://example.com.", "contact_or_link"),
        ("Here is the Go HTTP API I built.", "chat_residue"),
    ],
)
def test_form_problems(text, expected):
    data = content()
    data["projects"][0]["bullets"][0]["text"] = text
    assert expected in errors(data)


def test_currency_amounts_are_not_markup():
    data = content()
    data["projects"][0]["bullets"][0]["text"] = "Built the Go HTTP API, $5 per call."
    assert "unsupported_markup" not in errors(data)
    data["projects"][0]["bullets"][0]["text"] = "Built the Go HTTP API $x^2$."
    assert "unsupported_markup" in errors(data)


def test_team_project_and_duplicates():
    data = content()
    data["projects"][0]["bullets"][0]["text"] = "Built the Go HTTP API."
    assert "Chat App:team_project" in run(data).warnings
    data = content()
    group = data["experience"][0]["groups"][0]["bullets"]
    group.append(dict(group[0]))
    assert "duplicate_of" in errors(data)


def test_internal_project_names_and_stale_inputs():
    data = content()
    data["projects"][0]["name"] = "chat-backend"  # the repository name from the source note
    assert "project_name_not_in_profile" in errors(data)
    data = content()
    data["profile_hash"] = "old"
    assert "profile_changed" in errors(data)
    assert "job_changed" in errors(content(), brief(fingerprint="new"))


def test_posting_tools_the_profile_lacks_cannot_appear():
    job = brief(posting_technologies=["Terraform"])
    assert "tool_not_in_source 'Terraform'" in errors(
        with_text("Designed 100+ REST API endpoints with terraform."), job
    )


def test_page_budget():
    report = cvcheck.check(
        cvcheck.CVContent.model_validate(content()),
        profile(),
        {**LAYOUT, "budget_lines": {"1": 5, "2": 90}},
        brief(),
    )
    assert any(e.startswith("too_long_for_1_page") for e in report.errors)


def test_claims_reads_qualifiers_units_and_spelled_numbers():
    found = {
        c.raw: (c.value, c.qualifier, c.unit)
        for c in cvcheck.claims("100+ APIs, 30K+ staff, 5×+, ≈ 0.88, up to 2, 2.66%, Rails 7.x")
    }
    assert found["100"] == (100, "at_least", None)
    assert found["30"] == (30_000, "at_least", None)
    assert found["5"] == (5, "at_least", "multiple")
    assert found["0.88"] == (0.88, "approx", None)
    assert found["2"] == (2, "at_most", None)
    bounds = {
        c.raw: c.qualifier for c in cvcheck.claims("more than 3, at least 4, under 5, 6 or more")
    }
    assert bounds == {"3": "more_than", "4": "at_least", "5": "less_than", "6": "at_least"}
    assert found["2.66"] == (2.66, None, "percent")
    assert "7" not in found  # a version, not a claim
    (spelled,) = cvcheck.claims("serving ten million users")
    assert spelled.value == 10_000_000


def test_cloud_command_checks_exchange_files(tmp_path, capsys):
    folder = tmp_path / "cv"
    (folder / "jobs").mkdir(parents=True)
    (folder / "out").mkdir()
    (folder / "profile.json").write_text(json.dumps(profile()), encoding="utf-8")
    (folder / "layout.json").write_text(json.dumps(LAYOUT), encoding="utf-8")
    (folder / "jobs" / "1.json").write_text(json.dumps(brief()), encoding="utf-8")
    (folder / "out" / "1.json").write_text(json.dumps(content()), encoding="utf-8")
    assert cvcheck.main(["--repo", str(tmp_path), "1"]) == 0
    assert "1: OK" in capsys.readouterr().out
    data = with_text("Spearheaded **100+ REST API endpoints** using Ruby on Rails.")
    (folder / "out" / "1.json").write_text(json.dumps(data), encoding="utf-8")
    assert cvcheck.main(["--repo", str(tmp_path), "1"]) == 1
    assert "REVIEW Software Engineer 1.1:strong_verb:spearheaded" in capsys.readouterr().out
    (folder / "out" / "1.json").write_text("{not json", encoding="utf-8")
    assert cvcheck.main(["--repo", str(tmp_path), "1"]) == 1
    assert "unreadable_cv_file" in capsys.readouterr().out
