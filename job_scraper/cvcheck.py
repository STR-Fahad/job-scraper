"""Check a tailored CV's additions (`cv-v2`) against the approved profile, with no LaTeX.

The user's own CV stays whole: the writer sends only what to add and what to put first, and
`assemble` puts every original bullet, project and skill it did not mention back in its place. So
nothing can be left out. The original lines are the user's own and are not checked; every added
line is.

The same function runs in the cloud writer (`python -m job_scraper.cvcheck --repo . N`, on the
files `cvcloud` exports) and on this computer before anything is rendered. It needs only the
sanitized profile, the job's brief and `layout.json` (titles, headings, the original bullets,
projects and skills with their ids, and the room left, read from the user's `main.tex`; no contact
details).

What code can settle is an ERROR: wrong ids or evidence boundaries, numbers, qualifiers, units and
magnitudes absent from the cited lines, tool names absent from them, invented outcomes, headings and
skill categories outside the approved lists, internal notes, first person, markup, contact details,
duplicates, length. What only reading can settle is a REVIEW line (a strong verb, a number used for
another measure, a near-duplicate): the writer rewords it, or keeps it by listing its id in
`reviewed_warnings` with the cited words that support it. That is the writer's own reading, not a
verification; the user sees every kept one, and an error can never be confirmed away. Passing this check does not prove a CV is true; it proves the listed
mechanical properties.
"""

import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .candidate import EMAIL, PHONE, URL
from .evidence import ALIAS_TO_SKILL, SKILL_ALIASES, build_segments, technology_mentions

SCHEMA = "cv-v2"


class CVError(ValueError):
    """Nothing was written; `reasons` lists every problem found."""

    def __init__(self, reasons: list[str]):
        self.reasons = reasons
        super().__init__("; ".join(reasons))


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Bullet(_Strict):
    text: str = Field(min_length=1, max_length=420)
    sources: list[str] = Field(min_length=1, max_length=6)


class Group(_Strict):
    """Bullets of the main job under one heading: an original's id (kept as it is) or a new one."""

    heading: str = Field(default="", max_length=60)
    bullets: list[Bullet | str] = Field(min_length=1, max_length=8)


class KeptProject(_Strict):
    """An original project, optionally with new bullets after its own."""

    keep: str
    add: list[Bullet] = Field(default_factory=list, max_length=2)


class Project(_Strict):
    """A project from the profile that the original CV does not show."""

    name: str = Field(min_length=1, max_length=90)
    tech: list[str] = Field(min_length=1, max_length=9)
    bullets: list[Bullet] = Field(min_length=1, max_length=3)


class Skills(_Strict):
    category: str = Field(min_length=1, max_length=40)
    items: list[str] = Field(min_length=1, max_length=20)


class ReviewedWarning(_Strict):
    """A REVIEW line the writer kept after rereading the cited text; not an independent check."""

    id: str = Field(min_length=3, max_length=200)
    evidence: str = Field(min_length=12, max_length=400)  # verbatim from the bullet's cited text


class CVContent(_Strict):
    schema_version: str = Field(alias="schema", pattern=r"^cv-v2$")
    job_id: int
    job_fingerprint: str
    profile_hash: str
    # Best match first. Whatever these lists leave out follows in the original order.
    experience: list[Group] = Field(default_factory=list, max_length=7)
    projects: list[KeptProject | Project] = Field(default_factory=list, max_length=10)
    skills: list[Skills] = Field(default_factory=list, max_length=10)
    # REVIEW lines the writer kept, each with the cited words that support it (optional, additive).
    reviewed_warnings: list[ReviewedWarning] = Field(default_factory=list, max_length=40)


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: dict[str, str] = field(default_factory=dict)  # id -> message
    cited: dict[str, str] = field(default_factory=dict)  # warning id -> the text it was checked on
    added_lines: dict[str, float] = field(default_factory=dict)  # page -> lines
    confirmed: dict[str, dict] = field(default_factory=dict)  # writer-confirmed, with evidence

    def open_warnings(self) -> dict[str, str]:
        """Warnings the writer has not confirmed with a quote (all of them before `confirm`)."""
        return {k: v for k, v in self.warnings.items() if k not in self.confirmed}

    def confirm(self, reviewed: list) -> None:
        """Accept the writer's confirmations that quote the warning's own cited text.

        Only REVIEW lines can be confirmed: an error id is not a warning and stays an error. A
        confirmation is the writer's reading, kept apart from checks code could make."""
        for item in reviewed:
            if item.id not in self.warnings:
                continue  # an error, or a warning that no longer applies
            cited = _fold(self.cited.get(item.id, ""))
            if len(_fold(item.evidence)) < 12 or _fold(item.evidence) not in cited:
                self.errors.append(f"{item.id}: confirmation_evidence_not_in_cited_text")
                continue
            self.confirmed[item.id] = {"warning": self.warnings[item.id], "evidence": item.evidence}


def read_content(path: Path) -> CVContent:
    try:
        return CVContent.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as error:
        raise CVError([f"unreadable_cv_file: {error}"]) from None


# --- the whole CV: the original plus the additions -------------------------------------------


@dataclass
class Assembled:
    """The CV to print. A bullet is an original's id or a new `Bullet`."""

    groups: list[tuple[str, list]]
    projects: list[tuple[dict | None, Project | None, list[Bullet]]]  # original, new, added
    skills: list[tuple[str, list[str]]]


def assemble(content: CVContent, original: dict) -> Assembled:
    """The writer's order and additions, completed with every original line it did not mention."""
    listed = {b for g in content.experience for b in g.bullets if isinstance(b, str)}
    groups = [(g.heading, list(g.bullets)) for g in content.experience]
    by_heading = {_fold(heading): bullets for heading, bullets in groups}
    for group in original["groups"]:
        rest = [b["id"] for b in group["bullets"] if b["id"] not in listed]
        if not rest:
            continue
        if _fold(group["heading"]) in by_heading:
            by_heading[_fold(group["heading"])].extend(rest)
        else:
            groups.append((group["heading"], rest))
    own = {p["id"]: p for p in original["projects"]}
    projects: list = []
    for item in content.projects:
        if isinstance(item, Project):
            projects.append((None, item, []))
        elif item.keep in own:
            projects.append((own.pop(item.keep), None, list(item.add)))
    projects += [(p, None, []) for p in own.values()]
    rows = {_fold(row["category"]): row for row in original["skills"]}
    skills = []
    for row in content.skills:
        kept = rows.pop(_fold(row.category), {"items": []})["items"]
        names = {_fold(i) for i in row.items}
        skills.append((row.category, [*row.items, *(i for i in kept if _fold(i) not in names)]))
    skills += [(row["category"], list(row["items"])) for row in rows.values()]
    return Assembled(groups, projects, skills)


# --- text helpers --------------------------------------------------------------------------


def plain(text: str) -> str:
    return text.replace("**", "")


def _fold(text: str) -> str:
    return " ".join(plain(text).casefold().split())


def _has(haystack: str, term: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(_fold(term))}(?!\w)", haystack) is not None


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z][a-z0-9+#'-]*(?:\.[a-z0-9]+)*", _fold(text))


# --- numbers -------------------------------------------------------------------------------

# Bounds are kept apart: "100+" and "at least 100" mean 100 or more; "more than 100" and "over 100"
# mean strictly above 100. The same split holds below ("up to" versus "under").
AT_LEAST = ("at least", "a minimum of", "minimum of", "upwards of")
MORE_THAN = ("more than", "over", "in excess of", "above")
AT_MOST = ("up to", "at most", "a maximum of", "maximum of")
LESS_THAN = ("under", "less than", "fewer than", "below")
APPROX = ("approximately", "approx.", "about", "around", "roughly", "nearly", "~", "≈")
SMALL = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}  # fmt: skip
SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
MAGNITUDES = ("dozens", "hundreds", "thousands", "millions", "billions", "trillions")
SPELLED = re.compile(
    r"\b(?:"
    + "|".join([*SMALL, *SCALES])
    + r")(?:[\s-]+(?:"
    + "|".join([*SMALL, *SCALES])
    + r"))*\b",
    re.I,
)
COMPARATIVES = {"times", "faster", "slower", "more", "less", "higher", "lower", "better", "total"}
STOP = {"the", "and", "for", "with", "from", "into", "across", "of", "to", "in", "a", "an", "by"}


@dataclass
class Claim:
    raw: str
    value: float
    qualifier: str | None  # lower, upper, approx
    unit: str | None  # percent, multiple
    after: list[str]  # the words that follow, for the context check
    near: set[str]  # words around it, for matching a cited claim's context


def _qualifier(before: str, plus: bool, after: str = "") -> str | None:
    """at_least, more_than, at_most, less_than or approx; None for an exact figure."""
    if plus or re.match(r"\s?or (?:more|above|higher)\b", after, re.I):
        return "at_least"
    if re.match(r"\s?or (?:less|fewer|below)\b", after, re.I):
        return "at_most"
    tail = before.casefold().rstrip()
    groups = (
        ("at_least", AT_LEAST),
        ("more_than", MORE_THAN),
        ("at_most", AT_MOST),
        ("less_than", LESS_THAN),
        ("approx", APPROX),
    )
    for name, words in groups:
        if any(re.search(rf"(?<![\w]){re.escape(w)}$", tail) for w in words):
            return name
    return None


def _stems(words) -> set[str]:
    return {w[:5] for w in words if w not in STOP and len(w) > 2}


def _claim(text, start, end, value, raw, plus=False, unit=None) -> Claim:
    clause = re.split(r"[,;:()]|\.\s", text[end : end + 60])[0]
    after = [w for w in _words(clause) if w not in STOP and w not in COMPARATIVES][:2]
    near = _stems(_words(text[max(0, start - 50) : end + 70]))
    qualifier = _qualifier(text[max(0, start - 20) : start], plus, text[end : end + 12])
    return Claim(raw, value, qualifier, unit, after, near)


def claims(text: str) -> list[Claim]:
    """Every number a text states: digits (100+, 30K+, 1,000, 2.66%, 5×) and spelled-out ones."""
    text = plain(text)
    found = []
    for hit in re.finditer(r"(?<![\w.#])\d[\d,]*(?:\.\d+)?", text):
        raw, end = hit.group().rstrip(",."), hit.start() + len(hit.group().rstrip(",."))
        rest = text[end:]
        scale = re.match(r"\s?([kKmM])(?![A-Za-z])", rest)
        if scale:
            end += scale.end()
            rest = text[end:]
        elif re.match(r"\.?[A-Za-z_]", rest) and not re.match(r"(?:x|×)(?![A-Za-z0-9])", rest):
            continue  # part of a name or version: 7.x, 2nd, 3D
        tail = re.match(r"\s?(\+)?\s?(%|×|x(?![A-Za-z0-9])|times\b|percent\b)?\s?(\+)?", rest)
        plus = bool(tail.group(1) or tail.group(3))
        unit = tail.group(2)
        unit = (
            "percent"
            if unit in ("%", "percent")
            else "multiple"
            if unit in ("×", "x", "times")
            else None
        )
        try:
            value = float(raw.replace(",", ""))
        except ValueError:
            continue
        if scale:
            value *= {"k": 1_000, "m": 1_000_000}[scale.group(1).lower()]
        found.append(_claim(text, hit.start(), end + tail.end(), value, raw, plus, unit))
    for hit in SPELLED.finditer(text):
        total, current = 0, 0
        for word in re.split(r"[\s-]+", hit.group().casefold()):
            if word in SMALL:
                current += SMALL[word]
            elif word == "hundred":
                current = max(current, 1) * 100
            else:
                total += max(current, 1) * SCALES[word]
                current = 0
        value = total + current
        rest = text[hit.end() :]
        unit = "multiple" if re.match(r"\s?times\b", rest) else None
        unit = "percent" if re.match(r"\s?percent\b", rest) else unit
        found.append(_claim(text, hit.start(), hit.end(), value, hit.group(), False, unit))
    return found


def number_problems(text: str, cited: str, where: str, report: Report) -> None:
    mine, theirs = claims(text), claims(cited)
    for claim in mine:
        same = [c for c in theirs if math.isclose(c.value, claim.value)]
        if not same:
            report.errors.append(f"{where}: number_not_in_source '{claim.raw}'")
            continue
        same_unit = [c for c in same if c.unit == claim.unit]
        if not same_unit:
            report.errors.append(f"{where}: number_measure_changed '{claim.raw}'")
            continue
        fits = [
            c
            for c in same_unit
            if c.qualifier == claim.qualifier
            or (claim.qualifier == "approx" and c.qualifier is None)
        ]
        if not fits:
            source = same_unit[0].qualifier
            code = (
                "qualifier_dropped"
                if claim.qualifier is None
                else "qualifier_added"
                if source is None
                else "qualifier_changed"
            )
            mine = claim.qualifier or "exact"
            report.errors.append(
                f"{where}: {code} '{claim.raw}' (source: {source or 'exact'}, here: {mine})"
            )
            continue
        if claim.after and not any(_stems(claim.after) & c.near for c in fits):
            report.warnings[f"{where}:number_context:{claim.raw}"] = (
                f"'{claim.raw} {' '.join(claim.after)}': check the number measures the same thing "
                "as in the cited line"
            )
    low = _fold(cited)
    for word in MAGNITUDES:
        if _has(_fold(text), word) and not _has(low, word):
            report.errors.append(f"{where}: magnitude_not_in_source '{word}'")


# --- names, verbs, outcomes ----------------------------------------------------------------

# Named tools that job postings ask for but the profile may lack (lowercase spellings count too).
KNOWN_TECH = (
    "Java", "Spring", "Spring Boot", "Kafka", "Kubernetes", "k8s", "Terraform", "Ansible",
    "GraphQL", "gRPC", "RabbitMQ", "Celery", "Django", "Flask", "FastAPI", "Angular", "Vue",
    "Vue.js", "Next.js", "Nuxt", "Svelte", "Swift", "Kotlin", "Rust", "Scala", "C#", ".NET",
    "Laravel", "Symfony", "Spark", "Hadoop", "Airflow", "Snowflake", "BigQuery", "Databricks",
    "dbt", "GCP", "Google Cloud", "Azure", "DynamoDB", "Cassandra", "Elixir", "Phoenix",
    "Erlang", "Jenkins", "Helm", "Prometheus", "Grafana", "Datadog", "Flutter", "Dart",
    "Unity", "Unreal", "Solidity", "Pinecone", "LlamaIndex", "Kinesis", "SQS", "SNS", "ECS",
    "EKS", "EC2", "CloudFormation", "Pulumi", "OpenShift", "Nginx", "Oracle", "SQL Server",
    "MSSQL", "Cobol", "Perl", "Haskell", "Clojure", "Julia", "MATLAB", "Salesforce", "SAP",
    "Shopify", "Magento", "Webflow", "Zapier", "Vertex AI", "SageMaker", "Bedrock",
    "Anthropic", "Claude API", "MLflow", "Kubeflow", "Ray", "vLLM", "CUDA", "Triton",
)  # fmt: skip
GENERIC_SKILL_WORDS = {
    "webhooks", "embeddings", "authentication", "authorization", "transformers", "gan", "vae",
    "xai", "nlp", "ner", "fine-tuning", "rag", "llms", "linux",
}  # fmt: skip
CASE_SENSITIVE = {
    "Go",
    "Expo",
    "Cursor",
    "Joi",
    "Argo",
    "Ray",
    "Unity",
    "Dart",
    "Phoenix",
    "Spring",
}
STRONG_VERBS = re.compile(
    r"\b(led|lead|leading|architected|owned|owning|directed|spearheaded|managed|oversaw|"
    r"oversee|headed|championed|pioneered|drove|founded|launched|single-handedly)\b",
    re.I,
)
WEAK_MARKERS = re.compile(
    r"\b(assisted|supported|helped|contributed|contributing|participated|shadowed|team)\b", re.I
)
SCOPE_WORDS = re.compile(
    r"\b(entire|all|every|company-wide|organization-wide|organisation-wide|sole|solely|"
    r"independently|end-to-end)\b",
    re.I,
)
OUTCOMES = {
    "improvement": r"improv|boost|faster|speed(?:ed|ing)? up|accelerat|enhanc",
    "reduction": r"reduc|\bcut|lower(?:ed|ing)\b|decreas|\bsav(?:ed|ing|ings)\b|minimi|eliminat|"
    r"prevent|halv",
    "growth": r"increas|\bgrew\b|\bgrow|doubl|tripl|\braised?\b",
}
STYLE_WORDS = re.compile(
    r"\b(delve|tapestry|testament|showcas\w*|pivotal|seamless\w*|cutting-edge|world-class|"
    r"leverag\w*|spearhead\w*|synerg\w*|passionate|results-driven|proven track record|"
    r"groundbreaking|game-chang\w*|state-of-the-art|innovative|dynamic|fostered|robust|"
    r"successfully|effectively|various|utiliz\w*)\b",
    re.I,
)
SHALLOW_ING = re.compile(
    r",\s*(ensuring|enabling|driving|highlighting|underscoring|showcasing|reflecting|"
    r"demonstrating|fostering|empowering|resulting in)\b",
    re.I,
)
INTERNAL_NOTES = re.compile(
    r"\(?\bsources?:|github repo|private repo|\bcommits?\b|pull requests? #|\bPRs? #|"
    # counts of pull requests or contributors ("116 pull requests", "12 PRs", "12 teammates' ...")
    r"\b\d[\d,]*\+?\s+(?:\w+\s+)?(?:pull requests?|PRs)\b|"
    r"\b\d+\+?\s+(?:teammates|contributors)\b|"
    r"collaborator|\bREADME\b|AGENTS\.md|CLAUDE\.md|\bP-[0-9a-f]{12}\b|profile hash|fingerprint|"
    # a README remark reworded ("The project documents a shared workflow ...", seen 2026-12-17)
    r"\b(?:project|repo|repository|codebase) (?:documents|describes)\b|"
    r"\b(?:session )?transcripts? (?:is|are) included\b|\bin the repo\b",
    re.I,
)
# "Built with Claude Code": an evidence note, except for a vacancy that asks how the candidate uses
# AI coding tools (the brief's `asks_for_ai_coding_tools`); the claim checks still need the source.
AI_TOOL_NOTE = re.compile(
    r"with (?:claude|codex|chatgpt|copilot|cursor)|(?:claude|codex|chatgpt)'?s? assistance", re.I
)
FIRST_PERSON = re.compile(r"\b(I|I'm|I've|me|my|mine|we|our|ours|us)\b")
RESIDUE = re.compile(
    r"\b(here is|here's|as an ai|i hope|let me know|certainly|great question|in summary|"
    r"this cv|this resume)\b",
    re.I,
)
# `$` is allowed only before a figure ($64.9); anywhere else it would start LaTeX maths.
MARKUP = re.compile(r"`|__|\\|<[a-z/]|\[[^\]]*\]\(|^#|\$(?!\d)|(?<!\*)\*(?!\*)", re.M)
# Signs that read as notes instead of a CV: ×, ≈, ~, →, "5x", a loose " + ". Real names (C++,
# FaceForensics++) and counts written like "100+" keep their plus (user decision 2026-12-23).
KEPT_PLUS = re.compile(r"[A-Za-z]\w*\+\+(?!\+)|\d[\d.,]*[KMB]?\+(?!\+)")
ODD_SIGN = re.compile(r"[+×✕✖∗≈~±→⇒≥≤=]|\b\d+(?:\.\d+)?x\b")
PROFICIENCY = re.compile(
    r"\b(expert|advanced|proficient|mastery|master|specialist|fluent|senior|guru|ninja)\b", re.I
)


# "Spring 2025", "Spring '25", "Spring semester": the season, not the Java framework. The profile's
# coursework dates made the check demand Spring in three CVs (2026-12-23).
SEASON = r"(?!,?\s+(?:of\s+)?(?:(?:19|20)\d\d\b|['’]\d\d\b|(?:semester|term|intake|break)\b))"


def _one_term_in(term: str, text: str) -> bool:
    if term in CASE_SENSITIVE:
        season = SEASON if term == "Spring" else ""
        return re.search(rf"(?<![\w.]){re.escape(term)}(?![\w]){season}", plain(text)) is not None
    return _has(_fold(text), term)


def _term_in(term: str, text: str) -> bool:
    """`term` or one of its known spellings (TS for TypeScript, RESTful APIs for REST APIs)."""
    canonical = ALIAS_TO_SKILL.get(term.casefold())
    spellings = {term, *(SKILL_ALIASES.get(canonical, ()))} if canonical else {term}
    if term.casefold().startswith("restful"):
        spellings |= set(SKILL_ALIASES["rest api"])
    return any(_one_term_in(s, text) for s in spellings if len(s) > 2 or s == term)


def tool_terms(profile: dict, posting: list[str] | tuple = ()) -> list[str]:
    """Tool and product names a bullet may only use when its cited lines name them."""
    terms = set(KNOWN_TECH) | {t for t in posting if t}
    for item in [*profile.get("skills", []), *profile.get("technologies", [])]:
        named = len(item.split()) == 1 or re.search(r"[0-9.+#/]|[a-z][A-Z]|[A-Z]{2}", item)
        if named and item.casefold() not in GENERIC_SKILL_WORDS:
            terms.add(item)
    return sorted(terms, key=len, reverse=True)


def _names(text: str) -> set[str]:
    """Capitalised or oddly shaped words (a sentence's first word only when its shape says so)."""
    found = {hit.group() for hit in technology_mentions(text)}
    for sentence in re.split(r"(?<=[.;:])\s+", plain(text)):
        words = re.findall(r"[A-Za-z][A-Za-z0-9+#]*(?:[.'’-][A-Za-z0-9+#]+)*", sentence)
        for index, word in enumerate(words):
            shaped = any(c.isupper() for c in word[1:]) or any(c in "+#0123456789" for c in word)
            if shaped or (index and word[0].isupper()):
                found.add(word)
    return {re.sub(r"['’]s$", "", word) for word in found}


def claim_problems(text: str, cited: str, where: str, terms, report: Report) -> None:
    """Every claim check for one bullet against the text it cites."""
    number_problems(text, cited, where, report)
    low = _fold(cited)
    used = set()
    for term in terms:
        if _term_in(term, text) and not _term_in(term, cited):
            if not any(term.casefold() in u.casefold() for u in used):
                report.errors.append(f"{where}: tool_not_in_source '{term}'")
            used.add(term)
    for name in sorted(_names(text)):
        folded = _fold(name)
        if any(folded in u.casefold() for u in used):
            continue
        if not (_has(low, folded) or _has(low, folded.removesuffix("s")) or folded in low):
            report.errors.append(f"{where}: name_not_in_source '{name}'")
    for family, pattern in OUTCOMES.items():
        if re.search(pattern, _fold(text)) and not re.search(pattern, low):
            report.errors.append(f"{where}: outcome_not_in_source ({family})")
    for hit in {m.group().casefold() for m in STRONG_VERBS.finditer(plain(text))}:
        stem = re.sub(r"(?:ing|ed|s)$", "", hit)  # owning / owned / owns: the same verb
        if re.search(rf"\b{re.escape(hit[:4])}", low) or (
            len(stem) >= 3 and re.search(rf"\b{re.escape(stem)}", low)
        ):
            continue
        if WEAK_MARKERS.search(cited):
            report.errors.append(
                f"{where}: ownership_raised '{hit}' (the source says it assisted or supported)"
            )
        else:
            report.warnings[f"{where}:strong_verb:{hit}"] = (
                f"'{hit}' is stronger than the cited text; confirm it states this ownership"
            )
    for hit in {m.group().casefold() for m in SCOPE_WORDS.finditer(plain(text))}:
        if not _has(low, hit):
            report.warnings[f"{where}:scope:{hit}"] = f"'{hit}' widens the scope of the source"
    for hit in {m.group().casefold() for m in STYLE_WORDS.finditer(plain(text))}:
        if not _has(low, hit):
            report.warnings[f"{where}:style:{hit}"] = f"'{hit}' reads as filler or praise"
    hit = SHALLOW_ING.search(plain(text))
    if hit and not _has(low, hit.group(1)):
        report.warnings[f"{where}:ing_ending"] = f"', {hit.group(1)} ...' implies a result"


def is_phone(text: str) -> bool:
    """A phone-shaped run of at least 10 digits (a year range such as 2023-2024 is not one)."""
    return any(sum(c.isdigit() for c in m.group()) >= 10 for m in PHONE.finditer(text))


def odd_sign(text: str) -> str | None:
    """The first math or note sign that does not belong in a CV line, if any."""
    found = ODD_SIGN.search(KEPT_PLUS.sub("", text.replace("**", "")))
    return found.group() if found else None


def form_problems(text: str, where: str, report: Report, *, ai_note_ok: bool = False) -> None:
    """Problems of form any CV string can have."""
    if text.count("**") % 2:
        report.errors.append(f"{where}: unbalanced_bold")
    elif text.startswith("**") and text.endswith("**") and text.count("**") == 2:
        report.errors.append(f"{where}: whole_bullet_bold")
    bold = "".join(re.findall(r"\*\*(.+?)\*\*", text))
    if bold and len(bold) > 0.6 * len(plain(text)):
        report.warnings[f"{where}:heavy_bold"] = "more than half the bullet is bold"
    if MARKUP.search(text.replace("**", "")):
        report.errors.append(f"{where}: unsupported_markup")
    if sign := odd_sign(text):
        report.errors.append(
            f"{where}: out_of_place_sign '{sign}': write it in words ('and', 'about', 'times')"
        )
    if INTERNAL_NOTES.search(text):
        report.errors.append(f"{where}: internal_note '{INTERNAL_NOTES.search(text).group()}'")
    if not ai_note_ok and AI_TOOL_NOTE.search(text):
        report.errors.append(f"{where}: internal_note '{AI_TOOL_NOTE.search(text).group()}'")
    if FIRST_PERSON.search(plain(text)) or re.search(r"\b(?:my|our|we)\b", _fold(text)):
        report.errors.append(f"{where}: first_person")
    if RESIDUE.search(plain(text)):
        report.errors.append(f"{where}: chat_residue")
    if EMAIL.search(text) or URL.search(text) or is_phone(text):
        report.errors.append(f"{where}: contact_or_link")


# --- layout budget -------------------------------------------------------------------------

# The original CV fills two pages, so only the room won by tighter spacing is left. Page 1 holds the
# education and the main job, page 2 the older jobs, projects and skills. Lines are bullet lines.
BULLET_CHARS = 104  # characters per bullet line at the template's \small size
BOLD_WIDTH = 1.1  # bold text is wider
HEADING_LINES = 1.5
SKILL_CHARS = 112
MAX_NEW_BULLETS = 6
MAX_NEW_SKILLS = 10


def _width(text: str) -> float:
    bold = sum(len(part) for part in re.findall(r"\*\*(.+?)\*\*", text))
    return len(plain(text)) + (BOLD_WIDTH - 1) * bold


def _bullet_lines(bullets) -> int:
    return sum(math.ceil(_width(b.text) / BULLET_CHARS) for b in bullets if isinstance(b, Bullet))


def _skill_lines(category: str, items: list[str]) -> int:
    return math.ceil((len(category) + 2 + len(", ".join(items))) / SKILL_CHARS)


def added_lines(content: CVContent, original: dict) -> dict[str, float]:
    """Lines the additions put on each page, beyond the original CV."""
    whole = assemble(content, original)
    own_headings = {_fold(g["heading"]) for g in original["groups"]}
    first = sum(
        _bullet_lines(bullets) + (HEADING_LINES if _fold(heading) not in own_headings else 0)
        for heading, bullets in whole.groups
    )
    second = sum(
        _bullet_lines(added) + (HEADING_LINES + _bullet_lines(new.bullets) if new else 0)
        for _, new, added in whole.projects
    )
    second += sum(_skill_lines(*row) for row in whole.skills) - sum(
        _skill_lines(row["category"], row["items"]) for row in original["skills"]
    )
    return {"1": round(first, 1), "2": round(second, 1)}


# --- the check -----------------------------------------------------------------------------


def _entries(by_id, bullet: Bullet, group: str, where: str, report: Report) -> set[int]:
    found = set()
    for source in bullet.sources:
        segment = by_id.get(source)
        if segment is None:
            report.errors.append(f"{where}: unknown_profile_id {source}")
            continue
        match = re.match(rf"{group}\[(\d+)\]", segment.field)
        if not match:
            report.errors.append(f"{where}: source {source} is not from {group}")
            continue
        found.add(int(match.group(1)))
    return found


ALREADY_SAID = 0.8  # share of a new bullet's words that one original bullet already has


def _content_words(text: str) -> set[str]:
    return {w for w in _stems(_words(text)) if len(w) > 3}


def _unversioned(skill: str) -> str:
    """'Elasticsearch 7.x' and 'Elasticsearch 8' are the same skill."""
    return re.sub(r"\s+v?\d[\w.]*$", "", _fold(skill))


def _same_project(name: str, profile_text: str) -> bool:
    return _fold(_project_heading(profile_text)).startswith(_fold(name))


def _project_heading(text: str) -> str:
    return text.split(" | ")[0] if " | " in text else text.split("\n")[0]


def _without_notes(text: str) -> str:
    return re.sub(r"\((?:Sources?|My GitHub)[^)]*\)", "", text)


# "Name | tech, tech" must fit one line or it runs past the right margin (it does not wrap).
# Calibrated on real renders 2026-12-17: 114.6 fitted (the user's own longest heading), 125.6
# ran off the page. The bold name is about 10% wider than the italic tech list.
PROJECT_HEADING_WIDTH = 116


TEAM_SUFFIX = re.compile(r"\s*\(team project\)$", re.I)  # allowed after a team project's name


TAKE_HOME = re.compile(r"\b(?:take-home|assessment)\b", re.I)
COMPANY_FILLER = {
    "labs",
    "group",
    "technologies",
    "technology",
    "limited",
    "gmbh",
    "systems",
    "engineering",
    "software",
    "solutions",
    "services",
    "company",
    "health",
}


def own_assessment(project_text: str, company: str) -> bool:
    """The project was a take-home test set by the company this CV goes to."""
    if not TAKE_HOME.search(project_text):
        return False
    words = [w for w in re.findall(r"[a-z0-9]{4,}", _fold(company)) if w not in COMPANY_FILLER]
    return any(re.search(rf"\b{re.escape(w)}\b", _fold(project_text)) for w in words)


def heading_width(project: Project) -> float:
    return len(project.name) * 1.1 + 3 + len(", ".join(project.tech))


def check(content: CVContent, profile: dict, layout: dict, brief: dict | None = None) -> Report:
    """Every mechanical check of a written CV. `profile` is `judge.profile_data` output."""
    report = Report()
    if content.profile_hash != profile["profile_hash"]:
        report.errors.append("profile_changed: write the CV again from the current profile")
    if brief is not None:
        if content.job_id != brief["job_id"]:
            report.errors.append("wrong_job_id")
        if content.job_fingerprint != brief["fingerprint"]:
            report.errors.append("job_changed: write the CV again from the current posting")
    data = profile["profile"]
    _, people = build_segments({"description": ""}, data)
    by_id = {segment.id: segment for segment in people}
    terms = tool_terms(data, (brief or {}).get("posting_technologies", ()))
    skills = {_fold(s) for s in [*data.get("skills", []), *data.get("technologies", [])]}
    headings = {_fold(h) for h in layout["headings"]}
    original = layout["original"]
    own_lines = [b["text"] for g in original["groups"] for b in g["bullets"]]
    own_lines += [text for p in original["projects"] for text in p["bullets"]]
    own_words = [_content_words(text) for text in own_lines]
    seen: dict[str, str] = {}

    def cited_text(bullet, group, indexes) -> str:
        cited = " ".join(by_id[s].text for s in bullet.sources if s in by_id)
        heads = " ".join(data[group][i]["text"].split("\n")[0] for i in indexes)
        return _without_notes(f"{cited} {heads}")

    ai_note_ok = bool((brief or {}).get("asks_for_ai_coding_tools"))

    def bullet(b: Bullet, where: str, cited: str) -> None:
        form_problems(b.text, where, report, ai_note_ok=ai_note_ok)
        claim_problems(b.text, cited, where, terms, report)
        for key in report.warnings:
            if key.startswith(where + ":"):
                report.cited.setdefault(key, cited)
        mine = _content_words(b.text)
        for text, words in zip(own_lines, own_words, strict=True):
            if mine and len(mine & words) / len(mine) >= ALREADY_SAID:
                report.errors.append(
                    f"{where}: already_on_the_cv '{text[:60]}...': add work the original leaves out"
                )
                break
        key = " ".join(_words(b.text))
        if key in seen:
            report.errors.append(f"{where}: duplicate_of {seen[key]}")
        for other_key, other in seen.items():
            mine, theirs = set(key.split()), set(other_key.split())
            if mine and len(mine & theirs) / len(mine | theirs) >= 0.75 and key != other_key:
                report.warnings[f"{where}:near_duplicate"] = f"close to {other}"
                break
        seen[key] = where

    title = layout["titles"][0]  # additions go to the main job; the older jobs print as they are
    home = {b["id"]: _fold(g["heading"]) for g in original["groups"] for b in g["bullets"]}
    own_headings = set(home.values())
    kept: set[str] = set()
    used_headings: set[str] = set()
    for group in content.experience:
        heading = _fold(group.heading)
        name = group.heading or "no heading"
        if heading not in headings | own_headings:
            report.errors.append(f"heading_not_allowed '{group.heading}'")
        if heading in used_headings:
            report.errors.append(f"heading_used_twice '{group.heading}'")
        used_headings.add(heading)
        number = 0
        for item in group.bullets:
            if isinstance(item, str):
                if item not in home:
                    report.errors.append(f"{name}: unknown_original_bullet '{item[:60]}'")
                elif item in kept:
                    report.errors.append(f"{name}: original_bullet_used_twice {item}")
                elif home[item] != heading and heading in own_headings:
                    report.errors.append(
                        f"{name}: moved_under_another_original_heading {item}: keep it under its "
                        "own heading, or under a heading the original does not use"
                    )
                kept.add(item)
                continue
            number += 1
            where = f"{name} +{number}"
            indexes = _entries(by_id, item, "experience", where, report)
            if any(not data["experience"][i]["text"].startswith(title) for i in indexes):
                report.errors.append(f"{where}: cites_a_different_job")
            bullet(item, where, cited_text(item, "experience", indexes))
    whole = assemble(content, original)
    printed = {_fold(heading) for heading, _ in whole.groups}
    report.errors += [
        f"original_heading_emptied '{g['heading']}': leave at least one of its bullets there"
        for g in original["groups"]
        if _fold(g["heading"]) not in printed
    ]

    own_projects = {p["id"]: p for p in original["projects"]}
    kept_projects: set[str] = set()
    for project in content.projects:
        if isinstance(project, Project):
            continue
        if project.keep not in own_projects:
            report.errors.append(f"unknown_original_project '{project.keep[:60]}'")
            continue
        if project.keep in kept_projects:
            report.errors.append(f"original_project_used_twice {project.keep}")
        kept_projects.add(project.keep)
        name = own_projects[project.keep]["name"]
        for number, item in enumerate(project.add, 1):
            where = f"{name} +{number}"
            found = _entries(by_id, item, "projects", where, report)
            if any(not _same_project(name, data["projects"][i]["text"]) for i in found):
                report.errors.append(f"{where}: cites_a_different_project")
            bullet(item, where, cited_text(item, "projects", found))

    new_projects = [p for p in content.projects if isinstance(p, Project)]
    for project in new_projects:
        indexes: set[int] = set()
        for number, item in enumerate(project.bullets, 1):
            where = f"{project.name} {number}"
            found = _entries(by_id, item, "projects", where, report)
            indexes |= found
            bullet(item, where, cited_text(item, "projects", found))
        if len(indexes) != 1:
            report.errors.append(f"{project.name}: bullets_must_come_from_one_project")
            continue
        text = data["projects"][next(iter(indexes))]["text"]
        source = _fold(_without_notes(text))
        if own_assessment(text, (brief or {}).get("company") or ""):
            report.errors.append(
                f"{project.name}: own_assessment: this company set this project as its test; "
                "use another project"
            )
        heading = _project_heading(text)
        own_name = TEAM_SUFFIX.sub("", plain(project.name))
        if not re.match(rf"{re.escape(own_name)}(?![\w])", heading):
            report.errors.append(f"{project.name}: project_name_not_in_profile")
        if any(_same_project(p["name"], text) for p in own_projects.values()):
            report.errors.append(f"{project.name}: project_already_on_the_cv: use its `keep` id")
        if sum(_fold(p.name) == _fold(project.name) for p in new_projects) > 1:
            report.errors.append(f"{project.name}: project_listed_twice")
        form_problems(project.name, f"{project.name} name", report)
        width = heading_width(project)
        if width > PROJECT_HEADING_WIDTH:
            report.errors.append(
                f"{project.name}: project_heading_too_wide ({width:.0f} of "
                f"{PROJECT_HEADING_WIDTH}): drop tech items until it fits one line"
            )
        report.errors += [
            f"{project.name}: tech_not_in_project '{item}'"
            for item in project.tech
            if not _has(source, item)
        ]
        team = re.search(r"\bteam\b", _fold(_project_heading(text)))
        mentions = " ".join([project.name, *(b.text for b in project.bullets)])
        if team and not re.search(r"\bteam\b", _fold(mentions)):
            report.warnings[f"{project.name}:team_project"] = (
                "the profile calls this a team project; say so"
            )
            report.cited[f"{project.name}:team_project"] = text

    categories = {_fold(c) for c in layout["skill_categories"]}
    own_rows = {_fold(r["category"]): {_fold(i) for i in r["items"]} for r in original["skills"]}
    own_items = [i for r in original["skills"] for i in r["items"]]
    on_cv = {_unversioned(part) for i in own_items for part in (i, *i.split("/"))}
    listed: dict[str, str] = {}
    used_categories: set[str] = set()
    new_skills = 0
    for group in content.skills:
        category = _fold(group.category)
        if category not in categories or PROFICIENCY.search(group.category):
            report.errors.append(f"skill_category_not_allowed '{group.category}'")
        if category in used_categories:
            report.errors.append(f"skill_category_used_twice '{group.category}'")
        used_categories.add(category)
        for item in group.items:
            if _fold(item) in own_rows.get(category, set()):
                continue  # an original item, only moved forward in its row
            new_skills += 1
            if _unversioned(item) in on_cv:
                report.errors.append(f"skill_already_on_the_cv '{item}'")
            if _fold(item) not in skills:
                report.errors.append(f"skill_not_in_profile '{item}'")
            if PROFICIENCY.search(item):
                report.errors.append(f"skill_proficiency_label '{item}'")
            if _fold(item) in listed:
                report.errors.append(f"skill_listed_twice '{item}' ({listed[_fold(item)]})")
            listed[_fold(item)] = group.category

    if brief is not None:
        report.errors += posting_terms_left_out(content, data, brief, original)

    report.confirm(content.reviewed_warnings)
    new_bullets = sum(isinstance(b, Bullet) for g in content.experience for b in g.bullets)
    new_bullets += sum(
        len(p.bullets if isinstance(p, Project) else p.add) for p in content.projects
    )
    if new_bullets > MAX_NEW_BULLETS:
        report.errors.append(f"too_many_new_bullets: {new_bullets}, at most {MAX_NEW_BULLETS}")
    if new_skills > MAX_NEW_SKILLS:
        report.errors.append(f"too_many_new_skills: {new_skills}, at most {MAX_NEW_SKILLS}")
    report.added_lines = added_lines(content, original)
    for page, room in layout["room_lines"].items():
        if report.added_lines[page] > room:
            report.errors.append(
                f"too_long_on_page_{page}: about {report.added_lines[page]:g} added lines, room for "
                f"{room}; shorten or drop the least relevant addition"
            )
    return report


def cv_text(content: CVContent, original: dict) -> str:
    """All the text of the finished CV's variable part: the original lines and the additions."""
    whole = assemble(content, original)
    own = {b["id"]: b["text"] for g in original["groups"] for b in g["bullets"]}
    lines = [
        own.get(b, "") if isinstance(b, str) else b.text
        for _, bullets in whole.groups
        for b in bullets
    ]
    for kept, new, added in whole.projects:
        if kept:
            lines += [f"{kept['name']}: {kept['tech']}", *kept["bullets"]]
        if new:
            lines += [f"{new.name}: {', '.join(new.tech)}", *(b.text for b in new.bullets)]
        lines += [b.text for b in added]
    lines += [", ".join(items) for _, items in whole.skills]
    return "\n".join(lines)


def posting_terms_left_out(
    content: CVContent, data: dict, brief: dict, original: dict
) -> list[str]:
    """A tool the posting names and the profile has must appear somewhere: a bullet, a project's
    tech list or a skills row. Short fragments (js) and the posting's unsupported tools are out."""
    known = " ".join(
        [
            *data.get("skills", []),
            *data.get("technologies", []),
            *(e["text"] for e in data.get("experience", [])),
            *(e["text"] for e in data.get("projects", [])),
        ]
    )
    written = cv_text(content, original)
    unsupported = set(brief.get("unsupported_technologies", []))
    missing = []
    for term in brief.get("posting_technologies", []):
        if len(term) < 3 or term in unsupported or not _term_in(term, known):
            continue
        if _term_in(term, written) or _term_in(_unversioned(term), written):
            continue
        if not any(_term_in(m, term) for m in missing):
            missing.append(term)
    return [
        f"posting_term_left_out '{term}': the posting asks for it and the profile has it; add it "
        "to a bullet, a new project's tech list or a skills row"
        for term in missing
    ]


def raise_for_errors(report: Report) -> None:
    if report.errors:
        raise CVError(report.errors)


# --- cloud command -------------------------------------------------------------------------


def check_files(folder: Path, job_id: int) -> tuple[Report | None, list[str]]:
    """Check `cv/out/N.json` in an exchange folder (the `cv/` directory) and return the lines."""
    try:
        profile = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
        layout = json.loads((folder / "layout.json").read_text(encoding="utf-8"))
        brief = json.loads((folder / "jobs" / f"{job_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return None, [f"{job_id}: ERROR missing exchange file: {error}"]
    try:
        content = read_content(folder / "out" / f"{job_id}.json")
    except CVError as error:
        return None, [f"{job_id}: ERROR {reason}" for reason in error.reasons]
    report = check(content, profile, layout, brief)
    lines = [f"{job_id}: ERROR {reason}" for reason in report.errors]
    lines += [f"{job_id}: REVIEW {key}: {why}" for key, why in report.open_warnings().items()]
    if not lines:
        lines = [
            f"{job_id}: OK (added lines: page 1 {report.added_lines['1']:g}, page 2 {report.added_lines['2']:g})"
        ]
    return report, lines


def main(argv=None) -> int:
    """`python -m job_scraper.cvcheck --repo . 7098`: check written CVs in `<repo>/cv/out/`."""
    args = list(sys.argv[1:] if argv is None else argv)
    repo = Path(".")
    if "--repo" in args:
        index = args.index("--repo")
        repo = Path(args[index + 1])
        del args[index : index + 2]
    if not args:
        print("usage: python -m job_scraper.cvcheck --repo REPO JOB_ID [JOB_ID ...]")
        return 2
    failed = 0
    for text in args:
        _, lines = check_files(repo / "cv", int(text))
        failed += not lines[0].endswith(")") or "OK" not in lines[0]
        print("\n".join(lines))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
