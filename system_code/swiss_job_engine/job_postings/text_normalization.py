"""Normalisation helpers shared by ingestion and deduplication."""

from __future__ import annotations

import hashlib
import re
import unicodedata

_LEGAL_SUFFIX = re.compile(
    r"\b(ag|sa|s\.a\.|gmbh|sàrl|sarl|ltd|limited|plc|p\.l\.c\.|inc|llc|group|holding|se|nv|bv)\b\.?",
    re.IGNORECASE,
)
_PLACEHOLDER_COMPANIES = {"", "unknown", "not specified", "not_specified", "n/a", "confidential"}


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def normalize_company(name: str | None) -> str | None:
    """'Wüest Partner AG' -> 'wuest partner'; placeholders ('unknown_ai_company') -> None."""
    if not name:
        return None
    s = strip_accents(name).replace("_", " ").lower()
    s = s.replace("&", " and ").replace("+", " ")
    s = _LEGAL_SUFFIX.sub(" ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if s in _PLACEHOLDER_COMPANIES or s.startswith(("unknown ", "not specified")):
        return None
    return s


def normalize_text(text: str) -> str:
    """Whitespace/case/punctuation-insensitive form used for hashing and shingling."""
    s = strip_accents(text).lower()
    s = re.sub(r"[^\w]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def jd_id_for(text: str) -> str:
    return hashlib.sha1(normalize_text(text).encode("utf-8")).hexdigest()[:12]


def shingles(text: str, k: int = 5) -> set[str]:
    words = normalize_text(text).split()
    if len(words) < k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def display_name(name: str) -> str:
    """'hico_group_ag' -> 'Hico Group AG'; names with real casing are left alone."""
    if "_" not in name and not name.islower():
        return name
    words = name.replace("_", " ").split()
    keep_upper = {"ag", "sa", "plc", "ai", "it", "uk", "ch", "ey"}
    fixed = {"gmbh": "GmbH", "sarl": "Sàrl"}
    return " ".join(fixed.get(w, w.upper() if w in keep_upper else w.capitalize()) for w in words)
