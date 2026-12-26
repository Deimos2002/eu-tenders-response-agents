"""Word export of the buyer's version of a draft: one heading per tender section, no internal ids.

Reads the small Markdown subset the writer and tw.buyer produce: "##"/"###" headings, paragraphs, "-" and "1."
lists, "**bold**" and pipe tables.
"""
from __future__ import annotations

import io
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Cm, Pt

from tw.buyer import leaks

BOLD = re.compile(r"\*\*(.+?)\*\*")


def _runs(paragraph, text: str) -> None:
    for i, part in enumerate(BOLD.split(text)):
        if part:
            paragraph.add_run(part.replace("**", "")).bold = bool(i % 2)


def _table(doc, rows: list[str]) -> None:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows
             if not re.fullmatch(r"[\s|:-]+", r)]
    columns = max(len(r) for r in cells)
    table = doc.add_table(rows=len(cells), cols=columns, style="Table Grid")
    table.autofit = False
    # A column's width follows the square root of its text, so that a date stays narrow and a long text gets fewer lines.
    column = [[r[j] for r in cells if j < len(r)] for j in range(columns)]
    weight = [max(3.5, sum(map(len, c)) / len(cells)) ** 0.5 for c in column]
    # Never narrower than its longest word at 9 points.
    least = [0.5 + 0.18 * min(16, max(len(w) for text in c for w in re.split(r"[\s/-]", text))) for c in column]
    spare = max(0, 17 - sum(least))
    width = [Cm(low + spare * w / sum(weight)) for low, w in zip(least, weight, strict=True)]
    for i, row in enumerate(cells):
        for j, value in enumerate(row):
            table.cell(i, j).width = width[j]
            paragraph = table.cell(i, j).paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.keep_with_next = i == 0  # no header left alone at the foot of a page
            _runs(paragraph, f"**{value}**" if i == 0 else value)
            for run in paragraph.runs:
                run.font.size = Pt(9)  # six columns must fit on a portrait page
            if i == 0:
                table.cell(i, j)._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="DCE6F1"/>'))
        table.rows[i]._tr.get_or_add_trPr().append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))
    table.rows[0]._tr.get_or_add_trPr().append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))  # repeated on each page
    doc.add_paragraph().paragraph_format.space_after = Pt(0)


def _page(doc) -> None:
    """A4, 2 cm margins and a page number at the foot of each page."""
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Cm(2)
    foot = section.footer.paragraphs[0]
    foot.alignment = WD_ALIGN_PARAGRAPH.CENTER
    foot._p.append(parse_xml(f'<w:fldSimple {nsdecls("w")} w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple>'))


def to_docx(text: str, *, title: str, buyer: str, language: str) -> bytes:
    """The buyer text as a .docx file; refuses text that still carries internal identifiers."""
    if found := leaks(text):
        raise ValueError(f"internal identifiers in the buyer text: {', '.join(found)}")
    fr = language == "FRA"
    doc = Document()
    _page(doc)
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
        elif re.match(r"^\d+[.)]\s+", stripped):  # the number stays in the text: Word would count on from the list before
            _runs(doc.add_paragraph(style="List Paragraph"), stripped)
        else:
            _runs(doc.add_paragraph(), stripped)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
