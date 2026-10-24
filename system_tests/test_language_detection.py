from swiss_job_engine.parsing.language_detection import detect_language, language_requirements


def test_detects_german_posting():
    text = "Du entwickelst und pflegst unsere Modelle. Wir bieten dir ein Team, das mit dir wächst."
    assert detect_language(text) == "de"


def test_detects_english_posting():
    text = "You will build dashboards and work with our stakeholders across the business."
    assert detect_language(text) == "en"


def test_detects_french_posting():
    text = "Pour notre département, nous recherchons des analystes qui sont responsables de la mission."
    assert detect_language(text) == "fr"


def test_german_required_at_fluent_level():
    text = "Du verfügst über sehr gute Kommunikationsfähigkeiten auf Deutsch und Englisch."
    reqs = language_requirements(text)
    assert reqs["de"] == "fluent"
    assert reqs["en"] == "fluent"


def test_language_as_plus_is_not_a_requirement():
    reqs = language_requirements("Fluent in English; Japanese is considered a plus.")
    assert reqs["en"] == "fluent"
    assert reqs["ja"] == "plus"


def test_hard_requirement_overrides_earlier_plus():
    text = "German is a plus.\nProfessional proficiency in German is required for Zurich."
    assert language_requirements(text)["de"] == "fluent"


def test_levels_split_by_clause():
    text = "Du verfügst über sehr gute Kommunikationsfähigkeiten auf Deutsch- und Englisch, Französischkenntnisse sind von Vorteil"
    assert language_requirements(text) == {"de": "fluent", "en": "fluent", "fr": "plus"}


def test_parenthetical_plus():
    reqs = language_requirements("Languages: English (French and/ or German is a plus)")
    assert reqs == {"en": "mentioned", "fr": "plus", "de": "plus"}


def test_c1_detected():
    assert language_requirements("Deutsch verhandlungssicher (C1)")["de"] == "C1"
