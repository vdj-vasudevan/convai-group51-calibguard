#!/usr/bin/env python3
"""Build docs/final_report.pdf from docs/final_report.md (Member 4: Akshay).

    pip install reportlab
    python scripts/build_report_pdf.py

Supports the small Markdown subset the report uses: # / ## / ### headings, paragraphs,
"- " lists, pipe tables, ``` code blocks, **bold**, `code`. The marker <!-- DIAGRAM -->
inserts a block diagram of the architecture.
"""
import html
import os
import re
import sys

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (ListFlowable, ListItem, Paragraph, Preformatted, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "docs", "final_report.md")
OUT = os.path.join(ROOT, "docs", "final_report.pdf")

ss = getSampleStyleSheet()
BODY = ParagraphStyle("body", parent=ss["BodyText"], fontSize=10, leading=14, spaceAfter=6)
H1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=20, leading=24, spaceAfter=8)
H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=14, spaceBefore=12, spaceAfter=6)
H3 = ParagraphStyle("h3", parent=ss["Heading3"], fontSize=11.5, spaceBefore=8, spaceAfter=4)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=8.5, leading=11, spaceAfter=0)
CODE = ParagraphStyle("code", fontName="Courier", fontSize=8, leading=10, backColor=colors.whitesmoke,
                      borderPadding=4, spaceAfter=8)


def inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`(.+?)`", r'<font face="Courier" size="9">\1</font>', text)
    return text


def diagram() -> Drawing:
    d = Drawing(170 * mm, 62 * mm)
    boxes = [(0, 22, "User / web page"), (38, 22, "Flask API\napp.py routes.py"),
             (78, 36, "Dialogue manager\nNLU + Responder"), (118, 22, "Backend Protocol\ncontracts.py")]
    for x, y, label in boxes:
        d.add(Rect(x * mm, y * mm, 34 * mm, 18 * mm, fillColor=colors.HexColor("#e8f0fe"), strokeColor=colors.HexColor("#2457d6")))
        for i, line in enumerate(label.split("\n")):
            d.add(String((x + 17) * mm, (y + 11 - 5 * i) * mm, line, textAnchor="middle", fontSize=7.5))
    for x1, y1, x2, y2 in [(34, 31, 38, 31), (72, 31, 78, 43), (112, 43, 118, 31)]:
        d.add(Line(x1 * mm, y1 * mm, x2 * mm, y2 * mm, strokeColor=colors.grey))
    for x, y, label in [(118, 2, "Real: store, validator, actions"), (118, 50, "Stub: dev_stub_backend")]:
        d.add(Rect(x * mm, y * mm, 50 * mm, 8 * mm, fillColor=colors.HexColor("#f1f3f5"), strokeColor=colors.grey))
        d.add(String((x + 25) * mm, (y + 2.5) * mm, label, textAnchor="middle", fontSize=7.5))
    d.add(Line(135 * mm, 22 * mm, 135 * mm, 10 * mm, strokeColor=colors.grey))
    d.add(Line(135 * mm, 40 * mm, 135 * mm, 50 * mm, strokeColor=colors.grey))
    d.add(String(0, 56 * mm, "Figure 1. Conversation layer (left) talks to a swappable backend (right).", fontSize=8))
    return d


def table(rows):
    cells = [[Paragraph(inline(c.strip()), CELL) for c in r] for r in rows]
    t = Table(cells, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f0fe")),
                           ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return [t, Spacer(1, 8)]


def build(lines):
    out, i = [], 0
    while i < len(lines):
        ln = lines[i].rstrip("\n")
        if ln.startswith("```"):
            i += 1
            buf = []
            while i < len(lines) and not lines[i].startswith("```"):
                buf.append(lines[i].rstrip("\n"))
                i += 1
            out.append(Preformatted("\n".join(buf), CODE))
        elif ln.strip() == "<!-- DIAGRAM -->":
            out += [diagram(), Spacer(1, 8)]
        elif ln.startswith("### "):
            out.append(Paragraph(inline(ln[4:]), H3))
        elif ln.startswith("## "):
            out.append(Paragraph(inline(ln[3:]), H2))
        elif ln.startswith("# "):
            out.append(Paragraph(inline(ln[2:]), H1))
        elif ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = lines[i].strip().strip("|").split("|")
                if not all(re.fullmatch(r"\s*:?-+:?\s*", c) for c in cells):
                    rows.append(cells)
                i += 1
            out += table(rows)
            continue
        elif ln.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(ListItem(Paragraph(inline(lines[i][2:].strip()), BODY)))
                i += 1
            out.append(ListFlowable(items, bulletType="bullet", leftIndent=14))
            continue
        elif ln.strip():
            para = [ln.strip()]
            while i + 1 < len(lines) and lines[i + 1].strip() and not re.match(r"(#|\||- |```|<!--)", lines[i + 1]):
                i += 1
                para.append(lines[i].strip())
            out.append(Paragraph(inline(" ".join(para)), BODY))
        i += 1
    return out


def main() -> int:
    with open(SRC, encoding="utf-8") as f:
        lines = f.readlines()
    doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm, title="CalibGuard Final Report",
                            author="BITS WILP Group 51")
    doc.build(build(lines), onFirstPage=_footer, onLaterPages=_footer)
    print("wrote", os.path.relpath(OUT, ROOT))
    return 0


def _footer(canvas, doc):
    canvas.setFont("Helvetica", 8)
    canvas.drawCentredString(A4[0] / 2, 10 * mm, f"CalibGuard - Group 51 - page {doc.page}")


if __name__ == "__main__":
    sys.exit(main())
