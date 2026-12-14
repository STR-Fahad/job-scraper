"""Is a line with a number of years asking the candidate for them?

Shared by Module 2 (`screening.experience`) and the Module 3 checker (`judge`), so company history,
benefit schedules and marketing are read the same way by both. Pattern based and deliberately
cautious: a line counts as a requirement unless it clearly shows it is something else.
"""

import re

_NUMBER = (
    r"(?:\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|twenty|several)"
)
_QUANTITY = (
    _NUMBER + r"(?:\s*\(\d+\))?\s*\+?\s*(?:(?:-|–|to)\s*" + _NUMBER + r"\s*\+?\s*)?"
    r"(?:(?:plus|or more)\s+)?(?:years?|yrs?)\b"
)
# A line may be dismissed only when it shows it is about the employer, a benefit or marketing.
# Anything else is refused, so a requirement worded in an unforeseen way stays a requirement.
EMPLOYER_HISTORY = re.compile(
    r"\bcelebrat\w+\b.{0,30}\byears\b|\byears (?:in business|ago)\b|\bfounded\b|\bheritage\b"
    r"|\b(?:over|in|during) the (?:last|past|next|coming) (?:"
    + _NUMBER
    + r" (?:to "
    + _NUMBER
    + r" )?)?years\b"
    r"|\b(?:has|have) (?:been|spent)\b.{0,60}\byears\b|\bwe['’]ve (?:been|spent)\b"
    # The employer owns the years: "For over 20 years, Acme has...", "With 35 years, we...".
    r"|\bfor (?:over |more than |nearly |almost )?" + _QUANTITY + r",? (?:we\b|we['’]ve|they\b|"
    r"(?:[\w'’.-]+ ){1,3}(?:has|have)\b)"
    r"|^\W*with (?:over |more than |nearly |almost )?" + _QUANTITY + r"[^.]{0,80}?, (?:we|our)\b"
    r"|\b(?:company|firm|agency|provider|partner|vendor)\b[^.]{0,100}?\bwith (?:over |more than )?"
    + _QUANTITY
    + r"|\bfor (?:over |more than )?"
    + _QUANTITY
    + r", (?:in the|across)\b"
    r"|\byears (?:in (?:the )?(?:market(?!ing)|games space)|of (?:market experience|successful operations))\b"
    r"|\byears of expertise\s*[-–|]"
    # More ways employers describe their own age or their team's combined years.
    r"|\b(?:(?<=[\w,] )(?:brings|bringing)|backed by|built on|leveraging|drawing (?:on|upon)|teams? bring)\b[^.]{0,25}?"
    + _QUANTITY
    + r"|\bteams? average\b|\b(?:team of|founder)\b[^.]{0,60}?\bwith (?:over |more than )?"
    + _QUANTITY
    + r"|\b(?:industry|market|world|customers|clients|diseases|data|platform|surgeries|business)\b[^.]{0,60}?"
    r"\bfor (?:over |more than |nearly )"
    + _QUANTITY
    + r"|\bis an? [^.]{0,140}?\b(?:company|leader|innovator|administrator|provider|business)\b[^.]{0,90}?"
    r"\b(?:with|and) (?:over |more than |nearly )?"
    + _QUANTITY
    + r"|^\W*with (?:over |more than |nearly )?"
    + _QUANTITY
    + r"[^.]{0,200}?(?:\bour\b|\bwe (?:are|strive)\b|vast network)"
    r"|^\W*after "
    + _QUANTITY
    + r"[^.]{0,120}?, we\b|\byears of experience[^.]{0,80}?\bwe are\b|\bin business for\b"
    r"|\bas an? (?:[\w-]+ ){0,3}(?:leader|provider|company) with \d+\+? years\b"
    r"|\bpreviously spent\b|\bwithin the next\b|\byears['’]? worth of\b|\byears of data\b"
    r"|\byears of [\w ]{0,20}anywhere else\b"
    # A manager's or founder's biography.
    r"|\bjoins [\w.'’-]+ with\b|\bis an? [^.]{0,60}\bleader with\b|\bfounder has\b"
    r"|\bChief \w+(?: \w+)? Officer\b"
    # "With more than 15 years ..., Simon is an advocate": a named person's biography.
    r"|^\W*with (?:over |more than )?"
    + _QUANTITY
    + r"[^.]{0,220}?, (?-i:[A-Z][a-z]+) (?:is|has)\b",
    re.I,
)
BENEFIT_OR_MARKETING = re.compile(
    r"\bsabbatical\b|\bvacation\b|\bholidays?\b|\bannual leave\b|\banniversary\b"
    r"|\bvest(?:s|ed|ing)?\b|\bservice (?:compensation|award)"
    r"|\byears? (?:of )?(?:service|employment|tenure)\b(?! (?:desk|law|experience))"
    r"|\byears elsewhere\b|\byears anywhere else\b|\byears in a row\b|\bgreat place to work\b"
    r"|\byear[- ]olds?\b",
    re.I,
)
YEARS_OF_EXPERIENCE = re.compile(_QUANTITY + r"['’]? (?:of )?(?:[\w&/+-]+ ){0,5}experience\b", re.I)
ROLE_WITH_YEARS = re.compile(
    r"\b(?:degree|bachelor|master|mba|j\.?d\.?|phd|postgraduate)\b[^.]{0,100}?"
    + _QUANTITY
    + r"|\b(?:engineer|developer|attorney|lawyer|executive|paralegal|practitioner|professional|"
    r"sdet|specialist|consultant|analyst|manager|someone)\b[^.:]{0,45}\bwith (?:over |nearly |"
    r"more than )?" + _QUANTITY,
    re.I,
)
# Wording that asks the candidate for the years: it wins over everything above.
ASKED_OF_CANDIDATE = re.compile(
    r"\b(?:you (?:have|bring|need|must|should|possess|are)|you['’](?:ve|re)|candidates?|applicants?|"
    r"required|requires|requirements?|minimum|at least|or more years|plus years|looking for|seeking|"
    r"ideal(?:ly)?|preferred|typically|proven|(?<!teams )bring|your (?:last|past)|relevant (?:work )?experience)\b"
    r"|\b(?:have|has) \d|^\W*have\b"
    r"|\([^)]{0,20}" + _QUANTITY + r"\)",
    re.I,
)
OPENS_WITH_YEARS = re.compile(r"^\W*(?:experience\W+)?(?:over |more than )?" + _QUANTITY, re.I)


def states_candidate_requirement(text: str) -> bool:
    """False only for a year line that is clearly not asked of the candidate."""
    if ASKED_OF_CANDIDATE.search(text) or ROLE_WITH_YEARS.search(text):
        return True
    # "10+ years as a Great Place to Work" opens with years but is a benefit or marketing line; one
    # that also names years of experience is not.
    about_else = BENEFIT_OR_MARKETING.search(text) and not YEARS_OF_EXPERIENCE.search(text)
    if about_else:
        return False
    return bool(OPENS_WITH_YEARS.search(text)) or not EMPLOYER_HISTORY.search(text)


# "Experience managing client teams for over 5 years": experience wording first, years after.
EXPERIENCE_FOR_YEARS = re.compile(
    r"^\W*experience\b[^.]{0,80}?\bfor (?:over |more than |at least )?" + _QUANTITY, re.I
)

# "React.js: 3+ years, Node.js: 5+ years": a skill with the years it needs.
SKILL_COLON_YEARS = re.compile(r"[\w.+#-]+\s*:\s*" + _QUANTITY, re.I)

# A line that opens with an amount of time, months included: "6+ months of experience with REST
# APIs", "About 1-3 years building web applications", "Up to 5 years writing firmware".
OPENS_WITH_AMOUNT = re.compile(
    r"^\W*(?:about |around |approximately |up to |ideally |minimum of |min\.? )?\d+(?:\.\d+)?"
    r"\s*(?:(?:-|–|to)\s*\d+\s*)?\+?\s*(?:months?|years?|yrs?)\b",
    re.I,
)
# Wording about the candidate's own work. Outside an employer-history, benefit or biography
# line it means the years are asked of the candidate.
CANDIDATE_WORDS = re.compile(
    r"\b(?:experience[sd]?|you|your|candidates?|required|requires|minimum|at least|proven|"
    r"professional|hands-on|building|writing|developing|working with|knowledge|"
    r"in an? [\w -]{0,30}(?:position|role))\b",
    re.I,
)


def clearly_asks_candidate(text: str) -> bool:
    """True when a year line plainly asks the candidate for years (2026-12-11).

    Used to refuse a judge's `not_a_requirement` dismissal. Since this date the judge decides
    whether a year line is about the employer, a benefit or a biography; Python refuses only a
    line that asks the candidate ("you have", "at least", "required", "5+ years of ...
    experience", a role with years). Before, a dismissal needed a known employer-history
    phrasing, so every unforeseen phrasing ("For over 30 years we've been making games") had to
    be labelled a minimum. `states_candidate_requirement` keeps the stricter old reading for
    screening and for Python's own automatic marking."""
    if ASKED_OF_CANDIDATE.search(text) or ROLE_WITH_YEARS.search(text):
        return True
    if SKILL_COLON_YEARS.search(text) or EXPERIENCE_FOR_YEARS.search(text):
        return True
    # "10+ years as a Great Place to Work" opens with years but is marketing.
    benefit = BENEFIT_OR_MARKETING.search(text) and not YEARS_OF_EXPERIENCE.search(text)
    if OPENS_WITH_YEARS.search(text) and not benefit:
        return True
    if OPENS_WITH_AMOUNT.search(text) and not benefit:
        return True
    about_else = EMPLOYER_HISTORY.search(text) or BENEFIT_OR_MARKETING.search(text)
    return bool(CANDIDATE_WORDS.search(text)) and not about_else
