from email.utils import parsedate_to_datetime

from .base import Collector
from .feedxml import MAX_FEED_BYTES, rss_items, split_company


class RailsJobsCollector(Collector):
    """The official Rails Job Board's public RSS feed (the site invites visitors to subscribe).

    The board also lists hybrid and office jobs, and the feed carries no location or workplace
    field, so the workplace stays unknown and Module 2 reads the posting text.
    """

    endpoint = "https://jobs.rubyonrails.org/jobs.rss"
    fields = ("title", "description", "link", "guid", "pubDate")

    def collect(self):
        text = self.get(self.endpoint, as_text=True, max_bytes=MAX_FEED_BYTES)
        items = rss_items(text, "jobs.rubyonrails.org", self.fields)
        self.stats.pages += 1
        yield from self.normalize_records(items, {"feed": self.endpoint})

    def normalize(self, raw):
        company, title = split_company(raw["title"])
        return self.job(
            raw,
            source_id=raw["guid"] or raw["link"],
            company=company,
            title=title,
            description_html=raw["description"],
            posted_at=parsedate_to_datetime(raw["pubDate"]) if raw["pubDate"] else None,
            source_url=raw["link"],
            application_url=None,
            attribution="Rails Job Board",
            attribution_url="https://jobs.rubyonrails.org",
        )
