"""Render a cover letter (one A4 page) with the same fonts as the CV."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from swiss_job_engine.documents.cv_pdf import _esc, _register_fonts, _styles


def render_cover_letter(letter: dict, name: str, sender_lines: list[str], language: str, out_path: Path) -> Path:
    st = _styles(*_register_fonts())
    today = date.today()
    place_date = f"Zürich, {today:%d.%m.%Y}" if language == "de" else f"Zurich, {today.day} {today:%B %Y}"
    story = [Paragraph(_esc(name), st["employer"])]
    story += [Paragraph(_esc(line), st["contact"]) for line in sender_lines]
    story += [Spacer(1, 9 * mm), Paragraph(place_date, st["body"]), Spacer(1, 6 * mm),
              Paragraph(_esc(letter["subject"]), st["employer"]), Spacer(1, 5 * mm),
              Paragraph(_esc(letter["salutation"]), st["body"]), Spacer(1, 3 * mm)]
    for paragraph in letter["paragraphs"]:
        story += [Paragraph(_esc(paragraph), st["body"]), Spacer(1, 3 * mm)]
    closing = letter["closing"].replace(name, "").strip(" ,\n")  # the signature line below carries the name
    story += [Spacer(1, 2 * mm), Paragraph(_esc(closing), st["body"]), Spacer(1, 10 * mm), Paragraph(_esc(name), st["body"])]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=22 * mm, rightMargin=22 * mm, topMargin=20 * mm,
                      bottomMargin=16 * mm, title=f"{letter['subject']} — {name}", author=name).build(story)
    return out_path
