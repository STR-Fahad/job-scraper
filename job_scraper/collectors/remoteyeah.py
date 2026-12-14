from .base import Collector
from .feedxml import MAX_FEED_BYTES, rss_items, split_company


class RemoteYeahCollector(Collector):
    """RemoteYeah public RSS feed of remote engineering jobs (https://remoteyeah.com/rss-feeds).

    Descriptions are the site's own summaries of each posting, so an employer's exact wording may
    be missing. The location field lists where the company hires ("Worldwide", "Canada").
    """

    endpoint = "https://remoteyeah.com/rss.xml"
    fields = ("title", "company", "description", "location", "link", "guid", "pubDate")

    def collect(self):
        text = self.get(self.endpoint, as_text=True, max_bytes=MAX_FEED_BYTES)
        items = rss_items(text, "remoteyeah.com", self.fields)
        self.stats.pages += 1
        yield from self.normalize_records(items, {"feed": self.endpoint})

    def normalize(self, raw):
        company, title = split_company(raw["title"], raw["company"])
        location = raw["location"]
        return self.job(
            raw,
            source_id=raw["guid"] or raw["link"],
            company=company,
            title=title.removeprefix("Remote "),
            description_html=raw["description"],
            location=[location] if location else [],
            restrictions={"candidate_required_location": location} if location else {},
            posted_at=raw["pubDate"] or None,
            source_url=raw["link"],
            application_url=None,
            attribution="RemoteYeah",
            attribution_url="https://remoteyeah.com",
        )
