"""Parse job-description text files of the form:

    COMPANY: acme
    ROLE_TITLE: Data Analyst
    MARKET: CH
    DATE_FOUND: 2026-09-06
    SOURCE: LinkedIn
    JD_TEXT:
    <free text>
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from swiss_job_engine.job_postings.text_normalization import jd_id_for
from swiss_job_engine.parsing.language_detection import detect_language, language_requirements, language_shares

_HEADER = re.compile(r"^([A-Z_]+):\s*(.*)$")
_LOCATION = re.compile(
    r"^\s*([A-ZÄÖÜ][\wäöüéè .'-]+),\s*([A-ZÄÖÜ][\wäöüéè .'-]+)(?:,\s*Switzerland)?\s*$"
)
_CANTON_HINTS = {
    "zurich": "ZH", "zürich": "ZH", "schlieren": "ZH", "stäfa": "ZH",
    "basel": "BL/BS", "allschwil": "BL", "reinach": "BL",
    "lucerne": "LU", "luzern": "LU",
    "vevey": "VD", "geneva": "GE", "genève": "GE",
    "stabio": "TI", "lugano": "TI", "ticino": "TI",
    "biel": "BE", "bern": "BE",
}
_SOURCE_NORMALISE = {"linkedin": "LinkedIn", "company website": "Company website"}


@dataclass
class JDRecord:
    jd_id: str
    file: str
    company: str
    role_title: str
    market: str
    date_found: str
    source: str
    text: str
    posting_language: str
    language_shares: dict[str, float]
    language_requirements: dict[str, str]
    location: str | None = None
    canton: str | None = None
    extra_headers: dict[str, str] = field(default_factory=dict)

    def to_dict(self, include_text: bool = False) -> dict:
        d = asdict(self)
        if not include_text:
            d.pop("text")
        return d


def parse_jd_text(raw: str, file: str = "<memory>") -> JDRecord:
    headers: dict[str, str] = {}
    lines = raw.splitlines()
    body_start = len(lines)
    for i, line in enumerate(lines):
        m = _HEADER.match(line)
        if not m:
            continue
        key, value = m.groups()
        if key == "JD_TEXT":
            body_start = i + 1
            break
        headers[key] = value.strip()
    text = "\n".join(lines[body_start:]).strip()

    location, canton = find_location(text)
    source = headers.get("SOURCE", "unknown").strip()
    source = _SOURCE_NORMALISE.get(source.lower(), source)

    known = {"COMPANY", "ROLE_TITLE", "MARKET", "DATE_FOUND", "SOURCE"}
    return JDRecord(
        jd_id=jd_id_for(text),
        file=file,
        company=headers.get("COMPANY", "unknown"),
        role_title=headers.get("ROLE_TITLE", "unknown"),
        market=headers.get("MARKET", "unknown"),
        date_found=headers.get("DATE_FOUND", ""),
        source=source,
        text=text,
        posting_language=detect_language(text),
        language_shares=language_shares(text),
        language_requirements=language_requirements(text),
        location=location,
        canton=canton,
        extra_headers={k: v for k, v in headers.items() if k not in known},
    )


def find_location(text: str) -> tuple[str | None, str | None]:
    for line in text.splitlines()[:15]:
        m = _LOCATION.match(line)
        if m:
            return line.strip(), _canton_for(line)
    for hint in _CANTON_HINTS:
        if hint in text[:600].lower():
            return None, _CANTON_HINTS[hint]
    return None, None


def _canton_for(text: str) -> str | None:
    low = text.lower()
    for hint, canton in _CANTON_HINTS.items():
        if hint in low:
            return canton
    return None


def load_jd_file(path: Path) -> JDRecord:
    return parse_jd_text(path.read_text(encoding="utf-8"), file=path.name)
