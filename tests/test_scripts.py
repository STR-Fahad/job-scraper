"""The nightly shell scripts stay in step with the configuration and the lock messages."""

import re
from pathlib import Path

import pytest

from job_scraper.config import load_settings
from job_scraper.locking import WriterLock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = (ROOT / "scripts" / "collect_all.sh").read_text(encoding="utf-8")


def test_the_nightly_run_collects_every_enabled_source():
    listed = re.search(r"for s in (.*?); do", SCRIPT, re.S)[1].replace("\\", " ").split()
    enabled = {s.source for s in load_settings(ROOT / "config.toml").sources if s.enabled}
    assert len(listed) == len(set(listed)) and set(listed) == enabled


def test_the_nightly_run_retries_on_the_real_busy_messages(tmp_path):
    busy = re.compile(re.search(r'^busy="(.*?)"', SCRIPT, re.M)[1].replace(r"\|", "|"), re.I)
    assert SCRIPT.count('grep -qi "$busy"') == 2
    for name in ("", "collection"):
        with WriterLock(tmp_path / "jobs.sqlite3", name):
            with pytest.raises(OSError) as error, WriterLock(tmp_path / "jobs.sqlite3", name):
                pass
        assert busy.search(str(error.value))
    assert busy.search("database is locked")
