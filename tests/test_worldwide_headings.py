"""Employer wording that says worldwide, sub-headings counted as requirements, and look-back
windows read as experience minimums (found 2026-12-09)."""

import pytest

from job_scraper.decision import BARE_LABEL
from job_scraper.models import Job
from job_scraper.screening import classify


def _job(line, source="himalayas", countries=("United States",)):
    return Job(
        source=source,
        board="acme" if source in {"greenhouse", "ashby", "lever"} else "",
        source_id="1",
        company="Acme",
        title="Backend Engineer",
        description=f"About the role\nBuild software services.\n{line}",
        location=list(countries),
        restrictions={"locationRestrictions": list(countries)} if countries else {},
        workplace_type="remote",
        source_url="https://example.com/jobs/1",
        attribution="Synthetic",
        attribution_url="https://example.com",
    )


@pytest.mark.parametrize(
    "line",
    [
        "We're always looking for talented and experienced engineers worldwide.",
        "We're remote-first and welcome applications globally, including from South Africa.",
        "Fully Remote: Work from anywhere in the world (with 4+ hours EU timezone overlap).",
        "We hire globally.",
    ],
)
def test_worldwide_wording_on_a_job_site_goes_to_a_judge(line):
    assert classify(_job(line)).decisions["geography"].status == "UNVERIFIED"


@pytest.mark.parametrize(
    "line",
    [
        "Work from anywhere in the world for up to 45 days per year.",
        "Enjoy working from anywhere in the world for two weeks out of the year!",
        "We hire globally in any country where we have a legal entity.",
        "Experience hiring and employing talent globally through providers.",
        "We make sure to hire, boost and develop the best people worldwide.",
        "We are looking for people who make life better for people around the world.",
        "We serve customers worldwide.",
    ],
)
def test_perks_duties_and_boilerplate_keep_the_block(line):
    assert classify(_job(line)).decisions["geography"].status == "INELIGIBLE"


def test_a_company_board_keeps_its_own_location_label():
    job = _job("We are looking for engineers worldwide.", source="ashby", countries=())
    job = job.model_copy(update={"location": ["Remote, AMER"]})
    assert classify(job).decisions["geography"].status == "INELIGIBLE"


@pytest.mark.parametrize(
    ("line", "status"),
    [
        ("At least 3 years of professional experience within the past 5 years.", "ELIGIBLE"),
        ("2 years of hospital experience within the last 4 years.", "ELIGIBLE"),
        ("5 years of software engineering experience within the past 8 years.", "INELIGIBLE"),
        ("Your last 5 years as a software engineer shipping product.", "INELIGIBLE"),
    ],
)
def test_a_look_back_window_is_not_the_minimum(line, status):
    job = _job(line, countries=())
    assert classify(job).decisions["experience"].status == status


def test_only_a_bare_label_counts_as_a_sub_heading():
    assert BARE_LABEL.match("Web Fundamentals:")
    assert BARE_LABEL.match("Educational Background:")
    assert not BARE_LABEL.match("Requirements: 3 years of Go.")
    assert not BARE_LABEL.match("Practical experience with HTML and CSS")
