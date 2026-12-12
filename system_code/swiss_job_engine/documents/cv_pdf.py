"""Render a CVContent to an ATS-friendly A4 PDF.

Choices driven by the parse checks in parsing/cv_parser.py (which flagged real problems in
earlier CVs):
- single column, text in reading order; one employer line per role, dates on the same line;
- TrueType fonts embedded with a Unicode map, so bullets and accents extract as text
  (not '(cid:127)');
- standard section headings; languages in their own section; permit in the first lines;
- photo top-right (Swiss convention), as an image beside the header text.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    HRFlowable,
    Image,
    KeepTogether,
    PageTemplate,
    Paragraph,

    Spacer,
    Table,
    TableStyle,
)

from swiss_job_engine.documents.cv_content import CVContent

_SECTION_TITLES = {"de": {"Profile": "Profil", "Skills": "Kenntnisse", "Languages": "Sprachen",
                          "Professional Experience": "Berufserfahrung", "Education": "Ausbildung",
                          "Certifications": "Zertifikate", "Selected Achievements": "Ausgewählte Erfolge",
                          "Career Overview": "Werdegang im Überblick"}}
ACCENT = colors.HexColor("#1F3A5F")
MUTED = colors.HexColor("#555555")

_FONT_CANDIDATES = [
    # (regular, bold, italic) — Windows, then common Linux/macOS open fonts
    ("C:/Windows/Fonts/calibri.ttf", "C:/Windows/Fonts/calibrib.ttf", "C:/Windows/Fonts/calibrii.ttf"),
    ("/usr/share/fonts/truetype/crosextra/Carlito-Regular.ttf", "/usr/share/fonts/truetype/crosextra/Carlito-Bold.ttf",
     "/usr/share/fonts/truetype/crosextra/Carlito-Italic.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"),
]


def _register_fonts() -> tuple[str, str, str]:
    for regular, bold, italic in _FONT_CANDIDATES:
        if all(Path(p).exists() for p in (regular, bold, italic)):
            pdfmetrics.registerFont(TTFont("CV", regular))
            pdfmetrics.registerFont(TTFont("CV-Bold", bold))
            pdfmetrics.registerFont(TTFont("CV-Italic", italic))
            pdfmetrics.registerFontFamily("CV", normal="CV", bold="CV-Bold", italic="CV-Italic", boldItalic="CV-Bold")
            return "CV", "CV-Bold", "CV-Italic"
    raise RuntimeError("No embeddable TrueType font found (need Calibri, Carlito or DejaVu Sans).")


BULLET_INDENT = 10  # wrapped lines of a bullet start exactly under the first line's text


def _styles(regular: str, bold: str, italic: str, scale: float = 1.0) -> dict[str, ParagraphStyle]:
    """Text styles; `scale` grows or shrinks every size and gap together (see render_cv_pdf)."""
    s = scale
    base = ParagraphStyle("base", fontName=regular, fontSize=9.6 * s, leading=12.4 * s, textColor=colors.black)
    return {
        "name": ParagraphStyle("name", parent=base, fontName=bold, fontSize=22 * s, leading=26 * s, textColor=ACCENT),
        "headline": ParagraphStyle("headline", parent=base, fontName=bold, fontSize=11.5 * s, leading=15 * s, textColor=MUTED),
        "contact": ParagraphStyle("contact", parent=base, fontSize=9.2 * s, leading=12 * s),
        "section": ParagraphStyle("section", parent=base, fontName=bold, fontSize=10.5 * s, leading=13 * s, textColor=ACCENT,
                                  spaceBefore=10 * s, spaceAfter=1),
        # Running text is justified; header, employer/date rows and titles stay left-aligned.
        "body": ParagraphStyle("body", parent=base, alignment=TA_JUSTIFY),
        "employer": ParagraphStyle("employer", parent=base, fontName=bold),
        "dates": ParagraphStyle("dates", parent=base, alignment=TA_RIGHT),
        "title": ParagraphStyle("title", parent=base, fontName=italic, spaceAfter=1),
        "scope": ParagraphStyle("scope", parent=base, textColor=MUTED, spaceAfter=1.5 * s, alignment=TA_JUSTIFY),
        # Hanging indent: the bullet sits in the margin strip, every line of text starts at BULLET_INDENT.
        "bullet": ParagraphStyle("bullet", parent=base, leftIndent=BULLET_INDENT * s, firstLineIndent=0, bulletIndent=1,
                                 bulletFontName=regular, spaceAfter=1.5 * s, alignment=TA_JUSTIFY),
        "footer": ParagraphStyle("footer", parent=base, fontName=italic, fontSize=8.8 * s, textColor=MUTED, spaceBefore=8 * s),
    }


def _bullet(text: str, style: ParagraphStyle) -> Paragraph:
    """A bullet whose wrapped lines align with its first line (the '•' hangs to the left of the text)."""
    return Paragraph(f'<bullet indent="1">•</bullet>{text}', style)


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _linkify(item: str) -> str:
    """Clickable link; the visible text stays the plain address so an ATS still reads it."""
    text = _esc(item)
    if "@" in item and " " not in item:
        href = f"mailto:{item}"
    elif item.startswith(("linkedin.com", "github.com", "www.")) or "://" in item:
        href = item if "://" in item else f"https://{item}"
    else:
        return text
    return f'<a href="{_esc(href)}" color="#1F3A5F">{text}</a>'


def _photo(path: Path, crop: tuple[int, int, int, int] | None, width_mm: float = 30) -> Image:
    from PIL import Image as PILImage

    img = PILImage.open(path).convert("RGB")
    if crop:
        img = img.crop(crop)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    buf.seek(0)
    w = width_mm * mm
    return Image(buf, width=w, height=w * img.height / img.width)


SCALES = (1.14, 1.1, 1.06, 1.03, 1.0, 0.97, 0.94, 0.91)  # largest first
MAX_PAGES = 2


def render_cv_pdf(content: CVContent, out_path: Path, max_pages: int = MAX_PAGES) -> Path:
    """Render at the largest text size that still fits `max_pages` (so page 2 isn't half empty and the
    text isn't smaller than it needs to be). If nothing fits, the smallest size is used and the page
    check reports it."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for scale in SCALES:
        pdf, pages = _render(content, scale)
        if pages <= max_pages:
            break
    out_path.write_bytes(pdf)
    try:  # editable Word copy next to the PDF, for the candidate's own last touches
        from swiss_job_engine.documents.cv_docx import render_cv_docx

        render_cv_docx(content, out_path.with_suffix(".docx"))
    except Exception as exc:  # noqa: BLE001 - the PDF is the deliverable; a Word problem must not block it
        print(f"warning: Word copy not written ({exc})")
    return out_path


def _is_phone(item: str) -> bool:
    return bool(re.fullmatch(r"\+?[\d\s()/-]{7,}", item.strip()))


def _render(content: CVContent, scale: float) -> tuple[bytes, int]:
    regular, bold, italic = _register_fonts()
    st = _styles(regular, bold, italic, scale)
    page_w, _ = A4
    margin = 16 * mm
    # Frame padding is 0 (see the template below), so tables, text and photo share both edges.
    usable = page_w - 2 * margin
    story: list = []

    # --- header: text left, photo right ------------------------------------------------------
    sep = "  |  "
    phone = [i for i in content.contact_items if _is_phone(i)]
    others = [i for i in content.contact_items if not _is_phone(i)]
    address_line = sep.join(x for x in [content.address, *phone] if x)  # phone next to the address
    header_text = [
        Paragraph(_esc(content.name), st["name"]),
        Paragraph(_esc(content.headline), st["headline"]),
        Paragraph(_esc(address_line), st["contact"]),
        Paragraph(sep.join(_linkify(i) for i in others), st["contact"]),
        # Permit on its own line (most important fact for a Swiss screener), the rest below it.
        Paragraph(f"<b>{_esc(content.details_items[0])}</b>", st["contact"]),
        Paragraph(_esc(sep.join(content.details_items[1:])), st["contact"]),
    ]
    photo_w = 30 * mm
    if content.photo_path and content.photo_path.exists():
        header = Table([[header_text, _photo(content.photo_path, content.photo_crop)]],
                       colWidths=[usable - photo_w - 4 * mm, photo_w + 4 * mm])
    else:
        header = Table([[header_text]], colWidths=[usable])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
    story += [header, Spacer(1, 2 * mm)]

    def section(title: str) -> list:
        title = _SECTION_TITLES.get(content.language, {}).get(title, title)
        return [Paragraph(title.upper(), st["section"]),
                HRFlowable(width="100%", thickness=0.6, color=ACCENT, spaceBefore=0, spaceAfter=3)]

    # --- profile, skills, languages ----------------------------------------------------------
    story += section("Profile") + [Paragraph(_esc(content.summary.text), st["body"])]
    if content.achievements:
        story += section("Selected Achievements")
        story += [_bullet(_esc(a.text), st["bullet"]) for a in content.achievements]
    if content.overview:
        story += section("Career Overview")
        widest = max(pdfmetrics.stringWidth(d, regular, st["body"].fontSize) for d, _ in content.overview) + 10
        rows = Table([[Paragraph(d, st["contact"]), Paragraph(_esc(t), st["contact"])] for d, t in content.overview],
                     colWidths=[widest, usable - widest])
        rows.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                  ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                                  ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(rows)
    story += section("Skills")
    for label, items in content.skill_groups:
        story.append(Paragraph(f"<b>{_esc(label)}:</b> {_esc(items)}", st["body"]))
    story += section("Languages") + [Paragraph(_esc(content.languages_line.text), st["body"])]

    # --- experience --------------------------------------------------------------------------
    # Date column just wide enough for the widest date range, so employer lines get the rest.
    all_dates = [r.dates for r in content.roles] + [e["dates"] for e in content.education]
    date_w = max(pdfmetrics.stringWidth(d, regular, st["dates"].fontSize) for d in all_dates) + 6 if all_dates else usable * 0.2
    story += section("Professional Experience")
    previous_employer = None
    for r in content.roles:
        # Visible break between roles: a clear gap at a new company, a smaller one between roles
        # at the same company.
        if previous_employer is not None:
            same = r.employer_line.split(" – ")[0] == previous_employer
            story.append(Spacer(1, (4 if same else 9) * scale))
        previous_employer = r.employer_line.split(" – ")[0]
        # Role title first, in bold, with the dates; company, industry and location below in italics.
        row = Table([[Paragraph(_esc(r.title), st["employer"]), Paragraph(r.dates, st["dates"])]],
                    colWidths=[usable - date_w, date_w])
        row.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                                 ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
        block = [row, Paragraph(_esc(r.employer_line), st["title"])]
        # Scope line (+ team size) on its own line: on the title line an ATS would read it as
        # part of the job title.
        scope_parts = [_esc(r.scope.text)] if r.scope else []
        if r.team_note:
            scope_parts.append(_esc(r.team_note) + ".")
        if scope_parts:
            block.append(Paragraph(" ".join(scope_parts), st["scope"]))
        block += [_bullet(_esc(b.text), st["bullet"]) for b in r.bullets]
        story.append(KeepTogether(block))

    # --- education, certifications -----------------------------------------------------------
    story += section("Education")
    for i, e in enumerate(content.education):
        if i:
            story.append(Spacer(1, 5 * scale))
        row = Table([[Paragraph(f"{_esc(e['degree'])} – {_esc(e['institution'])}", st["employer"]),
                      Paragraph(e["dates"], st["dates"])]], colWidths=[usable - date_w, date_w])
        row.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        block = [row]
        block += [_bullet(_esc(n.text), st["bullet"]) for n in e["notes"]]
        story.append(KeepTogether(block))
    story += section("Certifications")
    story += [_bullet(_esc(c), st["bullet"]) for c in content.certifications]
    if content.footer:
        story.append(Paragraph(_esc(content.footer), st["footer"]))

    buf = io.BytesIO()
    doc = _NoPaddingDoc(buf, pagesize=A4, leftMargin=margin, rightMargin=margin,
                        topMargin=14 * mm, bottomMargin=13 * mm, title=f"CV – {content.name}", author=content.name)
    doc.build(story)
    return buf.getvalue(), doc.page


class _NoPaddingDoc(BaseDocTemplate):
    """SimpleDocTemplate's frame adds 6 pt inside the margins for running text but not for tables,
    which put the header, employer rows and photo out of line with the text. No padding: one edge."""

    def build(self, flowables, **kw):
        self._calc()
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="normal",
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        self.addPageTemplates([PageTemplate(id="page", frames=[frame])])
        super().build(flowables, **kw)
