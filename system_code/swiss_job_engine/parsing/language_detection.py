"""Cheap, dependency-free language detection and language-requirement extraction.

Good enough to tell a German posting from an English one; not a general-purpose detector.
"""

from __future__ import annotations

import re
from collections import Counter

_STOPWORDS: dict[str, frozenset[str]] = {
    "de": frozenset(
        "und der die das mit für ist du wir sie ein eine einer unsere unser deine dein "
        "bei von zu auf als auch oder sind wird werden nicht dich uns im den dem des".split()
    ),
    "en": frozenset(
        "and the with for is you we our your a an of to in on as or are will be "
        "this that who have has from by at".split()
    ),
    "fr": frozenset(
        "et le la les des du une un pour avec est vous nous notre votre dans sur "
        "au aux ou sont sera être qui que".split()
    ),
    "it": frozenset(
        "e il lo la gli le dei delle per con è sei noi nostro vostro nel sulla "
        "che sono essere una uno".split()
    ),
}

_WORD = re.compile(r"[a-zäöüàâçéèêëîïôûùœß]+", re.IGNORECASE)


def detect_language(text: str) -> str:
    """Return 'de', 'en', 'fr' or 'it' — whichever stopword set dominates."""
    words = [w.lower() for w in _WORD.findall(text)]
    scores = Counter({lang: sum(w in sw for w in words) for lang, sw in _STOPWORDS.items()})
    lang, score = scores.most_common(1)[0]
    return lang if score > 0 else "unknown"


def language_shares(text: str) -> dict[str, float]:
    """Share of stopword hits per language; useful for mixed DE/EN postings."""
    words = [w.lower() for w in _WORD.findall(text)]
    hits = {lang: sum(w in sw for w in words) for lang, sw in _STOPWORDS.items()}
    total = sum(hits.values()) or 1
    return {lang: round(n / total, 2) for lang, n in hits.items()}


# --- language requirements ---------------------------------------------------

_LANG_NAMES = {
    "de": r"german|deutsch",
    "fr": r"french|französisch|franzosisch|français|francais",
    "en": r"english|englisch|anglais",
    "it": r"italian|italienisch|italiano",
    "ja": r"japanese|japanisch",
}

# Ordered strongest-first; first match within the sentence wins.
_LEVELS: list[tuple[str, str]] = [
    ("native", r"native|muttersprach"),
    ("C2", r"\bC2\b"),
    ("C1", r"\bC1\b|verhandlungssicher|business fluent|excellent (?:written and verbal )?communication"),
    ("fluent", r"fluent|fliessend|fließend|sehr gute|excellent|professional proficiency"),
    ("B2", r"\bB2\b|good knowledge|gute kenntnisse"),
    ("plus", r"\bplus\b|advantage|von vorteil|nice to have|asset|wünschenswert"),
]


def language_requirements(text: str) -> dict[str, str]:
    """Map language -> strongest level stated in the same sentence/bullet.

    'plus' means the language is mentioned as an advantage, not a requirement.
    """
    out: dict[str, str] = {}
    # Split on clause boundaries too: "sehr gute Deutsch- und Englisch, Französisch von Vorteil"
    # carries two different levels in one sentence.
    for sentence in re.split(r"[.\n;,()]", text):
        s = sentence.lower()
        for lang, name_rx in _LANG_NAMES.items():
            if not re.search(name_rx, s):
                continue
            for level, level_rx in _LEVELS:
                if re.search(level_rx, s, re.IGNORECASE):
                    # A requirement beats a "plus" seen elsewhere; keep the first hard level.
                    if lang not in out or out[lang] == "plus":
                        out[lang] = level
                    break
            else:
                out.setdefault(lang, "mentioned")
    return out
