import pytest

from job_scraper.candidate import MAX_PROFILE_CHARS, CandidateProfile, profile_json


def _profile(skill_chars: int) -> CandidateProfile:
    return CandidateProfile(skills=["a" * skill_chars], experience_months=12)


def test_profile_over_old_20k_cap_is_accepted():
    assert MAX_PROFILE_CHARS == 30_000
    assert len(profile_json(_profile(24_000))) > 20_000


def test_profile_over_cap_is_rejected():
    with pytest.raises(ValueError, match="exceeds 30,000 characters"):
        profile_json(_profile(MAX_PROFILE_CHARS))
