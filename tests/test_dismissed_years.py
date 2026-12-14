"""Year numbers that are not asked of the candidate, a posting's own "Location: Global" line and
refusals of relocation help (found 2026-12-08)."""

import pytest
from test_judge import CONFIG, DESCRIPTION, _packet, _reasons, _verdict, _world, _write
from test_judge import store as store  # noqa: F401  (fixture)

from job_scraper.judge import import_judgment, states_candidate_requirement
from job_scraper.models import Job
from job_scraper.screening import classify, relocation_offer

NOT_ASKED = [
    "Version 1 has celebrated 30 years in business and is trusted by global brands.",
    "For over 20 years, Smartsheet has empowered teams to manage work seamlessly.",
    "Our product offering has grown a lot in the last 10 years in the UK.",
    "Your first 12 months compress what takes 3 years elsewhere.",
    "We offer a 30 days sabbatical after completing 3 years of employment.",
    "With over 35 years of experience and a global presence, we empower our customers.",
    "10+ years as a Great Place to Work in Ireland & UK",
    "Simon, Chief Technology Officer, has more than 15 years of experience in software.",
    "Tony is an engineering and platform leader with 25+ years of leadership experience.",
    "With 60 years of experience across industries and a vast network of over 100 sites,",
    "Backed by nearly 70 years of experience,",
    "Acme is a leading technology company with offices in Oradea and 20 years of experience.",
    "We have served the offshore industry all over the world for over 30 years.",
    "Our teams average 15+ years of experience.",
]
ASKED = [
    "5+ years of professional experience required.",
    "You have 3+ years of experience in DevOps.",
    "3+ years building production web applications.",
    "At least 4 years with Java.",
    "5+ years",
    "We are looking for someone with 6 years of backend experience.",
    "Bring five years of software engineering experience.",
    # Wordings found in stored postings that an earlier guard let through.
    "Four or more years of nursing experience; prior telephonic experience a plus",
    "Ten or more years of progressively responsible experience in construction.",
    "Extensive experience (10+ years) building server-side applications.",
    "MBA with 3-7 years of experience in management consulting or business operations.",
    "7+ years of employment law experience, ideally at a technology company.",
    "2 to 4 years of service desk experience",
    "Has 5+ years of engineering management leading web engineering teams.",
    "Have at last 5 years of experience in Solvency 2.",
    "A CPU verification engineer with 7+ years of experience who has worked on ARM cores",
    "HighLevel is hiring a Lead SDET with 8+ years of experience to own performance.",
    "Ideally from a growth environment with 3+ years tenure in at least one company",
    "Your last 2 to 3 years as an engineer at a venture backed startup shipping product.",
    "React.js: 3+ years, Node.js: 5+ years",
    "We are seeking an Software Engineer (4+ years of experience) to join our team.",
    "- Brings 12-15 years of progressive field service experience",
    "We recommend 8+ years of professional software engineering experience for this level.",
    "Experience managing client teams for over 5 years in a software company.",
    "At our company you will use your 6 years of backend experience.",
]


@pytest.mark.parametrize("text", NOT_ASKED)
def test_company_and_benefit_lines_may_be_dismissed(text):
    assert not states_candidate_requirement(text)


@pytest.mark.parametrize("text", ASKED)
def test_a_real_requirement_may_not_be_dismissed(text):
    assert states_candidate_requirement(text)


def _dismiss(packet, needle):
    """An honest verdict that dismisses the item containing `needle`."""
    item = next(r for r in packet["requirements"] if needle in r["text"])
    data = _verdict(_without(packet, item["id"]), "ELIGIBLE")
    data["requirements"].append(
        {
            "requirement_id": item["id"],
            "kinds": ["nonreq"],
            "verdict": "not_applicable",
            "job_quote": item["text"],
            "cv_evidence": [],
            "note": "Company history, not asked of the candidate.",
            "not_a_requirement": True,
        }
    )
    return data


def _without(packet, item_id):
    return {**packet, "requirements": [r for r in packet["requirements"] if r["id"] != item_id]}


def test_a_dismissed_company_line_counts_for_nothing(store, tmp_path):  # noqa: F811
    text = DESCRIPTION.replace(
        "We are a small synthetic company.",
        "We are a small synthetic company.\nSynthetic Co has celebrated 30 years in business.",
    )
    ids = _world(store, a=text)
    data = _dismiss(_packet(store, ids["a"], tmp_path), "30 years")
    saved = import_judgment(store, CONFIG, _write(tmp_path, data))
    assert saved["effective_final_decision"]["status"] == "ELIGIBLE"


def test_a_dismissed_line_inside_requirements_is_accepted(store, tmp_path):  # noqa: F811
    text = DESCRIPTION.replace(
        "Experience with PostgreSQL databases.",
        "Experience with PostgreSQL databases.\nSynthetic Co has celebrated 30 years in business.",
    )
    ids = _world(store, a=text)
    data = _dismiss(_packet(store, ids["a"], tmp_path), "30 years")
    assert import_judgment(store, CONFIG, _write(tmp_path, data))["saved"]


def test_dismissing_a_real_requirement_saves_nothing(store, tmp_path):  # noqa: F811
    text = DESCRIPTION.replace("Python\n", "Python\n3+ years of professional experience.\n")
    ids = _world(store, a=text)
    data = _dismiss(_packet(store, ids["a"], tmp_path), "3+ years")
    assert "not_a_requirement_refused" in _reasons(store, _write(tmp_path, data))


def _job(description, restrictions=None, location=("United States",)):
    return Job(
        source="himalayas",
        source_id="1",
        company="Acme",
        title="Backend Engineer",
        description=description,
        location=list(location),
        restrictions=restrictions or {"locationRestrictions": ["United States"]},
        workplace_type="remote",
        source_url="https://example.com/jobs/1",
        attribution="Synthetic",
        attribution_url="https://example.com",
    )


@pytest.mark.parametrize(
    "line",
    [
        "**Location:** Global, fully remote",
        "Location: Worldwide",
        "Location:\nGlobal, fully remote",
        "Job Location: Remote - Anywhere",
        "Location: Anywhere in the world",
        "Role Title: Data Scientist Location: Global, fully remote Job Type: Contract",
    ],
)
def test_a_global_location_line_goes_to_a_judge(line):
    found = classify(_job(f"Build Python services.\n{line}"))
    assert found.decisions["geography"].status == "UNVERIFIED"


@pytest.mark.parametrize(
    "line",
    [
        "Location: Anywhere in the United States",
        "Location: Global, fully remote. You must be based in Germany.",
        "We serve customers worldwide.",
        "Our location: global headquarters in Austin.",
    ],
)
def test_other_wording_keeps_the_country_block(line):
    found = classify(_job(f"Build Python services.\n{line}"))
    assert found.decisions["geography"].status == "INELIGIBLE"


@pytest.mark.parametrize(
    "text",
    [
        "Relocation assistance is not provided for this position.",
        "Candidates must work from this location without company-sponsored relocation support.",
        "Relocation support will not be offered.",
        "This role is not eligible for relocation.",
        "Eligible for Relocation Package: No",
        "Relocation assistance: Not available",
    ],
)
def test_a_relocation_refusal_is_not_an_offer(text):
    assert relocation_offer(text) is None


# Module 2 (the first screening step) reads the same lines the same way.
@pytest.mark.parametrize(
    ("line", "status"),
    [
        ("For over 20 years, Acme has empowered engineering teams.", "UNVERIFIED"),
        ("Acme has celebrated 30 years in business in software.", "UNVERIFIED"),
        ("Applicants must be at least 18 years of age with software skills.", "UNVERIFIED"),
        ("5+ years managing paid search programmes", "INELIGIBLE"),
        ("5 years Front-End JavaScript (preferred framework: React)", "INELIGIBLE"),
        ("8+ years of engineering design (Siemens NX preferred)", "INELIGIBLE"),
        ("5 years of experience in campaign management (preferred).", "UNVERIFIED"),
        ("Ideally 6+ years of software engineering experience", "UNVERIFIED"),
        ("2+ years building web applications", "ELIGIBLE"),
    ],
)
def test_the_first_screening_step_reads_year_lines(line, status):
    job = _job(f"About the role\n{line}", restrictions={}, location=())
    assert classify(job).decisions["experience"].status == status


# The judge decides since 2026-12-11: unforeseen employer wording may be dismissed, while a
# line that asks the candidate for years is still refused (lines from stored postings).
JUDGE_MAY_DISMISS = [
    "For over 30 years we've been making award-winning games.",
    "For more than 30 years, SonicWall has delivered a partner-first cybersecurity portfolio.",
    "Partner in 5-6 years possible",
    "Royal NLR has kept innovating for over 100 years.",
    "Resulting from 5 years of collaboration between experts, Sonio uses AI to improve care.",
    "Yanis grew from Lead Engineer to Head of Engineering over 4 years at Qonto.",
]
STILL_REFUSED = [
    "6+ months of experience working with REST APIs, SQL, CSS and HTML",
    "About 1-3 years building web applications or internal tools with Python.",
    "Up to 5 years writing production firmware for embedded or IoT systems.",
    "Knowledge of QA theory and prior experience in a QA position 1 year+.",
    "Hands-on programming experience in a major language, with 2+ years writing code.",
    "Around 2-5 years of professional engineering experience.",
    "12 months industrial experience, for example through a placement year.",
    "6-12 months in a high-pressure, results-driven environment",
]


@pytest.mark.parametrize("text", JUDGE_MAY_DISMISS)
def test_the_judge_may_dismiss_unforeseen_employer_wording(text):
    from job_scraper.yearlines import clearly_asks_candidate

    assert not clearly_asks_candidate(text)


@pytest.mark.parametrize("text", STILL_REFUSED + ASKED)
def test_a_line_that_asks_the_candidate_is_still_refused(text):
    from job_scraper.yearlines import clearly_asks_candidate

    assert clearly_asks_candidate(text)
