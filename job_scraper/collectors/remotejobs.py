from ..http import CollectionError
from ..models import Salary
from ..normalization import period
from .base import Collector, employment, strings

# A page of 50 jobs with full descriptions is about 0.5 MB.
MAX_PAGE_BYTES = 4_000_000
CATEGORIES = ("programming", "ai-machine-learning", "devops", "data-science")
# The site's own parsing notes: bulky, and they change when its parser changes.
DERIVED_FIELDS = ("location_normalization", "search_facts")


class RemoteJobsCollector(Collector):
    """RemoteJobs.org public API (https://remotejobs.org/developers/api).

    Free, no key, at most 200 requests an hour per address. Its attribution rule: link back to
    RemoteJobs.org and keep each job's application link. Only software-related categories are read.
    """

    endpoint = "https://remotejobs.org/api/v1/jobs"

    def collect(self):
        seen = set()
        for category in CATEGORIES:
            params = {"category": category, "limit": 50, "offset": 0}
            for _ in range(self.config.max_pages):
                payload = self.get(self.endpoint, params=params, max_bytes=MAX_PAGE_BYTES)
                rows = self.records(payload, key="data")
                more = bool((payload.get("pagination") or {}).get("has_more"))
                fresh = []
                for row in rows:
                    if isinstance(row, dict):
                        if str(row.get("id")) in seen:
                            continue
                        seen.add(str(row.get("id")))
                        row = {k: v for k, v in row.items() if k not in DERIVED_FIELDS}
                    fresh.append(row)
                yield from self.normalize_records(fresh, {"category": category})
                if not more:
                    break
                if not rows:
                    raise CollectionError("RemoteJobs.org returned an empty page but has more")
                params = {**params, "offset": params["offset"] + len(rows)}
            else:
                self.stats.truncated = True

    def normalize(self, raw):
        location = strings(raw.get("location"))
        lower, upper = raw.get("salary_min"), raw.get("salary_max")
        salary = (
            Salary(
                minimum=lower,
                maximum=upper,
                currency=raw.get("salary_currency"),
                period=period(raw.get("salary_period")),
                text=raw.get("salary_text"),
            )
            if lower is not None or upper is not None
            else None
        )
        return self.job(
            raw,
            source_id=raw["id"],
            company=raw["company"]["name"],
            title=raw["title"],
            description_html=raw.get("description"),
            location=location,
            restrictions={"candidate_required_location": location[0]} if location else {},
            employment_type=employment(raw.get("employment_types")),
            salary=salary,
            posted_at=raw.get("posted_at"),
            source_url=raw["url"],
            application_url=raw.get("apply_url"),
            attribution="RemoteJobs.org",
            attribution_url="https://remotejobs.org",
        )
