from copy import deepcopy
from pathlib import Path

import httpx
import pytest

from job_scraper.collectors import COLLECTORS
from job_scraper.config import SourceConfig
from job_scraper.http import HttpClient
from job_scraper.models import Statistics


def pytest_configure(config):
    # Keep test scratch files inside the repository, including on a fresh clone.
    Path(config.rootpath, "work").mkdir(exist_ok=True)


ROWS = {
    "himalayas": {
        "guid": "https://himalayas.app/companies/acme/jobs/engineer",
        "title": "Engineer",
        "companyName": "Acme",
        "description": "<p>Full description</p>",
        "locationRestrictions": [{"name": "Pakistan", "alpha2": "PK", "slug": "pakistan"}],
        "timezoneRestrictions": ["UTC+5"],
        "employmentType": "Full Time",
        "minSalary": 40,
        "maxSalary": 60,
        "currency": "USD",
        "salaryPeriod": "hourly",
        "pubDate": 1700000000,
        "applicationLink": "https://himalayas.app/apply/1",
    },
    "greenhouse": {
        "id": 1,
        "title": "Engineer",
        "content": "&lt;p&gt;Full description&lt;/p&gt;",
        "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
        "location": {"name": "London"},
        "updated_at": "2026-01-01T00:00:00Z",
    },
    "ashby": {
        "title": "Engineer",
        "descriptionHtml": "<p>Full description</p>",
        "jobUrl": "https://jobs.ashbyhq.com/acme/one",
        "applyUrl": "https://jobs.ashbyhq.com/acme/one/apply",
        "location": "London",
        "secondaryLocations": [{"location": "Paris"}],
        "employmentType": "FullTime",
        "isRemote": True,
        "publishedAt": "2026-01-01T00:00:00Z",
        "compensation": {
            "scrapeableCompensationSalarySummary": "$50K-$60K",
            "compensationTiers": [],
        },
    },
    "lever": {
        "id": "one",
        "text": "Engineer",
        "description": "<p>Full description</p>",
        "lists": [{"text": "Requirements", "content": "<li>Python</li>"}],
        "additional": "<p>Closing section</p>",
        "hostedUrl": "https://jobs.lever.co/acme/one",
        "applyUrl": "https://jobs.lever.co/acme/one/apply",
        "categories": {
            "location": "London",
            "allLocations": ["London", "Paris"],
            "commitment": "Full-time",
        },
        "salaryRange": {"min": 10, "max": 20, "currency": "USD", "interval": "hourly"},
    },
    "remotive": {
        "id": 1,
        "title": "Engineer",
        "company_name": "Acme",
        "description": "<p>Full description</p>",
        "url": "https://remotive.com/remote-jobs/engineer-1",
        "candidate_required_location": "Worldwide",
        "job_type": "full_time",
        "salary": "$50K-$60K",
        "publication_date": "2026-01-01T00:00:00",
    },
    "arbeitnow": {
        "slug": "engineer-1",
        "title": "Engineer",
        "company_name": "Acme",
        "description": "&lt;p&gt;Full description&lt;/p&gt;",
        "url": "https://www.arbeitnow.com/jobs/engineer-1",
        "location": "Berlin",
        "remote": False,
        "job_types": ["full-time"],
        "created_at": 1700000000,
    },
    "jobicy": {
        "id": 1,
        "url": "https://jobicy.com/jobs/1-engineer",
        "jobTitle": "Engineer",
        "companyName": "Acme",
        "jobGeo": "Poland,  Portugal",
        "jobLevel": "Junior",
        "jobType": ["Full-Time"],
        "jobDescription": "<p>Full description</p>",
        "pubDate": "2026-01-01T00:00:00+00:00",
    },
    "remoteok": {
        "id": "1",
        "slug": "engineer-1",
        "position": "Engineer",
        "company": "Acme",
        "description": "<p>Full description</p>",
        "location": "Worldwide",
        "date": "2026-01-01T00:00:00+00:00",
        "url": "https://remoteok.com/remote-jobs/engineer-1",
    },
    "workingnomads": {
        "url": "https://www.workingnomads.com/job/go/2027058/",
        "title": "Engineer",
        "company_name": "Acme",
        "description": "<p>Full description</p>",
        "location": "Worldwide",
        "pub_date": "2026-11-16T11:56:02-05:00",
        "category_name": "Development",
        "tags": "python",
    },
    "weworkremotely": {
        "title": "Acme: Engineer",
        "region": "Anywhere in the World",
        "country": "",
        "state": "",
        "skills": "Python",
        "category": "Full-Stack Programming",
        "type": "Full-Time",
        "description": "<p>Full description</p>",
        "link": "https://weworkremotely.com/remote-jobs/acme-engineer",
        "guid": "https://weworkremotely.com/remote-jobs/acme-engineer",
        "pubDate": "Mon, 16 Nov 2026 11:56:02 +0000",
    },
    "fourdayweek": {
        "id": "01a23260-65d3-7d0e-b664-96c030b87340",
        "slug": "engineer-at-acme-4e400d45",
        "title": "Engineer",
        "description": "Full description",
        "url": "https://4dayweek.io/job/engineer-at-acme-4e400d45",
        "category": "engineering",
        "level": "mid",
        "contract_type": "permanent",
        "work_arrangement": "remote",
        "locations": [{"city": "Madrid", "country": "Spain", "work_arrangement": "remote"}],
        "timezones": ["CET"],
        "salary_min": 8000000,
        "salary_max": 12000000,
        "salary_currency": "USD",
        "salary_period": "year",
        "posted_at": "2026-12-01T16:11:48Z",
        "expires_at": "2027-01-01T00:00:00Z",
        "company": {"id": "c1", "slug": "acme", "name": "Acme"},
    },
    "remotefirstjobs": {
        "title": "Engineer at Acme",
        "description": "<p>Full description</p>",
        "link": "https://remotefirstjobs.com/companies/acme/jobs/engineer-1",
        "guid": "engineer-1",
        "pubDate": "Thu, 03 Dec 2026 09:34:20 +0000",
    },
    "realworkfromanywhere": {
        "title": "Engineer at Acme",
        "description": "<p>Full description</p>",
        "link": "https://www.realworkfromanywhere.com/jobs/engineer-acme-1",
        "guid": "https://www.realworkfromanywhere.com/jobs/engineer-acme-1",
        "pubDate": "Tue, 24 Nov 2026 15:28:47 GMT",
        "author": "Acme",
    },
    "railsjobs": {
        "title": "Engineer  at Acme",
        "description": "<p>Full description</p>",
        "link": "https://jobs.rubyonrails.org/jobs/1-engineer-acme",
        "guid": "https://jobs.rubyonrails.org/jobs/1-engineer-acme",
        "pubDate": "Wed, 02 Dec 2026 22:11:21 +0000",
    },
    "pythonjobs": {
        "title": "Engineer, Acme",
        "description": "Remote, Worldwide\n<p>Full description</p>",
        "link": "https://www.python.org/jobs/1/",
        "guid": "https://www.python.org/jobs/1/",
    },
    "djangojobs": {
        "title": "Engineer at Acme",
        "description": "<p>Full description</p>",
        "link": "https://djangojobs.net/jobs/engineer",
        "guid": "https://djangojobs.net/jobs/id/1",
        "pubDate": "Mon, 14 Dec 2026 14:05:28 GMT",
        "company": "Acme",
        "location": "APAC",
        "work_mode": "remote",
        "employment_type": "Full-time",
    },
    "remoteyeah": {
        "title": "Remote Engineer at Acme",
        "company": "Acme",
        "description": "<p>Full description</p>",
        "location": "Worldwide",
        "link": "https://remoteyeah.com/jobs/remote-engineer-acme",
        "guid": "engineer-acme",
        "pubDate": "2026-12-14T13:31:32+00:00",
    },
    "remotejobs": {
        "id": "26ef7014-b0a8-48f5-a516-a7155182cf43",
        "title": "Engineer",
        "description": "<p>Full description</p>",
        "url": "https://remotejobs.org/remote-jobs/engineer-acme",
        "apply_url": "https://remotejobs.org/remote-jobs/engineer-acme",
        "company": {"name": "Acme"},
        "location": "Anywhere in the World",
        "employment_types": ["FULL_TIME"],
        "salary_min": 80000,
        "salary_max": 120000,
        "salary_currency": "USD",
        "salary_period": "year",
        "posted_at": "2026-12-08T12:27:29+00:00",
    },
}


@pytest.fixture
def rows():
    return deepcopy(ROWS)


@pytest.fixture
def make_collector():
    clients = []

    def make(source, responses=None, handler=None, **overrides):
        config = {"source": source, "fetch_details": False}
        if source in {"greenhouse", "ashby", "lever"}:
            config.update(board="acme", company="Acme")
        config.update(overrides)
        calls = []
        queue = iter(responses or [])

        def respond(request):
            calls.append(request)
            if handler:
                return handler(request)
            result = next(queue)
            return (
                result if isinstance(result, httpx.Response) else httpx.Response(200, json=result)
            )

        client = httpx.Client(transport=httpx.MockTransport(respond))
        clients.append(client)
        http = HttpClient(client, retries=0, sleep=lambda _: None)
        stats = Statistics(source=source)
        return COLLECTORS[source](SourceConfig(**config), http, stats), calls, stats

    yield make
    for client in clients:
        client.close()
