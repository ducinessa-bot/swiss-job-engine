"""CV extraction and ATS-style checks.

The checks deliberately mimic what an applicant-tracking parser (Workday, SuccessFactors,
SmartRecruiters, HiBob…) does with a PDF: take the text layer in reading order, then try to
recover contact fields, section headings and (employer, title, start, end) tuples.
Anything that only a human eye can reconstruct counts as a defect.

`analyse_cv_lines` is pure (text in, findings out) so it can be unit-tested without PDFs.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

# --- patterns ---------------------------------------------------------------

_EN_MONTHS = set("jan feb mar apr may jun jul aug sep sept oct nov dec".split())
_EN_MONTH_NAMES = set(
    "january february march april may june july august september october november december".split()
)
_MONTH_TOKEN = r"[A-Za-zä]{3,9}"
_DATE = rf"(?:{_MONTH_TOKEN}\.?\s+\d{{4}}|\d{{1,2}}/\d{{4}}|\d{{4}})"
_DATE_RANGE = re.compile(
    rf"(?P<start>{_DATE})\s*[–—\-]+\s*(?P<end>{_DATE}|present|today|heute|current)", re.IGNORECASE
)

# "Company: X Role: Y Period: Z" — labels-as-text layout.
_INLINE_ROLE = re.compile(
    r"^Company:\s*(?P<company>.+?)\s+Role:\s*(?P<title>.+?)\s+Period:\s*(?P<period>.+)$"
)
# "Employer, Country -- Industry      MM/YYYY – MM/YYYY" followed by a title line.
_EMPLOYER_LINE = re.compile(
    rf"^(?P<company>[^|]+?)\s+(?:--|—|–)\s+(?P<industry>.+?)\s+(?P<period>{_DATE_RANGE.pattern})\s*$"
)

# "Job Title      MM/YYYY – MM/YYYY" followed by an "Employer – Industry, Location" line.
_TITLE_LINE = re.compile(rf"^(?P<title>[^|]+?)\s+(?P<period>{_DATE_RANGE.pattern})\s*$")

_PERMIT = re.compile(
    r"permit|bewilligung|ausweis\s*[bc]\b|aufenthalt|niederlassung|work authori[sz]ation|right to work",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE = re.compile(r"\+?\d[\d ()-]{8,}\d")
_LINKEDIN = re.compile(r"linkedin\.com/in/", re.IGNORECASE)
_DOB = re.compile(r"\b(?:geb\.|dob|born|date of birth)\b", re.IGNORECASE)
_SWISS_ADDRESS = re.compile(r"\b(\d{4})\s+([A-ZÄÖÜ][\wäöü-]+)\s+([A-Z]{2})\b")

STANDARD_HEADINGS = {
    "profile", "profil", "summary", "professional summary", "about me", "areas of expertise",
    "experience", "professional experience", "work experience", "berufserfahrung",
    "education", "ausbildung", "skills", "kenntnisse", "languages", "sprachen",
    "certifications", "zertifikate", "projects", "references", "referenzen",
}
_GARBAGE = re.compile(r"\(cid:\d+\)|�")
_HTML_ENTITY_BUG = re.compile(r"&[A-Za-z]{2,8};")


# --- data classes -------------------------------------------------------------


@dataclass
class RoleEntry:
    company: str
    title: str
    period: str
    start_ok: bool
    end_ok: bool
    bullets: int
    layout: str  # "inline_labels" | "employer_line" | "title_first"
    titles_collapsed: bool = False


@dataclass
class CVAnalysis:
    name_line: str
    headline: str | None
    first_lines: list[str]
    permit_line_index: int | None  # 1-based index among non-empty lines; None = absent
    permit_text: str | None
    has_email: bool
    has_phone: bool
    has_linkedin: bool
    has_dob: bool
    address_canton: str | None
    headings_found: list[str]
    has_languages_section: bool
    roles: list[RoleEntry]
    orphan_role_headers: list[str]  # headers with zero bullets of their own
    unparseable_dates: list[str]
    garbage_tokens: int
    html_entity_bugs: list[str]
    word_count: int
    defects: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CVDocument:
    file: str
    producer: str | None
    pages: int
    photo_on_page1: bool
    fonts: list[str]
    text: str
    analysis: CVAnalysis

    def to_dict(self, include_text: bool = False) -> dict:
        d = asdict(self)
        if not include_text:
            d.pop("text")
        return d


# --- pure analysis -------------------------------------------------------------


def _month_ok(date_str: str) -> bool:
    date_str = date_str.strip().lower()
    if re.fullmatch(r"\d{1,2}/\d{4}|\d{4}|present|today|current|heute", date_str):
        return True
    token = date_str.split()[0].rstrip(".")
    return token in _EN_MONTHS or token in _EN_MONTH_NAMES


def _is_bullet(line: str) -> bool:
    return bool(re.match(r"^(?:[•·\-–*]|\(cid:\d+\)|�)\s*", line))


def analyse_cv_lines(lines: list[str]) -> CVAnalysis:
    lines = [ln.rstrip() for ln in lines]
    nonempty = [ln.strip() for ln in lines if ln.strip()]
    first = nonempty[:10]

    name_line = nonempty[0] if nonempty else ""
    headline = None
    if len(nonempty) > 1 and not any(
        rx.search(nonempty[1]) for rx in (_EMAIL, _PHONE, _SWISS_ADDRESS)
    ):
        headline = nonempty[1]

    permit_idx, permit_text = None, None
    for i, ln in enumerate(nonempty, start=1):
        if _PERMIT.search(ln):
            permit_idx, permit_text = i, ln
            break

    full = "\n".join(nonempty)
    addr = _SWISS_ADDRESS.search(full[:400])

    headings = [ln for ln in nonempty if ln.lower().strip(" :") in STANDARD_HEADINGS]

    roles, orphans, bad_dates = _parse_roles(nonempty)

    analysis = CVAnalysis(
        name_line=name_line,
        headline=headline,
        first_lines=first,
        permit_line_index=permit_idx,
        permit_text=permit_text,
        has_email=bool(_EMAIL.search(full)),
        has_phone=bool(_PHONE.search(full)),
        has_linkedin=bool(_LINKEDIN.search(full)),
        has_dob=bool(_DOB.search(full)),
        address_canton=addr.group(3) if addr else None,
        headings_found=headings,
        has_languages_section=any(h.lower() in {"languages", "sprachen"} for h in headings),
        roles=roles,
        orphan_role_headers=orphans,
        unparseable_dates=bad_dates,
        garbage_tokens=len(_GARBAGE.findall(full)),
        html_entity_bugs=sorted(set(_HTML_ENTITY_BUG.findall(full))),
        word_count=len(full.split()),
    )
    analysis.defects = _defects(analysis)
    return analysis


_NON_EXPERIENCE_HEADINGS = {"education", "ausbildung", "certifications", "zertifikate", "languages", "sprachen",
                             "skills", "kenntnisse", "projects", "references", "referenzen"}


def _parse_roles(nonempty: list[str]) -> tuple[list[RoleEntry], list[str], list[str]]:
    roles: list[RoleEntry] = []
    bad_dates: list[str] = []
    i = 0
    in_other_section = False
    while i < len(nonempty):
        ln = nonempty[i]
        heading = ln.lower().strip(" :")
        if heading in STANDARD_HEADINGS:
            # Like an ATS: entries under Education/Skills/... are not jobs.
            in_other_section = heading in _NON_EXPERIENCE_HEADINGS
            i += 1
            continue
        if in_other_section:
            i += 1
            continue
        entry: RoleEntry | None = None
        m = _INLINE_ROLE.match(ln)
        nxt = nonempty[i + 1] if i + 1 < len(nonempty) else ""
        if m:
            period = m.group("period")
            entry = _make_entry(m.group("company"), m.group("title"), period, "inline_labels", bad_dates)
        elif _is_title_first(ln, nxt):
            m3 = _TITLE_LINE.match(ln)
            company = re.split(r"\s+(?:--|—|–)\s+", nxt)[0]
            entry = _make_entry(company, m3.group("title"), m3.group("period"), "title_first", bad_dates)
            i += 1  # consume employer line
        else:
            m2 = _EMPLOYER_LINE.match(ln)
            if m2:
                entry = _make_entry(m2.group("company"), nxt, m2.group("period"), "employer_line", bad_dates)
                entry.titles_collapsed = "|" in nxt
                i += 1  # consume title line
        if entry:
            j = i + 1
            while j < len(nonempty) and not _starts_role(nonempty, j):
                if nonempty[j].upper() == nonempty[j] and nonempty[j].lower().strip() in STANDARD_HEADINGS:
                    break
                if _is_bullet(nonempty[j]):
                    entry.bullets += 1
                j += 1
            roles.append(entry)
        i += 1
    orphans = [f"{r.title} @ {r.company}" for r in roles if r.bullets == 0]
    return roles, orphans, bad_dates


def _is_title_first(line: str, nxt: str) -> bool:
    """'Job Title      MM/YYYY – MM/YYYY' followed by 'Employer – industry, location' (no dates)."""
    return bool(_TITLE_LINE.match(line)) and not _EMPLOYER_LINE.match(line) \
        and bool(re.search(r"\s(?:--|—|–)\s", nxt)) and not _DATE_RANGE.search(nxt)


def _starts_role(lines: list[str], j: int) -> bool:
    nxt = lines[j + 1] if j + 1 < len(lines) else ""
    return bool(_INLINE_ROLE.match(lines[j]) or _EMPLOYER_LINE.match(lines[j]) or _is_title_first(lines[j], nxt))


def _make_entry(company: str, title: str, period: str, layout: str, bad_dates: list[str]) -> RoleEntry:
    dm = _DATE_RANGE.search(period)
    start_ok = end_ok = False
    if dm:
        start_ok, end_ok = _month_ok(dm.group("start")), _month_ok(dm.group("end"))
        if not start_ok:
            bad_dates.append(dm.group("start"))
        if not end_ok:
            bad_dates.append(dm.group("end"))
    else:
        bad_dates.append(period)
    return RoleEntry(company.strip(), title.strip(), period.strip(), start_ok, end_ok, 0, layout)


def _defects(a: CVAnalysis) -> list[str]:
    out: list[str] = []
    if a.permit_line_index is None:
        out.append("Permit status not stated anywhere in the CV.")
    elif a.permit_line_index > 6:
        out.append(f"Permit status only appears on non-empty line {a.permit_line_index}.")
    if a.orphan_role_headers:
        out.append(
            "Role headers with no bullets of their own (a parser attaches the following bullets "
            f"to the last header in the stack): {', '.join(a.orphan_role_headers)}."
        )
    if any(r.titles_collapsed for r in a.roles):
        out.append("Several job titles collapsed into one entry with '|' — parser records one composite title.")
    if any(r.layout == "inline_labels" for r in a.roles):
        out.append("Experience uses 'Company: … Role: … Period: …' on one line — labels become part of field values.")
    if a.unparseable_dates:
        out.append(f"Non-English or unparseable date tokens: {', '.join(sorted(set(a.unparseable_dates)))}.")
    if a.garbage_tokens:
        out.append(f"{a.garbage_tokens} unmapped glyphs in text layer (e.g. '(cid:127)' bullets).")
    if a.html_entity_bugs:
        out.append(f"Literal HTML-entity artefacts in text: {', '.join(a.html_entity_bugs)}.")
    if not a.has_languages_section:
        out.append("No standalone Languages section — language levels buried in Skills.")
    return out


# --- PDF wrapper ---------------------------------------------------------------


def load_cv_pdf(path: Path) -> CVDocument:
    import pdfplumber  # local import: keeps the pure analysis importable without the dependency

    with pdfplumber.open(path) as pdf:
        pages = len(pdf.pages)
        text_pages = [p.extract_text() or "" for p in pdf.pages]
        page1 = pdf.pages[0]
        photo = any(im["width"] > 50 and im["height"] > 50 for im in page1.images)
        fonts = Counter(c["fontname"].split("+")[-1] for p in pdf.pages for c in p.chars)
        producer = pdf.metadata.get("Producer")
    text = "\n".join(text_pages)
    return CVDocument(
        file=path.name,
        producer=producer,
        pages=pages,
        photo_on_page1=photo,
        fonts=[f for f, _ in fonts.most_common()],
        text=text,
        analysis=analyse_cv_lines(text.splitlines()),
    )


def keyword_coverage(cv_text: str, requirements: dict[str, list[str]]) -> dict[str, bool]:
    """requirements: canonical name -> list of regex alternatives. Case-insensitive, word-bounded."""
    low = cv_text.lower()
    out: dict[str, bool] = {}
    for name, alts in requirements.items():
        out[name] = any(re.search(rf"(?<![a-z]){a.lower()}(?![a-z])", low) for a in alts)
    return out
