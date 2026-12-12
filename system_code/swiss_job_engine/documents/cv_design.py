"""Designed two-column CV (beige sidebar, round photo), built on request only.

Same content as the standard CV (a CVContent loaded from a cv_content*.yaml and checked against the
profile); only the presentation differs. The standard single-column PDF stays the one to upload to
application portals: screening software reads two-column layouts less reliably. This one is for
people: emails, networking, printing.

Layout: page 1 has a header band with the name; the sidebar carries profile, contact, details and
languages on page 1, and skills and certifications on page 2. The main column flows across pages
with the selected achievements, the experience (roles at the same employer grouped under one
company line), the career break, and the education.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from swiss_job_engine.documents.cv_content import CVContent, RoleBlock
from swiss_job_engine.documents.cv_pdf import _SECTION_TITLES, _esc

PAGE_W, PAGE_H = A4
SIDEBAR_X, SIDEBAR_W = 16.0, 188.0          # beige column, with a thin white strip on the left
MAIN_X = SIDEBAR_X + SIDEBAR_W + 24.0
MAIN_W = PAGE_W - MAIN_X - 26.0
BAND_TOP, BAND_H = 34.0, 100.0              # header band on page 1 (from the top edge)
MAIN_TOP_P1 = 158.0                          # main column starts below the name on page 1
SIDE_TOP_P1 = 175.0                          # sidebar starts below the photo on page 1
TOP, BOTTOM = 40.0, 34.0

SIDEBAR = colors.HexColor("#EFD3AE")
SIDEBAR_BAND = colors.HexColor("#EACA98")
BAND = colors.HexColor("#FAF3E3")
TEAL = colors.HexColor("#1D4B5E")
TEXT = colors.HexColor("#5F5F5F")
DARK = colors.HexColor("#4A4A4A")

_DE_EXTRA = {"Contact": "Kontakt", "Technical Skills": "Kenntnisse", "Career break": "Berufliche Auszeit",
             "Personal Details": "Persönliche Angaben"}

_FONTS = {
    "D-Display": ["C:/Windows/Fonts/bahnschrift.ttf"],
    "D-Body": ["C:/Windows/Fonts/segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    "D-Bold": ["C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    "D-Italic": ["C:/Windows/Fonts/segoeuii.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"],
}


def _register() -> None:
    for name, paths in _FONTS.items():
        if name in pdfmetrics.getRegisteredFontNames():
            continue
        path = next((p for p in paths if Path(p).exists()), None)
        if path is None:  # no display font: fall back to the body font
            path = next(p for p in _FONTS["D-Body"] if Path(p).exists())
        pdfmetrics.registerFont(TTFont(name, path))
    pdfmetrics.registerFontFamily("D-Body", normal="D-Body", bold="D-Bold", italic="D-Italic", boldItalic="D-Bold")


def _t(title: str, lang: str) -> str:
    if lang != "de":
        return title
    return _SECTION_TITLES["de"].get(title) or _DE_EXTRA.get(title, title)


class _Spaced(Flowable):
    """Letter-spaced heading with a short rule below (sidebar), or a plain bold heading (main)."""

    def __init__(self, text: str, size: float, color, char_space: float, rule: bool, font: str = "D-Bold"):
        super().__init__()
        self.text, self.size, self.color, self.cs, self.rule, self.font = text, size, color, char_space, rule, font

    def wrap(self, avail_w, avail_h):
        self.width = avail_w
        # Tighten the letter spacing (then the size) when a long title would run past the column.
        while self.cs > 0.5 and pdfmetrics.stringWidth(self.text, self.font, self.size) + self.cs * len(self.text) > avail_w:
            self.cs -= 0.25
        while pdfmetrics.stringWidth(self.text, self.font, self.size) + self.cs * len(self.text) > avail_w:
            self.size -= 0.25
        self.height = self.size + (14 if self.rule else 4)
        return self.width, self.height

    def draw(self):
        c = self.canv
        c.setFillColor(self.color)
        c.setFont(self.font, self.size)
        y = self.height - self.size
        c.drawString(0, y, self.text, charSpace=self.cs)
        if self.rule:
            c.setStrokeColor(self.color)
            c.setLineWidth(0.8)
            c.line(0, y - 9, 24, y - 9)


def _styles(s: float) -> dict[str, ParagraphStyle]:
    base = dict(fontName="D-Body", textColor=TEXT)
    return {
        "side": ParagraphStyle("side", **base, fontSize=8.6 * s, leading=12.8 * s, alignment=TA_JUSTIFY),
        "side_item": ParagraphStyle("side_item", **base, fontSize=8.6 * s, leading=12.2 * s, spaceAfter=3.6 * s),
        "body": ParagraphStyle("body", **base, fontSize=8.4 * s, leading=11.6 * s),
        "bullet": ParagraphStyle("bullet", **base, fontSize=8.6 * s, leading=12.4 * s, alignment=TA_JUSTIFY,
                                 leftIndent=11, bulletIndent=2, spaceAfter=1.6 * s, bulletFontName="D-Body"),
        "role": ParagraphStyle("role", fontName="D-Display", textColor=TEAL, fontSize=8.8, leading=12.4 * s),
        "dates": ParagraphStyle("dates", fontName="D-Display", textColor=TEAL, fontSize=8.8, leading=12.4 * s,
                                alignment=TA_RIGHT),
        "employer": ParagraphStyle("employer", **base, fontSize=8.6 * s, leading=12.4 * s, spaceAfter=4 * s),
        "footer": ParagraphStyle("footer", fontName="D-Italic", textColor=TEXT, fontSize=8.2 * s, leading=11.6 * s,
                                alignment=TA_JUSTIFY),
    }


def _round_photo(path: Path, crop, frame=None) -> ImageReader:
    """frame: [left, top, right, bottom] square around the face in the original photo (photo.design_frame)."""
    from PIL import Image as PILImage, ImageDraw

    img = PILImage.open(path).convert("RGB")
    if frame:
        img = img.crop(tuple(frame))
    else:  # centre of the CV crop, square
        if crop:
            img = img.crop(crop)
        side = min(img.size)
        x, y = (img.width - side) // 2, (img.height - side) // 2
        img = img.crop((x, y, x + side, y + side))
    img = img.resize((600, 600))
    ring = 24
    out = PILImage.new("RGBA", (600 + 2 * ring, 600 + 2 * ring), (0, 0, 0, 0))
    ImageDraw.Draw(out).ellipse((0, 0, out.width - 1, out.height - 1), fill=(255, 255, 255, 255))
    mask = PILImage.new("L", (600, 600), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 599, 599), fill=255)
    out.paste(img, (ring, ring), mask)
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    buf.seek(0)
    return ImageReader(buf)


def _start(dates: str) -> tuple[int, int]:
    m = re.match(r"(\d{2})/(\d{4})", dates)
    return (int(m.group(2)), int(m.group(1))) if m else (0, 0)


def _groups(roles: list[RoleBlock]) -> list[list[RoleBlock]]:
    """Consecutive roles at the same employer share one company line, as in the template."""
    out: list[list[RoleBlock]] = []
    for r in roles:
        if out and out[-1][0].employer_line.split(" – ")[0] == r.employer_line.split(" – ")[0]:
            out[-1].append(r)
        else:
            out.append([r])
    return out


def _dated(left: str, right: str, st: dict, top: float = 0) -> Table:
    date_w = pdfmetrics.stringWidth(right, "D-Display", st["dates"].fontSize) + 3
    t = Table([[Paragraph(left, st["role"]), Paragraph(right, st["dates"])]], colWidths=[MAIN_W - date_w, date_w])
    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), top), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                           ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    return t


def _bullet(text: str, st: dict) -> Paragraph:
    return Paragraph(_esc(text), st["bullet"], bulletText="•")


def _main_story(c: CVContent, st: dict, s: float, air: float = 1.0) -> list:
    lang = c.language

    def heading(title: str) -> list:
        return [Spacer(1, 10 * s * air), _Spaced(_t(title, lang).upper(), 11.5 * s, TEAL, 0.3, False), Spacer(1, 3 * s * air)]

    story: list = []
    if c.achievements:
        story += heading("Selected Achievements")
        story += [_bullet(a.text, st) for a in c.achievements]

    story += heading("Professional Experience")
    brk = None
    if c.break_note:
        brk = next(((d, t) for d, t in c.overview if t == c.break_note.text), None)
    for i, group in enumerate(_groups(c.roles)):
        # The career break goes where it falls in time (after the newest group that started later).
        if brk and _start(group[0].dates) <= _start(brk[0]):
            title, _, rest = brk[1].partition(":")
            block = [_dated(_esc(title.strip()), brk[0], st), Paragraph(_esc(rest.strip()), st["employer"])]
            story += [KeepTogether(block), Spacer(1, 8 * s * air)]
            brk = None
        block = [_dated(_esc(r.title), r.dates, st) for r in group]
        block.append(Paragraph(_esc(group[0].employer_line), st["employer"]))
        # Only the latest position's scope per company (candidate, 2026-12-12): fewer bullets.
        latest = group[0]
        if latest.scope:
            block.append(_bullet(latest.scope.text + (f" {latest.team_note}." if latest.team_note else ""), st))
        for r in group:
            block += [_bullet(b.text, st) for b in r.bullets]
        story += [KeepTogether(block), Spacer(1, 8 * s * air)]

    story += heading("Education")
    for e in c.education:
        block = [_dated(_esc(e["degree"]), e["dates"], st), Paragraph(_esc(e["institution"]), st["employer"])]
        block += [_bullet(n.text, st) for n in e["notes"]]
        story += [KeepTogether(block), Spacer(1, 6 * s * air)]
    if c.footer:
        story += [Spacer(1, 4 * s), Paragraph(_esc(c.footer), st["footer"])]
    return story


def _sidebar(c: CVContent, st: dict, s: float) -> tuple[list, list]:
    lang = c.language

    def heading(title: str) -> list:
        return [_Spaced(_t(title, lang).upper(), 11 * s, TEAL, 3.2, True), Spacer(1, 4 * s)]

    def gap() -> Spacer:
        return Spacer(1, 16 * s)

    page1: list = heading("Profile") + [Paragraph(_esc(c.summary.text), st["side"]), gap()]
    contact = [c.address, *c.contact_items, c.details_items[0]]
    page1 += heading("Contact") + [Paragraph(_esc(x), st["side_item"]) for x in contact if x]
    page1 += [gap()] + heading("Languages")
    page1 += [Paragraph(_esc(x.strip()), st["side_item"]) for x in re.split(r",\s*(?![^()]*\))", c.languages_line.text)]

    page2: list = heading("Technical Skills")
    for label, items in c.skill_groups:
        page2 += [Paragraph(f"<font name='D-Bold' color='#4A4A4A'>{_esc(label)}:</font><br/>{_esc(items)}",
                            st["side_item"]), Spacer(1, 3 * s)]
    page2 += [gap()] + heading("Certifications") + [Paragraph(_esc(x), st["side_item"]) for x in c.certifications]
    page2 += [gap()] + heading("Personal Details") + [Paragraph(_esc(x), st["side_item"]) for x in c.details_items[1:]]
    return page1, page2


def _render(c: CVContent, s: float, photo_frame=None, air: float = 1.0) -> tuple[bytes, int, bool]:
    _register()
    st = _styles(s)
    side1, side2 = _sidebar(c, st, s)
    sides = {1: side1, 2: side2}
    overflow = {"sidebar": False}
    photo = _round_photo(c.photo_path, c.photo_crop, photo_frame) if c.photo_path and c.photo_path.exists() else None
    first, _, rest = c.headline.partition("·")
    rest = " · ".join(x.strip() for x in rest.split("·"))

    def background(canv, doc):
        page = doc.page
        canv.saveState()
        canv.setFillColor(SIDEBAR)
        canv.rect(SIDEBAR_X, 0, SIDEBAR_W, PAGE_H, stroke=0, fill=1)
        if page == 1:
            canv.setFillColor(BAND)
            canv.rect(0, PAGE_H - BAND_TOP - BAND_H, PAGE_W, BAND_H, stroke=0, fill=1)
            canv.setFillColor(SIDEBAR_BAND)
            canv.rect(SIDEBAR_X, PAGE_H - BAND_TOP - BAND_H, SIDEBAR_W, BAND_H, stroke=0, fill=1)
            if photo:
                d = 138
                canv.drawImage(photo, SIDEBAR_X + (SIDEBAR_W - d) / 2, PAGE_H - 26 - d, d, d, mask="auto")
            canv.setFillColor(TEAL)
            canv.setFont("D-Display", 30)
            canv.drawString(MAIN_X, PAGE_H - 88, c.name.upper(), charSpace=2.5)
            canv.setFillColor(DARK)
            canv.setFont("D-Display", 13.5)
            canv.drawString(MAIN_X, PAGE_H - 112, first.strip().upper(), charSpace=2.2)
            if rest.strip():
                canv.setFont("D-Body", 8.2)
                canv.setFillColor(TEXT)
                canv.drawString(MAIN_X, PAGE_H - 126, rest.strip())
        items = sides.get(page)
        if items:
            top = SIDE_TOP_P1 if page == 1 else TOP
            f = Frame(SIDEBAR_X + 19, BOTTOM, SIDEBAR_W - 38, PAGE_H - top - BOTTOM,
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
            f.addFromList(items, canv)
            if items:
                overflow["sidebar"] = True
        canv.restoreState()

    def frame(top: float) -> Frame:
        return Frame(MAIN_X, BOTTOM, MAIN_W, PAGE_H - top - BOTTOM,
                     leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, title=f"CV – {c.name}", author=c.name)
    doc.addPageTemplates([PageTemplate(id="first", frames=[frame(MAIN_TOP_P1)], onPage=background,
                                       autoNextPageTemplate="later"),
                          PageTemplate(id="later", frames=[frame(TOP)], onPage=background)])
    doc.build(_main_story(c, st, s, air))
    return buf.getvalue(), doc.page, not overflow["sidebar"]


_last: dict = {}
SCALES = (1.2, 1.16, 1.12, 1.08, 1.04, 1.0, 0.97, 0.94, 0.91, 0.88)


def render_cv_design(content: CVContent, out_path: Path, max_pages: int = 2, photo_frame=None) -> tuple[Path, int]:
    """Largest text size that fits on max_pages with the sidebar complete; returns (path, pages)."""
    data, pages = b"", 0
    for s in SCALES:
        # At the largest text size that fits, give the sections the most air that still fits.
        for air in (2.2, 1.9, 1.6, 1.3, 1.0):
            data, pages, side_ok = _render(content, s, photo_frame, air)
            if pages <= max_pages and side_ok:
                break
        if pages <= max_pages and side_ok:
            break
    _last["scale"], _last["air"] = s, air
    out_path.write_bytes(data)
    return out_path, pages
