from email.utils import parsedate_to_datetime

from .base import Collector, employment
from .feedxml import MAX_FEED_BYTES, rss_items, split_company

NAMESPACE = "{https://djangojobs.net/ns/jobs/1.0}"
JOB_FIELDS = ("company", "location", "work_mode", "employment_type")
NO_LOCATION = "Location not specified"


class DjangoJobsCollector(Collector):
    """DjangoJobs.net public RSS feed (linked from the site; robots.txt disallows only /api/).

    Its work_mode field is sometimes wrong (a "Remote, worldwide" posting was marked hybrid), so
    only "remote" is used; any other value leaves the workplace unknown for Module 2 to read.
    """

    endpoint = "https://djangojobs.net/feed.xml"
    fields = ("title", "description", "link", "guid", "pubDate")

    def collect(self):
        text = self.get(self.endpoint, as_text=True, max_bytes=MAX_FEED_BYTES)
        wanted = (*self.fields, *(NAMESPACE + name for name in JOB_FIELDS))
        items = [
            {name.removeprefix(NAMESPACE): value for name, value in item.items()}
            for item in rss_items(text, "djangojobs.net", wanted)
        ]
        self.stats.pages += 1
        yield from self.normalize_records(items, {"feed": self.endpoint})

    def normalize(self, raw):
        company, title = split_company(raw["title"], raw["company"])
        location = "" if raw["location"] == NO_LOCATION else raw["location"]
        return self.job(
            raw,
            source_id=raw["guid"] or raw["link"],
            company=company,
            title=title,
            description_html=raw["description"],
            location=[location] if location else [],
            employment_type=employment(raw["employment_type"]),
            posted_at=parsedate_to_datetime(raw["pubDate"]) if raw["pubDate"] else None,
            source_url=raw["link"],
            application_url=None,
            attribution="DjangoJobs.net",
            attribution_url="https://djangojobs.net",
        )
