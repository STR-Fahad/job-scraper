"""Evidence-based screening rules for a Pakistan-based, 0–4-year target profile.

English rules are deliberately bounded. Unrecognized wording remains unknown;
country eligibility never establishes citizenship or employment authorization.
"""

import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from .countries import location_country, territory
from .models import Job
from .yearlines import states_candidate_requirement

Status = Literal["ELIGIBLE", "INELIGIBLE", "UNVERIFIED"]
CATEGORIES = {
    "backend": r"\bback[ -]?end\b",
    "full-stack": r"\bfull[ -]?stack\b",
    "Rails": r"\b(?:ruby on rails|rails)\b",
    "Python": r"\bpython\b",
    "AI/ML": r"\b(?:AI/ML|machine learning|artificial intelligence|ML engineer|AI engineer)\b",
    "LLM": r"\b(?:LLMs?|large language models?|generative AI)\b",
    "data engineering": r"\bdata engineer(?:ing)?\b",
    "DevOps": r"\b(?:devops|site reliability|SRE|platform engineer(?:ing)?)\b",
}


class Evidence(BaseModel):
    field: str
    quote: str
    rule: str


class Decision(BaseModel):
    status: Status = "UNVERIFIED"
    evidence: list[Evidence] = Field(default_factory=list)
    reason: str
    conflict: bool = False


class Classification(BaseModel):
    status: Status
    categories: list[str]
    workplace_type: str
    employment_types: list[str]
    experience_requirements: list[dict]
    decisions: dict[str, Decision]


def finding(status, quote, rule, field="description", reason="Advertised condition"):
    return Decision(
        status=status, reason=reason, evidence=[Evidence(field=field, quote=quote, rule=rule)]
    )


def unknown(reason):
    return Decision(reason=reason)


def agree(items, reason):
    """Claims about the SAME fact must agree. Conflicts do not become exclusion."""
    states = {item.status for item in items}
    state = next(iter(states)) if len(states) == 1 else "UNVERIFIED"
    return Decision(
        status=state,
        reason=reason,
        evidence=[e for item in items for e in item.evidence],
        conflict="ELIGIBLE" in states and "INELIGIBLE" in states,
    )


def requirements(items, reason):
    """Independent requirements are conjunctive: one definite blocker suffices."""
    states = {item.status for item in items}
    state = (
        "INELIGIBLE"
        if "INELIGIBLE" in states
        else "UNVERIFIED"
        if not states or "UNVERIFIED" in states
        else "ELIGIBLE"
    )
    return Decision(
        status=state,
        reason=reason,
        evidence=[e for item in items for e in item.evidence],
        conflict=any(item.conflict for item in items),
    )


def clauses(text):
    # Do not split decimals, U.S. abbreviations or quoted year possessives.
    return [
        part.strip(" \t•●-")
        for part in re.split(r"[\n;]+|(?<=[.!?])\s+(?=[A-Z]|\d+\s+days?\b)", text)
        if part.strip()
    ]


PROHIBITED_PK = re.compile(
    r"\b(?:cannot|can't|may not|do not|not able to)\s+(?:hire|employ|engage|accept|work from)"
    r"(?:\s+(?:anyone|people|applicants|candidates|contractors))?"
    r"(?:\s+(?:working|based|located))?(?:\s+(?:in|from))?\s+Pakistan\b"
    r"|\b(?:excluding|except) Pakistan\b",
    re.I,
)


def within_country(label: str) -> str:
    """ "Anywhere, USA" is anywhere inside that country, not anywhere in the world."""
    found = re.fullmatch(r"\s*anywhere\s*,\s*(.+?)\s*", label, re.I)
    return found[1] if found and territory(found[1]) == "INELIGIBLE" else label


def candidate_territory(value):
    quote = json.dumps(value, ensure_ascii=False)
    if re.search(r"\b(?:except|excluding|only if|subject to)\b", quote, re.I):
        return "UNVERIFIED"
    if isinstance(value, str):
        value = within_country(value)
    if isinstance(value, str) and territory(value) != "UNVERIFIED":
        return territory(value)
    labels = value if isinstance(value, list) else re.split(r"[,;/]|\band\b", str(value))
    states = []
    for label in labels:
        if isinstance(label, dict):
            # Contradictory code/name pairs are not silently resolved by priority.
            values = [str(label[k]) for k in ("alpha2", "name") if label.get(k)]
            answers = {territory(v) for v in values}
            states.append(next(iter(answers)) if len(answers) == 1 else "UNVERIFIED")
        else:
            states.append(territory(str(label)))
    # A territory list is a set of alternatives, not simultaneous restrictions.
    return (
        "ELIGIBLE"
        if "ELIGIBLE" in states
        else "INELIGIBLE"
        if states and set(states) == {"INELIGIBLE"}
        else "UNVERIFIED"
    )


# Hyphenated "-based" compounds that describe a method or product, not where a
# person lives ("role-based access control"), and "based on/upon" reasons. Place
# compounds such as "UK-based", "Berlin-based" or "non-US-based" are deliberately
# absent so they still count. Only the exception keyword check uses this pattern.
NON_LOCATION_BASED = re.compile(
    r"\b(?:role|skill|skills|project|projects|cloud|web|team|merit|rule|rules|evidence|"
    r"performance|usage|data|agent|model|text|browser|location|token|subscription|outcome|"
    r"value|risk|policy|attribute|community|knowledge|content|api|app|mobile|task|goal|"
    r"problem|competency|commission|cost|tag|graph|vector|query|event|node|tool|result|"
    r"results|score|trust|open|consensus|time|hour|hourly|fee|incentive|equity|ai|llm|"
    r"experience)-based\b"
    # "discrimination based on race" gives a reason, not a place; "based on site" is a place.
    r"|\bbased\s+(?:on|upon)\b(?![- ]?site\b)",
    re.I,
)


# Some ATS boards state the hiring geography in the location field itself, for example
# "Home based - Worldwide" or "Home Based - APAC; Home based - EMEA" (Canonical on Greenhouse).
HOME_BASED = re.compile(r"\b(?:home|remote)[ -]?based\s*[-–:]\s*([^;|]+)", re.I)
# "Remote, Global" / "Remote - Australia" (Ashby, Greenhouse): the label counts only when it is a
# known region or country, so "Remote - Hybrid" or "Remote, flexible hours" state nothing.
REMOTE_REGION = re.compile(r"\bremote\s*(?:,|[-–])\s*([^;|,]+)", re.I)
# "Remote in EU, Europe, North America" (a list of regions after "in"): used only when every label
# in the list is a known region or country, so vague text such as "Remote in the office" states
# nothing.
REMOTE_IN_LIST = re.compile(r"\bremote(?:ly)?\s+in\s+([^;|]+)", re.I)
REGION_STATE = {
    "worldwide": "ELIGIBLE",
    "global": "ELIGIBLE",
    "anywhere": "ELIGIBLE",
    "amer": "INELIGIBLE",
    "namer": "INELIGIBLE",
    "emea": "INELIGIBLE",
    "europe": "INELIGIBLE",
    "eu": "INELIGIBLE",
    "european union": "INELIGIBLE",
    "americas": "INELIGIBLE",
    "north america": "INELIGIBLE",
    "latam": "INELIGIBLE",
    "latin america": "INELIGIBLE",
    "south america": "INELIGIBLE",
    "africa": "INELIGIBLE",
    "middle east": "INELIGIBLE",
    # APAC and Asia are named regions that may or may not include Pakistan: unresolved.
    "apac": "UNVERIFIED",
    "asia": "UNVERIFIED",
    "asia pacific": "UNVERIFIED",
}


# A location that is only a region or country list, as aggregator feeds write it: "USA Only",
# "Canada", "LATAM", "Switzerland, Australia, Germany". It counts only when EVERY label is a known
# region or country, so a city ("Munich, Germany") or free text states nothing here.
BARE_LOCATION_SUFFIX = re.compile(r"\s+(?:only|based|residents?|citizens?|candidates?)$", re.I)


# A posting that says in its own text that the role can be done from anywhere ("work remotely from
# anywhere in the world", "hiring worldwide") overrides a bare country in the location field, which
# is often only the company's office: the bare-location rule then states nothing. "Anywhere in
# Europe" is a limit, not an opening.
OPEN_HIRING = re.compile(
    r"\b(?:work(?:ing)?|hire|hiring|candidates?|applicants?|talent|remote(?:ly)?)\b\W+"
    r"(?:\w+\W+){0,3}?(?:from\s+)?"
    r"(?:anywhere(?!\s+in\s+(?!the\s+world\b))|worldwide|any\s+country)",
    re.I,
)


def _known_region(label: str) -> bool:
    return label.casefold() in REGION_STATE or territory(label) != "UNVERIFIED"


def home_based_regions(job) -> list[str]:
    open_posting = bool(OPEN_HIRING.search(job.description or ""))
    found = [m[1].strip(" .") for value in job.location for m in HOME_BASED.finditer(value)]
    for value in job.location:
        for m in REMOTE_REGION.finditer(value):
            label = m[1].strip(" .")
            if label.casefold() in REGION_STATE or territory(label) != "UNVERIFIED":
                found.append(label)
        for m in REMOTE_IN_LIST.finditer(value):
            labels = [x.strip(" .") for x in re.split(r",|\band\b|\bor\b|/", m[1]) if x.strip(" .")]
            if labels and all(
                label.casefold() in REGION_STATE or territory(label) != "UNVERIFIED"
                for label in labels
            ):
                found.extend(labels)
        if open_posting:
            continue  # the posting itself says anywhere: a bare location states nothing
        if HOME_BASED.search(value) or REMOTE_REGION.search(value) or REMOTE_IN_LIST.search(value):
            continue
        text = BARE_LOCATION_SUFFIX.sub("", value.strip(" ."))
        text = within_country(text)
        labels = [x.strip(" .") for x in re.split(r",|;|/|\band\b|\bor\b", text) if x.strip(" .")]
        if labels and all(_known_region(label) for label in labels):
            found.extend(labels)
    return found


def region_state(label: str) -> str:
    return REGION_STATE.get(label.casefold().strip()) or territory(label)


def provider_location_state(regions: list[str]) -> str:
    """Alternatives, like a provider territory list: any open region opens the job."""
    states = [region_state(label) for label in regions]
    if "ELIGIBLE" in states:
        return "ELIGIBLE"
    return "INELIGIBLE" if states and set(states) == {"INELIGIBLE"} else "UNVERIFIED"


# The candidate is willing to relocate when an employer sponsors the visa or helps with the move
# (decided 2026-12-07). Such an offer turns a country condition from a blocker into a question.
RELOCATION_OFFER = re.compile(
    r"\bvisa sponsorship (?:is |will be )?(?:available|offered|provided|possible|supported)"
    r"|\b(?:we|the company|our company) (?:can|will|do|are able to|offer to) (?:provide |offer )?"
    r"(?:visa |work permit )?sponsor"
    r"|\b(?:offer|offering|provide|providing|including) (?:full |complete )?(?:visa|work permit) "
    r"(?:sponsorship|support|assistance)"
    r"|\bsponsor(?:ship)? (?:for |of )?(?:your |a |the )?(?:work )?(?:visa|work permit)"
    r"|\brelocation (?:support|package|assistance|bonus|allowance|budget|stipend|help)"
    r"|\brelocation (?:is |will be )?(?:available|offered|provided|covered|supported)"
    r"|\b(?:help|support|assist) (?:you )?(?:with )?(?:your )?relocat",
    re.I,
)
# Any of these anywhere in the posting means no offer, whatever else it says.
NO_RELOCATION_OFFER = re.compile(
    r"\b(?:unable|not able) to (?:provide |offer )?(?:visa )?sponsor"
    r"|\b(?:do|does|will|can|are|is)(?: not|n't) (?:currently )?(?:provide |offer |able to )?"
    r"(?:visa |immigration |work permit )?sponsor"
    r"|\bno (?:visa |work permit |immigration )?sponsorship"
    r"|\bsponsorship (?:is )?not (?:available|offered|provided|possible)"
    r"|\bwithout (?:the need for )?(?:current or future |now or in the future )?(?:visa )?sponsorship"
    r"|\b(?:no|not|cannot|can't|unable to) (?:offer |provide |support |cover )?relocation"
    r"|\brelocation (?:is )?not (?:available|offered|provided|covered|supported)"
    r"|\brelocation (?:support|package|assistance|allowance|help|benefits?) (?:is |are |will )?"
    r"(?:not|n't) (?:be )?(?:available|offered|provided|covered|supported)"
    r"|\bwithout (?:any )?(?:company[- ]sponsored |company )?relocation"
    r"|\bnot eligible for (?:\w+ ){0,2}relocation"
    r"|\brelocation[\w ]{0,30}[:?]\s*\**\s*(?:no|none|not)\b",
    re.I,
)
# The many other ways a posting says no to sponsorship, read one sentence at a time.
SPONSORSHIP_REFUSED = re.compile(
    r"\b(?:unable|not able|not be able|not being able) to (?:\w+ ){0,5}?sponsor"
    r"|\bunable to (?:provide|support|offer) (?:\w+ )?visas?\b"
    r"|\b(?:cannot|can't|won't|(?:can|do|does|will|are|is)(?: not|n't)) (?:\w+ ){0,4}?sponsor"
    r"|\bsponsorship (?:\w+ ){0,5}?(?:is|are) (?:currently )?not (?:currently )?"
    r"(?:available|offered|provided|possible|supported)"
    r"|\b(?<!with or )without (?:\w+[ -]){0,6}?sponsor",
    re.I,
)
# A refusal that covers only some roles, places or people, a preference, or another kind of sponsor.
SPONSORSHIP_PARTLY_REFUSED = re.compile(
    r"\bevery (?:role|candidate|position)|\bguarantee|\bprefer|\bif you\b|\bfollowing\b"
    r"|\bother (?:countries|locations)|\bcitizenship from\b|\bthese criteria\b|\bexecutive\b"
    r"|\betc\b|\bU\.?S\.?-based roles",
    re.I,
)
# Sponsoring a worker, not a sponsor of a project, a trial or an event.
SPONSORSHIP_WORD = re.compile(
    r"sponsorship|sponsored|visa|spons.*\b(?:roles?|positions?|applicants?|candidates?|work|licen[cs]e)"
    r"|(?:roles?|positions?|applicants?|candidates?|\bwork|licen[cs]ed)\b.*spons",
    re.I,
)
SENTENCE_END = re.compile(r"[.!?;]+(?=\s|$)|\n")
NEGATION = re.compile(
    r"\b(?:no|not|unable|cannot|can't|won't|don't|doesn't|isn't|unfortunately)\b", re.I
)


def _plain(text: str) -> str:
    return (text or "").replace("\u2019", "'")  # postings write "can't" with either apostrophe


def refuses_sponsorship(text: str) -> bool:
    """The posting's own words say it does not sponsor visas or help with the move."""
    text = _plain(text)
    if NO_RELOCATION_OFFER.search(text):
        return True
    return any(
        SPONSORSHIP_REFUSED.search(sentence) and not SPONSORSHIP_PARTLY_REFUSED.search(sentence)
        for sentence in SENTENCE_END.split(text)
        if SPONSORSHIP_WORD.search(sentence)
    )


def relocation_offer(text: str) -> str | None:
    """The clause that offers visa sponsorship or relocation help, or None (also on any refusal)."""
    if not text or refuses_sponsorship(text):
        return None
    for clause in clauses(text):
        if RELOCATION_OFFER.search(clause) and not NEGATION.search(_plain(clause)):
            return clause[:300]
    return None


def sponsorship_evidence(job) -> Evidence | None:
    """Why this job counts as offering a sponsored move: its text, or the source's own list.

    A refusal in the text wins over the list."""
    offer = relocation_offer(job.description)
    if offer:
        return Evidence(field="description", quote=offer, rule="relocation_offered")
    mark = job.restrictions.get("visaSponsorship")
    if mark and not refuses_sponsorship(job.description):
        return Evidence(
            field="restrictions.visaSponsorship", quote=str(mark), rule="relocation_offered"
        )
    return None


# The posting's own "Location: Global" line. A job site's location field naming one country
# contradicts it, so the job goes to a judge instead of being rejected.
GLOBAL_LOCATION_LINE = re.compile(
    r"\blocation[\s*_]*:[\s*_]*(?:(?:fully )?remote\s*[-–,(]?\s*)?(?:global(?:ly)?|worldwide|anywhere)\b"
    r"(?!\s+(?:in|within)\s+(?!the\s+world\b))(?!\s+(?:head|hq|company|business|team|office))",
    re.I,
)
SOURCE_FIELD_RULES = {"provider_location", "candidate_territory"}


def global_location_line(text: str) -> str | None:
    # The whole text is searched: many postings put "Location:" and its value on separate lines.
    found = GLOBAL_LOCATION_LINE.search(text or "")
    return found.group() if found else None


# "We're looking for engineers worldwide", "welcome applications globally", "work from anywhere in
# the world": said by the employer in a posting copied to a job site, whose own country field may be
# wrong. Company boards are left alone: there the location label is the employer's own.
WORLDWIDE_HIRING = re.compile(
    r"\b(?:looking for|hiring|hire|seeking|welcom(?:e|es|ing))\b[^.]{0,60}?\b(?:engineers|developers|"
    r"applications|applicants|candidates|talent|people)\b[^.]{0,20}?\b(?:worldwide|globally|"
    r"from anywhere|around the world|from (?:any|all) countr(?:y|ies))\b"
    r"|\bwe hire (?:globally|worldwide|from anywhere)\b"
    r"|\bwork(?:ing)? (?:remotely |fully remotely )?from anywhere in the world\b",
    re.I,
)
# A holiday perk, hiring only where the company has a presence, a duty of the role ("experience
# hiring talent globally") or employer boilerplate ("hire and develop the best people worldwide").
LIMITED_WORLDWIDE = re.compile(
    r"\b(?:(?:\d+|one|two|three|four|five|six)\s+(?:\w+\s+)?(?:days?|weeks?|months?)|up to|per year|"
    r"a year|each year|out of the year|restrictions apply|presence|legal entit\w+|where we|"
    r"some roles|may carry|experience|develop(?:s|ing)?|for people)\b",
    re.I,
)
COMPANY_BOARDS = {"greenhouse", "ashby", "lever"}


# On a company board only the employer's flat statement counts: Supabase labels roles "Remote, AMER"
# but says "We hire globally" (the user's choice, 2026-12-09).
EMPLOYER_HIRES_GLOBALLY = re.compile(r"\bwe hire (?:globally|worldwide|from anywhere)\b", re.I)


def worldwide_hiring(job) -> str | None:
    wording = EMPLOYER_HIRES_GLOBALLY if job.source in COMPANY_BOARDS else WORLDWIDE_HIRING
    for clause in clauses(job.description):
        if wording.search(clause) and not LIMITED_WORLDWIDE.search(clause):
            return clause[:300]
    return None


def geography(job):
    territorial, schedules = [], []
    regions = home_based_regions(job)
    if regions:
        territorial.append(
            finding(
                provider_location_state(regions),
                json.dumps(job.location, ensure_ascii=False),
                "provider_location",
                "location",
            )
        )
    for key in ("locationRestrictions", "candidate_required_location"):
        value = job.restrictions.get(key)
        if value:
            territorial.append(
                finding(
                    candidate_territory(value),
                    json.dumps(value),
                    "candidate_territory",
                    f"restrictions.{key}",
                )
            )
    for clause in clauses(job.description):
        if re.search(r"\b(?:customers?|clients?|users?|products?)\b", clause, re.I):
            continue
        state = None
        if PROHIBITED_PK.search(clause):
            state = "INELIGIBLE"
        elif re.search(r"\b(?:not|no|unless|except|excluding)\b", clause, re.I):
            if re.search(
                r"\b(?:remote|work from|hire|based|located)\b",
                NON_LOCATION_BASED.sub("", clause),
                re.I,
            ):
                state = "UNVERIFIED"
        else:
            patterns = [
                r"^(?:(?:you|candidates|applicants) (?:can |may |will )?)?work (?:remotely )?from (?!home\b)(.+)",
                r"\b(?:must (?:be (?:based|located)|reside|live)|(?:only|exclusively) (?:based|located)) in (.+)",
                r"\b(?:open to|accepting) (?:candidates|applicants|people) (?:based |located )?(?:in|from) (.+)",
                r"\bwe (?:can |do )?hire (?:candidates )?(?:in|from) (.+)",
                r"\b(?:fully )?remote within (.+)",
                r"\b(?:this (?:role|position) (?:is|will be) )based remotely in (.+)",
                r"^(?:this (?:role|position) is )?remote (worldwide.*)",
            ]
            for pattern in patterns:
                match = re.search(pattern, clause, re.I)
                if match:
                    label = match[1].strip().rstrip(".! ")
                    # Consume the restricted suffix before interpreting 'anywhere'.
                    label = re.sub(r"^anywhere (?:in|within) (?:the )?", "", label, flags=re.I)
                    if label.casefold() == "world":
                        label = "worldwide"
                    state = territory(label)
                    break
            if state is None:
                match = re.fullmatch(r"(.+?)[- ]only[.!]?", clause, re.I)
                if match:
                    state = territory(match[1])
                elif re.fullmatch(r"worldwide remote[.!]?", clause, re.I):
                    state = "ELIGIBLE"
        if state:
            territorial.append(finding(state, clause, "explicit_geography"))
        # "remote roles in every time zone" states that there is no time-zone limit.
        if re.search(
            r"\b(?:time[ -]?zone|overlap|working hours|business hours)\b", clause, re.I
        ) and not re.search(r"\b(?:every|any|all)\s+time[ -]?zones?\b", clause, re.I):
            schedules.append(finding("UNVERIFIED", clause, "schedule_review"))
    if job.workplace_type in {"onsite", "hybrid"} and job.location:
        codes = [location_country(v) for v in job.location]
        state = "ELIGIBLE" if "PK" in codes else "INELIGIBLE" if all(codes) else "UNVERIFIED"
        territorial.append(
            finding(state, json.dumps(job.location), "attendance_country", "location")
        )
    if job.restrictions.get("timezoneRestrictions"):
        schedules.append(
            finding(
                "UNVERIFIED",
                json.dumps(job.restrictions["timezoneRestrictions"]),
                "schedule_review",
                "restrictions.timezoneRestrictions",
            )
        )
    country = agree(
        territorial, "Territory claims must agree; missing or contradictory geography needs review"
    )
    states = {item.status for item in territorial}
    if "INELIGIBLE" in states and "ELIGIBLE" not in states:
        country.status = "INELIGIBLE"
        offer = sponsorship_evidence(job)
        everywhere = global_location_line(job.description) or worldwide_hiring(job)
        only_source_fields = all(
            e.rule in SOURCE_FIELD_RULES
            for item in territorial
            if item.status == "INELIGIBLE"
            for e in item.evidence
        )
        if everywhere and only_source_fields:
            country.status = "UNVERIFIED"
            country.conflict = True
            country.reason = (
                "The posting's own text says it hires worldwide, but the job site's location field "
                "names other countries"
            )
            country.evidence.append(
                Evidence(field="description", quote=everywhere[:300], rule="posting_says_global")
            )
        elif offer:
            # A country or office condition can be met by moving, which the candidate accepts.
            country.status = "UNVERIFIED"
            country.reason = (
                "The job is limited to other countries, but the posting offers visa sponsorship "
                "or relocation help"
            )
            country.evidence.append(offer)
    return requirements(
        [country, *schedules], "Country eligibility and schedule are independent requirements"
    )


OPTIONAL = re.compile(
    r"\b(?:preferred|nice[- ]to[- ]have|desirable|bonus|ideally|not required|optional)\b", re.I
)
NUMBER_WORDS = {
    word: value
    for value, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve".split(), start=1
    )
}
_NUMBER = r"(?:\d+(?:\.\d+)?|\b(?:" + "|".join(NUMBER_WORDS) + r")\b)"
# Digits ("3+ years", "2-4 years"), clear English number words ("five years", "Four to
# seven years") and bracketed numerals ("[3+] years", "(3+) years", "five (5) years").
YEARS = re.compile(
    r"(?:[\[(]\s*)?(?P<low>" + _NUMBER + r")(?:\s*\(\d+\))?"
    # The last two are an en dash that a source decoded wrongly.
    r"\s*(?:(?:-|–|to|â\x80\x93|â€“)\s*(?P<high>" + _NUMBER + r"))?"
    r"(?:\s*\+|\s+plus\b)?\s*[\])]?\s*(?:or more\s+)?(?P<unit>years?|yrs?|months?)(?:['’])?\b",
    re.I,
)
# Durations that are not experience minimums; applied to the word and bracket forms.
NOT_EXPERIENCE = re.compile(
    r"\b(?:contract|probation(?:ary)?|trial|notice|fixed[- ]term|deadline|warranty|"
    r"lock[- ]in|vesting|cliff|renewable|internship|apprenticeship|tenure|term|"
    r"for (?:every|each))\b",
    re.I,
)


# "within the last three years" is a recency window, not an experience minimum.
# "After one year", "every six months" and "the next two years" describe time spans too.
PAST_WINDOW = re.compile(r"\bthe\s+(?:past|last|previous|preceding)\s+$", re.I)
RECENCY_WINDOW = re.compile(
    r"\b(?:within|after|every|each|per|during)\s+(?:the\s+)?(?:(?:last|past|next|previous|coming|first)\s+)?$"
    r"|\b(?:last|past|next|previous|coming|first)\s+$|\bnot\s+$",
    re.I,
)
# "Bachelor's degree or six years of experience" is an alternative, not a minimum.
DEGREE_ALTERNATIVE = re.compile(
    r"\b(?:degree|diploma|bachelor|master|certification|education)\b[^.;]{0,80}"
    r"\bor\s+(?:(?:an? )?(?:additional |minimum of |at least )?)?$",
    re.I,
)
APPROXIMATE = re.compile(r"\b(?:around|approximately|roughly|about|circa)\s+$", re.I)
# "Preferably 5+ years": the word directly before the number makes those years optional.
PREFERABLY = re.compile(r"\bpreferabl[ye]\W+(?:(?:at least|minimum(?: of)?)\s+)?$", re.I)
# "In lieu of a degree, 5+ years" is asked only of people without the degree; the candidate has one.
IN_LIEU_OF_DEGREE = re.compile(r"^\W*in lieu of (?:an? |the )?(?:[\w'’]+ )?degree\b", re.I)
# "[3+] years as a Backend Engineer" names the role instead of the word "experience".
ROLE_CONTEXT = re.compile(r"\bas an?\b[^.;]{0,40}\b(?:engineer|developer)\b", re.I)


# The highest required minimum that still fits the target (raised from 3 on 2026-12-09, user choice).
MAX_REQUIRED_YEARS = 4


def number(value):
    value = value.strip().casefold()
    return NUMBER_WORDS[value] if value in NUMBER_WORDS else float(value)


CONTEXT = re.compile(
    r"\b(?:experience|engineering|development|python|java|ruby|rails|react|software|programming|sales|recruiting|leadership|management|front-?end|back-?end|coding|full[- ]?stack)\b",
    re.I,
)
# A bare "6+ years" under a heading such as "Experience:" has no context word of its own.
EXPERIENCE_LABEL = re.compile(
    r"\b(?:experience|background|qualifications|skills)\b[^.!?]{0,30}:?\s*$", re.I
)


# "(preferred framework: React)" or "(Siemens NX preferred)" qualifies a detail, not the years: a
# bracket without a quantity is left out when looking for an optional marker.
ASIDE = re.compile(r"\([^()]*\)")
# A bracket holding only the marker, "(preferred)", still makes the whole requirement optional.
BARE_MARKER = re.compile(
    r"^\(\W*(?:(?:strongly|highly|is|but|a)\s+)*(?:preferred|bonus|plus|nice[- ]to[- ]have|desirable|"
    r"optional|ideally|not required)\W*\)$",
    re.I,
)
# "At least 18 years of age" is not experience.
AGE = re.compile(r"\byears? (?:of age|old)\b|\byears or older\b|\bage of \d", re.I)
# A line opening with the years asks for them even without a word such as "experience":
# "5+ years managing paid search", "5-8 years in analytics".
OPENS_WITH_REQUIREMENT = re.compile(
    r"^\W*(?:(?:at least|minimum(?: of)?)\s+)?\d{1,2}\s*(?:\+|plus\b)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?"
    r"(?:or more\s+)?(?:years?|yrs?)['’]?\s+(?:of\b|in\b|as\b|with\b|working\b|building\b|developing\b|"
    r"designing\b|managing\b|leading\b|writing\b|shipping\b|running\b|delivering\b|operating\b|"
    r"owning\b|selling\b|hands[- ]on\b)",
    re.I,
)


def optional_marker(part: str) -> bool:
    kept = ASIDE.sub(lambda m: m[0] if YEARS.search(m[0]) or BARE_MARKER.match(m[0]) else " ", part)
    return bool(OPTIONAL.search(kept))


def experience(job):
    findings, extracted = [], []
    optional_section = False
    credits = [
        c
        for c in clauses(job.description)
        if re.search(
            r"\b(?:degree|master'?s|bachelor'?s|ph\.?d)\b.*\b(?:count as|substitute for|equivalent to|replace|credited as)\b.*\b(?:years?|months?|experience)\b",
            c,
            re.I,
        )
    ]
    statements = clauses(job.description)
    for position, clause in enumerate(statements):
        previous = statements[position - 1] if position else ""
        if re.fullmatch(
            r"(?:preferred (?:qualifications|skills)|nice[- ]to[- ]haves?|bonus(?: points| skills| qualifications)?|desirable(?: skills)?)[\s:]*",
            clause,
            re.I,
        ):
            optional_section = True
            continue
        if re.fullmatch(
            r"(?:requirements|required(?: qualifications| skills)?|minimum qualifications|must[- ]haves?|what you (?:bring|need)|essential(?: skills)?)[\s:]*",
            clause,
            re.I,
        ):
            optional_section = False
            continue
        if clause in credits or re.search(
            r"\b(?:our (?:company|team|founder|CEO|CTO)|company has|we have|we['’]ve been|combined experience)\b",
            clause,
            re.I,
        ):
            continue
        if re.search(
            r"\bno (?:\w+\s+){0,6}experience (?:is )?(?:required|necessary)\b", clause, re.I
        ):
            findings.append(finding("ELIGIBLE", clause, "no_experience_required"))
            continue
        # 'Ideally' can modify a second qualification without weakening the first.
        parts = re.split(r",\s*(?=(?:ideally|preferably|prefer(?:red|ably))\b)", clause, flags=re.I)
        for part in parts:
            matches = list(YEARS.finditer(part))
            labelled = (
                len(part) <= 45
                and len(previous) <= 60
                and re.match(r"^\W*[\[(]?\d", part)
                and EXPERIENCE_LABEL.search(previous)
            )
            if not matches or not (
                CONTEXT.search(part)
                or ROLE_CONTEXT.search(part)
                or labelled
                or OPENS_WITH_REQUIREMENT.search(part)
            ):
                continue
            # Company history, a benefit schedule or marketing is not asked of the candidate.
            if AGE.search(part) or not states_candidate_requirement(part):
                continue
            alternatives = any(
                re.search(
                    r"\bor\s+(?:(?:at least|minimum of)\s+)?$",
                    part[left.end() : right.start()],
                    re.I,
                )
                for left, right in zip(matches, matches[1:], strict=False)
            )
            for match in matches:
                extended = not match["low"][0].isdigit() or match[0][0] in "[("
                in_months = match["unit"].lower().startswith("month")
                if (
                    extended
                    and (
                        NOT_EXPERIENCE.search(part[max(0, match.start() - 30) : match.end() + 30])
                        or (in_months and not re.search(r"\bexperience\b", part, re.I))
                    )
                ) or ((extended or in_months) and RECENCY_WINDOW.search(part[: match.start()])):
                    continue
                # "3 years within the past 5 years": the 5 is the window, not the minimum.
                if PAST_WINDOW.search(part[: match.start()]):
                    continue
                scale = 12 if match["unit"].lower().startswith("month") else 1
                low = number(match["low"]) / scale
                high = number(match["high"]) / scale if match["high"] else None
                maximum = bool(
                    re.search(
                        r"\b(?:at most|up to|maximum(?: of)?|no more than)\s*$",
                        part[: match.start()],
                        re.I,
                    )
                )
                if maximum:
                    low, high = 0, high if high is not None else low
                optional = (
                    optional_section
                    or optional_marker(part)
                    or bool(PREFERABLY.search(part[: match.start()]))
                    or bool(IN_LIEU_OF_DEGREE.search(part))
                )
                uncertain = (
                    alternatives
                    or bool(re.search(r"\b(?:or equivalent|alternatively|unless)\b", part, re.I))
                    or (high is not None and high < low)
                    or (extended and DEGREE_ALTERNATIVE.search(part[: match.start()]))
                    # "Around 5 years" is not a strict minimum, whether written in digits or words.
                    or (
                        (extended or low > MAX_REQUIRED_YEARS)
                        and APPROXIMATE.search(part[: match.start()])
                    )
                )
                # A degree may satisfy some required years, but no candidate degree
                # is known. Preserve its evidence, never subtract guessed credits.
                degree_sensitive = low > MAX_REQUIRED_YEARS and bool(credits)
                state = (
                    "UNVERIFIED"
                    if uncertain or degree_sensitive
                    else "INELIGIBLE"
                    if low > MAX_REQUIRED_YEARS
                    else "ELIGIBLE"
                )
                extracted.append(
                    dict(
                        minimum_years=low,
                        maximum_years=high,
                        optional=optional,
                        quote=clause,
                        degree_credit_evidence=credits if degree_sensitive else [],
                    )
                )
                if not optional:
                    findings.append(finding(state, clause, "experience_years"))
                    if degree_sensitive:
                        findings.extend(
                            finding("UNVERIFIED", c, "degree_credit_review") for c in credits
                        )
    return requirements(
        findings,
        "Each required minimum/maximum must fit 0–4 years; alternatives and degree credit need review",
    ), extracted


def relevance(job):
    title = job.title
    excluded_role = bool(
        re.search(
            r"\b(?:sales|mechanical|civil|electrical|chemical|manufacturing|accountant|recruiter|marketing)\b",
            title,
            re.I,
        )
    )
    engineering = (
        bool(re.search(r"\b(?:engineer|developer|programmer|devops|SRE)\b", title, re.I))
        and not excluded_role
    )
    software_title = bool(
        re.search(
            r"\b(?:software|back[ -]?end|full[ -]?stack|python|rails|data|ML|AI|LLM|devops|platform|site reliability)\b",
            title,
            re.I,
        )
    )
    matches, items = [], []
    for name, pattern in CATEGORIES.items():
        title_match = re.search(pattern, title, re.I)
        if engineering and title_match:
            matches.append(name)
            items.append(Evidence(field="title", quote=title_match[0], rule=f"category:{name}"))
            continue
        for clause in clauses(job.description):
            if not engineering or re.search(
                r"\b(?:not|no|without|other (?:roles|positions)|sell|selling|customers?|clients?|our company|our platform)\b",
                clause,
                re.I,
            ):
                continue
            match = re.search(pattern, clause, re.I)
            action = re.search(
                r"\b(?:build|develop|implement|design|maintain|deploy|engineer|write|program)\w*\b",
                clause,
                re.I,
            )
            skill = re.search(
                r"\b(?:experience|proficien\w*|skills?|expertise|required|fundamentals|familiarity)\b",
                clause,
                re.I,
            )
            if match and (action or (software_title and skill)):
                matches.append(name)
                items.append(Evidence(field="description", quote=clause, rule=f"category:{name}"))
                break
    return matches, Decision(
        status="ELIGIBLE" if matches else "UNVERIFIED",
        evidence=items,
        reason="Relevant engineering role and affirmative role-specific technology evidence required",
    )


STUDENT_TITLE = re.compile(
    r"\b(?:working\s+student|werkstudent(?:in)?(?:\*in)?|pflichtpraktikum|pflichtpraktikant(?:in)?)\b",
    re.I,
)
STUDENT_ENROLLED = re.compile(
    r"\b(?:(?:must|need to|should)\s+be\s+(?:a\s+)?(?:currently\s+|actively\s+)?(?:enrolled|registered)\b"
    r"|(?:currently|actively)\s+enrolled\s+(?:full[- ]time\s+|part[- ]time\s+)?(?:in|at)\b"
    r"|enrolled\s+(?:full[- ]time\s+)?(?:in|at)\s+(?:a|an|the)?\s*(?:accredited\s+|top\s+)?"
    r"(?:university|college|school|institution|bachelor|master|msc|bsc|degree|programme|program)"
    r"|enrol?lment\s+(?:for the whole duration|throughout|during)\b[^.]{0,60}\b(?:msc|bsc|master|bachelor|degree|university)"
    r"|immatrikuliert|eingeschrieben)",
    re.I,
)


def student_only(job):
    """Roles open only to enrolled students. The approved candidate is a graduate."""
    found = []
    if STUDENT_TITLE.search(job.title):
        found.append(finding("INELIGIBLE", job.title, "student_enrollment_required", "title"))
    for clause in clauses(job.description):
        if STUDENT_ENROLLED.search(clause) and not re.search(
            r"\b(?:not|no)\s+(?:need|required|necessary)\b|\bor\s+(?:have\s+|has\s+)?(?:recent(?:ly)?\s+)?graduat\w*|\bstudents and (?:recent )?graduates\b|\brecent(?:ly)?\s+(?:fresh\s+)?graduat\w*|\bfresh\s+graduates?\b",
            clause,
            re.I,
        ):
            found.append(finding("INELIGIBLE", clause, "student_enrollment_required"))
    return found


def employment(job):
    groups = {
        "citizenship": [],
        "authorization": [],
        "residency": [],
        "sponsorship": [],
        "employment": [],
        "pakistan_engagement": [],
    }
    blanket = []
    pk_engagement = []
    for field, text in (
        ("description", job.description),
        ("restrictions", json.dumps(job.restrictions)),
    ):
        for clause in clauses(text):
            if PROHIBITED_PK.search(clause):
                groups["pakistan_engagement"].append(
                    finding("INELIGIBLE", clause, "pakistan_employment_prohibited", field)
                )
                continue
            clear = re.fullmatch(
                r"(?:There are )?No (?:citizenship,? (?:or |and )?residency (?:or |and )?)?(?:work authorization|employment) restrictions[.!]?",
                clause,
                re.I,
            )
            if clear:
                blanket.append(
                    finding("ELIGIBLE", clause, "explicit_unrestricted_employment", field)
                )
                continue
            if re.search(
                r"\b(?:can|are able to) (?:legally )?(?:hire|employ|engage)\b.*\b(?:in|from) Pakistan\b",
                clause,
                re.I,
            ):
                pk_engagement.append(finding("ELIGIBLE", clause, "pakistan_engagement", field))
                groups["pakistan_engagement"].append(pk_engagement[-1])
            patterns = {
                "citizenship": r"\bcitizen(?:ship|s)?\b",
                "authorization": r"\b(?:work (?:authorization|permit)|(?:authori[sz]ed|eligible|right) to work)\b",
                "residency": r"\bresiden(?:cy|ts?)\b",
                "sponsorship": r"\b(?:sponsor(?:ship)?|visa)\b",
                "employment": r"\b(?:contractor|employees? only|W-?2|1099|C2C|employment restrictions|security clearance)\b",
            }
            for name, pattern in patterns.items():
                if not re.search(pattern, clause, re.I):
                    continue
                waiver = (
                    name == "citizenship"
                    and re.search(
                        r"\b(?:regardless of citizenship|any citizenship|all citizenships|no citizenship restrictions)\b",
                        clause,
                        re.I,
                    )
                    or name == "residency"
                    and re.search(r"\bno residency restrictions\b", clause, re.I)
                    or name == "authorization"
                    and re.search(
                        r"\b(?:no (?:foreign )?work (?:authorization|permit) (?:is )?required|(?:foreign )?work authorization is not required)\b",
                        clause,
                        re.I,
                    )
                )
                groups[name].append(
                    finding("ELIGIBLE" if waiver else "UNVERIFIED", clause, f"{name}_review", field)
                )
    students = student_only(job)
    # Explicit complementary facts can resolve eligibility without a magic
    # phrase: permitted Pakistan engagement, citizenship neutrality and no foreign
    # authorization requirement. A mere geographic invitation cannot do this.
    independent = [agree(values, f"{name} evidence") for name, values in groups.items() if values]
    if students:
        independent.append(agree(students, "Current student status is required"))
    if blanket:
        independent.append(agree(blanket, "Explicit general employment permission"))
    else:
        for name in ("citizenship", "authorization"):
            if not groups[name]:
                independent.append(unknown(f"Candidate {name} is not established"))
        if not pk_engagement:
            independent.append(unknown("Hiring arrangement for Pakistan is not established"))
        else:
            independent.append(agree(pk_engagement, "Explicit Pakistan engagement permission"))
    return requirements(
        independent,
        "Employment, citizenship, residency and authorization constraints are independently applicable",
    )


OFFICE_REQUIRED = re.compile(
    r"\b(?:must|expected to|required to|need to)\s+(?:work|be|attend|come)"
    r"\s+(?:(?:from|at|in|to|into)\s+)?(?:the\s+|our\s+|an\s+)?(?:office|on[- ]site)\b"
    r"|\b(?:requires? (?:you to )?|requirement to )\s*(?:work|be|attend|come)"
    r"\s+(?:(?:from|at|in|to|into)\s+)?(?:the\s+|our\s+|an\s+)?(?:office|on[- ]site)\b"
    r"|\b(?:office attendance|on[- ]site attendance|in[- ]office presence)\s+"
    r"(?:is\s+|are\s+)?(?:mandatory|required)\b"
    r"|\b(?:requires?|mandates?)\s+(?:regular\s+|occasional\s+)?"
    r"(?:office|in[- ]office|on[- ]site)\s+(?:attendance|presence|visits?)\b"
    r"|\b(?:office|in[- ]office|on[- ]site)\s+(?:attendance|presence|visits?)\s+"
    r"(?:is\s+)?(?:required|mandatory)\b"
    r"|\b(?:required|expected)\s+(?:to\s+)?visit\s+(?:the\s+|our\s+)?office\b"
    r"|\b(?:\d+|at least (?:one|two|three|four|five|\d+))\s+days?\s+"
    r"(?:per|a|each)\s+week\s+(?:in|at)\s+(?:the\s+|our\s+)?office\b"
    r"|\bwork\s+from\s+(?:the\s+|our\s+)?office\s+"
    r"(?:\d+|at least (?:one|two|three|four|five|\d+))\s+days?\b"
    r"|\b\d+\s+days?\s+(?:in|at)\s+(?:the\s+|our\s+)?office\s+"
    r"(?:per|a|each)\s+week\b"
    r"|\b(?:hybrid|on[- ]site|in[- ]office)\s+(?:schedule|attendance)\s+"
    r"(?:is\s+)?(?:required|mandatory)\b"
    r"|\bhybrid\s+(?:role|position|schedule)\b.{0,45}"
    r"\b(?:\d+\s+days?|office|on[- ]site)\b"
    r"|\b(?:must|expected to|required to|need to)\s+(?:commute|travel)\s+to\s+"
    r"(?:the\s+|our\s+)?office\b",
    re.I,
)
CONDITIONAL_OFFICE = re.compile(
    r"^\W*(?:if\b|where\b|depending on\b|"
    r"for\s+(?:candidates|those|employees|people|team members|applicants|colleagues)\s+"
    r"(?:who\s+are\s+)?(?:based|located|living|residing)\b|"
    r"(?:employees|candidates|those|people|team members)\s+(?:who\s+are\s+)?"
    r"(?:based|located|living)\s+(?:in|near)\b)",
    re.I,
)
# The same kind of case rule, worded later in the sentence or naming the employees it covers.
CONDITIONAL_OFFICE_ELSEWHERE = re.compile(
    r"\bemployees (?:who are )?(?:based|located|living) in (?:our )?office locations\b"
    r"|^\W*our (?-i:[A-Z]{2,3}(?:/[A-Z]{2,3})*) employees\b",
    re.I,
)
OFFICE_OPTIONAL = re.compile(
    r"\b(?:no|without|optional|voluntary)\b.{0,45}\b(?:office|on[- ]site|in[- ]office)\b"
    r"|\b(?:office|on[- ]site|in[- ]office)\b.{0,45}"
    r"\b(?:not required|optional|voluntary)\b",
    re.I,
)


def workplace(job):
    provider = finding(
        "ELIGIBLE"
        if job.workplace_type == "remote"
        else "INELIGIBLE"
        if job.workplace_type in {"hybrid", "onsite"}
        else "UNVERIFIED",
        job.workplace_type,
        "normalized_workplace",
        "workplace_type",
    )
    if job.workplace_type == "unknown" and home_based_regions(job):
        provider = finding(
            "ELIGIBLE",
            json.dumps(job.location, ensure_ascii=False),
            "home_based_location",
            "location",
        )
    statements = clauses(job.description)
    required = [
        clause
        for clause in statements
        if OFFICE_REQUIRED.search(clause) and not OFFICE_OPTIONAL.search(clause)
    ]
    # "If the posting is onsite…" and "For candidates based in London…" state a rule for a
    # case that may not be this job or this candidate, so they cannot exclude the job.
    conditional = [
        c for c in required if CONDITIONAL_OFFICE.match(c) or CONDITIONAL_OFFICE_ELSEWHERE.search(c)
    ]
    mandatory = [
        finding("INELIGIBLE", clause, "mandatory_office_attendance")
        for clause in required
        if clause not in conditional
    ] + [finding("UNVERIFIED", clause, "conditional_office_attendance") for clause in conditional]
    waived = [
        finding("ELIGIBLE", clause, "office_attendance_waived")
        for clause in statements
        if re.search(
            r"\bno (?:mandatory |required )?(?:office|in[- ]office|on[- ]site) "
            r"(?:attendance|presence|visits?)(?: is required)?\b"
            r"|\b(?:office|in[- ]office|on[- ]site) (?:attendance|presence|visits?) "
            r"(?:is )?not required\b"
            r"|\bnot required to (?:work|attend|come).*\boffice\b",
            clause,
            re.I,
        )
    ]
    if mandatory and waived and job.workplace_type == "remote":
        return Decision(
            status="UNVERIFIED",
            reason="Posting both requires and waives office attendance",
            evidence=[e for item in [provider, *mandatory, *waived] for e in item.evidence],
            conflict=True,
        )
    # A concrete attendance obligation outweighs a provider's generic remote flag.
    decision = requirements(
        [provider, *mandatory], "Only fully remote roles fit the workplace preference"
    )
    offer = sponsorship_evidence(job) if decision.status == "INELIGIBLE" else None
    if offer:
        # Office work after a sponsored move is acceptable to the candidate.
        decision.status = "UNVERIFIED"
        decision.reason = "Office attendance is required, but the posting offers visa sponsorship or relocation help"
        decision.evidence.append(offer)
    return decision


def classify(job: Job) -> Classification:
    matches, category = relevance(job)
    exp, extracted = experience(job)
    decisions = {
        "category": category,
        "experience": exp,
        "geography": geography(job),
        "restrictions": employment(job),
        "workplace": workplace(job),
    }
    status = requirements(
        list(decisions.values()), "All independent screening dimensions apply"
    ).status
    return Classification(
        status=status,
        categories=matches,
        workplace_type=job.workplace_type,
        employment_types=job.employment_type,
        experience_requirements=extracted,
        decisions=decisions,
    )
