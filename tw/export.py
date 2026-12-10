"""Word export of the buyer's version of a draft: one heading per tender section, no internal ids.

Reads the small Markdown subset the writer and tw.buyer produce: "##"/"###" headings, paragraphs, "-" and "1."
lists, "**bold**" and pipe tables.
"""
from __future__ import annotations

import io
import re

from docx import Document
from docx.shared import Pt

from tw.buyer import leaks

BOLD = re.compile(r"\*\*(.+?)\*\*")


def _runs(paragraph, text: str) -> None:
    for i, part in enumerate(BOLD.split(text)):
        if part:
            paragraph.add_run(part.replace("**", "")).bold = bool(i % 2)


def _table(doc, rows: list[str]) -> None:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows
             if not re.fullmatch(r"[\s|:-]+", r)]
    table = doc.add_table(rows=len(cells), cols=max(len(r) for r in cells), style="Table Grid")
    for i, row in enumerate(cells):
        for j, value in enumerate(row):
            paragraph = table.cell(i, j).paragraphs[0]
            _runs(paragraph, f"**{value}**" if i == 0 else value)


def to_docx(text: str, *, title: str, buyer: str, language: str) -> bytes:
    """The buyer text as a .docx file; refuses text that still carries internal identifiers."""
    if found := leaks(text):
        raise ValueError(f"internal identifiers in the buyer text: {', '.join(found)}")
    fr = language == "FRA"
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading("Mémoire technique" if fr else "Technical proposal", level=0)
    doc.add_paragraph(title)
    doc.add_paragraph(f"Pouvoir adjudicateur : {buyer}" if fr else f"Contracting authority: {buyer}")
    doc.add_paragraph("Candidat : Quorvelle Conseil" if fr else "Tenderer: Quorvelle Conseil")
    table: list[str] = []
    for line in text.splitlines() + [""]:
        if line.lstrip().startswith("|"):
            table.append(line)
            continue
        if table:
            _table(doc, table)
            table = []
        stripped = line.strip()
        if not stripped or re.match(r"^#\s", stripped):
            continue  # the cover already carries the title
        if m := re.match(r"^(#{2,4})\s+(.*)", stripped):
            doc.add_heading(m.group(2), level=len(m.group(1)) - 1)
        elif m := re.match(r"^[-*]\s+(.*)", stripped):
            _runs(doc.add_paragraph(style="List Bullet"), m.group(1))
        elif m := re.match(r"^\d+[.)]\s+(.*)", stripped):
            _runs(doc.add_paragraph(style="List Number"), m.group(1))
        else:
            _runs(doc.add_paragraph(), stripped)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
