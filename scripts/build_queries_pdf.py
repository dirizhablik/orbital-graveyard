"""Build group43_queries_and_output.pdf from sql/queries.sql.

Each query is run live against the orbital_graveyard database, so the
output tables in the PDF always match what the SQL actually returns.

Run from the project root:
    MYSQL_PWD=... python3 scripts/build_queries_pdf.py
The password comes from the MYSQL_PWD environment variable (which the mysql
client reads on its own), so it is never written into this file.
"""

import os
import re
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle,
                                XPreformatted)

ROOT = Path(__file__).resolve().parent.parent
QUERIES = ROOT / "sql" / "queries.sql"
GROUP = "43"
OUT = ROOT / "deliverables" / f"group{GROUP}_queries_and_output.pdf"
DB = "orbital_graveyard"
MYSQL_USER = os.environ.get("MYSQL_USER", "root")

INK = colors.HexColor("#1f2933")
MUTED = colors.HexColor("#5f6b7a")
ACCENT = colors.HexColor("#1d4e89")
COMMENT = colors.HexColor("#3d7a4a")
CODE_BG = colors.HexColor("#f4f6f8")
RULE = colors.HexColor("#d5dbe1")
STRIPE = colors.HexColor("#f7f9fb")

TITLE = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=20,
                       leading=24, textColor=INK, spaceAfter=6)
SUB = ParagraphStyle("sub", fontName="Helvetica", fontSize=10.5, leading=14,
                     textColor=MUTED)
H1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=14, leading=18,
                    textColor=ACCENT, spaceAfter=6)
LABEL = ParagraphStyle("label", fontName="Helvetica-Bold", fontSize=9,
                       leading=12, textColor=MUTED, spaceBefore=8, spaceAfter=4,
                       keepWithNext=1)
CODE = ParagraphStyle("code", fontName="Courier", fontSize=7.6, leading=9.4,
                      textColor=INK)
CELL = ParagraphStyle("cell", fontName="Helvetica", fontSize=7.8, leading=9.6,
                      textColor=INK)
CELL_R = ParagraphStyle("cellr", parent=CELL, alignment=2)
HEAD = ParagraphStyle("head", parent=CELL, fontName="Helvetica-Bold",
                      textColor=colors.white)
HEAD_R = ParagraphStyle("headr", parent=HEAD, alignment=2)

# Shown above the second half of a SQL block that had to be split
CONT = Paragraph("SQL (CONTINUED)", LABEL)


def split_queries(text):
    """Return [(number, title, block_text)] where block_text is the comment
    header plus the SQL, exactly as written in queries.sql."""
    sep = re.compile(r"^-- -{20,}\n(?=-- Q\d\.)", re.M)
    starts = [m.start() for m in sep.finditer(text)]
    blocks = []
    for i, s in enumerate(starts):
        block = text[s:starts[i + 1] if i + 1 < len(starts) else len(text)]
        block = block.rstrip() + "\n"
        m = re.search(r"^-- Q(\d)\.\s*(.+?)\n(?=--\s*\n)", block, re.M | re.S)
        title = " ".join(l.lstrip("- ").strip() for l in m.group(2).splitlines())
        blocks.append((int(m.group(1)), title, block))
    return blocks


def run_query(sql):
    """Run one query with the mysql client; return (header, rows)."""
    proc = subprocess.run(
        ["mysql", "-u", MYSQL_USER, "--batch", DB],
        input=sql, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.exit(f"Query failed:\n{proc.stderr}")
    lines = proc.stdout.rstrip("\n").split("\n")
    return lines[0].split("\t"), [l.split("\t") for l in lines[1:]]


def highlight(line):
    """One SQL line as markup, with comments in green."""
    if line.lstrip().startswith("--"):
        return f'<font color="{COMMENT.hexval()}">{escape(line)}</font>'
    if "--" in line:  # trailing comment after code
        code, _, note = line.partition("--")
        return f'{escape(code)}<font color="{COMMENT.hexval()}">--{escape(note)}</font>'
    return escape(line)


def code_table(lines):
    """A list of SQL lines as one shaded box."""
    t = Table([[XPreformatted(highlight(l) or " ", CODE)] for l in lines],
              colWidths=[None])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), CODE_BG),
        ("BOX", (0, 0), (-1, -1), 0.5, RULE),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, 0), 6),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 6),
    ]))
    return t


def height(flowable, width):
    return flowable.wrap(width, 10_000)[1]


def segments(lines):
    """Split SQL at blank lines. A segment that is only a connector like
    'UNION ALL' is glued to the segment after it, so a page never ends on
    a dangling 'UNION ALL'."""
    segs, cur = [], []
    for line in lines:
        if not line.strip():
            if cur:
                segs.append(cur)
            cur = []
        else:
            cur.append(line)
    if cur:
        segs.append(cur)
    merged = []
    for seg in segs:
        if merged and merged[-1] and merged[-1][-1].strip().upper() in ("UNION", "UNION ALL"):
            merged[-1] = merged[-1] + [""] + seg
        else:
            merged.append(seg)
    return merged


def code_pages(heading, block, width, page_h):
    """Heading + SQL kept on one page. If the SQL is taller than a page,
    split it at a blank line (never mid-statement) into page-sized chunks,
    each kept whole."""
    lines = block.rstrip("\n").split("\n")
    head_h = height(heading, width)
    if head_h + height(code_table(lines), width) <= page_h:
        return [KeepTogether([heading, code_table(lines)])]

    chunks, cur, room = [], [], page_h - head_h
    for seg in segments(lines):
        trial = cur + ([""] if cur else []) + seg
        if cur and height(code_table(trial), width) > room:
            chunks.append(cur)
            cur, room = seg, page_h - height(CONT, width)
        else:
            cur = trial
    chunks.append(cur)

    out = [KeepTogether([heading, code_table(chunks[0])])]
    for c in chunks[1:]:
        out += [PageBreak(), KeepTogether([CONT, code_table(c)])]
    return out


def is_number(v):
    return re.fullmatch(r"-?\d+(\.\d+)?", v) is not None


def result_table(header, rows, width):
    numeric = [all(is_number(r[i]) or r[i] == "NULL" for r in rows)
               for i in range(len(header))]
    # Every column gets at least its header's width (so headers never break
    # mid-word); the remaining space is shared out by content length.
    pad = 9
    min_w = [stringWidth(h, "Helvetica-Bold", HEAD.fontSize) + pad for h in header]
    want = [max([min_w[i]] + [stringWidth(r[i], "Helvetica", CELL.fontSize) + pad
                              for r in rows]) for i in range(len(header))]
    if sum(want) <= width:
        extra = width - sum(want)
        widths = [w + extra * w / sum(want) for w in want]
    else:
        extra = width - sum(min_w)
        grow = [w - m for w, m in zip(want, min_w)]
        widths = [m + extra * g / sum(grow) for m, g in zip(min_w, grow)]

    data = [[Paragraph(escape(h), HEAD_R if numeric[i] else HEAD)
             for i, h in enumerate(header)]]
    for r in rows:
        data.append([Paragraph(escape(v), CELL_R if numeric[i] else CELL)
                     for i, v in enumerate(r)])
    t = Table(data, colWidths=widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for i in range(2, len(data), 2):
        style.append(("BACKGROUND", (0, i), (-1, i), STRIPE))
    t.setStyle(TableStyle(style))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(doc.leftMargin, 0.4 * inch,
                      f"Group {GROUP}  |  Orbital Graveyard  |  Queries and output")
    canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 0.4 * inch,
                           f"Page {doc.page}")
    canvas.restoreState()


def main():
    blocks = split_queries(QUERIES.read_text())
    OUT.parent.mkdir(exist_ok=True)
    doc = SimpleDocTemplate(str(OUT), pagesize=letter,
                            leftMargin=0.6 * inch, rightMargin=0.6 * inch,
                            topMargin=0.55 * inch, bottomMargin=0.65 * inch,
                            title=f"Group {GROUP}: Queries and Output",
                            author="Alexandr Saidov, Jiawen Ruan, Aarush Singh")
    width = doc.width

    story = [
        Paragraph("Orbital Graveyard: SQL Queries and Output", TITLE),
        Paragraph(f"Intro to Databases, Prof. Rachlin &nbsp;|&nbsp; Group {GROUP}: "
                  "Alexandr Saidov, Jiawen Ruan, Aarush Singh", SUB),
        Spacer(1, 6),
        Paragraph("Database: <b>orbital_graveyard</b> (MySQL 8.0). Data from "
                  "Jonathan McDowell's GCAT and the CelesTrak SATCAT. Each query "
                  "below has a comment explaining the question it answers, then "
                  "the SQL, then its actual output. Every query runs against the "
                  "loaded database when this document is built.", SUB),
        Spacer(1, 14),
    ]

    for n, title, block in blocks:
        header, rows = run_query(block)
        if n > 1:
            story.append(PageBreak())
        story += code_pages(Paragraph(f"Q{n}. {escape(title)}", H1),
                            # frame padding + heading spacing eat ~24pt
                            block, width, doc.height - 24)
        story.append(Paragraph(
            f"OUTPUT ({len(rows)} row{'s' if len(rows) != 1 else ''})", LABEL))
        story.append(result_table(header, rows, width))
        print(f"Q{n}: {len(rows)} rows")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print(f"Wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
