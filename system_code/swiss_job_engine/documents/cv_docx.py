"""Render a CVContent to an editable Word file, next to the PDF.

Same content and order as the PDF (cv_pdf.py), built from ordinary Word features so it stays easy to
edit: real bullet lists, a right tab stop for dates (no tables in the body), plain paragraph styles.
The YAML stays the source of truth: changes made in Word are not read back by the engine and are not
checked against the profile.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from swiss_job_engine.documents.cv_content import CVContent

ACCENT = RGBColor(0x1F, 0x3A, 0x5F)
MUTED = RGBColor(0x55, 0x55, 0x55)
FONT = "Calibri"
BODY_PT = 9.6
from swiss_job_engine.documents.cv_pdf import _SECTION_TITLES  # noqa: E402 - one list of section names for both files


def _is_phone(item: str) -> bool:
    return bool(re.fullmatch(r"\+?[\d\s()/-]{7,}", item.strip()))


def _spacing(p, before: float = 0, after: float = 0, line: float = 1.08) -> None:
    f = p.paragraph_format
    f.space_before, f.space_after, f.line_spacing = Pt(before), Pt(after), line


def _run(p, text: str, size: float = BODY_PT, bold: bool = False, italic: bool = False, color=None):
    r = p.add_run(text)
    r.font.name, r.font.size, r.bold, r.italic = FONT, Pt(size), bold, italic
    if color is not None:
        r.font.color.rgb = color
    return r


def _bottom_border(p) -> None:
    """The thin accent rule under a section heading."""
    ppr = p._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "5"), ("w:space", "1"), ("w:color", "1F3A5F")):
        bottom.set(qn(k), v)
    borders.append(bottom)
    ppr.append(borders)


def _no_borders(table) -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "nil")
        borders.append(el)
    tbl_pr.append(borders)


def render_cv_docx(content: CVContent, out_path: Path) -> Path:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.left_margin = sec.right_margin = Mm(16)
    sec.top_margin, sec.bottom_margin = Mm(14), Mm(13)
    usable = sec.page_width - sec.left_margin - sec.right_margin

    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = FONT, Pt(BODY_PT)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    bullet_style = doc.styles["List Bullet"]
    bullet_style.font.name, bullet_style.font.size = FONT, Pt(BODY_PT)

    def para(container=None, align=None):
        p = (container or doc).add_paragraph()
        _spacing(p)
        if align is not None:
            p.alignment = align
        return p

    # --- header: text left, photo right ------------------------------------------------------
    sep = "  |  "
    phone = [i for i in content.contact_items if _is_phone(i)]
    others = [i for i in content.contact_items if not _is_phone(i)]
    has_photo = bool(content.photo_path and content.photo_path.exists())
    table = doc.add_table(rows=1, cols=2 if has_photo else 1)
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    _no_borders(table)
    cell = table.cell(0, 0)
    if has_photo:
        cell.width, table.cell(0, 1).width = usable - Mm(34), Mm(34)
    first = cell.paragraphs[0]
    _spacing(first)
    _run(first, content.name, 22, bold=True, color=ACCENT)
    _run(para(cell), content.headline, 11.5, bold=True, color=MUTED)
    _run(para(cell), sep.join(x for x in [content.address, *phone] if x), 9.2)
    _run(para(cell), sep.join(others), 9.2)
    if content.details_items:
        _run(para(cell), content.details_items[0], 9.2, bold=True)  # permit: most important fact for a Swiss screener
        if content.details_items[1:]:
            _run(para(cell), sep.join(content.details_items[1:]), 9.2)
    if has_photo:
        from PIL import Image as PILImage

        img = PILImage.open(content.photo_path).convert("RGB")
        if content.photo_crop:
            img = img.crop(content.photo_crop)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        buf.seek(0)
        pic = table.cell(0, 1).paragraphs[0]
        pic.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        pic.add_run().add_picture(buf, width=Mm(30))

    def section(title: str) -> None:
        p = para()
        _spacing(p, before=10, after=3)
        _run(p, _SECTION_TITLES.get(content.language, {}).get(title, title).upper(), 10.5, bold=True, color=ACCENT)
        _bottom_border(p)

    def body(text: str, bold_label: str | None = None) -> None:
        p = para(align=WD_ALIGN_PARAGRAPH.JUSTIFY)
        if bold_label:
            _run(p, f"{bold_label}: ", bold=True)
        _run(p, text)

    def bullet(text: str) -> None:
        p = doc.add_paragraph(style="List Bullet")
        _spacing(p, after=1.5)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        _run(p, text)

    def dated_line(left: str, dates: str, before: float) -> None:
        p = para()
        _spacing(p, before=before)
        p.paragraph_format.tab_stops.add_tab_stop(usable, WD_TAB_ALIGNMENT.RIGHT)
        _run(p, left, bold=True)
        _run(p, f"\t{dates}")

    # --- profile, skills, languages ----------------------------------------------------------
    section("Profile")
    body(content.summary.text)
    if content.achievements:
        section("Selected Achievements")
        for a in content.achievements:
            bullet(a.text)
    if content.overview:
        section("Career Overview")
        for dates, text in content.overview:
            p = para()
            _spacing(p, after=1)
            f = p.paragraph_format
            f.left_indent, f.first_line_indent = Mm(34), Mm(-34)  # wrapped text stays aligned after the dates
            f.tab_stops.add_tab_stop(Mm(34))
            _run(p, f"{dates}\t{text}", 9.2)
    section("Skills")
    for label, items in content.skill_groups:
        body(items, bold_label=label)
    section("Languages")
    body(content.languages_line.text)

    # --- experience --------------------------------------------------------------------------
    section("Professional Experience")
    previous = None
    for r in content.roles:
        employer = r.employer_line.split(" – ")[0]
        gap = 0 if previous is None else (4 if employer == previous else 9)
        previous = employer
        dated_line(r.title, r.dates, gap)  # role title in bold first, then company and industry in italics
        p = para()
        _spacing(p, after=1)
        _run(p, r.employer_line, italic=True)
        scope = " ".join(([r.scope.text] if r.scope else []) + ([f"{r.team_note}."] if r.team_note else []))
        if scope:
            p = para(align=WD_ALIGN_PARAGRAPH.JUSTIFY)
            _spacing(p, after=1.5)
            _run(p, scope, color=MUTED)
        for b in r.bullets:
            bullet(b.text)

    # --- education, certifications -----------------------------------------------------------
    section("Education")
    for i, e in enumerate(content.education):
        dated_line(f"{e['degree']} – {e['institution']}", e["dates"], 5 if i else 0)
        for n in e["notes"]:
            bullet(n.text)
    section("Certifications")
    for c in content.certifications:
        bullet(c)
    if content.footer:
        p = para()
        _spacing(p, before=8)
        _run(p, content.footer, 8.8, italic=True, color=MUTED)

    doc.core_properties.title, doc.core_properties.author = f"CV – {content.name}", content.name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return out_path
