"""Jobs limited to other countries stay in when the posting offers visa sponsorship or relocation
(the candidate decided on 2026-12-07 to relocate for a sponsored job)."""

import pytest

from job_scraper.judgecloud import CLOUD_RULES
from job_scraper.models import Job
from job_scraper.screening import classify, relocation_offer

OFFERS = [
    "We offer visa sponsorship and a relocation package to Berlin.",
    "Relocation support is available for this role.",
    "We can sponsor your work visa.",
    "Visa sponsorship is available for the right candidate.",
]
REFUSALS = [
    "We are unable to sponsor visas for this role.",
    "Unfortunately we cannot offer relocation.",
    "Candidates must have the right to work in the UK without sponsorship now or in the future.",
    "Relocation package offered. Note: we do not sponsor visas.",
    "Visa sponsorship is not available.",
    "No relocation assistance.",
    "You will help customers relocate their data to the cloud.",
    "",
]


@pytest.mark.parametrize("text", OFFERS)
def test_an_offer_is_found(text):
    assert relocation_offer(text)


@pytest.mark.parametrize("text", REFUSALS)
def test_a_refusal_or_an_unrelated_use_is_not_an_offer(text):
    assert relocation_offer(text) is None


def job(description, location=("Berlin, Germany",), workplace="onsite"):
    return Job(
        source="greenhouse",
        board="acme",
        source_id="1",
        company="Acme",
        title="Backend Engineer",
        description="Build Python services. Must be based in Germany. " + description,
        location=list(location),
        workplace_type=workplace,
        source_url="https://boards.greenhouse.io/acme/jobs/1",
        attribution="Greenhouse",
        attribution_url="https://www.greenhouse.com",
    )


def test_a_country_limited_job_with_a_relocation_offer_is_kept_as_a_question():
    plain = classify(job(""))
    assert plain.decisions["geography"].status == "INELIGIBLE"
    offered = classify(job("We offer visa sponsorship and relocation support."))
    geography = offered.decisions["geography"]
    assert geography.status == "UNVERIFIED" and offered.status != "INELIGIBLE"
    assert any(e.rule == "relocation_offered" for e in geography.evidence)


def test_a_refusal_keeps_the_country_block():
    refused = classify(job("Relocation support available, but we do not sponsor visas."))
    assert refused.decisions["geography"].status == "INELIGIBLE"


def test_other_blockers_are_untouched():
    senior = job("We offer visa sponsorship. You need 10+ years of professional experience.")
    assert classify(senior).status == "INELIGIBLE"  # the experience minimum still blocks it


def test_the_judges_are_told_about_relocation_offers():
    assert "relocation_offered" in CLOUD_RULES and "does not sponsor" in CLOUD_RULES


def test_the_dashboard_card_shows_the_offer():
    from test_dashboard import _fake_snapshot, _row

    from job_scraper.dashboard import focus

    row = {**_row(1, "Backend Engineer", "UNVERIFIED"), "relocation": True}
    result = focus.build(_fake_snapshot([row]), {}, {"d": "UNVERIFIED"}, {})
    assert "Visa sponsorship / relocation offered" in focus.focus_page(result, "token")
    plain = focus.build(
        _fake_snapshot([_row(1, "Backend Engineer", "UNVERIFIED")]), {}, {"d": "UNVERIFIED"}, {}
    )
    assert "relocation offered" not in focus.focus_page(plain, "token")


def test_the_remote_only_rule_also_yields_to_a_relocation_offer():
    assert classify(job("")).decisions["workplace"].status == "INELIGIBLE"
    workplace = classify(job("Relocation package provided.")).decisions["workplace"]
    assert workplace.status == "UNVERIFIED"
    assert any(e.rule == "relocation_offered" for e in workplace.evidence)
    refused = classify(job("Relocation package provided. We do not sponsor visas."))
    assert refused.decisions["workplace"].status == "INELIGIBLE"
