"""Postings that Module 2 rejected by misreading them (audit of 2026-12-09)."""

import pytest
from test_processing import candidate

from job_scraper.screening import classify


def decision(name, **changes):
    return classify(candidate(**changes)).decisions[name].status


@pytest.mark.parametrize(
    "line,status",
    [
        ("With more than 15 years of experience in software, Simon is an advocate.", "UNVERIFIED"),
        ("Preferably 5+ years of experience developing models", "UNVERIFIED"),
        ("5+ years of experience, preferably in support", "INELIGIBLE"),
        ("3\u00e2\u0080\u00935+ years engineering experience with Python", "ELIGIBLE"),
        ("In lieu of a degree, 5+ years of relevant experience may suffice.", "UNVERIFIED"),
        ("Approximately 5+ years in software engineering", "UNVERIFIED"),
        ("Around 2 years of software experience", "ELIGIBLE"),
    ],
)
def test_year_lines(line, status):
    assert decision("experience", description=line) == status


@pytest.mark.parametrize(
    "line",
    [
        "Employees based in office locations are expected to come into the office.",
        "Our NYC/NJ employees need to work in the office.",
    ],
)
def test_office_rule_for_some_employees_does_not_reject(line):
    assert decision("workplace", workplace_type="remote", description=line) != "INELIGIBLE"


def test_students_or_graduates_is_not_students_only():
    line = "Must be currently enrolled in a university or have graduated within the past 12 months."
    assert decision("restrictions", description=line) != "INELIGIBLE"


def test_company_that_hires_globally_is_not_rejected_by_its_region_label():
    changes = {"source": "ashby", "location": ["Remote, AMER"]}
    assert decision("geography", description="We hire globally.", **changes) == "UNVERIFIED"
    assert decision("geography", description="We build databases.", **changes) == "INELIGIBLE"


def test_anywhere_in_one_country_is_that_country():
    field = {"candidate_required_location": "Anywhere, USA"}
    changes = {"location": ["Anywhere, USA"], "description": "", "restrictions": field}
    assert decision("geography", **changes) == "INELIGIBLE"
