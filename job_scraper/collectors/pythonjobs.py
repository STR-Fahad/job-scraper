import re

from .base import Collector
from .feedxml import MAX_FEED_BYTES, rss_items

# A company name may itself hold a comma: "Data Engineer, Acme, Inc."
COMPANY = re.compile(r"^(.+?), ([^,]+(?:, (?:Inc|LLC|Ltd|GmbH|Corp|Co|S\.?A|B\.?V)\.?)?)$", re.I)


class PythonJobsCollector(Collector):
    """The Python.org job board's public RSS feed.

    Titles read 'Job title, Company' and the first line of each description is the location. The
    board also lists office jobs, so a job is remote only when its location line starts with Remote.
    The feed has no posting date.
    """

    endpoint = "https://www.python.org/jobs/feed/rss/"
    fields = ("title", "description", "link", "guid")

    def collect(self):
        text = self.get(self.endpoint, as_text=True, max_bytes=MAX_FEED_BYTES)
        items = rss_items(text, "python.org", self.fields)
        self.stats.pages += 1
        yield from self.normalize_records(items, {"feed": self.endpoint})

    def normalize(self, raw):
        match = COMPANY.match(raw["title"])
        if not match:
            raise ValueError("title is not 'Job title, Company'")
        location, separator, description = raw["description"].partition("\n")
        if not separator or "<" in location:  # no location line: keep the whole text
            location, description = "", raw["description"]
        location = location.strip()
        remote = location.lower().startswith("remote")
        return self.job(
            raw,
            source_id=raw["guid"] or raw["link"],
            company=match[2],
            title=match[1],
            description_html=description,
            location=[location] if location else [],
            restrictions={"candidate_required_location": location} if remote else {},
            source_url=raw["link"],
            application_url=None,
            attribution="Python.org Jobs",
            attribution_url="https://www.python.org/jobs/",
        )
