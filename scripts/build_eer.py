"""Build deliverables/eer_diagram.png from the live orbital_graveyard schema.

Tables, columns, PKs, FKs, and relationship lines are read from
information_schema, so the diagram always matches sql/schema.sql.

Run from the project root (needs graphviz: brew install graphviz):
    MYSQL_PWD=... python3 scripts/build_eer.py
"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_queries_pdf import DB, run_query  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "deliverables"


def sql(text):
    header, rows = run_query(text)
    return [dict(zip(header, r)) for r in rows]


def eer_diagram():
    cols = sql(f"""
        SELECT table_name AS t, column_name AS c, column_type AS ty,
               column_key AS k, is_nullable AS n
        FROM information_schema.columns
        WHERE table_schema = '{DB}'
        ORDER BY table_name, ordinal_position""")
    fks = sql(f"""
        SELECT table_name AS t, column_name AS c,
               referenced_table_name AS rt, referenced_column_name AS rc
        FROM information_schema.key_column_usage
        WHERE table_schema = '{DB}' AND referenced_table_name IS NOT NULL
        ORDER BY table_name, column_name""")
    fk_cols = {(f["t"], f["c"]) for f in fks}
    # single-column UNIQUE keys make an FK one-to-one (e.g. celestrak_object.jcat)
    unique_cols = {(u["t"], u["c"]) for u in sql(f"""
        SELECT table_name AS t, column_name AS c
        FROM information_schema.statistics
        WHERE table_schema = '{DB}' AND non_unique = 0 AND index_name <> 'PRIMARY'
        GROUP BY table_name, index_name, column_name
        HAVING COUNT(*) = 1""")}

    tables = {}
    for c in cols:
        tables.setdefault(c["t"], []).append(c)

    # Lookup tables get a lighter header so the core tables stand out
    lookups = {"object_type", "object_status", "orbit_class", "debris_cause"}

    lines = [
        "digraph eer {",
        '  graph [rankdir=LR, splines=spline, nodesep=0.5, ranksep=1.4, '
        'pad=0.3, bgcolor="white", fontname="Helvetica"];',
        '  node [shape=plaintext, fontname="Helvetica"];',
        '  edge [color="#6b6a66", penwidth=1.3, fontname="Helvetica", '
        'fontsize=10, fontcolor="#52514e", dir=both, arrowtail=crow, arrowhead=tee];',
    ]
    for t, tcols in tables.items():
        head = "#8fb5e8" if t in lookups else "#1d4e89"
        head_ink = "#0b0b0b" if t in lookups else "white"
        rows = [f'<tr><td colspan="3" bgcolor="{head}" align="left">'
                f'<font color="{head_ink}" point-size="15"><b>{t}</b></font></td></tr>']
        for c in tcols:
            key = []
            if c["k"] == "PRI":
                key.append("PK")
            if (t, c["c"]) in fk_cols:
                key.append("FK")
            name = f'<b>{c["c"]}</b>' if c["k"] == "PRI" else c["c"]
            ty = c["ty"].replace("varchar", "VARCHAR").replace("int", "INT") \
                        .replace("char", "CHAR").replace("date", "DATE") \
                        .replace("double", "DOUBLE").replace("decimal", "DECIMAL") \
                        .replace("tinyINT", "TINYINT").replace("enum", "ENUM")
            if ty.startswith("ENUM"):
                ty = "ENUM"
            # graphviz rejects empty <b></b>, so only add markup when there's a key
            key_cell = (f'<font color="#1d4e89"><b>{" ".join(key)}</b></font>'
                        if key else " ")
            rows.append(
                f'<tr><td align="left" port="{c["c"]}">{name}</td>'
                f'<td align="left"><font color="#52514e">{ty}</font></td>'
                f'<td align="left" port="{c["c"]}_r">{key_cell}</td></tr>')
        lines.append(
            f'  {t} [label=<<table border="1" cellborder="0" cellspacing="0" '
            f'cellpadding="4" color="#b9b8b2">{"".join(rows)}</table>>];')
    for f in fks:
        # child (many, crow's foot) -> parent (one, bar). Edges leave the FK
        # column on the right and enter the PK column on the left, so lines
        # point at the exact columns without needing text labels.
        if f["t"] == f["rt"]:
            # self-reference (organization.parent_code): loop on the right edge
            lines.append(f'  {f["t"]}:{f["c"]}_r:e -> {f["rt"]}:{f["rc"]}_r:e;')
        else:
            # "_r" ports sit on each row's last cell, i.e. the table's right edge
            one = ' [arrowtail=teeodot]' if (f["t"], f["c"]) in unique_cols else ''
            lines.append(f'  {f["t"]}:{f["c"]}_r:e -> {f["rt"]}:{f["rc"]}:w{one};')
    lines.append("}")

    dot = OUT / "eer_diagram.dot"
    dot.write_text("\n".join(lines))
    subprocess.run(["dot", "-Tpng", "-Gdpi=200", str(dot), "-o",
                    str(OUT / "eer_diagram.png")], check=True)
    dot.unlink()
    print(f"  eer_diagram.png ({len(tables)} tables, {len(fks)} FKs)")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    eer_diagram()
