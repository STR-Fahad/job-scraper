from ..http import CollectionError
from ..models import Salary
from ..normalization import period
from .base import Collector, employment

# Larger than the default 2 MB cap: a page of 100 full job descriptions can be ~0.8 MB.
MAX_PAGE_BYTES = 4_000_000


def _places(locations) -> list[str]:
    """'City, Country' for one place, countries only for a long list of allowed countries."""
    if not isinstance(locations, list):
        return []
    places = [x for x in locations if isinstance(x, dict)]
    result = []
    for place in places:
        country = (place.get("country") or "").strip()
        city = (place.get("city") or "").strip()
        value = f"{city}, {country}" if city and country and len(places) == 1 else country or city
        if value and value not in result:
            result.append(value)
    return result


class FourDayWeekCollector(Collector):
    """4dayweek.io public v2 JSON API (https://4dayweek.io/developers).

    Free, no key. Its terms ask for a credit with a link back, stay under 60 requests a minute per
    IP and forbid building a competing job board. Only remote engineering jobs are requested; the
    description is plain text and the apply link is the 4dayweek.io job page.
    """

    endpoint = "https://4dayweek.io/api/v2/jobs"

    def collect(self):
        params = {
            "category": "engineering",
            "work_arrangement": "remote",
            "limit": self.config.page_size,
            "page": 1,
        }
        for _ in range(self.config.max_pages):
            payload = self.get(self.endpoint, params=params, max_bytes=MAX_PAGE_BYTES)
            rows = self.records(payload, key="data")
            yield from self.normalize_records(
                rows, {k: v for k, v in payload.items() if k != "data"}
            )
            if not payload.get("has_more"):
                return
            if not rows:
                raise CollectionError("4dayweek.io returned an empty page but has_more is true")
            params["page"] += 1
        self.stats.truncated = True

    def normalize(self, raw):
        company = raw["company"]["name"]
        lower, upper = raw.get("salary_min"), raw.get("salary_max")
        # Salary values are in cents.
        salary = (
            Salary(
                minimum=lower / 100 if lower is not None else None,
                maximum=upper / 100 if upper is not None else None,
                currency=raw.get("salary_currency"),
                period=period(raw.get("salary_period")),
                compensation_type="base_salary",
            )
            if lower is not None or upper is not None
            else None
        )
        restrictions = {k: raw[k] for k in ("level", "timezones", "work_arrangement") if raw.get(k)}
        return self.job(
            raw,
            source_id=raw["id"],
            company=company,
            title=raw["title"],
            description=raw.get("description") or "",
            location=_places(raw.get("locations")),
            restrictions=restrictions,
            employment_type=employment(raw.get("contract_type")),
            salary=salary,
            posted_at=raw.get("posted_at"),
            expires_at=raw.get("expires_at"),
            source_url=raw["url"],
            application_url=None,
            attribution="4dayweek.io",
            attribution_url="https://4dayweek.io",
        )
