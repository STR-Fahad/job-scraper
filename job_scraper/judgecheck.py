"""Entry point for a cloud judge: `python -m job_scraper.judgecheck --repo . JOB_ID ...`."""

from .judgecloud import check_main

if __name__ == "__main__":
    raise SystemExit(check_main())
