"""CV content: wording lives in a content file; facts come from the profile.

A content file (YAML) holds only what is *written* — headline, summary, skill groups, and the
bullets for each role. Everything that is a *fact* — job titles, employers, dates, team sizes,
education, certificates, contact details — is read from profile.yaml by id, so a CV cannot
misstate a title or a date.

Every bullet cites the profile achievements it is based on (`sources`). `check_traceability`
then verifies that every number in the text appears in those sources — the first, mechanical
layer of the Critic. Numbers that are derived (e.g. a career span) must be declared under
`derived:` with how they were computed, so a reviewer can see them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)")


@dataclass
class Bullet:
    text: str
    sources: list[str]


@dataclass
class RoleBlock:
    role_id: str
    employer_line: str
    dates: str
    title: str
    team_note: str | None
    bullets: list[Bullet]
    scope: Bullet | None = None  # one line: what the role was responsible for


@dataclass
class CVContent:
    language: str
    name: str
    headline: str
    address: str
    contact_items: list[str]
    details_items: list[str]
    photo_path: Path | None
    photo_crop: tuple[int, int, int, int] | None
    summary: Bullet
    languages_line: Bullet
    skill_groups: list[tuple[str, str]]
    roles: list[RoleBlock]
    education: list[dict[str, Any]]
    certifications: list[str]
    footer: str
    derived: dict[str, str] = field(default_factory=dict)
    # Optional skim layer under the profile (both only when the content file asks for them).
    achievements: list[Bullet] = field(default_factory=list)
    overview: list[tuple[str, str]] = field(default_factory=list)  # (dates, "Title, Employer" or career break)
    break_note: Bullet | None = None  # the career-break line's text, traced like any bullet


# --- formatting helpers ----------------------------------------------------------------------


def month_year(value: Any) -> str:
    """'2026-05' / date -> '05/2026'."""
    s = str(value)
    m = re.match(r"(\d{4})-(\d{1,2})", s)
    return f"{int(m.group(2)):02d}/{m.group(1)}" if m else s


def _team_note(role: dict, lang: str = "en") -> str | None:
    dr = role.get("direct_reports")
    if isinstance(dr, dict) and dr.get("count"):
        levels = str(dr.get("levels", ""))
        if "analyst" in levels:
            return f"Team von {dr['count']} Analysten" if lang == "de" else f"Team of {dr['count']} analysts"
        return f"Team: {levels}"
    return None


def _team_note_unless_said(role: dict, lang: str, block: dict) -> str | None:
    """The team-size note, unless the scope line already states the team size
    ('…led a team of 3 analysts. Team of 3 analysts.' must never happen)."""
    note = _team_note(role, lang)
    dr = role.get("direct_reports")
    scope = (block.get("scope") or {}).get("text", "")
    if note and isinstance(dr, dict):
        words = "|".join([str(dr["count"]), *_NUMBER_WORDS.get(dr["count"], ())])
        if re.search(rf"\b({words})\b[^.;]{{0,25}}(analyst|team|report|mitarbeit|person|people)", scope, re.I):
            return None
    return note


_NUMBER_WORDS = {2: ("two", "zwei"), 3: ("three", "drei"), 4: ("four", "vier"), 5: ("five", "fünf"), 6: ("six", "sechs"),
                 7: ("seven", "sieben"), 8: ("eight", "acht"), 9: ("nine", "neun"), 10: ("ten", "zehn")}


def normalise_numbers(text: str, lang: str) -> str:
    """German/Portuguese number formats -> the dotted form used by the profile ('15.000' -> '15000', '0,95' -> '0.95')."""
    if lang in ("de", "pt"):
        text = re.sub(r"(?<=\d)[.'’](?=\d{3}\b)", "", text)
        text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    return text


_COUNTRIES = {"de": {"Brazil": "Brasilien", "UK": "Vereinigtes Königreich", "United Kingdom": "Vereinigtes Königreich"}}


def _local_country(text: str | None, lang: str) -> str | None:
    """'London, UK' -> 'London, Vereinigtes Königreich' in a German CV (country name at the end only)."""
    for en, local in _COUNTRIES.get(lang, {}).items():
        if text:
            text = re.sub(rf"\b{en}$", local, text)
    return text


def _localised(role: dict, key: str, lang: str):
    """`industry_de` / `title_de` etc. when the profile has one for this language, else the default."""
    return role.get(f"{key}_{lang}") or role.get(key)


def _display_title(role: dict, block: dict, lang: str) -> str:
    """Title, plus the allowed descriptor when the CV asks for it or the profile says always."""
    title = _localised(role, "title", lang)
    wanted = block.get("title_descriptor") or role.get("title_descriptor_always")
    return f"{title} ({role['title_descriptor_allowed']})" if wanted and role.get("title_descriptor_allowed") else title


def _employer_line(role: dict, all_roles: list[dict], lang: str = "en") -> str:
    """'Employer – industry (or unit), location', filling gaps from other roles at the same employer."""
    same = [role] + [r for r in all_roles if r["employer"] == role["employer"]]
    pick = lambda key: next((v for r in same if (v := _localised(r, key, lang))), None)  # noqa: E731
    descriptor = pick("industry") or pick("unit")  # the candidate wants the industry shown (2026-12-12)
    if descriptor:
        descriptor = descriptor[0].upper() + descriptor[1:]
    location = _local_country(pick("location"), lang)
    tail = ", ".join(x for x in (descriptor, location) if x)
    return f"{role['employer']} – {tail}" if tail else role["employer"]


# --- loading ---------------------------------------------------------------------------------

_MONTHS = "January February March April May June July August September October November December".split()


_MONTHS_DE = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()


HIDEABLE = {"address", "phone", "email", "date_of_birth", "photo"}


def _hidden(c: dict) -> set[str]:
    """`hide: [address, phone, date_of_birth, photo]` in a content file — for senders you don't trust yet."""
    hidden = set(c.get("hide") or [])
    unknown = hidden - HIDEABLE
    if unknown:
        raise ValueError(f"hide: unknown item(s) {sorted(unknown)}; allowed: {sorted(HIDEABLE)}")
    return hidden


def _city_only(address: str, lang: str = "en") -> str:
    """'Street 1, 8057 Zürich' -> 'Zürich, Switzerland' (or 'Zürich, Schweiz')."""
    m = re.search(r"\b\d{4}\s+([^,]+)$", address)
    return f"{m.group(1).strip()}, {'Schweiz' if lang == 'de' else 'Switzerland'}" if m else ""


def _languages_line(c: dict, profile: dict, lang: str) -> Bullet:
    """The Languages line comes from the profile's `cv` wording when every CV language has one,
    so no CV can show other details (e.g. the IELTS band score); otherwise from the content file."""
    langs = [x for x in profile.get("languages", []) if x.get("use_on_cv", True)]
    if langs and all(isinstance(x.get("cv"), dict) and x["cv"].get(lang) for x in langs):
        return Bullet(", ".join(x["cv"][lang] for x in langs), ["languages"])
    return Bullet(c["languages"]["text"], c["languages"].get("sources", []))


def _postcode_city(address: str) -> str:
    """'Street 1, 8057 Zürich' -> '8057 Zürich' (the whole address if it has no Swiss postcode)."""
    m = re.search(r"\b\d{4}\s+[^,]+$", address)
    return m.group(0).strip() if m else address


def _details_items(c: dict, profile: dict) -> list[str]:
    """Permit wording from the content file; nationality, birth date, availability from the profile."""
    ident = profile["identity"]
    de = c.get("language") == "de"
    months = _MONTHS_DE if de else _MONTHS
    nationality = {"Brazilian": "Brasilien"} if de else {}
    items = [c["permit_statement"], ("Nationalität: " if de else "Nationality: ")
             + ", ".join(nationality.get(n, n) for n in ident["nationality"]["value"])]
    if ident["date_of_birth"].get("show_on_cv", True) and "date_of_birth" not in _hidden(c):
        dob = str(ident["date_of_birth"]["value"])  # YYYY-MM-DD
        items.append(f"{'Geboren' if de else 'Born'} {dob[8:10]}.{dob[5:7]}.{dob[0:4]}")
    start = str(profile.get("targets", {}).get("availability", {}).get("earliest_start", ""))
    if len(start) >= 7:
        items.append(f"{'Verfügbar ab' if de else 'Available from'} {months[int(start[5:7]) - 1]} {start[:4]}")
    return items



def load_cv_content(content_path: Path, profile: dict, evidence_dir: Path) -> CVContent:
    c = yaml.safe_load(content_path.read_text(encoding="utf-8"))
    ident = profile["identity"]
    roles_by_id = {r["id"]: r for r in profile["experience"]}

    lang = c.get("language", "en")
    roles: list[RoleBlock] = []
    for block in c["experience"]:
        role = roles_by_id[block["role"]]  # KeyError = content cites a role the profile lacks
        roles.append(RoleBlock(
            role_id=role["id"],
            employer_line=_employer_line(role, profile["experience"], lang),
            dates=f"{month_year(role['start'])} – {month_year(role['end'])}",
            title=_display_title(role, block, lang),
            team_note=_team_note_unless_said(role, lang, block) if block.get("show_team", True) else None,
            bullets=[Bullet(b["text"], b.get("sources", [])) for b in block.get("bullets", [])],
            scope=Bullet(block["scope"]["text"], block["scope"].get("sources", [])) if block.get("scope") else None,
        ))

    education = []
    for e in profile["education"]:
        extra = c.get("education_notes", {}).get(e["degree"], {})
        dates = e.get("dates", {})
        raw_notes = extra.get("bullets") or ([{"text": extra["text"], "sources": extra.get("sources", [])}]
                                             if extra.get("text") else [])
        education.append({
            "degree": extra.get("display_degree", e["degree"]),  # shorter label, same degree
            "institution": _local_country(e["institution"], lang),
            "dates": f"{month_year(dates.get('start'))} – {month_year(dates.get('end'))}",
            "notes": [Bullet(n["text"], n.get("sources", [])) for n in raw_notes],
        })

    certifications = []
    for cert in profile.get("certifications", []):
        if cert["name"].startswith("IELTS"):
            continue  # shown under languages
        year = str(cert.get("awarded", ""))[:4]
        issuer = cert.get("issuer", "").split(",")[0]
        certifications.append(f"{cert['name']} – {issuer}, {year}")

    overview, break_note = _career_overview(c, profile, lang)

    hidden = _hidden(c)
    photo = None
    if c.get("photo") and "photo" not in hidden:
        photo = evidence_dir / c["photo"]["file"]
    links = ident.get("links", {})
    address = ident["address"]["value"]
    contact = [ident[k]["value"] for k in ("phone", "email") if k not in hidden]
    return CVContent(
        language=c.get("language", "en"),
        name=ident["display_name"]["value"],
        headline=c["headline"],
        # No street on a CV (candidate, 2026-12-12): postcode and city only, e.g. "8057 Zürich".
        address=_city_only(address, lang) if "address" in hidden else _postcode_city(address),
        contact_items=[*contact, *[links[k] for k in ("linkedin", "github") if links.get(k)]],
        details_items=_details_items(c, profile),
        photo_path=photo,
        photo_crop=tuple(c["photo"]["crop"]) if photo and c["photo"].get("crop") else None,
        summary=Bullet(c["summary"]["text"], c["summary"].get("sources", [])),
        languages_line=_languages_line(c, profile, lang),
        skill_groups=[(g["label"], g["items"]) for g in c["skills"]],
        roles=roles,
        education=education,
        certifications=certifications,
        footer=c.get("footer", ""),
        derived={str(k): v for k, v in (c.get("derived") or {}).items()},
        achievements=[Bullet(a["text"], a.get("sources", [])) for a in c.get("achievements") or []],
        overview=overview,
        break_note=break_note,
    )


_LEGAL_SUFFIX = re.compile(r",?\s+(S\.A\.|p\.l\.c\.|plc|AG|GmbH|Ltd\.?|Inc\.?)$")


def _career_overview(c: dict, profile: dict, lang: str) -> tuple[list[tuple[str, str]], Bullet | None]:
    """One line per role (from the profile, so it always matches the experience section), newest first,
    plus an optional career break: `career_overview: {career_break: {start, end, text, sources}}`."""
    spec = c.get("career_overview")
    if not spec:
        return [], None
    blocks = {b["role"]: b for b in c["experience"]}
    all_roles = profile["experience"]
    rows = []
    for role in all_roles:
        if role["id"] not in blocks:
            continue
        same = [r for r in all_roles if r["employer"] == role["employer"]]
        industry = next((v for r in [role, *same] if (v := _localised(r, "industry", lang))), None)
        company = role.get("employer_short") or _LEGAL_SUFFIX.sub("", role["employer"])
        # "Title, Company (industry)": the company name and its industry (candidate, 2026-12-12).
        where = f"{company} ({industry})" if industry else company
        rows.append((str(role["start"]), f"{month_year(role['start'])} – {month_year(role['end'])}",
                     f"{_display_title(role, blocks[role['id']], lang)}, {where}"))
    note = None
    brk = spec.get("career_break") if isinstance(spec, dict) else None
    if brk:
        note = Bullet(brk["text"], brk.get("sources", []))
        rows.append((str(brk["start"]), f"{month_year(brk['start'])} – {month_year(brk['end'])}", brk["text"]))
    rows.sort(key=lambda r: r[0], reverse=True)
    return [(dates, text) for _, dates, text in rows], note


# --- traceability (mechanical Critic layer) --------------------------------------------------


def _numbers(text: str) -> set[str]:
    out = set()
    for m in _NUMBER.finditer(text):
        n = m.group(1).replace(",", "")
        if re.fullmatch(r"(19|20)\d{2}", n):  # years are checked by the dates, not here
            continue
        out.add(n.rstrip("0").rstrip(".") if "." in n else n)
    return out


def _with_rounding(numbers: set[str]) -> set[str]:
    """A source value of 79.40 may be written as 79 (marks, percentages)."""
    out = set(numbers)
    for n in numbers:
        if "." in n:
            out.add(str(round(float(n))))
    return out


def _source_texts(profile: dict) -> dict[str, str]:
    """Every citable id -> all text and metric values under it, flattened."""
    index: dict[str, str] = {}

    def flatten(node) -> str:
        if isinstance(node, dict):
            return " ".join(flatten(v) for v in node.values())
        if isinstance(node, list):
            return " ".join(flatten(v) for v in node)
        if isinstance(node, float):
            # 0.79 is citable as 79 (%); 0.5 as 50
            return f"{node} {round(node * 100, 6):g}"
        return str(node)

    for role in profile.get("experience", []):
        index[role["id"]] = flatten({k: v for k, v in role.items() if k != "achievements"})
        for a in role.get("achievements", []):
            index[a["id"]] = flatten(a)
    for edu in profile.get("education", []):
        for proj in edu.get("individual_projects", []):
            if proj.get("id"):
                index[proj["id"]] = flatten(proj)
    for section in ("identity", "work_authorisation", "languages", "education", "certifications", "skills", "targets"):
        if section in profile:
            index[section] = flatten(profile[section])
    return index


def _similar(a: str, b: str) -> bool:
    """Near-identical wording (a bullet that only restates the scope line)."""
    import difflib

    norm = lambda s: " ".join(s.split()).lower()  # noqa: E731
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio() > 0.7


# Wording a native German speaker struck from the candidate's German CV, with the advice to show.
GERMAN_AVOID = {
    r"\bgeschäftliche[n]? Anforderungen\b": "don't use 'geschäftliche Anforderungen'",
    r"\betwa\b": "use 'wie' instead of 'etwa'",
    r"Fachfrau": "use 'Datenanalystin', never 'Fachfrau'",
    r"\bu\. a\.": "write 'u.a.', not 'u. a.'",
}
# A mark ("76/100", "(70/100)", "(79 %)"). UK MSc marks read as low to Swiss readers (70 = Distinction).
_MARK = re.compile(r"\b\d{2}(?:[.,]\d+)?\s*/\s*100\b")
# "(79 %)" is a mark only in a line about modules or the dissertation; elsewhere it is a project result.
_PERCENT_MARK = re.compile(r"\(\s*\d{2}(?:[.,]\d+)?\s*%\s*\)")
_GRADED = re.compile(r"Modul|Dissertation|Masterarbeit", re.IGNORECASE)


def _msc_mark(text: str):
    """The first module or dissertation mark in an MSc note, or None."""
    return _MARK.search(text) or (_PERCENT_MARK.search(text) if _GRADED.search(text) else None)


_CATCH_ALL = re.compile(r"\b(also used|other|others|misc|weitere|sonstige|auch verwendet)\b", re.IGNORECASE)
_SEEKING = re.compile(r"\b(seeking|looking for|auf der suche|suche (eine|nach))\b", re.IGNORECASE)


def style_problems(text: str, language: str) -> list[str]:
    """German phrases the candidate's reviewer ruled out."""
    if language != "de":
        return []
    return [advice for pattern, advice in GERMAN_AVOID.items() if re.search(pattern, text)]


def check_traceability(content: CVContent, profile: dict) -> list[str]:
    """Problems found; empty list = every number traced and every cited id exists."""
    index = _source_texts(profile)
    problems: list[str] = []
    blocks: list[tuple[str, Bullet]] = [("summary", content.summary), ("languages", content.languages_line)]
    for label, _ in content.skill_groups:  # the candidate's rule: tools sit in their cluster
        if _CATCH_ALL.search(label):
            problems.append(f"skills: '{label}' is a catch-all line; put each tool in the cluster it belongs to")
    if _SEEKING.search(content.summary.text):  # the candidate's rule: the headline says what she seeks, not the summary
        problems.append("summary: remove the sentence about the role she is seeking (the headline covers it)")
    blocks += [(f"achievement {i + 1}", a) for i, a in enumerate(content.achievements)]
    if content.break_note:
        blocks.append(("career break", content.break_note))
    for r in content.roles:
        if r.scope and r.scope.text.strip():
            blocks.append((f"{r.role_id} scope", r.scope))
            for i, b in enumerate(r.bullets):
                if _similar(b.text, r.scope.text):
                    problems.append(f"{r.role_id} bullet {i + 1}: repeats the scope line; delete it or say something new")
        else:  # the candidate's rule: every role shows what it was responsible for, in every CV
            problems.append(f"{r.role_id}: scope line missing (every role must state its scope, in every CV)")
        blocks += [(f"{r.role_id} bullet {i + 1}", b) for i, b in enumerate(r.bullets)]
    for e in content.education:
        blocks += [(f"education {e['degree']} note {i + 1}", n) for i, n in enumerate(e["notes"])]
        if e["degree"].startswith("MSc"):  # the candidate's rule: no MSc module or dissertation marks on a CV
            problems += [f"education {e['degree']} note {i + 1}: remove the mark ('{m.group()}'); MSc marks never go on a CV"
                         for i, n in enumerate(e["notes"]) for m in [_msc_mark(n.text)] if m]

    for where, b in blocks:
        problems += [f"{where}: {advice}" for advice in style_problems(b.text, content.language)]
        missing_ids = [s for s in b.sources if s not in index]
        if missing_ids:
            problems.append(f"{where}: cites unknown source ids {missing_ids}")
        if not b.sources:
            problems.append(f"{where}: no sources cited")
            continue
        pool = _with_rounding(_numbers(" ".join(index.get(s, "") for s in b.sources)))
        for n in sorted(_numbers(normalise_numbers(b.text, content.language))):
            if n not in pool and n not in content.derived:
                problems.append(f"{where}: number '{n}' not found in cited sources {b.sources}")
    return problems
