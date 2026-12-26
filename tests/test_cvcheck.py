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
            "Mentored up to 2 junior engineers concurrently (4 total).\n"
            "Built billing reports in Python.",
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
    "room_lines": {"1": 8, "2": 8},
    "original": {
        "groups": [
            {"heading": "Product Engineering", "bullets": [
                {"id": "E-1", "text": "Shipped **billing screens**, 5×+ faster with A + B."},
                {"id": "E-2", "text": "Built the admin console."}]},
            {"heading": "Engineering Ownership", "bullets": [
                {"id": "E-3", "text": "Planned sprints with Product and Design."}]},
        ],
        "projects": [
            {"id": "E-4", "name": "Vision Thesis", "tech": "Python, PyTorch",
             "bullets": ["Trained a deepfake detector."]},
            {"id": "E-5", "name": "Old Game", "tech": "C", "bullets": ["Wrote a game."]},
        ],
        "skills": [
            {"category": "Programming Languages", "items": ["SQL", "Python"]},
            {"category": "Backend Engineering", "items": ["REST APIs", "Elasticsearch 7.x"]},
        ],
    },
}  # fmt: skip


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
        "schema": "cv-v2",
        "job_id": 1,
        "job_fingerprint": "f",
        "profile_hash": profile()["profile_hash"],
        "experience": [
            {
                "heading": "Backend & Systems Engineering",
                "bullets": [
                    bullet(
                        "Designed and developed **100+ REST API endpoints** using "
                        "**Ruby on Rails**.",
                        "experience[0].text[1]",
                    ),
                    "E-2",
                    bullet(
                        "Modernized legacy systems with **Elasticsearch**, making "
                        "report response times at least **5 times faster**.",
                        "experience[0].text[3]",
                    ),
                ],
            }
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


def whole(data):
    return cvcheck.assemble(cvcheck.CVContent.model_validate(data), LAYOUT["original"])


def run(data, job=None):
    return cvcheck.check(cvcheck.CVContent.model_validate(data), profile(), LAYOUT, job or brief())


def errors(data, job=None):
    return " | ".join(run(data, job).errors)


def with_text(text, number=0):
    data = content()
    data["experience"][0]["bullets"][number]["text"] = text
    return data


def test_honest_cv_passes_cleanly():
    report = run(content())
    assert report.errors == [] and report.warnings == {}
    assert report.added_lines == {"1": 3.5, "2": 2.5}


def test_nothing_of_the_original_can_be_left_out():
    """The writer sends an order and additions; every line it does not mention comes back."""
    for data in (content(), {**content(), "experience": [], "projects": [], "skills": []}):
        made = whole(data)
        assert sorted(b for _, g in made.groups for b in g if isinstance(b, str)) == [
            "E-1", "E-2", "E-3"]  # fmt: skip
        assert {p["id"] for p, _, _ in made.projects if p} == {"E-4", "E-5"}
        items = {(c, i) for c, row in made.skills for i in row}
        for row in LAYOUT["original"]["skills"]:
            assert {(row["category"], i) for i in row["items"]} <= items
        assert run(data).errors == []
    made = whole(content())
    assert [h for h, _ in made.groups] == [
        "Backend & Systems Engineering", "Product Engineering", "Engineering Ownership"]  # fmt: skip
    assert made.skills[0] == ("Programming Languages", ["Python", "Go", "SQL"])


def test_original_lines_are_kept_in_place_and_never_doubled():
    def grouped(*groups):
        data = content()
        data["experience"] = [{"heading": h, "bullets": list(b)} for h, b in groups]
        return errors(data)

    assert (
        grouped(("Engineering Ownership", ["E-3"]), ("Product Engineering", ["E-2", "E-1"])) == ""
    )
    assert "unknown_original_bullet" in grouped(("Product Engineering", ["E-9"]))
    assert "original_bullet_used_twice" in grouped(("Product Engineering", ["E-1", "E-1"]))
    assert "moved_under_another_original_heading" in grouped(("Engineering Ownership", ["E-1"]))
    assert "original_heading_emptied 'Engineering Ownership'" in grouped(
        ("Backend & Systems Engineering", ["E-3"])
    )
    assert "heading_used_twice" in grouped(
        ("Product Engineering", ["E-1"]), ("Product Engineering", ["E-2"])
    )
    data = content()
    data["projects"] = [{"keep": "E-4"}, {"keep": "E-4"}, {"keep": "E-0"}]
    found = errors(data)
    assert "original_project_used_twice" in found and "unknown_original_project" in found


def test_a_bullet_the_original_already_has_is_refused():
    data = with_text("Shipped the billing screens faster.")
    assert "already_on_the_cv" in errors(data)
    data = content()
    data["projects"][0] = {
        "name": "Vision Thesis",
        "tech": ["PyTorch"],
        "bullets": [bullet("Used 8,000+ frames.", "projects[1].text[0]")],
    }
    assert "project_already_on_the_cv" in errors(data)
    data["projects"][0] = {
        "keep": "E-4",
        "add": [bullet("Built the Go HTTP API.", "projects[0].text[0]")],
    }
    assert "cites_a_different_project" in errors(data)


def test_additions_have_a_limit():
    data = content()
    extra = [bullet(f"Built billing reports in Python {w}.", "experience[0].text[6]")
             for w in ("alpha", "bravo", "delta", "gamma")]  # fmt: skip
    data["experience"][0]["bullets"] += extra
    assert "too_many_new_bullets: 7" in errors(data)
    tight = {**LAYOUT, "room_lines": {"1": 3, "2": 2}}
    report = cvcheck.check(cvcheck.CVContent.model_validate(content()), profile(), tight, brief())
    text = " ".join(report.errors)
    assert "too_long_on_page_1" in text and "too_long_on_page_2" in text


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
    data["experience"][0]["bullets"][0]["sources"] = [ids()["experience[0].text[2]"]]
    assert "magnitude_not_in_source 'billions'" in errors(data)
    data = content()
    data["projects"][0] = {
        "keep": "E-4",
        "add": [bullet("Reached ROC-AUC 0.88 on 8,000+ frames.", "projects[1].text[0]")],
    }
    assert "qualifier_dropped '0.88'" in errors(data)
    data["projects"][0]["add"][0]["text"] = (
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
    data["experience"][0]["bullets"][0]["sources"] = [ids()["experience[0].text[4]"]]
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
        {
            "id": "Backend & Systems Engineering +1: qualifier_dropped",
            "evidence": "Designed and developed",
        }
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
        data["experience"][0]["bullets"][0]["sources"] = [ids()["experience[0].text[5]"]]
        return errors(data)

    assert mentoring("Mentored up to 2 junior engineers at a time (4 total).") == ""
    assert "qualifier_dropped '2'" in mentoring("Mentored 2 junior engineers concurrently.")
    assert "qualifier_changed '2'" in mentoring("Mentored under 2 junior engineers at a time.")


def test_headings_and_skill_categories_come_from_the_approved_lists():
    data = content()
    data["experience"][0]["heading"] = "Kubernetes Leadership"
    data["skills"][0]["category"] = "Expert Java Skills"
    found = errors(data)
    assert "heading_not_allowed 'Kubernetes Leadership'" in found
    assert "skill_category_not_allowed 'Expert Java Skills'" in found


def test_new_skills_are_from_the_profile_once_and_not_on_the_cv_yet():
    data = content()
    data["skills"].append(
        {"category": "Backend Engineering", "items": ["Go", "Kafka", "Elasticsearch 8", "Python"]}
    )
    found = errors(data)
    assert "skill_already_on_the_cv 'Elasticsearch 8'" in found  # the original says 7.x
    assert "skill_already_on_the_cv 'Python'" in found
    assert "skill_listed_twice 'Go'" in found and "skill_not_in_profile 'Kafka'" in found


def test_evidence_boundaries():
    data = content()
    data["experience"][0]["bullets"][0]["sources"] = [ids()["experience[1].text[0]"]]
    assert "cites_a_different_job" in errors(data)
    data = content()
    data["experience"][0]["bullets"][0]["sources"] = [ids()["projects[0].text[0]"]]
    assert "is not from experience" in errors(data)
    data = content()
    data["projects"][0]["bullets"].append(bullet("Used Python.", "projects[1].text[0]"))
    assert "bullets_must_come_from_one_project" in errors(data)
    data = content()
    data["projects"][0]["tech"].append("PyTorch")
    assert "tech_not_in_project 'PyTorch'" in errors(data)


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
    group = data["experience"][0]["bullets"]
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
    assert (
        "REVIEW Backend & Systems Engineering +1:strong_verb:spearheaded" in capsys.readouterr().out
    )
    (folder / "out" / "1.json").write_text("{not json", encoding="utf-8")
    assert cvcheck.main(["--repo", str(tmp_path), "1"]) == 1
    assert "unreadable_cv_file" in capsys.readouterr().out


def test_the_writer_is_told_every_schema_limit():
    """A limit the rules leave out costs the writer a correction (2026-12-17: 10 tech items)."""
    from job_scraper import cvrules

    rules = " ".join(cvrules.CV_WRITING_RULES.split())
    for phrase in (
        "at most 9",
        "at most 420 characters",
        "1 to 6 `sources`",
        "at most 6 new bullets and 10 new skills",
        "at most 8 bullets",
        "at most 60 characters",
        "at most 7 headings",
        "at most 3 bullets",
        "at most 2 added bullets",
        "at most 90 characters",
        "at most 20 listed items",
        "at most 10 projects and 10 skills rows",
    ):
        assert phrase in rules, phrase
    assert (cvcheck.MAX_NEW_BULLETS, cvcheck.MAX_NEW_SKILLS) == (6, 10)
    fields = cvcheck.Project.model_fields["tech"].metadata
    assert any(getattr(m, "max_length", None) == 9 for m in fields)


def test_a_project_heading_that_would_run_off_the_page_is_an_error():
    """Seen 2026-12-17: a 9-item tech list after a long name ran past the right margin."""
    long = cvcheck.Project(
        name="AI-Powered Instagram Sales Assistant",
        tech=["Ruby on Rails 8", "Sidekiq", "PostgreSQL", "pgvector", "LangChain", "Groq", "RAG",
              "Docker", "Kamal"],
        bullets=[cvcheck.Bullet(text="Built it.", sources=["P-x"])],
    )  # fmt: skip
    fits = long.model_copy(update={"tech": ["LangChain", "Groq", "RAG", "pgvector"]})
    assert cvcheck.heading_width(long) > cvcheck.PROJECT_HEADING_WIDTH
    assert cvcheck.heading_width(fits) <= cvcheck.PROJECT_HEADING_WIDTH
    own = "LangChain, Groq, RAG, pgvector, Retrieval, Vector Search, Meta Graph API".split(", ")
    assert (
        cvcheck.heading_width(fits.model_copy(update={"tech": own}))
        <= cvcheck.PROJECT_HEADING_WIDTH
    )  # the user's own


def test_a_verb_form_of_the_source_is_not_a_stronger_claim():
    report = cvcheck.Report()
    cvcheck.claim_problems(
        "Integrated LLM workflows, owning prompt engineering.",
        "Integrated LLM workflows. Owned prompt engineering.",
        "x",
        [],
        report,
    )
    assert not any("strong_verb" in k for k in report.warnings)
    cvcheck.claim_problems("Owned the API.", "Built the API.", "y", [], report)
    assert any(k.startswith("y:strong_verb") for k in report.warnings)


def test_ai_tool_note_is_allowed_only_when_the_vacancy_asks_for_ai_tools():
    plain_report, asked_report = cvcheck.Report(), cvcheck.Report()
    cvcheck.form_problems("Built with Claude's assistance.", "x", plain_report)
    cvcheck.form_problems("Built with Claude's assistance.", "x", asked_report, ai_note_ok=True)
    assert any("internal_note" in e for e in plain_report.errors)
    assert not asked_report.errors


def test_team_suffix_is_stripped_before_the_name_is_matched():
    assert cvcheck.TEAM_SUFFIX.sub("", "Join Me (team project)") == "Join Me"
    assert cvcheck.TEAM_SUFFIX.sub("", "Join Me") == "Join Me"


def test_posting_terms_the_profile_has_must_appear_somewhere():
    data = {
        "skills": ["Python", "Linux", "Docker"],
        "technologies": [],
        "experience": [{"text": "Engineer. Built APIs in Python."}],
        "projects": [{"text": "Demo | Node.js. Built a Node.js service."}],
    }
    content = cvcheck.CVContent.model_validate(
        {
            "schema": "cv-v2", "job_id": 1, "job_fingerprint": "f", "profile_hash": "h",
            "experience": [{"bullets": [{"text": "Built APIs in Python.", "sources": ["P-a"]}]}],
            "projects": [{"name": "Demo", "tech": ["Node.js"], "bullets": [
                {"text": "Built a service.", "sources": ["P-b"]}]}],
            "skills": [{"category": "Tools", "items": ["Docker"]}],
        }
    )  # fmt: skip
    brief = {
        "posting_technologies": ["Python", "Linux", "Node.js", "Docker", "Kubernetes", "js"],
        "unsupported_technologies": ["Kubernetes"],
    }
    original = {"groups": [], "projects": [], "skills": []}
    missing = cvcheck.posting_terms_left_out(content, data, brief, original)
    assert [m.split("'")[1] for m in missing] == ["Linux"]  # in the profile, not on the CV
    original["skills"] = [{"category": "Tools", "items": ["Linux"]}]  # an original line counts
    assert cvcheck.posting_terms_left_out(content, data, brief, original) == []


def test_a_reworded_readme_remark_is_still_an_internal_note():
    report = cvcheck.Report()
    cvcheck.form_problems(
        "The project documents a shared workflow for AI coding assistants.", "x", report
    )
    cvcheck.form_problems(
        "Built with Claude Code; the session transcript is included in the repo.", "y", report
    )
    assert any(e.startswith("x:") and "internal_note" in e for e in report.errors)
    assert any(e.startswith("y:") and "internal_note" in e for e in report.errors)


@pytest.mark.parametrize(
    "text",
    [
        "Opened **116 pull requests** (96 merged) on the backend.",
        "Built refund visibility (12 PRs) with a receipt PDF.",
        "Reviewed 12 teammates' pull requests on Rails conventions.",
    ],
)
def test_pull_request_and_contributor_counts_are_internal_notes(text):
    report = cvcheck.Report()
    cvcheck.form_problems(text, "job", report)
    assert any("internal_note" in e for e in report.errors)


def test_the_same_work_without_the_count_is_fine():
    report = cvcheck.Report()
    text = "Reviewed teammates' pull requests; mentored up to 2 junior engineers (4 total)."
    cvcheck.form_problems(text, "job", report)
    assert not report.errors


def test_spring_the_season_is_not_the_framework():
    for season in ("Dean's List (Spring 2024, Fall 2024 & Spring 2025).", "Coursework (Spring '25)",
                   "Taught in the Spring semester", "Spring, 2025"):  # fmt: skip
        assert not cvcheck._term_in("Spring", season), season
    for framework in ("Java, Spring, Kafka", "Spring Boot services", "Spring 5 and Java 17",
                      "Spring 2025 coursework. Built APIs with Spring."):  # fmt: skip
        assert cvcheck._term_in("Spring", framework), framework

    data = {"skills": [], "technologies": [], "experience": [],
            "projects": [{"text": "Coursework (Spring 2025) | Python."}]}  # fmt: skip
    brief = {"posting_technologies": ["Spring"], "unsupported_technologies": []}
    written = cvcheck.CVContent.model_validate(content())
    assert cvcheck.posting_terms_left_out(written, data, brief, LAYOUT["original"]) == []
    cited = "Vision coursework (Spring 2025) | Python."
    report = cvcheck.Report()
    cvcheck.claim_problems("Built Spring services.", cited, "x", ["Spring"], report)
    assert any("tool_not_in_source 'Spring'" in line for line in report.errors)


@pytest.mark.parametrize(
    "text",
    [
        "Built a ResNet50 + LSTM extractor.",
        "Reached ROC-AUC ≈ 0.88.",
        "Owned a ~950-line helper.",
        "Made reports 5× faster.",
        "Made reports 5x faster.",
        "Made reports 5+ + times faster.",
    ],
)
def test_out_of_place_signs_are_errors(text):
    assert cvcheck.odd_sign(text)
    assert "out_of_place_sign" in errors(with_text(text))


@pytest.mark.parametrize(
    "text",
    [
        "Built games in C++ and C/C++.",
        "**100+ REST API** endpoints",
        "30K+ staff, 1,000+ calls",
        "FaceForensics++ frames",
        "x86 assembly",
        "CI/CD (Go)",
    ],
)
def test_real_names_and_counts_keep_their_plus(text):
    assert cvcheck.odd_sign(text) is None


def test_a_company_is_not_sent_its_own_assessment():
    text = "Freight Rates - take-home assessment for Spotter (Dec 2026) | Python"
    assert cvcheck.own_assessment(text, "Spotter Labs")
    assert not cvcheck.own_assessment(text, "Beta Labs")
    assert not cvcheck.own_assessment("Freight Rates | Python for Spotter", "Spotter Labs")
    assert not cvcheck.own_assessment(text, "")


def test_the_writer_is_told_to_add_and_never_remove():
    from job_scraper import cvrules

    rules = " ".join(cvrules.CV_WRITING_RULES.split())
    assert "You never remove, shorten or reword an original line" in rules
    assert "No math or note signs" in rules and '"schema": "cv-v2"' in rules
    assert "take-home assessment never appears" in rules
    assert "Lead with the result" in cvrules.CV_STYLE
