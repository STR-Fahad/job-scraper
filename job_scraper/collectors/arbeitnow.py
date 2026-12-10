import logging
from urllib.parse import urljoin, urlsplit

from ..http import CollectionError
from ..normalization import SPONSOR_KEY, VISA_RESTRICTION
from .base import Collector, employment, strings

logger = logging.getLogger(__name__)


class ArbeitnowCollector(Collector):
    endpoint = "https://www.arbeitnow.com/api/job-board-api"

    def collect(self):
        # The feed does not say which jobs sponsor a visa; only the filtered list does.
        sponsored = self._sponsored() if self.config.visa_sponsorship else {}
        for rows, metadata in self._pages(self.endpoint):
            marked = []
            for row in rows:
                slug = row.get("slug") if isinstance(row, dict) else None
                if isinstance(slug, str) and slug in sponsored:
                    sponsored.pop(slug)
                    row = {**row, SPONSOR_KEY: True}
                marked.append(row)
            yield from self.normalize_records(marked, metadata)
        # Sponsored jobs the feed did not reach (older than its page limit).
        yield from self.normalize_records([{**r, SPONSOR_KEY: True} for r in sponsored.values()])

    def _sponsored(self) -> dict:
        found = {}
        try:
            for rows, _ in self._pages(self.endpoint + "?visa_sponsorship=true"):
                for row in rows:
                    if isinstance(row, dict) and isinstance(row.get("slug"), str):
                        found[row["slug"]] = row
        except CollectionError as exc:  # still collect the normal feed
            self.stats.errors += 1
            logger.warning("Arbeitnow visa sponsorship list incomplete: %s", exc)
        return found

    def _pages(self, url):
        seen = set()
        for _ in range(self.config.max_pages):
            if url in seen:
                raise CollectionError("Arbeitnow repeated next link")
            seen.add(url)
            payload = self.get(url)
            rows = self.records(payload, key="data")
            yield rows, {k: v for k, v in payload.items() if k != "data"}
            next_url = payload.get("links", {}).get("next")
            if not next_url:
                return
            url = urljoin(self.endpoint, next_url)
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or parsed.netloc != "www.arbeitnow.com"
                or parsed.path != "/api/job-board-api"
            ):
                raise CollectionError("Arbeitnow next link outside documented API")
        self.stats.truncated = True

    def normalize(self, raw):
        return self.job(
            raw,
            source_id=raw["slug"],
            company=raw["company_name"],
            title=raw["title"],
            description_html=raw.get("description"),
            location=strings(raw.get("location")),
            restrictions={VISA_RESTRICTION: "listed by Arbeitnow"} if raw.get(SPONSOR_KEY) else {},
            employment_type=employment(raw.get("job_types")),
            posted_at=raw.get("created_at"),
            source_url=raw["url"],
            application_url=None,
            attribution_url="https://www.arbeitnow.com",
        )
