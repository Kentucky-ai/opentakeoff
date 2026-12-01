"""Schedules found on a sheet's OWN text layer, for when the project has no Plan Indexer read (owner 2026-11-21:
"If Claude or Codex can do something, then the indexer isn't gated" — an agent can read a schedule off the sheet's
words itself, so find_schedule and query_table do it for free, on this computer).

Plain rule, no model: a line whose words name a schedule ("DOOR SCHEDULE", "ROOM FINISH SCHEDULE", "… LEGEND") is a
title; the first line under it with two or more words is its header, whose words' left edges are the columns; each
following line, until a gap of more than ~2.5 line heights or a line far to the left of the table, is one row, its words
dropped into the column whose left edge is nearest at or before them. The first column's text is the row key.

Each table has the shape the sheet graph's tables have (lib/queryTable.mjs reads both): {sheet, title: {text, bbox},
kind, columns, rows: [{key, sheet, cells: {COLUMN: {text, bbox}}}], source: "text_layer"}. Boxes are page fractions.
The index's read stays the fast and fuller path when it exists; this answers when it does not, and says so."""
from __future__ import annotations

import re
from pathlib import Path

TITLE = re.compile(r"\b(SCHEDULE|LEGEND)\b", re.I)
KINDS = (("ROOM FINISH", "room_finish"), ("FINISH", "finish"), ("DOOR", "door"), ("WINDOW", "window"),
         ("HARDWARE", "hardware"), ("FIXTURE", "fixture"), ("PLUMBING", "plumbing"), ("LIGHT", "lighting"),
         ("PANEL", "panel"), ("EQUIPMENT", "equipment"), ("DIFFUSER", "air_device"), ("GRILLE", "air_device"),
         ("FAN", "equipment"), ("WALL", "wall_type"), ("PARTITION", "wall_type"))
MAX_ROWS = 400


def _kind(title: str) -> str:
    t = title.upper()
    return next((k for word, k in KINDS if word in t), "schedule")


def _lines(words: list, W: float, H: float) -> list[dict]:
    """Words grouped into visual lines: [{y0, y1, x0, x1, words: [(x0, y0, x1, y1, text)]}] in points, top to bottom."""
    rows: list[dict] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        x0, y0, x1, y1, text = float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4])
        if not text.strip():
            continue
        cy, h = (y0 + y1) / 2, max(1.0, y1 - y0)
        hit = next((r for r in reversed(rows[-6:]) if abs((r["y0"] + r["y1"]) / 2 - cy) < h * 0.5), None)
        if hit is None:
            rows.append({"y0": y0, "y1": y1, "x0": x0, "x1": x1, "words": [(x0, y0, x1, y1, text)]})
        else:
            hit["words"].append((x0, y0, x1, y1, text))
            hit["y0"], hit["y1"] = min(hit["y0"], y0), max(hit["y1"], y1)
            hit["x0"], hit["x1"] = min(hit["x0"], x0), max(hit["x1"], x1)
    for r in rows:
        r["words"].sort()
        r["text"] = " ".join(w[4] for w in r["words"])
    return rows


def _segments(line: dict, gap: float) -> list[dict]:
    """A visual line split where its words are far apart (two schedules side by side, a note beside a table)."""
    out, cur = [], []
    for w in line["words"]:
        if cur and w[0] - cur[-1][2] > gap:
            out.append(cur)
            cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return [{"words": s, "x0": s[0][0], "x1": s[-1][2], "y0": min(w[1] for w in s), "y1": max(w[3] for w in s),
             "text": " ".join(w[4] for w in s)} for s in out]


def tables_on_page(words: list, W: float, H: float, sheet: str) -> list[dict]:
    lines = _lines(words, W, H)
    if not lines:
        return []
    med_h = sorted(l["y1"] - l["y0"] for l in lines)[len(lines) // 2] or 6.0
    tables = []
    for i, line in enumerate(lines):
        for seg in _segments(line, med_h * 6):
            if not TITLE.search(seg["text"]) or len(seg["text"]) > 80:
                continue
            x_lo, x_hi = seg["x0"] - med_h * 3, max(seg["x1"], seg["x0"]) + W * 0.45
            body = []
            last_y = seg["y1"]
            for nxt in lines[i + 1:]:
                if nxt["y0"] - last_y > med_h * 2.6:
                    break
                parts = [s for s in _segments(nxt, med_h * 6) if s["x1"] > x_lo and s["x0"] < x_hi]
                if not parts:
                    continue
                words_in = [w for s in parts for w in s["words"] if x_lo <= w[0] <= x_hi]
                if not words_in:
                    continue
                body.append({"words": words_in, "y0": min(w[1] for w in words_in), "y1": max(w[3] for w in words_in)})
                last_y = body[-1]["y1"]
                if len(body) > MAX_ROWS:
                    break
            header = next((b for b in body if len(b["words"]) >= 2), None)
            if header is None:
                continue
            cols = []
            for w in header["words"]:                     # adjacent header words close together are one column name
                if cols and w[0] - cols[-1]["x1"] < med_h * 0.9:
                    cols[-1]["name"] += " " + w[4]
                    cols[-1]["x1"] = w[2]
                else:
                    cols.append({"name": w[4], "x0": w[0], "x1": w[2]})
            names = [c["name"].upper() for c in cols]
            rows = []
            for b in body[body.index(header) + 1:]:
                cells: dict = {}
                for w in b["words"]:
                    ci = max([k for k, c in enumerate(cols) if c["x0"] - med_h <= w[0]] or [0])
                    name = names[ci]
                    cell = cells.setdefault(name, {"text": "", "bbox": [w[0] / W, w[1] / H, w[2] / W, w[3] / H]})
                    cell["text"] = (cell["text"] + " " + w[4]).strip()
                    bb = cell["bbox"]
                    cell["bbox"] = [min(bb[0], w[0] / W), min(bb[1], w[1] / H), max(bb[2], w[2] / W), max(bb[3], w[3] / H)]
                key = (cells.get(names[0]) or {}).get("text", "").strip()
                if key:
                    rows.append({"key": key, "sheet": sheet, "cells": cells})
            if rows:
                xs = [c["bbox"][0] for r in rows for c in r["cells"].values()] + [c["bbox"][2] for r in rows for c in r["cells"].values()]
                ys = [c["bbox"][3] for r in rows for c in r["cells"].values()]
                tables.append({"sheet": sheet, "title": {"text": seg["text"].strip(),
                                                         "bbox": [seg["x0"] / W, seg["y0"] / H, seg["x1"] / W, seg["y1"] / H]},
                               "kind": _kind(seg["text"]), "headers": names, "columns": names,
                               "region": [min(xs + [seg["x0"] / W]), seg["y0"] / H, max(xs + [seg["x1"] / W]), max(ys)],
                               "rows": rows, "source": "text_layer"})
    return tables


def project_tables(project_id: str, *, sheet_id: str = "", max_pages: int = 80) -> tuple[list[dict], list[str]]:
    """(tables, sheets read) from the text layer of the project's plan pages (one sheet when sheet_id is given)."""
    import page_tools
    import pdfdoc
    import store
    project = store.PROJECTS_DIR / project_id
    rec = store.get_project(project_id) or {}
    want = page_tools.sheet_key(*page_tools.parse_key(sheet_id)) if sheet_id else ""
    tables, read = [], []
    for f in rec.get("source_files") or []:
        if f.get("superseded_by"):
            continue
        path = project / "source" / Path(f["name"]).name
        if not path.exists() or not str(f["name"]).lower().endswith(".pdf"):
            continue
        with pdfdoc.open_pdf(path) as doc:
            for n in range(1, doc.page_count + 1):
                key = page_tools.sheet_key(f["name"], n)
                if want and key != want:
                    continue
                if len(read) >= max_pages:
                    return tables, read
                page = doc[n - 1]
                rect = pdfdoc.page_rect(page)
                tables += tables_on_page(pdfdoc.words(page), rect.width, rect.height, key)
                read.append(key)
    return tables, read
