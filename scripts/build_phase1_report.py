#!/usr/bin/env python3
"""Builds report/Group_51_A1_PhaseI_Report.pdf from report/Group_51_A1_PhaseI_Report.md,
embedding the screenshots in evidence/screenshots/ and the real test outputs in
evidence/test_results.json (run scripts/collect_evidence.py first).

    pip install reportlab
    python scripts/collect_evidence.py
    python scripts/build_phase1_report.py
"""
import json
import os
import re
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_report_pdf as b  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.lib.utils import ImageReader  # noqa: E402
from reportlab.platypus import (Image, KeepTogether, Paragraph, Preformatted, SimpleDocTemplate,  # noqa: E402
                                Spacer, Table, TableStyle)

ROOT = b.ROOT
MD = os.path.join(ROOT, "report", "Group_51_A1_PhaseI_Report.md")
OUT = os.path.join(ROOT, "report", "Group_51_A1_PhaseI_Report.pdf")
EVID = os.path.join(ROOT, "evidence", "test_results.json")
TRANSCRIPT_IDS = ["T01", "T03", "T04", "T05", "T06", "N01", "N04", "N05"]
CAPTION = b.ParagraphStyle("cap", parent=b.BODY, fontSize=8.5, leading=11, textColor=b.colors.HexColor("#444444"))


def wrap(prefix, text, width=96):
    out = []
    for i, line in enumerate(text.split("\n")):
        out += textwrap.wrap(line, width - len(prefix), subsequent_indent="  ") or [""]
    return [prefix + out[0]] + ["     " + x for x in out[1:]]


def transcripts(results):
    flow = []
    by_id = {r["id"]: r for r in results}
    for cid in TRANSCRIPT_IDS:
        r = by_id[cid]
        flow.append(Paragraph(b.inline(f"**{r['id']}** {r['title']} ({r['result']})"), b.H3))
        lines = []
        for t in r["turns"]:
            lines += wrap("USER: ", t["user"])
            lines += wrap("BOT : ", f"[{t['status']}] {t['reply']}")
            lines.append("")
        flow.append(Preformatted("\n".join(lines).rstrip(), b.CODE))
    return flow


def tests_table(results):
    rows = [["ID", "Test", "Input (first message)", "Expected status", "Actual status", "Result"]]
    for r in results:
        first = r["turns"][0]["user"].replace("|", "/")
        first = first if len(first) < 70 else first[:67] + "..."
        rows.append([f"{r['id']} ({r['type']})", r["title"], first, " > ".join(r["expected"]).replace("_", " "),
                     " > ".join(r["actual"]).replace("_", " "), r["result"]])
    cells = [[Paragraph(b.inline(c.strip()), b.CELL) for c in row] for row in rows]
    t = Table(cells, repeatRows=1, hAlign="LEFT",
              colWidths=[20 * mm, 38 * mm, 38 * mm, 29 * mm, 29 * mm, 13 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), b.colors.HexColor("#e8f0fe")),
                           ("GRID", (0, 0), (-1, -1), 0.4, b.colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return [t, Spacer(1, 8)]


def image(path, caption):
    full = os.path.join(ROOT, path)
    w, h = ImageReader(full).getSize()
    width = 165 * mm
    img = Image(full, width=width, height=width * h / w)
    return KeepTogether([img, Paragraph(b.inline(caption), CAPTION), Spacer(1, 8)])


_orig_table = b.table
WIDTHS = {("Member", 6): [27, 27, 31, 24, 27, 34], ("Member", 5): [34, 27, 38, 27, 44]}


def table_with_widths(rows):
    w = WIDTHS.get((rows[0][0].strip(), len(rows[0])))
    if not w:
        return _orig_table(rows)
    cells = [[Paragraph(b.inline(c.strip()), b.CELL) for c in r] for r in rows]
    t = Table(cells, repeatRows=1, hAlign="LEFT", colWidths=[x * mm for x in w])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), b.colors.HexColor("#e8f0fe")),
                           ("GRID", (0, 0), (-1, -1), 0.4, b.colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return [t, Spacer(1, 8)]


b.table = table_with_widths


def build(lines):
    results = json.load(open(EVID))["results"]
    flow, buf = [], []

    def flush():
        nonlocal buf
        if buf:
            flow.extend(b.build(buf))
            buf = []
    for ln in lines:
        s = ln.strip()
        m = re.match(r"!\[(.*)\]\((.*)\)$", s)
        if m:
            flush()
            flow.append(image(m.group(2), m.group(1)))
        elif s == "<!-- TESTS -->":
            flush()
            flow.extend(tests_table(results))
        elif s == "<!-- TRANSCRIPTS -->":
            flush()
            flow.extend(transcripts(results))
        else:
            buf.append(ln)
    flush()
    return flow


def footer(canvas, doc):
    canvas.setFont("Helvetica", 8)
    canvas.drawString(20 * mm, 10 * mm, "Group 51 | CalibGuard | Assignment 1 Phase I")
    canvas.drawRightString(190 * mm, 10 * mm, f"Page {doc.page}")


def main():
    lines = open(MD, encoding="utf-8").readlines()
    doc = SimpleDocTemplate(OUT, pagesize=b.A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                            bottomMargin=18 * mm, title="CalibGuard - Group 51 - Assignment 1 Phase I",
                            author="BITS WILP Group 51")
    doc.build(build(lines), onFirstPage=footer, onLaterPages=footer)
    print("wrote", os.path.relpath(OUT, ROOT))


if __name__ == "__main__":
    main()
