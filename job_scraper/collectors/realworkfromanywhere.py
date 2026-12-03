from email.utils import parsedate_to_datetime

from .base import Collector
from .feedxml import MAX_FEED_BYTES, rss_items, split_company


class RealWorkFromAnywhereCollector(Collector):
    """Real Work From Anywhere public RSS feed (free; the site says no account is needed).

    The feed has no location field: a posting's region limits, if any, are only in its text.
    robots.txt allows the feed; no terms page was found, so credit and link back are kept.
    """

    endpoint = "https://www.realworkfromanywhere.com/rss.xml"
    fields = ("title", "description", "link", "guid", "pubDate", "author")

    def collect(self):
        text = self.get(self.endpoint, as_text=True, max_bytes=MAX_FEED_BYTES)
        items = rss_items(text, "realworkfromanywhere.com", self.fields)
        self.stats.pages += 1
        yield from self.normalize_records(items, {"feed": self.endpoint})

    def normalize(self, raw):
        company, title = split_company(raw["title"], raw["author"])
        return self.job(
            raw,
            source_id=raw["guid"] or raw["link"],
            company=company,
            title=title,
            description_html=raw["description"],
            posted_at=parsedate_to_datetime(raw["pubDate"]) if raw["pubDate"] else None,
            source_url=raw["link"],
            application_url=None,
            attribution="Real Work From Anywhere",
            attribution_url="https://www.realworkfromanywhere.com",
        )
