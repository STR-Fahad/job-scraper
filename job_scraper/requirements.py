"""Stable, lossless job-description items and checked model classifications."""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .candidate import sanitize_text
from .evidence import (
    EXTRA_TECHNOLOGIES,
    SKILL_ALIASES,
    EvidenceError,
    JobFinding,
    JobResponse,
    Segment,
    canonical_skill,
    resolve_job_requirements,
)
from .experience import minimum_months, parse_requirement

VERSION = "requirements-v4"
HEADINGS = {
    "requirements": "requirements",
    "required qualifications": "requirements",
    "minimum qualifications": "requirements",
    "qualifications": "qualifications",
    "responsibilities": "responsibilities",
    "what you'll do": "responsibilities",
    "nice to have": "preferred",
    "preferred qualifications": "preferred",
    "how it works": "process",
    "terms": "terms",
    "benefits": "benefits",
}
# Headings that END a "Nice to Have" block. An unrecognised heading keeps the section before it, so
# "Your Profile" after "Nice to Have" put a 5-8 year minimum under preferred (job 11130) and
# "What we offer" put perk lines there too. Used only while the section is preferred, so no other
# job's sections change (added 2026-12-02).
LEAVES_PREFERRED = {
    "your profile": "requirements",
    "your skills": "requirements",
    "your background": "requirements",
    "your qualifications": "requirements",
    "your experience": "requirements",
    "what you bring": "requirements",
    "what you'll bring": "requirements",
    "what you’ll bring": "requirements",
    "what you will bring": "requirements",
    "what we're looking for": "requirements",
    "what we’re looking for": "requirements",
    "what we are looking for": "requirements",
    "who you are": "requirements",
    "about you": "requirements",
    "skills and experience": "requirements",
    "skills & experience": "requirements",
    "what we offer": "benefits",
    "what we offer you": "benefits",
    "what we offer colleagues": "benefits",
    "perks": "benefits",
    "perks and benefits": "benefits",
    "perks & benefits": "benefits",
}
BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
TECH_ALIASES = {
    *[alias for aliases in SKILL_ALIASES.values() for alias in aliases],
    *EXTRA_TECHNOLOGIES,
}
TECH = re.compile(
    r"(?<!\w)(?:"
    + "|".join(re.escape(x) for x in sorted(TECH_ALIASES, key=len, reverse=True))
    + r")(?!\w)",
    re.I,
)
RESTRICTION = re.compile(
    r"\b(?:remote|location|country|citizen|residen|visa|sponsor|authori[sz]ation|"
    r"based in|work from|office|hybrid)\b",
    re.I,
)
# A restriction-flagged item may be discarded as nonreq only when every flagged sentence is
# pay information, equal-opportunity boilerplate or a bare label. Anything else (including a
# sentence that mixes pay with a hiring condition) keeps the strict restriction_discarded rule.
PAY = re.compile(
    r"\b(?:salary|salaries|pay|paid|compensation|remuneration|wages?|bonus(?:es)?|equity|ote)\b",
    re.I,
)
EQUAL_OPPORTUNITY = re.compile(
    r"\b(?:equal[- ]opportunity|affirmative action|eeo|discriminat\w*|harass\w*|"
    r"protected (?:class|classes|characteristics?|status)|without regard to|regardless of)\b",
    re.I,
)
HIRING_CONDITION = re.compile(
    r"\b(?:must|required?|requires?|requirements?|need(?:s)? to|have to|eligib\w+|"
    r"authori[sz]\w+|permits?|visas?|sponsor\w*|citizen\w*|right to work|hire[sd]?|hiring|"
    r"relocat\w+|apply|applications?|only (?:candidates|applicants|those)|"
    r"(?:candidates|applicants) (?:based|located|residing|living|who))\b",
    re.I,
)
LABEL = re.compile(r"[A-Za-z][A-Za-z &/'\u2019-]{0,40}:")
# Explicit hiring, residency or work-authorization wording that RESTRICTION does not list.
EXPLICIT_HIRING = re.compile(
    r"\b(?:authori[sz]ed to work|work(?:ing)? (?:permit|authori[sz]ation)|right to work|visas?|"
    r"sponsorship|citizens?|citizenship|only hire|eligible to work|"
    r"hire (?:candidates|applicants|people|anyone)|"
    r"(?:(?:only|exclusively)\s+(?:available|open)|(?:available|open)\s+(?:only|exclusively)|"
    r"limited|restricted)\s+(?:to|for)\s+(?:\w+\s+){0,4}?"
    r"(?:located|based|residing|living|residents?|citizens?)|"
    r"(?:available|open)\s+to\s+(?:\w+\s+){0,3}residents?\s+(?:of\s+[\w ]{1,30}\s+)?only|"
    r"(?:must|need to|required to|have to)\s+(?:\w+\s+){0,3}(?:reside|live|located|based|resident)\w*)\b",
    re.I,
)
# Equal-opportunity text lists citizenship and similar words; only these make it a condition.
EQUAL_OPPORTUNITY_CONDITION = re.compile(
    r"\b(?:must|authori[sz]ed to work|work (?:permit|authori[sz]ation)|right to work|visas?|"
    r"sponsor\w*|only hire)\b",
    re.I,
)


def restriction_like(text: str) -> bool:
    return bool(RESTRICTION.search(text) or EXPLICIT_HIRING.search(text))


def claim_text(text: str, limit: int = 200) -> str:
    """First `limit` characters, cut at a word boundary so the quote stays a phrase of the item."""
    if len(text) <= limit or text[limit].isspace():
        return text[:limit]
    cut = text[:limit].rsplit(None, 1)
    return cut[0] if len(cut) == 2 else text[:limit]


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?;])\s+|\n+", text) if x.strip()]


def discardable_location_text(text: str) -> bool:
    """True when nonreq cannot hide a hiring, residency or work-authorization condition."""
    for sentence in _sentences(text):
        if not restriction_like(sentence) or LABEL.fullmatch(sentence):
            continue
        if EQUAL_OPPORTUNITY.search(sentence) and not EQUAL_OPPORTUNITY_CONDITION.search(sentence):
            continue
        if PAY.search(sentence) and not HIRING_CONDITION.search(sentence):
            continue
        return False
    return True


AMBIGUOUS = re.compile(r"\b(?:at least one|either|ideally|such as|or equivalent)\b", re.I)
SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "requirement_id": {"type": "string"},
                    "parts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "kind": {"type": "string"},
                            },
                            "required": ["kind"],
                        },
                    },
                },
                "required": ["requirement_id", "parts"],
            },
        }
    },
    "required": ["items"],
}


@dataclass(frozen=True)
class TechnologyMention:
    text: str
    canonical: str
    start: int
    end: int
    negated: bool

    def public(self) -> dict:
        return {
            "text": self.text,
            "canonical": self.canonical,
            "start": self.start,
            "end": self.end,
            "negated": self.negated,
        }


def extract_technologies(text: str) -> tuple[TechnologyMention, ...]:
    """Return explicit technology words only, with local span and negation evidence."""
    output = []
    for hit in TECH.finditer(text):
        label = hit.group()
        if label.casefold() == "go" and label != "Go":
            continue
        prefix = text[max(0, hit.start() - 45) : hit.start()]
        suffix = text[hit.end() : hit.end() + 35]
        negated = bool(
            re.search(r"\b(?:no|not|without|never)\b(?:\W+\w+){0,4}\W*$", prefix, re.I)
            or re.match(r"\s+(?:is\s+)?not\s+required\b", suffix, re.I)
        )
        output.append(
            TechnologyMention(label, canonical_skill(label), hit.start(), hit.end(), negated)
        )
    return tuple(output)


@dataclass(frozen=True)
class RequirementItem:
    id: str
    text: str
    section: str
    start: int
    end: int
    start_line: int
    end_line: int
    heading: bool = False

    @property
    def technologies(self) -> tuple[TechnologyMention, ...]:
        return extract_technologies(self.text)

    def public(self) -> dict:
        return {
            "id": self.id,
            "text": self.text,
            "section": self.section,
            "start": self.start,
            "end": self.end,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "heading": self.heading,
            "technologies": [x.public() for x in self.technologies],
        }


class ItemPart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["req", "pref", "exp", "duty", "eligibility", "nonreq", "unresolved"]


class ItemClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement_id: str = Field(pattern=r"^[RL]\d{3,}$")
    parts: list[ItemPart] = Field(min_length=1)


class ClassifiedRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[ItemClassification]


def _heading(text: str) -> str | None:
    clean = re.sub(r"^[#*\s]+|[#:*\s]+$", "", text).casefold()
    return HEADINGS.get(clean)


def _leaves_preferred(text: str) -> str | None:
    clean = re.sub(r"^[#*\s]+|[#:*\s]+$", "", text).casefold()
    return LEAVES_PREFERRED.get(clean)


def extract_requirements(description: str) -> list[RequirementItem]:
    """Preserve every nonempty logical source item and its exact substring offsets."""
    lines = description.splitlines(keepends=True)
    entries = []
    position = 0
    for number, line in enumerate(lines, 1):
        end = position + len(line)
        if line.strip():
            entries.append((number, position, end, line))
        position = end
    groups = []
    for entry in entries:
        number, start, end, raw = entry
        text = raw.strip()
        section = _heading(text)
        if groups:
            previous = groups[-1]
            old = previous[-1][3].rstrip()
            continued = (
                previous[-1][0] + 1 == number
                and not BULLET.match(raw)
                and section is None
                and _heading(previous[0][3].strip()) is None
                and (
                    (raw[:1].isspace() and not BULLET.match(raw))
                    or text[:1].islower()
                    or old.endswith((",", ";", "and", "or", "/"))
                )
            )
            if continued:
                previous.append(entry)
                continue
        groups.append([entry])
    output = []
    current_section = "overview"
    for group in groups:
        first, last = group[0], group[-1]
        raw = description[first[1] : last[2]].rstrip("\r\n")
        heading = _heading(raw.strip())
        if heading is None and current_section == "preferred":
            heading = _leaves_preferred(raw.strip())
        if heading:
            current_section = heading
        output.append(
            RequirementItem(
                id=f"R{len(output) + 1:03d}",
                text=raw,
                section=current_section,
                start=first[1],
                end=first[1] + len(raw),
                start_line=first[0],
                end_line=last[0],
                heading=heading is not None,
            )
        )
    assert all(description[x.start : x.end] == x.text for x in output)
    return output


# Deterministic normalizations of the model's labels. Each one is limited to wording that
# clearly justifies it, keeps the model's original label in the saved assessment, and never
# turns a mandatory hiring condition into anything but a hiring condition.
AMBIGUOUS_POLICY = re.compile(
    r"\b(?:some|certain|specific|particular)\s+(?:roles?|positions?|jobs?)\s+"
    r"(?:may|might|can|could)\s+(?:carry|have|require|include|be subject to)\b"
    r"[^.]{0,60}\b(?:location|country|region)(?:[- ]based|[- ]specific)?\b"
    r"[^.]{0,40}\b(?:eligibility|requirements?|restrictions?)\b",
    re.I,
)
GLOBAL_HIRING = re.compile(
    r"\b(?:hires?|recruits?)\s+(?:new\s+)?(?:team members|people|employees|talent)\s+"
    r"(?:in|from|across)\s+(?:\w+\s+){0,2}countries\s+around\s+the\s+world\b"
    r"|^\W*all\s+(?:of\s+our\s+)?roles\s+are\s+remote\b",
    re.I,
)
HELP_WITH_LOCATION = re.compile(
    r"\b(?:talent acquisition|recruiting|recruitment|hr|people)\s+team\s+can\s+(?:help|answer)\b"
    r"[^.]{0,60}\blocation\b",
    re.I,
)
# Job-board footer text ("Find more English Speaking Jobs in Germany on Arbeitnow") describes
# the board's own listing, not a condition set by the employer.
SOURCE_FOOTER = re.compile(
    r"^\W*(?:(?:find|search)\s+)?(?:more\s+)?(?:english\s+speaking\s+)?jobs\s+in\s+[^\n]{1,60}\s+"
    r"on\s+arbeitnow\W*$",
    re.I,
)


def ambiguous_location_policy(text: str) -> bool:
    """True when every restriction-like sentence is a vague location policy (or a global
    hiring or "ask us" sentence) and at least one says roles *may* carry location rules."""
    vague = False
    for sentence in _sentences(text):
        if not restriction_like(sentence):
            continue
        if AMBIGUOUS_POLICY.search(sentence):
            vague = True
        elif not (GLOBAL_HIRING.search(sentence) or HELP_WITH_LOCATION.search(sentence)):
            return False
    return vague


def normalize_kinds(item: "RequirementItem", kinds: list[str]):
    """(new kinds, rule, reason) when the source wording justifies a deterministic change."""
    if item.heading:
        return None
    if kinds == ["nonreq"] and ambiguous_location_policy(item.text):
        return (
            ["unresolved"],
            "ambiguous_location_policy",
            "The text says some roles may carry location-based requirements; it neither states "
            "nor rules out a restriction for this job, so it stays unresolved.",
        )
    if kinds == ["eligibility"] and SOURCE_FOOTER.fullmatch(item.text.strip()):
        return (
            ["nonreq"],
            "source_site_footer",
            "Job-board footer text, not an employer hiring condition.",
        )
    return None


def resolve_classifications(
    response: ClassifiedRequirements,
    inventory: list[RequirementItem],
    profile: list[Segment],
    experience_years: float | None,
    catalog=None,
    *,
    experience_months: int | None = None,
    notes: list | None = None,
    allow_unscored: bool = False,
) -> list[dict]:
    by_id = {item.id: item for item in inventory}
    seen = set()
    findings = []
    problems: list[EvidenceError] = []  # every bad line is reported together, not one per try
    for index, assignment in enumerate(response.items):
        field = f"items[{index}]"
        item = by_id.get(assignment.requirement_id)
        kinds = [part.kind for part in assignment.parts]
        change = normalize_kinds(item, kinds) if item is not None else None
        if change:
            if notes is not None:
                notes.append(
                    {
                        "requirement_id": item.id,
                        "original": list(kinds),
                        "normalized": list(change[0]),
                        "rule": change[1],
                        "reason": change[2],
                    }
                )
            kinds = list(change[0])

        def fail(
            location: str,
            reason: str,
            source_item: RequirementItem | None = item,
            source_id: str = assignment.requirement_id,
            source_kinds: tuple[str, ...] = tuple(kinds),
        ) -> EvidenceError:
            context = (
                sanitize_text(source_item.text).replace("\n", " ")[:120] if source_item else None
            )
            return EvidenceError(
                "requirement_validation",
                location,
                reason,
                requirement_id=source_id,
                classification=",".join(source_kinds),
                source_context=context or None,
            )

        if item is None:
            problems.append(fail(field + ".requirement_id", "unknown_id"))
            continue
        if item.id in seen:
            problems.append(fail(field + ".requirement_id", "duplicate_id"))
            continue
        seen.add(item.id)
        if len(kinds) != len(set(kinds)):
            problems.append(fail(field + ".parts", "duplicate_kind"))
            continue
        if "nonreq" in kinds and len(kinds) != 1:
            problems.append(fail(field + ".parts", "contradictory_assignment"))
            continue
        if item.heading and kinds != ["nonreq"]:
            problems.append(fail(field, "heading_misclassified"))
            continue
        if item.section == "requirements" and not item.heading and "nonreq" in kinds:
            problems.append(fail(field, "mandatory_item_discarded"))
            continue
        if item.section == "preferred" and "req" in kinds:
            problems.append(fail(field, "preferred_marked_required"))
            continue
        if minimum_months(item.text) is not None and "exp" not in kinds:
            problems.append(fail(field, "experience_minimum_misclassified"))
            continue
        # Items from the structured location fields (section "location") say where the job is
        # based, so plain "Remote" or a bare city is legitimately nonreq; the judge quotes a
        # real condition as eligibility, and Module 2 already screens region lists.
        if (
            restriction_like(item.text)
            and "nonreq" in kinds
            and not item.heading
            and item.section != "location"
            and not discardable_location_text(item.text)
        ):
            problems.append(fail(field, "restriction_discarded"))
            continue
        positive = [mention for mention in item.technologies if not mention.negated]
        if positive and "unresolved" in kinds and not AMBIGUOUS.search(item.text):
            problems.append(fail(field, "clear_skill_marked_unresolved"))
            continue
        if (
            positive
            and item.section in {"requirements", "preferred"}
            and not any(kind in {"req", "pref"} for kind in kinds)
            and "unresolved" not in kinds
        ):
            problems.append(fail(field, "technical_item_misclassified"))
            continue
        for kind in kinds:
            if kind in {"req", "pref"}:
                labels = list(dict.fromkeys(mention.text for mention in positive)) or [
                    claim_text(item.text)
                ]
                findings.extend(
                    JobFinding(kind=kind, text=label, job_evidence_id=item.id) for label in labels
                )
            elif kind in {"exp", "duty", "eligibility", "unresolved"}:
                text = claim_text(item.text)
                if kind == "exp":
                    requirement = parse_requirement(item.text)
                    if requirement:
                        text = requirement.quote
                findings.append(JobFinding(kind=kind, text=text, job_evidence_id=item.id))
    if problems:
        first = problems[0]
        first.all_errors = problems
        raise first
    if seen != set(by_id):
        missing = sorted(set(by_id) - seen)[0]
        raise EvidenceError(
            "requirement_validation",
            "items",
            "missing_requirement_id",
            requirement_id=missing,
            source_context=sanitize_text(by_id[missing].text).replace("\n", " ")[:120],
        )
    segments = [Segment(x.id, f"description[{x.start_line}]", x.text) for x in inventory]
    return resolve_job_requirements(
        JobResponse(findings=findings),
        segments,
        profile,
        experience_years,
        catalog,
        experience_months=experience_months,
        preferred_segments=frozenset(x.id for x in inventory if x.section == "preferred"),
        allow_unscored=allow_unscored,
    )
