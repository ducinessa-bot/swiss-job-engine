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
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from swiss_job_engine.documents.cv_content import CVContent

_SECTION_TITLES = {"de": {"Profile": "Profil", "Skills": "Kenntnisse", "Languages": "Sprachen",
                          "Professional Experience": "Berufserfahrung", "Education": "Ausbildung",
                          "Certifications": "Zertifikate"}}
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


def _styles(regular: str, bold: str, italic: str) -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName=regular, fontSize=9.6, leading=12.2, textColor=colors.black)
    return {
        "name": ParagraphStyle("name", parent=base, fontName=bold, fontSize=22, leading=26, textColor=ACCENT),
        "headline": ParagraphStyle("headline", parent=base, fontName=bold, fontSize=11.5, leading=15, textColor=MUTED),
        "contact": ParagraphStyle("contact", parent=base, fontSize=9.2, leading=12),
        "section": ParagraphStyle("section", parent=base, fontName=bold, fontSize=10.5, leading=13, textColor=ACCENT,
                                  spaceBefore=7, spaceAfter=1),
        # Running text is justified; header, employer/date rows and titles stay left-aligned.
        "body": ParagraphStyle("body", parent=base, alignment=TA_JUSTIFY),
        "employer": ParagraphStyle("employer", parent=base, fontName=bold),
        "dates": ParagraphStyle("dates", parent=base, alignment=TA_RIGHT),
        "title": ParagraphStyle("title", parent=base, fontName=italic, spaceAfter=1),
        "scope": ParagraphStyle("scope", parent=base, textColor=MUTED, spaceAfter=1.5, alignment=TA_JUSTIFY),
        "bullet": ParagraphStyle("bullet", parent=base, leftIndent=10, bulletIndent=1, bulletFontName=regular,
                                 spaceAfter=1.2, alignment=TA_JUSTIFY),
        "footer": ParagraphStyle("footer", parent=base, fontName=italic, fontSize=8.8, textColor=MUTED, spaceBefore=6),
    }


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


def render_cv_pdf(content: CVContent, out_path: Path) -> Path:
    regular, bold, italic = _register_fonts()
    st = _styles(regular, bold, italic)
    page_w, _ = A4
    margin = 16 * mm
    usable = page_w - 2 * margin
    story: list = []

    # --- header: text left, photo right ------------------------------------------------------
    sep = "  |  "
    header_text = [
        Paragraph(_esc(content.name), st["name"]),
        Paragraph(_esc(content.headline), st["headline"]),
        Paragraph(_esc(content.address), st["contact"]),
        Paragraph(sep.join(_linkify(i) for i in content.contact_items), st["contact"]),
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
    story += section("Skills")
    for label, items in content.skill_groups:
        story.append(Paragraph(f"<b>{_esc(label)}:</b> {_esc(items)}", st["body"]))
    story += section("Languages") + [Paragraph(_esc(content.languages_line.text), st["body"])]

    # --- experience --------------------------------------------------------------------------
    story += section("Professional Experience")
    for r in content.roles:
        row = Table([[Paragraph(_esc(r.employer_line), st["employer"]), Paragraph(r.dates, st["dates"])]],
                    colWidths=[usable * 0.78, usable * 0.22])
        row.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                                 ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
        block = [row, Paragraph(_esc(r.title), st["title"])]
        # Scope line (+ team size) on its own line: on the title line an ATS would read it as
        # part of the job title.
        scope_parts = [_esc(r.scope.text)] if r.scope else []
        if r.team_note:
            scope_parts.append(_esc(r.team_note) + ".")
        if scope_parts:
            block.append(Paragraph(" ".join(scope_parts), st["scope"]))
        block += [Paragraph(_esc(b.text), st["bullet"], bulletText="•") for b in r.bullets]
        story.append(KeepTogether(block))

    # --- education, certifications -----------------------------------------------------------
    story += section("Education")
    for e in content.education:
        row = Table([[Paragraph(f"{_esc(e['degree'])} — {_esc(e['institution'])}", st["employer"]),
                      Paragraph(e["dates"], st["dates"])]], colWidths=[usable * 0.78, usable * 0.22])
        row.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        block = [row]
        block += [Paragraph(_esc(n.text), st["bullet"], bulletText="•") for n in e["notes"]]
        story.append(KeepTogether(block))
    story += section("Certifications")
    story += [Paragraph(_esc(c), st["bullet"], bulletText="•") for c in content.certifications]
    if content.footer:
        story.append(Paragraph(_esc(content.footer), st["footer"]))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=margin, rightMargin=margin,
                            topMargin=14 * mm, bottomMargin=13 * mm, title=f"CV — {content.name}",
                            author=content.name)
    doc.build(story)
    return out_path
