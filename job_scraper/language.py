"""A cheap check for postings that are not written in English.

The judge reads the posting text, so a German, French or Dutch posting cannot be judged reliably and
is skipped. This is a heuristic on common function words, not a language detector: it only decides
"clearly not English", and anything doubtful counts as English so no job is dropped on a guess.
"""

import re

ENGLISH = frozenset(
    "the and of to in for with you our we are will your is as on that be have this from or by at an "
    "not can it their all about who what team work experience role".split()
)
OTHER = {
    "german": frozenset(
        "und der die das den dem des ein eine einen einer mit für von zu im auf ist sind wir sie ihre "
        "unser unsere werden bei als oder nach über aus durch auch sich nicht deine dein dich uns "
        "mitarbeiter erfahrung aufgaben kenntnisse bewerbung wir suchen".split()
    ),
    "french": frozenset(
        "le la les des du de un une et en pour dans avec sur vous nous est sont votre notre être au aux "
        "ce cette qui que par plus ou sa son ses leur poste équipe expérience mission profil "
        "rejoindre rejoignez".split()
    ),
    "dutch": frozenset(
        "de het een en van voor met jij je wij ons onze zijn wordt bij als ook naar die dat ervaring "
        "functie werken team vacature".split()
    ),
    "spanish": frozenset(
        "el la los las de del un una y en para con por que es son nuestro nuestra tu tus somos "
        "buscamos equipo experiencia puesto trabajo".split()
    ),
    "italian": frozenset(
        "il lo la gli le di del della un una e in per con che è sono nostro nostra tu siamo cerchiamo "
        "squadra esperienza ruolo lavoro".split()
    ),
}
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
SAMPLE_WORDS = 400  # enough words for a stable ratio; long postings are cut here
MIN_WORDS = 40  # shorter text is never called non-English
MARGIN = 1.5  # the other language must clearly beat English


def foreign_language(text) -> str | None:
    """The language name when the text is clearly not English, otherwise None."""
    words = [w.lower() for w in WORD.findall(text or "")][:SAMPLE_WORDS]
    if len(words) < MIN_WORDS:
        return None
    english = sum(w in ENGLISH for w in words)
    best, best_score = None, 0
    for name, vocabulary in OTHER.items():
        score = sum(w in vocabulary and w not in ENGLISH for w in words)
        if score > best_score:
            best, best_score = name, score
    if best and best_score >= 12 and best_score > english * MARGIN:
        return best
    return None
