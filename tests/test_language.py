"""The non-English posting check is conservative: only clear cases are called non-English."""

from job_scraper.language import foreign_language

ENGLISH_POSTING = (
    "We are looking for a backend engineer to join our team. You will build and maintain APIs, work "
    "with product managers and designers, and take part in code reviews. Experience with Python and "
    "PostgreSQL is a plus. We offer a remote role with flexible hours and a great team around you. "
) * 2
GERMAN_POSTING = (
    "Wir suchen einen Backend Entwickler für unser Team in Berlin. Sie werden mit unseren Kunden "
    "arbeiten und die Entwicklung der Software übernehmen. Ihre Aufgaben sind die Planung und der "
    "Betrieb der Systeme. Wir bieten Ihnen eine unbefristete Stelle mit flexiblen Arbeitszeiten und "
    "Erfahrung in einem starken Team. "
) * 2
FRENCH_POSTING = (
    "Nous recherchons un développeur pour rejoindre notre équipe à Paris. Vous serez en charge de la "
    "conception et de la maintenance des applications avec une grande autonomie. Votre profil : une "
    "expérience dans le développement et une envie de travailler en équipe sur notre produit. "
) * 2


def test_clearly_foreign_postings_are_named():
    assert foreign_language(GERMAN_POSTING) == "german"
    assert foreign_language(FRENCH_POSTING) == "french"


def test_english_postings_are_never_flagged():
    assert foreign_language(ENGLISH_POSTING) is None


def test_short_or_empty_text_is_given_the_benefit_of_the_doubt():
    assert foreign_language("") is None and foreign_language(None) is None
    assert foreign_language("Wir suchen einen Entwickler für unser Team") is None


def test_an_english_posting_with_a_few_foreign_words_stays_english():
    text = ENGLISH_POSTING + " Offices: Berlin, Paris. Bonjour und willkommen. " * 1
    assert foreign_language(text) is None
