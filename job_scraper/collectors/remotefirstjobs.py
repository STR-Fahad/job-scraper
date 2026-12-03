from email.utils import parsedate_to_datetime

from .base import Collector
from .feedxml import MAX_FEED_BYTES, rss_items, split_company

# Per-skill RSS feeds (each lists the latest 100 matching jobs). Only the RSS paths are used:
# the site's robots.txt disallows its JSON API.
FEEDS = tuple(
    f"https://remotefirstjobs.com/rss/jobs/{slug}.rss"
    for slug in (
        "python",
        "javascript",
        "typescript",
        "react",
        "golang",
        "java",
        "backend",
        "devops",
    )
)


class RemoteFirstJobsCollector(Collector):
    """Remote First Jobs public RSS feeds (free; credit the site and do not republish jobs).

    A feed item has only title ('Job title at Company'), link, description, guid and date, so the
    location, if any, is in the description text.
    """

    fields = ("title", "description", "link", "guid", "pubDate")

    def collect(self):
        seen = set()
        for url in FEEDS:
            text = self.get(url, as_text=True, max_bytes=MAX_FEED_BYTES)
            items = rss_items(text, "remotefirstjobs.com", self.fields)
            self.stats.pages += 1
            # One job appears in several skill feeds; keep it once.
            fresh = [i for i in items if (i["guid"] or i["link"]) not in seen]
            seen.update(i["guid"] or i["link"] for i in fresh)
            yield from self.normalize_records(fresh, {"feed": url})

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
            attribution="Remote First Jobs",
            attribution_url="https://remotefirstjobs.com",
        )
