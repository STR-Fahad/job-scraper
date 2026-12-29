"""Jobs limited to other countries stay in when the posting offers visa sponsorship or relocation
(the candidate decided on 2026-12-07 to relocate for a sponsored job)."""

import pytest

from job_scraper.collectors.arbeitnow import ArbeitnowCollector
from job_scraper.config import SourceConfig
from job_scraper.judgecloud import CLOUD_RULES
from job_scraper.models import Job, Statistics
from job_scraper.normalization import keep_visa_mark
from job_scraper.screening import (
    classify,
    refuses_sponsorship,
    relocation_offer,
    sponsorship_evidence,
)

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


def test_a_source_that_lists_a_job_as_sponsoring_counts_unless_the_text_refuses():
    listed = job("").model_copy(update={"restrictions": {"visaSponsorship": "listed by Arbeitnow"}})
    geography = classify(listed).decisions["geography"]
    assert geography.status == "UNVERIFIED"
    assert geography.evidence[-1].field == "restrictions.visaSponsorship"
    refused = job("We do not sponsor visas.").model_copy(
        update={"restrictions": listed.restrictions}
    )
    assert classify(refused).decisions["geography"].status == "INELIGIBLE"


@pytest.mark.parametrize(
    "text",
    [
        "Sponsorship:\nWe are unable to provide employment sponsorship for this role.",
        "We can\u2019t offer visa sponsorship, but we review sponsorship role by role.",
        "We cannot sponsor work visas for this role.",
        "This role does not support Visa sponsorship.",
        "At the moment, this role isn\u2019t open to visa sponsorship applications.",
        "This position is not eligible for employment visa sponsorship now or in the future.",
        "Visa sponsorship for this role is currently not available.",
        "Relocation and visa sponsorship are not provided.",
        "Candidates must have the right to work in the UK without requiring employer sponsorship.",
        "Please note we are not a licensed sponsor.",
    ],
)
def test_the_postings_own_refusal_beats_the_source_label(text):
    marked = job(text).model_copy(
        update={"restrictions": {"visaSponsorship": "listed by Arbeitnow"}}
    )
    assert refuses_sponsorship(text) and sponsorship_evidence(marked) is None
    assert classify(marked).decisions["geography"].status == "INELIGIBLE"


@pytest.mark.parametrize(
    "text",
    [
        "However, we aren\u2019t able to successfully sponsor visas for every role and every candidate.",
        "While we cannot guarantee your visa, we have been successful in sponsoring candidates.",
        "We welcome applications from candidates who require visa sponsorship.",
        "Preference will be given to candidates that do not require visa sponsorship.",
        "HRW cannot sponsor work authorization in the following locations: Nairobi, Beirut.",
        "For all other countries, you need work authorization, we cannot sponsor visas.",
        "Where BeOne is not the IVDR sponsor, support the partner.",
        "The example said: 5 days in office, unable to provide visas, etc.",
        "Visa sponsorship details were not provided.",
    ],
)
def test_a_partial_or_unrelated_no_keeps_the_source_label(text):
    marked = job(text).model_copy(
        update={"restrictions": {"visaSponsorship": "listed by Arbeitnow"}}
    )
    assert not refuses_sponsorship(text)
    assert sponsorship_evidence(marked)


def test_a_curly_apostrophe_refusal_is_not_read_as_a_relocation_offer():
    assert relocation_offer("We don\u2019t offer relocation support for this role.") is None


def test_arbeitnow_marks_sponsored_jobs_and_adds_those_the_feed_missed():
    def row(slug):
        return {
            "slug": slug,
            "company_name": "Acme",
            "title": "Developer",
            "description": "Python.",
            "location": "Berlin",
            "url": f"https://www.arbeitnow.com/jobs/{slug}",
            "remote": False,
            "tags": [],
            "job_types": [],
            "created_at": 1760000000,
        }

    asked = []

    class Http:
        def get(self, url, **kwargs):
            asked.append(url)
            names = ["b", "c"] if "visa_sponsorship=true" in url else ["a", "b"]
            return {"data": [row(n) for n in names], "links": {}}

    config = SourceConfig(source="arbeitnow", visa_sponsorship=True)
    collector = ArbeitnowCollector(config, Http(), Statistics(source="arbeitnow"))
    jobs = {j.source_id: j for j in collector.collect()}
    assert sorted(jobs) == ["a", "b", "c"] and len(asked) == 2
    assert [bool(jobs[n].restrictions) for n in "abc"] == [False, True, True]
    later = jobs["b"].model_dump()
    plain = {"restrictions": {}, "raw": row("b")}
    keep_visa_mark(later, plain)
    assert plain["restrictions"] == later["restrictions"]
