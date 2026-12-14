"""Provider facts mapped conservatively; eligibility is separate from arrangement."""

import re

from .models import Compensation, Salary

# Arbeitnow ends every posting with one of two versions of its own footer and switches between them
# from one fetch to the next ("Find Jobs in X on Arbeitnow" / "Find more English Speaking Jobs in X
# on Arbeitnow"). It is the board's text, not the employer's.
_BOARD_FOOTER = re.compile(
    r"\s*(?:<p>\s*)?Find(?: more)?\s+(?:<a [^>]*>\s*)?(?:English Speaking )?Jobs in [^<>\r\n]{1,60}"
    r"(?:</a>)?\s+on Arbeitnow\s*(?:</a>)?\s*(?:</p>)?\s*$"
)
_FOOTER_REACH = 400  # the footer, with its link, is always shorter than this


def without_board_footer(text: str) -> str:
    return text[:-_FOOTER_REACH] + _BOARD_FOOTER.sub("", text[-_FOOTER_REACH:])


SPONSOR_KEY = "visa_sponsorship"  # added to an Arbeitnow record found in its sponsorship list
VISA_RESTRICTION = "visaSponsorship"


def keep_visa_mark(old: dict, new: dict) -> None:
    """Keep the sponsorship mark once seen, so a partly read list cannot outdate a judgment."""
    mark = (old.get("restrictions") or {}).get(VISA_RESTRICTION)
    if not mark:
        return
    new["restrictions"] = {**(new.get("restrictions") or {}), VISA_RESTRICTION: mark}
    if isinstance(new.get("raw"), dict):
        new["raw"][SPONSOR_KEY] = True


def keep_known_footer(old: dict, new: dict) -> None:
    """Carry the stored text over into `new` where the two differ only in the board's footer.

    Otherwise a footer switch changes the job's fingerprint and outdates its judgment although the
    employer changed nothing. Both arguments are job payloads; `new` is changed in place.
    """
    pairs = [(old, new, "description"), (old, new, "description_html")]
    if isinstance(old.get("raw"), dict) and isinstance(new.get("raw"), dict):
        pairs.append((old["raw"], new["raw"], "description"))
    for before, after, key in pairs:
        a, b = before.get(key), after.get(key)
        if (
            isinstance(a, str)
            and isinstance(b, str)
            and a != b
            and without_board_footer(a) == without_board_footer(b)
        ):
            after[key] = a


def workplace(source, raw):
    if source in {
        "himalayas",
        "remotive",
        "jobicy",
        "remoteok",
        "workingnomads",
        "weworkremotely",
        "remotefirstjobs",
        "realworkfromanywhere",
        "remoteyeah",
    }:
        return "remote"
    if source == "pythonjobs":  # the first line of the description is the location
        place = str(raw.get("description") or "").partition("\n")[0].strip().lower()
        return "remote" if place.startswith("remote") and "hybrid" not in place else "unknown"
    if source == "djangojobs":  # its other values are unreliable, so they decide nothing
        return "remote" if raw.get("work_mode") == "remote" else "unknown"
    if source == "remotejobs":  # the board is remote-only unless the location says otherwise
        place = str(raw.get("location") or "").lower()
        if "hybrid" in place:
            return "hybrid"
        return "onsite" if re.search(r"\bon-?site\b", place) else "remote"
    if source == "fourdayweek":
        value = str(raw.get("work_arrangement") or "").lower().replace("-", "")
        return {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}.get(value, "unknown")
    if source in {"ashby", "lever"}:
        value = str(raw.get("workplaceType") or "").lower().replace("-", "")
        return {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}.get(value, "unknown")
    if source == "arbeitnow" and raw.get("remote") is True:
        return "remote"
    # A false remote flag does not distinguish hybrid from onsite.
    # Greenhouse's free-text location is not a structured workplace declaration.
    return "unknown"


def period(value):
    return {
        "1 year": "annual",
        "year": "annual",
        "yearly": "annual",
        "annual": "annual",
        "1 month": "monthly",
        "month": "monthly",
        "monthly": "monthly",
        "1 week": "weekly",
        "week": "weekly",
        "weekly": "weekly",
        "1 hour": "hourly",
        "hour": "hourly",
        "hourly": "hourly",
        "fortnightly": "fortnightly",
    }.get(str(value).lower())


def ashby_salary(raw):
    if not raw:
        return None
    components = raw.get("summaryComponents")
    if not components:
        components = [
            c for tier in raw.get("compensationTiers", []) for c in tier.get("components", [])
        ]
    parsed = [
        Compensation(
            minimum=c.get("minValue"),
            maximum=c.get("maxValue"),
            currency=c.get("currencyCode"),
            period=period(c.get("interval")),
            compensation_type={
                "Salary": "base_salary",
                "Bonus": "bonus",
                "EquityPercentage": "equity",
                "Equity": "equity",
            }.get(c.get("compensationType"), "unknown"),
        )
        for c in components
    ]
    bases = [c for c in parsed if c.compensation_type == "base_salary"]
    values = bases[0].model_dump() if len(bases) == 1 else {}
    return Salary(
        **values,
        text=raw.get("scrapeableCompensationSalarySummary"),
        details=raw,
        components=parsed,
    )


def greenhouse_salary(ranges):
    if not ranges:
        return None
    parsed = [
        Compensation(
            minimum=r["min_cents"] / 100 if r.get("min_cents") is not None else None,
            maximum=r["max_cents"] / 100 if r.get("max_cents") is not None else None,
            currency=r.get("currency_type"),
            period=None,
            compensation_type="unknown"
            if "ote" in str(r.get("title", "")).lower()
            else "base_salary",
        )
        for r in ranges
    ]
    # No period is supplied by this API. Never infer annual from amount or title.
    return Salary(
        **(parsed[0].model_dump() if len(parsed) == 1 else {}),
        details={"pay_input_ranges": ranges},
        components=parsed,
    )
