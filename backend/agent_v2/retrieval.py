"""Retrieval over everything the project indexed as text: a standard BM25 index (SQLite FTS5) over the indexer's units.

Units, each searched whole and handed whole:
  - a specification clause, read under its breadcrumb ("08 71 00 DOOR HARDWARE > 2.1 HINGES > A. …"), with its own
    sub-items;
  - a schedule row, read with its table title and column headers ("DOOR SCHEDULE — 101A: HARDWARE: 3 · …");
  - a record note, read with its heading and number, handed with the rest of its notes block;
  - a drawn detail, its reference and title with every callout;
  - a drawing page's printed line with the lines the index continues it on, under the sheet's number and title;
  - a printed row of cells on one baseline, read under its table's column headers;
  - a page window: the lines printed around a line, in reading order (a label and the value a line from it).

A question about several things (the rewrite's parts) is searched part by part, the parts' passages taken in turn; a
passage referring to another sheet brings that sheet's best passage after the others.

The question's subject (agent_v2.record.subject_terms: marks, words with their trade spellings, common words) is the
query: marks and detail references match a normalized codes field (WC-01 = WC1 = WC 1), words match the text field
(Porter stems). A passage must print a mark or a distinctive word of the subject (or what a partial composite missed);
BM25 ranks the rest. Units printed twice (a general note on every plan, a row also read as sheet text) are handed once.

search(project_id, subject, limit=16) → {"terms", "searched", "not_searched", "passages", "count", "matched_total",
                                        "partial"}
passage_lines(result) → the hand-off lines, grouped by sheet within one character budget
"""
from __future__ import annotations

import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

log = logging.getLogger("spline")

MAX_PASSAGES = 25
CANDIDATES = 300
UNIT_CHARS = 1200          # of one unit handed (its sub-items or notes block included)
BLOCK_UNITS = 16          # of a page unit's layout block handed with it
BLOCK_CHARS = 2400         # of a unit's block (its notes list, table, article, layout block) handed with it
TABLE_ROWS = 40            # other rows of a schedule handed with a matched row
HANDOFF_CHARS = 30000      # of every passage handed, grouped by sheet (the top 25 measure about 19k)
CODE_W, TEXT_W = 3.0, 1.0  # BM25 weight of the codes field against the text field

_CODE = re.compile(r"(?<![A-Z0-9])(?:\d{1,3}\s*/\s*)?[A-Z]{1,4}[\s.\-]?\d{1,4}(?:\.\d{1,2})?[A-Z]?(?![A-Z0-9])"
                   r"|(?<![A-Z0-9])\d{1,4}[A-Z]{1,2}(?![A-Z0-9])")
_NUMBERED = re.compile(r"^\s*\(?(\d{1,3}|[A-Z])[.)]\s+\S")

_cache: dict = {}
_lock = threading.Lock()


def code(text: str) -> str:
    """A mark or reference as one token: WC-01, WC1, WC 1 → WC1; 5/A-501 → 5A501; T0.01 → T0D1 (never T-1)."""
    # a decimal point between digits is kept (as D): sheet T0.01 is never mark T-1, 26.27 never 2627
    t = re.sub(r"(?<=\d)\.(?=\d)", "D", str(text).upper())
    return re.sub(r"(?<![0-9])0+(?=\d)", "", re.sub(r"[^A-Z0-9]", "", t))


def _codes(text: str) -> str:
    return " ".join(dict.fromkeys(code(m) for m in _CODE.findall(str(text).upper())))


def _sheet_meta(rec: dict) -> tuple[dict, set]:
    meta = {}
    for k, e in (rec.get("entities") or {}).items():
        if e.get("kind") != "sheet":
            continue
        f = e.get("facts") or {}
        title = f.get("title") or "; ".join(str(t) for t in (f.get("view_titles") or [])[:2])
        meta[k[6:]] = {"sheet": f.get("number") or (f.get("number_from_index") or {}).get("number") or "",
                       "title": str(title or "")[:120]}
    try:
        from project_record.specs import spec_sheet_keys
        spec_sheets = spec_sheet_keys(rec)
    except Exception:   # noqa: BLE001
        spec_sheets = set()
    return meta, spec_sheets


def _page_no(sheet_id: str):
    tail = str(sheet_id or "").rpartition("#")[2]
    return int(tail) if tail.isdigit() else (1 if sheet_id else None)


def _line_box(page: dict, line) -> list | None:
    items = page.get("items") or []
    boxes = [items[i][1:5] for i, *_r in (line[1] if len(line) > 1 else ()) if isinstance(i, int) and i < len(items)]
    if not boxes:
        return None
    w, h = float(page.get("w") or 1) or 1.0, float(page.get("h") or 1) or 1.0
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    if max(x1, y1) > 1.5:          # page units, not fractions
        x0, x1, y0, y1 = x0 / w, x1 / w, y0 / h, y1 / h
    return [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)]


# a line that opens its own item: a note number ("4.", "B.", "(2)"), a label ("GRAB BARS:"), a bullet
_NEW_ITEM = re.compile(r"^\s*(?:\(?\d{1,3}[.)]|\(?[A-Z][.)]\s|[-•*·]\s|[A-Z][A-Z0-9 &/'-]{2,40}(?::|\s[-–—]\s))")


def _geometric_next(page: dict, lines: list) -> dict:
    """{line: the line that continues it} by position where the index printed no link: the line directly under a long
    unfinished line in the same column (left edges within half a line height, the gap under 1.6 line heights)."""
    boxes = [(_line_box(page, ln) if ln else None) for ln in lines]
    out = {}
    for i, b in enumerate(boxes):
        text = str(lines[i][0] or "")
        if b is None or (len(lines[i]) > 2 and isinstance(lines[i][2], int) and lines[i][2] >= 0) \
                or re.search(r"[.:;!?]\s*$", text) or len(text.strip()) < 55:
            continue
        h = max(b[3] - b[1], 1e-4)
        best = None
        for j, c in enumerate(boxes):
            if c is None or j == i or c[1] <= b[1] or not (-0.3 * h <= c[1] - b[3] <= 1.6 * h) \
                    or abs(c[0] - b[0]) > 0.5 * h + 0.004:
                continue
            if best is None or c[1] < boxes[best][1]:
                best = j
        if best is not None and not _NEW_ITEM.match(str(lines[best][0] or "")):
            out[i] = best
    return out


def note_block(f: dict, notes: list[dict]) -> list[str]:
    """The rest of a record note's block (the notes under its heading on its sheet), its neighbours first: the answer
    is often the next note of the list ("12. … AC UNITS … SCREENED" with "13. A SIGN PERMIT MAY BE REQUIRED")."""
    key = str(f.get("key") or "")
    at = int(key) if key.isdigit() else None
    rest = sorted((x for x in notes if x is not f),
                  key=lambda x: (abs(int(x["key"]) - at) if at is not None and str(x.get("key") or "").isdigit() else 99,
                                 str(x.get("key") or "")))
    return [(f"{x['key']}. " if x.get("key") else "") + " ".join(str(x.get("text") or "").split()) for x in rest]


CHAIN_LINES = 12            # lines of one linked note read as one unit; a longer column continues in the next unit
ROW_GAP = 0.06              # of the page width between neighbouring cells of one printed row


def _printed_rows(units: list[dict]) -> list[dict]:
    """The sheet's printed rows as units of their own: cells on one baseline read left to right ("WP-1 | PAINT |
    SHERWIN WILLIAMS | SW7570 | EGRETWHITE | EGGSHELL"), a legend or table row the table reader did not read as one."""
    boxed = sorted((u["bbox_norm"][1], n) for n, u in enumerate(units) if u.get("bbox_norm"))
    out, used = [], set()
    for _y, i in boxed:
        if i in used:
            continue
        b = units[i]["bbox_norm"]
        h = max(b[3] - b[1], 1e-4)
        cy = (b[1] + b[3]) / 2
        same = sorted((units[j]["bbox_norm"][0], j) for _y2, j in boxed if j == i or j not in used
                      and abs((units[j]["bbox_norm"][1] + units[j]["bbox_norm"][3]) / 2 - cy) <= 0.5 * h
                      and abs(max(units[j]["bbox_norm"][3] - units[j]["bbox_norm"][1], 1e-4) - h) <= 0.6 * h)
        # the cells chained by small gaps either side of this one: one row, never two tables at the same height
        lo = hi = next(k for k, (_x, j) in enumerate(same) if j == i)
        while lo > 0 and units[same[lo][1]]["bbox_norm"][0] - units[same[lo - 1][1]]["bbox_norm"][2] <= ROW_GAP:
            lo -= 1
        while hi < len(same) - 1 and units[same[hi + 1][1]]["bbox_norm"][0] - units[same[hi][1]]["bbox_norm"][2] <= ROW_GAP:
            hi += 1
        chain = [j for _x, j in same[lo:hi + 1]]
        if len(chain) < 2:
            continue
        used.update(chain)
        text = " | ".join(units[j]["text"] for j in chain)
        if len(text) > 700:
            continue
        boxes = [units[j]["bbox_norm"] for j in chain]
        first = units[chain[0]]
        out.append({**{k: first[k] for k in ("kind", "sheet_id", "page", "sheet", "title", "place")}, "head": "",
                    "text": text, "bbox_norm": [min(x[0] for x in boxes), min(x[1] for x in boxes),
                                                max(x[2] for x in boxes), max(x[3] for x in boxes)],
                    "_cells": [(units[j]["text"], units[j]["bbox_norm"]) for j in chain]})
    _column_heads(out)
    return out


HEAD_ROWS = 0.25            # of the page height above a row within which its table's header row is looked for


def _column_heads(rows: list[dict]) -> None:
    """A printed row read under its table's column headers ("DESIGN SF: 433 | LOAD FACTOR: 15 | CODE OCCUPANCY: 28.87"):
    the nearest row above whose cells are words, not values, and stand over at least two of its cells."""
    def centre(b):
        return (b[0] + b[2]) / 2
    for r in rows:
        cells = r.get("_cells")
        if not cells or not any(re.search(r"\d", t) for t, _b in cells):
            continue
        y = r["bbox_norm"][1]
        for h in sorted((h for h in rows if h is not r and h.get("_cells") and y - HEAD_ROWS <= h["bbox_norm"][1] < y),
                        key=lambda h: -h["bbox_norm"][1]):
            words = [(t, b) for t, b in h["_cells"] if not re.search(r"\d", t)]
            if len(words) < 2 or len(words) < len(h["_cells"]) - 1:
                continue
            named, n = [], 0
            for t, b in cells:
                over = [w for w, hb in words if hb[0] - 0.01 <= centre(b) <= hb[2] + 0.01 or b[0] <= centre(hb) <= b[2]]
                named.append(f"{over[0]}: {t}" if over else t)
                n += bool(over)
            if n >= 2:
                r["text"] = " | ".join(named)
                break
    for r in rows:
        r.pop("_cells", None)


WINDOW_CHARS = 600          # of one page window: the lines printed around a line, in reading order


def _windows(units: list[dict]) -> list[dict]:
    """The page's lines in overlapping windows of about WINDOW_CHARS, each starting halfway into the last, as units of
    their own: a value and the label printed a line or two from it ("STANDING SEAM ROOF BY PEMB MFR" / "SLOPE 3-5/8:12")
    always share one."""
    out, i = [], 0
    while i < len(units):
        j, size, half = i, 0, None
        while j < len(units) and (size < WINDOW_CHARS or j == i):
            size += len(units[j]["text"]) + 3
            if half is None and size >= WINDOW_CHARS / 2:
                half = j + 1
            j += 1
        if j - i >= 2:
            part = units[i:j]
            heads = {u.get("head") or "" for u in part}
            boxes = [u["bbox_norm"] for u in part if u.get("bbox_norm")]
            out.append({**{k: part[0][k] for k in ("kind", "sheet_id", "page", "sheet", "title", "place")},
                        "head": heads.pop() if len(heads) == 1 else "", "window": True,
                        "text": " / ".join(u["text"] for u in part),
                        **({"bbox_norm": [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                                          max(b[3] for b in boxes)]} if boxes else {})})
        if j >= len(units):
            break
        i = max(half or j, i + 1)
    return out


def _layout_blocks(units: list[dict]) -> None:
    """Each page unit's layout block: the units printed in the same column under one another at line spacing (a notes
    list, a detail's stacked callouts). A unit is handed with the rest of its block, nearest first."""
    boxed = sorted((u["bbox_norm"][1], n) for n, u in enumerate(units) if u.get("bbox_norm") and u.get("_end"))
    parent = list(range(len(units)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for a, (_y, i) in enumerate(boxed):
        b, e = units[i]["bbox_norm"], units[i]["_end"]
        h = max(e[3] - e[1], 1e-4)
        for _y2, j in boxed[a + 1:a + 40]:
            c = units[j]["bbox_norm"]
            gap = c[1] - e[3]
            if gap > 2.0 * h:
                continue
            if gap >= -0.3 * h and abs(c[0] - b[0]) <= 0.5 * h + 0.004:
                parent[root(j)] = root(i)
                break
    groups: dict = {}
    for n in range(len(units)):
        groups.setdefault(root(n), []).append(n)
    for n, u in enumerate(units):
        u.pop("_end", None)
        mates = [m for m in groups[root(n)] if m != n]
        if mates and u.get("bbox_norm"):
            y = u["bbox_norm"][1]
            mates.sort(key=lambda m: abs((units[m].get("bbox_norm") or [0, y])[1] - y))
            u["near"] = [units[m]["text"] for m in mates[:BLOCK_UNITS]]


DETAIL_PAD = 0.01               # of the page, around the box a detail's title and callouts span


def _detail_regions(rec: dict) -> dict:
    """sheet_id → [(box, "ref TITLE")]: each drawn detail's extent, the box its title and its callouts span (padded)."""
    out: dict = {}
    for e in (rec.get("entities") or {}).values():
        if e.get("kind") != "detail":
            continue
        f = e.get("facts") or {}
        boxes = [x.get("bbox_norm") for x in e.get("sources") or [] if isinstance(x, dict) and x.get("bbox_norm")]
        boxes += [c.get("bbox") for c in f.get("callouts") or [] if isinstance(c, dict) and c.get("bbox")]
        boxes = [b for b in boxes if b and len(b) == 4]
        if len(boxes) < 2 or not f.get("title"):
            continue
        box = [min(b[0] for b in boxes) - DETAIL_PAD, min(b[1] for b in boxes) - DETAIL_PAD,
               max(b[2] for b in boxes) + DETAIL_PAD, max(b[3] for b in boxes) + DETAIL_PAD]
        sid = (e.get("sheet_ids") or [f.get("sheet") or ""])[0] or f.get("sheet") or ""
        out.setdefault(sid, []).append((box, f"{f.get('ref') or ''} {f['title']}".strip()))
    return out


def _in_detail(regions: list, box) -> str:
    """The title of the smallest detail whose extent holds the line's box, or ""."""
    if not box:
        return ""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    inside = [((r[2] - r[0]) * (r[3] - r[1]), t) for r, t in regions if r[0] <= cx <= r[2] and r[1] <= cy <= r[3]]
    return min(inside)[1] if inside else ""


def _units(d: Path, rec: dict) -> tuple[list[dict], list[str], list[str]]:
    """Every searchable unit of the project, with what was searched and what could not be."""
    from project_record import inputs
    meta, spec_sheets = _sheet_meta(rec)
    regions = _detail_regions(rec)
    units, searched, not_searched = [], [], []

    def where(sid, number=""):
        m = meta.get(sid, {})
        return {"sheet_id": sid, "page": _page_no(sid), "sheet": number or m.get("sheet", ""), "title": m.get("title", "")}

    proj = inputs.project(d)
    try:
        books, pending, _st = inputs.spec_books(d, proj)
    except Exception:   # noqa: BLE001 - stated, never treated as empty
        books, pending = [], [{"name": "specification books", "reason": "unreadable"}]
    book_shas, n_clauses = set(), 0
    for book in books:
        book_shas.add(book.get("source_sha256"))
        sections = {s["section_id"]: f"{s.get('number') or ''} {s.get('title') or ''}".strip()
                    for s in book.get("sections") or []}
        clauses = [c for c in book.get("clauses") or [] if (c.get("path") or [""])[0] != "Source furniture"
                   and not re.match(r"\s*END\s+OF\s+SECTION\b", str(c.get("text") or ""), re.I)]
        heads = {(c.get("section_id"), tuple(c.get("path") or ())): str(c.get("text") or "").split("\n")[0][:80]
                 for c in clauses}
        for i, c in enumerate(clauses):
            n_clauses += 1
            path = tuple(c.get("path") or ())
            sec = c.get("section_id")
            crumbs = [sections.get(sec, "")] + [heads.get((sec, path[:k]), "") for k in range(2, len(path))]
            # the clause's own sub-items (A. with its 1., 2.) are handed with it
            subs = []
            for c2 in clauses[i + 1:]:
                p2 = tuple(c2.get("path") or ())
                if c2.get("section_id") != sec or len(p2) <= len(path) or p2[:len(path)] != path or not path:
                    break
                subs.append(str(c2.get("text") or ""))
            # the rest of its article (2.1 HINGES: A., B., C.): a requirement is often the next paragraph
            art = path[:-1] if len(path) >= 3 else ()
            sibs = [str(c2.get("text") or "") for c2 in clauses if art and c2 is not c and c2.get("section_id") == sec
                    and tuple(c2.get("path") or ())[:len(art)] == art and len(c2.get("path") or ()) > len(art)
                    and str(c2.get("text") or "") not in subs] if art else []
            sid = f"{book['name']}#{c['page']}" if c.get("page") else book["name"]
            units.append({"kind": "specification book", **({"block": sibs, "block_head": heads.get((sec, art), "")}
                                                             if sibs else {}), "sheet_id": sid, "page": c.get("page"), "sheet": "",
                          "title": sections.get(sec, ""), "section": sections.get(sec, "").split(" ")[0] if sec in sections else "",
                          "head": " > ".join(x for x in crumbs if x), "text": str(c.get("text") or ""), "more": subs,
                          "place": f"spec:{sec}"})
    if books:
        searched.append(f"{n_clauses} clauses of {len(books)} specification book(s)")
    not_searched += [f"{p.get('name')}: {p.get('reason')}" for p in pending or []]

    E = rec.get("entities") or {}
    blocks: dict = {}
    for e in E.values():
        if e.get("kind") == "note":
            f = e.get("facts") or {}
            sid = (e.get("sheet_ids") or [f.get("sheet") or ""])[0] or f.get("sheet") or ""
            if f.get("heading"):
                blocks.setdefault((sid, str(f["heading"])), []).append(f)
    tables: dict = {}
    for e in E.values():
        if e.get("kind") == "row":
            f = e.get("facts") or {}
            cells = " · ".join(f"{k}: {v}" for k, v in (f.get("cells") or {}).items() if str(v).strip())
            if cells:
                tables.setdefault(f.get("schedule") or f.get("table_title"), []).append(cells)
    n = {"row": 0, "note": 0, "detail": 0, "legend": 0}
    for e in E.values():
        kind, f = e.get("kind"), e.get("facts") or {}
        if kind not in n:
            continue
        sid = (e.get("sheet_ids") or [f.get("sheet") or ""])[0] or f.get("sheet") or ""
        src = (e.get("sources") or [{}])[0] or {}
        if kind == "row":
            cells = " · ".join(f"{k}: {v}" for k, v in (f.get("cells") or {}).items() if str(v).strip())
            if not cells:
                continue
            # the table's other rows: "which is the largest", "which one is 100% outside air" read across rows
            u = {"kind": "schedule row", "head": str(f.get("table_title") or "Schedule"), "text": cells,
                 "code": str(f.get("key") or ""), "cells": {k: v for k, v in (f.get("cells") or {}).items() if str(v).strip()},
                 "block": [r for r in tables.get(f.get("schedule") or f.get("table_title")) or [] if r != cells][:TABLE_ROWS]}
        elif kind == "note":
            text = str(f.get("text") or "").strip()
            if not text:
                continue
            key = str(f.get("key") or "")
            u = {"kind": "note", "head": str(f.get("heading") or ""), "text": (f"{key}. " if key else "") + text,
                 "block": note_block(f, blocks.get((sid, str(f.get("heading") or ""))) or [])}
        elif kind == "legend":
            # a legend entry as the record paired it: its code (or symbol) with its description
            desc = " ".join(str(f.get("description") or "").split())
            if not desc:
                continue
            code_ = str(f.get("code") or "")
            u = {"kind": "legend", "head": str(f.get("legend_title") or "Legend"), "code": code_,
                 "text": f"{code_}: {desc}" if code_ else desc}
        else:
            calls = [str(c.get("text") or "") for c in f.get("callouts") or [] if str(c.get("text") or "").strip()]
            if not calls:
                continue
            u = {"kind": "detail", "head": f"{f.get('ref') or e.get('label') or ''} {f.get('title') or ''}".strip(),
                 "text": " · ".join(dict.fromkeys(calls))}
        n[kind] += 1
        units.append({**u, **where(sid, f.get("sheet_number") or ""), "bbox_norm": src.get("bbox_norm"), "place": sid})
    if any(n.values()):
        searched.append(f"{n['row']} schedule rows, {n['note']} notes, {n['legend']} legend entries and {n['detail']} drawn "
                        "details in the project record")

    files = [e for e in proj.get("source_files") or [] if isinstance(e, dict) and e.get("name")
             and e.get("kind") != "attachment" and str(e["name"]).lower().endswith(".pdf")
             and not e.get("superseded_by") and e.get("sha256") not in book_shas]
    n_pages = n_files = 0
    served_text = {f.get("sha256"): _served_page_text(d, str(f["name"])) for f in files}
    for fobj in files:
        name = Path(str(fobj["name"])).name
        pages = inputs.pages(d, fobj.get("sha256") or "")
        if pages is None:
            not_searched.append(f"{name}: not indexed")
            continue
        n_files += 1
        for p in pages:
            n_pages += 1
            pno = int(p.get("page") or 1)
            sid = name if pno <= 1 else f"{name}#{pno}"
            lines = p.get("lines") or []
            if not lines and served_text.get(fobj.get("sha256"), {}).get(pno):
                # the page's text as the Plan Indexer served it (no line geometry): each printed line a unit
                kind = "specification printed on the sheet" if sid in spec_sheets else "sheet text"
                units += [{"kind": kind, "head": "", "text": " ".join(t.split()), **where(sid, p.get("sheet_no") or ""),
                           "place": sid, "bbox_norm": None}
                          for t in _text_pieces(served_text[fobj["sha256"]][pno])]
                continue
            if not lines:
                if not p.get("has_text", True):
                    not_searched.append(f"{sid}: no text layer")
                continue
            kind = "specification printed on the sheet" if sid in spec_sheets else "sheet text"
            w = where(sid, p.get("sheet_no") or "")
            nxt_of = {i: ln[2] for i, ln in enumerate(lines) if len(ln) > 2 and isinstance(ln[2], int) and ln[2] >= 0}
            for i, j in _geometric_next(p, lines).items():
                nxt_of.setdefault(i, j)
            cont = set(nxt_of.values())
            page_units, done = [], set()
            # every line is read once: from the line that starts its chain, else (a chain with no start, a cycle) from
            # itself; a linked column is cut at each new item ("2. TREATED LUMBER:") and every CHAIN_LINES lines
            starts = [li for li in range(len(lines)) if li not in cont] + list(range(len(lines)))
            for li in starts:
                if li in done or not str(lines[li][0] if lines[li] else "").strip():
                    continue
                at = li
                while 0 <= at < len(lines) and at not in done:
                    first, parts = at, []
                    while 0 <= at < len(lines) and at not in done and len(parts) < CHAIN_LINES \
                            and not (parts and _NEW_ITEM.match(str(lines[at][0] or ""))):
                        done.add(at)
                        parts.append(str(lines[at][0]))
                        last, at = at, nxt_of.get(at, -1)
                    text = " / ".join(" ".join(x.split()) for x in parts if x.strip())
                    if text:
                        # a drawing line is read in the detail it sits in ("4/T701A WALL MOUNTED FURNITURE FEED": its
                        # "PROVIDE RANDL T-55017 BACK BOX" answers a furniture-feed question)
                        page_units.append({"kind": kind, "head": _in_detail(regions.get(sid, ()), _line_box(p, lines[first])),
                                           "text": text, **w, "place": sid,
                                           "bbox_norm": _line_box(p, lines[first]), "_end": _line_box(p, lines[last])})
            rows = _printed_rows(page_units)
            _layout_blocks(page_units)
            units += page_units + rows + _windows(page_units)
    if n_files:
        searched.append(f"{n_pages} indexed drawing page(s) of {n_files} file(s): every printed line (notes, callouts, "
                        "legends, schedule cells, specifications printed on sheets)")
    served = _served_units(d, units, where)
    if served:
        units += served
        searched.append(f"{len(served)} unit(s) of the Plan Indexer's search index not in the stores above")
    ocr = _ocr_units(d, units, where)
    if ocr:
        units += ocr
        searched.append(f"{len(ocr)} line(s) read by OCR on sheets whose text is drawn as linework or scanned")
    return units, searched, not_searched


def _served_page_text(d: Path, name: str) -> dict:
    """{page number: text} kept for a source file (the Plan Indexer's drawings.page_text, stored in doc_locate's
    page-texts cache), else {}. Never reads the PDF."""
    import json
    try:
        from modules.estimator_guide import doc_locate
        texts = json.loads(doc_locate._texts_cache(d / "source" / Path(name).name).read_text())
    except (OSError, ValueError, ImportError):
        return {}
    return {i + 1: str(t or "") for i, t in enumerate(texts if isinstance(texts, list) else [])}


PAGE_TEXT_WORDS = 40      # words of one unit cut from a page's served text (its printed lines joined by spaces)


def _text_pieces(text: str) -> list[str]:
    words = text.split()
    return [" ".join(words[i:i + PAGE_TEXT_WORDS]) for i in range(0, len(words), PAGE_TEXT_WORDS)]


def _served_units(d: Path, units: list[dict], where) -> list[dict]:
    """The Plan Indexer's search_index units the stores above did not already give (the same unit is handed once)."""
    import gzip
    import json
    try:
        doc = json.loads(gzip.decompress((d / "index" / "search_index.json.gz").read_bytes()))
    except (OSError, ValueError, EOFError):
        return []
    have = {(u.get("sheet_id"), _norm(u.get("text") or "")) for u in units}
    out = []
    for u in doc.get("units") or []:
        if not isinstance(u, dict) or not str(u.get("text") or "").strip() or not u.get("sheet_id"):
            continue
        sid = str(u["sheet_id"])
        if (sid, _norm(u["text"])) in have:
            continue
        have.add((sid, _norm(u["text"])))
        w = where(sid, str(u.get("sheet") or ""))
        out.append({"kind": "sheet text", "head": "", **w, "place": sid, "bbox_norm": None,
                    **{k: v for k, v in u.items() if not str(k).startswith("_")},
                    "title": u.get("title") or w["title"], "sheet": u.get("sheet") or w["sheet"]})
    return out


def _ocr_lines(words: list, w: float, h: float) -> list[tuple[str, list]]:
    """OCR words joined into printed lines: words on one baseline, each within a word gap or two of the last."""
    words = sorted((x for x in words if str(x.get("text") or "").strip() and not x.get("vertical")),
                   key=lambda x: (x["bbox"][1], x["bbox"][0]))
    lines: list = []
    for x in words:
        x0, y0, x1, y1 = x["bbox"]
        ht = max(y1 - y0, 1.0)
        for ln in lines:
            b = ln[1]
            if abs((b[1] + b[3]) / 2 - (y0 + y1) / 2) <= 0.5 * ht and -0.5 * ht <= x0 - b[2] <= 2.0 * ht:
                ln[0].append(x["text"])
                ln[1] = [min(b[0], x0), min(b[1], y0), max(b[2], x1), max(b[3], y1)]
                break
        else:
            lines.append([[x["text"]], [x0, y0, x1, y1]])
    return [(" ".join(t), [round(b[0] / w, 4), round(b[1] / h, 4), round(b[2] / w, 4), round(b[3] / h, 4)])
            for t, b in lines]


def _ocr_units(d: Path, units: list[dict], where) -> list[dict]:
    """Units of the words OCR read on scanned sheets (the Plan Indexer's search_index.ocr), minus lines the index already
    holds: the line, its printed row and its layout block, as on any sheet."""
    import json
    folder = d / "retrieval" / "ocr"
    if not folder.is_dir():
        return []
    indexed: dict = {}
    for u in units:
        if u.get("kind") in ("sheet text", "specification printed on the sheet"):
            indexed.setdefault(u["sheet_id"], []).append(_norm(u["text"]))
    out = []
    for f in sorted(folder.glob("*.json")):
        try:
            doc = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        sid = doc.get("sheet_id") or ""
        have = "".join(indexed.get(sid, ()))
        page_units = []
        for text, box in _ocr_lines(doc.get("words") or [], float(doc.get("w") or 1), float(doc.get("h") or 1)):
            g = _norm(text)
            if len(g) < 3 or g in have:
                continue
            page_units.append({"kind": "sheet text read by OCR", "head": "", "text": text, **where(sid),
                               "bbox_norm": box, "place": sid, "_end": box})
        rows = _printed_rows(page_units)
        _layout_blocks(page_units)
        out += page_units + rows
    return out


OCR_PAGE_TIMEOUT_S = 900.0


def ocr_path(project_dir: Path, sheet_id: str) -> Path:
    """Where a sheet's OCR words are kept (the Plan Indexer's search_index.ocr)."""
    return Path(project_dir) / "retrieval" / "ocr" / (re.sub(r"[^A-Za-z0-9._-]", "_", sheet_id) + ".json")




def _stamp(d: Path, rec: dict) -> tuple:
    from project_record import inputs
    proj = inputs.project(d)
    ocr = d / "retrieval" / "ocr"
    served = [d / "index" / "search_index.json.gz", *sorted((d / "index" / "page_texts").glob("*.json"))]
    return (rec.get("built_at"), rec.get("key"),
            tuple((p.name, p.stat().st_mtime_ns) for p in served if p.is_file()),
            tuple(sorted(str(e.get("sha256") or "") for e in proj.get("source_files") or [] if isinstance(e, dict))),
            tuple(sorted(f.name for f in ocr.glob("*.json"))) if ocr.is_dir() else ())


def _index(d: Path, rec: dict) -> dict:
    """The project's units in an in-memory FTS5 index, built once per record build and source set."""
    stamp = _stamp(d, rec)
    with _lock:
        got = _cache.get(str(d))
        if got and got["stamp"] == stamp:
            return got
        units, searched, not_searched = _units(d, rec)
        db = sqlite3.connect(":memory:", check_same_thread=False)
        db.execute("CREATE VIRTUAL TABLE u USING fts5(codes, body, tokenize='porter unicode61')")
        db.executemany("INSERT INTO u(rowid, codes, body) VALUES (?, ?, ?)",
                       [(i, " ".join(filter(None, (code(x["code"]) if x.get("code") else "",
                                                    _codes(f"{x['head']} {x['text']}")))), f"{x['head']} {x['text']}")
                        for i, x in enumerate(units)])
        # the same text with its spaces dropped, as trigrams: a text layer that prints "FIREALARMSEC.907.2.2" still
        # matches FIRE ALARM
        db.execute("CREATE VIRTUAL TABLE g USING fts5(glued, tokenize='trigram')")
        db.executemany("INSERT INTO g(rowid, glued) VALUES (?, ?)",
                       [(i, _norm(f"{x['head']} {x['text']}")) for i, x in enumerate(units)])
        got = {"stamp": stamp, "db": db, "units": units, "searched": searched, "not_searched": not_searched}
        _cache[str(d)] = got
        return got


EMBED_MODEL = "BAAI/bge-small-en-v1.5"      # the model main's specification search ships (MIT)
EMBED_QUERY = "Represent this sentence for searching relevant passages: "
DENSE = 100                                 # nearest units by meaning, fused with the term-ranked candidates
TERMS_W, DENSE_W = 1.0, 0.3               # the term-ranked lane leads; meaning helps at 0.3 (79% vs 78%), hurts at 1+
_building: set = set()
EMBED_ON = __import__("os").environ.get("OTP_RETRIEVAL_EMBED", "0") == "1"   # off: +1 point (79% vs 78%) for minutes of every core after each upload, starving takeoffs (live 2026-10-29)
_embedder = None
# Embedding runs behind the person's work (warm() starts it in the background): two threads, one embedding at a time,
# so it never takes the cores a takeoff needs (two projects embedding at once on every core starved a floor
# takeoff's sheet read for minutes; live 2026-10-29).
EMBED_THREADS = 2
_EMBED_GATE = threading.Lock()


def _embed(texts: list[str], query: bool = False):
    global _embedder
    import numpy as np
    with _EMBED_GATE:
        if _embedder is None:
            from fastembed import TextEmbedding
            _embedder = TextEmbedding(EMBED_MODEL, threads=EMBED_THREADS)
        vecs = np.array(list(_embedder.embed([EMBED_QUERY + t if query else t for t in texts], batch_size=64)),
                        dtype=np.float32)
    return vecs / np.maximum(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-9)


def vectors(d: Path, ix: dict, wait: bool = True):
    """The units' embeddings, kept beside the project's other indexes by each unit's text, so a re-index embeds only
    the units that changed (warm() builds them after indexing). wait=False: None while they are being built in the
    background, never a stalled question."""
    import hashlib
    import numpy as np
    if ix.get("vectors") is not None:
        return ix["vectors"]
    path = d / "retrieval" / f"vectors-{EMBED_MODEL.replace('/', '_')}.npz"
    if not wait:
        if str(path) not in _building:
            _building.add(str(path))
            threading.Thread(target=vectors, args=(d, ix), daemon=True, name="retrieval-vectors").start()
        return None
    texts = [" ".join(f"{u['head']} {u['text']}".split())[:400] for u in ix["units"]]
    keys = [hashlib.blake2b(t.encode(), digest_size=8).hexdigest() for t in texts]
    try:
        with np.load(path) as z:
            have = dict(zip(z["keys"].tolist(), z["vecs"]))
    except (OSError, ValueError, KeyError):
        have = {}
    todo = [n for n, k in enumerate(keys) if k not in have]
    if todo:
        for k, v in zip([keys[n] for n in todo], _embed([texts[n] for n in todo])):
            have[k] = v
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.stem + ".tmp.npz")
        live = list(dict.fromkeys(keys))
        np.savez(tmp, keys=np.array(live), vecs=np.stack([have[k] for k in live]))
        tmp.replace(path)
    _building.discard(str(path))
    ix["vectors"] = np.stack([have[k] for k in keys]).astype(np.float32)
    return ix["vectors"]


def warm(project_dir: Path, rec: dict | None = None) -> None:
    """Build the project's term index now (after indexing): it is ready in seconds and carries the ranking. OCR of the
    thin-text sheets and the embeddings follow in the background, one job per project: run in line they held the
    whole plan index at 'indexing' for minutes (7 min embedding a 20-page set; Office Building, 52 sheets of CAD lettering, OCR
    one sheet at a time; live 2026-10-29). A question asked meanwhile ranks by terms over what the index read; the OCR
    words join the term index when they land (its stamp names the OCR files)."""
    from project_record import storage
    d = Path(project_dir)
    rec = rec if rec is not None else storage.load(d) or {}
    _index(d, rec)
    with _lock:
        if str(d) in _finishing:
            return
        _finishing.add(str(d))
    threading.Thread(target=_finish, args=(d, rec, True), daemon=True, name="retrieval-finish").start()


_finishing: set = set()


def _finish(d: Path, rec: dict, background: bool = False) -> None:
    """Embed the units (the OCR words of scanned sheets come with the Plan Indexer's search_index.ocr)."""
    try:
        if EMBED_ON:
            vectors(d, _index(d, rec))
    except Exception:   # noqa: BLE001 - a question builds what is missing (terms always; embeddings on demand)
        log.warning("retrieval: OCR or embeddings failed for %s", d.name, exc_info=True)
    finally:
        if background:
            with _lock:
                _finishing.discard(str(d))


def _phrase(term: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", str(term))
    if not words:
        return ""
    if len(words) == 1 and len(words[0]) >= 4:
        return f"body:{words[0].lower()}*"        # a stem as a prefix: SPRINKLER finds SPRINKLERED
    return 'body:"' + " ".join(w.lower() for w in words) + '"'


def _groups(subject: dict, need_only: bool = False) -> list[tuple[float, list[str]]]:
    """(weight, [glued forms]) per subject term, its trade spellings with it: a unit counts each term once however
    many of its spellings it prints. need_only: the terms a passage must print (see query)."""
    def stem(w):
        g = _norm(w)
        return g[:max(4, len(g) - 2)] if len(g) > 5 else g
    al = subject.get("aliases") or {}
    focus = {str(f).lower() for f in subject.get("focus") or ()}
    out = []
    for m in [*(subject.get("marks") or []), *(subject.get("refs") or [])]:
        out.append((3.0, ["#" + code(m), *([_norm(m)] if re.fullmatch(r"[A-Za-z]{2,4}", str(m)) else [])]))
    for kind, w0 in (("words", 2.0), ("common", 1.0)):
        for w in subject.get(kind) or []:
            out.append((w0 + (3.0 if str(w).lower() in focus else 0), [stem(w), *[stem(a) for a in al.get(w, ())]]))
    for c in subject.get("concepts") or []:
        out.append((2.0, [stem(x) for x in c.get("printed") or []]))
    out = [(w, [f for f in fs if f]) for w, fs in out]
    if need_only:
        return [x for x in out if x[0] >= 2.0] or out
    return out


def _prints(text: str, groups, own_code: str = "") -> set:
    """The subject terms (their indexes in groups) a text prints (own_code: the unit's own mark, a row's key)."""
    glued, codes = _norm(text), set(_codes(text).split()) | ({code(own_code)} if own_code else set())
    words = " " + " ".join(re.findall(r"[A-Z0-9]+", str(text).upper())) + " "
    return {n for n, (_w, fs) in enumerate(groups)
            if any(f[1:] in codes if f.startswith("#") else f in glued if len(f) >= 4 else f" {f} " in words for f in fs)}


def _coverage(u: dict, groups) -> float:
    """How much of the subject a unit prints: each term's weight once, a term only its block or its detail's title prints
    at half."""
    # a sheet line's detail title is context, like its neighbours: half weight
    ctx = u.get("kind") in ("sheet text", "specification printed on the sheet", "sheet text read by OCR")
    own = _prints(u["text"] if ctx else f"{u['head']} {u['text']}", groups, u.get("code") or "")
    near = _prints(" ".join([*(u.get("near") or ()), u["head"] if ctx else ""]), groups) - own
    return sum(groups[n][0] for n in own) + 0.5 * sum(groups[n][0] for n in near)


_STOP = set("what which where when does have with that this from there their about into they them will would should "
             "could shall must need needs any each other more most also than then here just like make made used use "
             "want know tell show said says give".split())


def query(subject: dict) -> tuple[str, list[str]]:
    """The FTS5 query for a subject and the terms it searches. A passage must print a mark, a reference or a
    distinctive word (what a partial composite missed, when it names it); common words and trade spellings rank."""
    def forms(w):
        return [_phrase(w), *[_phrase(a) for a in (subject.get("aliases") or {}).get(w, ())]]
    marks = [f'codes:"{code(m)}"' for m in [*(subject.get("marks") or []), *(subject.get("refs") or [])] if code(m)]
    # a mark without a digit ("LR", "WP") is never in the codes field: the word itself, of two letters or more
    marks += [f'body:"{m.lower()}"' for m in subject.get("marks") or [] if re.fullmatch(r"[A-Za-z]{2,4}", str(m))]
    # a designator alone ("B", "5") is searched with the word printed with it ("PANEL B")
    marks += [_phrase(re.sub(r"\\[bsdwBSDW]|[^A-Za-z0-9 ]", " ", f))
              for f in (subject.get("mark_forms") or {}).values() if f]
    words = [x for w in subject.get("words") or [] for x in forms(w)]
    common = [x for w in subject.get("common") or [] for x in forms(w)]
    printed = [_phrase(s) for c in subject.get("concepts") or [] for s in c.get("printed") or []]
    focus = [x for w in subject.get("focus") or [] for x in forms(w)]
    # the question's other words rank too ("which one is the largest", "outside air"): never required
    asked = [_phrase(w) for w in re.findall(r"[A-Za-z]{4,}", str(subject.get("text") or ""))
             if w.lower() not in _STOP]
    every = [x for x in dict.fromkeys([*marks, *words, *common, *printed, *focus, *asked]) if x]
    # what a partial composite missed ranks first (its weight in _groups); it never narrows the search to itself, so the
    # question's own mark ("T-12") is still searched
    need = [x for x in dict.fromkeys([*marks, *words, *printed, *focus] or common) if x]
    terms = [*(subject.get("marks") or []), *(subject.get("refs") or []), *(subject.get("words") or []),
             *(subject.get("common") or [])]
    if not need:
        return "", terms
    # (need) AND (every): only units printing what is needed, ranked by every term they print
    return f"({' OR '.join(need)}) AND ({' OR '.join(every)})", terms


def _norm(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text).upper())


def _window(text: str, words: list[str], limit: int) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    up = text.upper()
    at = min((i for w in words for i in [up.find(w)] if i >= 0), default=0)
    lo = max(0, min(at - limit // 3, len(text) - limit))
    cut = text[lo:lo + limit]
    return ("…" + cut.split(" ", 1)[-1] if lo else cut) + ("…" if lo + limit < len(text) else "")


REWRITE_ON = __import__("os").environ.get("OTP_QUERY_REWRITE", "1") != "0"   # measured: 79% -> 82% of retrievable facts
_rewrites: dict = {}
REWRITE_PROMPT = """A contractor asks about a set of construction drawings and specifications:
{question}

List the words, phrases and abbreviations the drawings, schedules, notes and specification sections would PRINT for \
what this asks (the item's printed names and abbreviations, the properties asked and how they are labelled, related \
section titles), not the question's own wording. If it asks about two or more different items or \
topics (not one item's details), also list each as a short question of its own in "parts" (else []). Reply with JSON only: {{"printed": ["...", "..."], "parts": ["..."]}} \
(at most 12 printed, 4 parts)."""


def rewrite(question: str, project_id: str = "") -> dict:
    """The printed vocabulary for a question ("concrete strengths" → F'C, PSI, COMPRESSIVE STRENGTH, FOOTINGS…) and, for
    a question about several things, each part as a question of its own, from the light model, once per question;
    {"printed": [], "parts": []} when the call fails."""
    q = " ".join(str(question or "").split())
    if q in _rewrites:
        return _rewrites[q]
    try:
        import json as _json
        import llm
        r = llm.complete(llm.Task.FILTER, system="You know how construction documents are worded.",
                         messages=[{"role": "user", "content": REWRITE_PROMPT.format(question=q)}], max_tokens=300,
                         project_id=project_id, log_kind="query_rewrite", thinking_off=True)
        text = "".join(getattr(b, "text", "") or "" for b in r.content if getattr(b, "type", None) == "text")
        m = re.search(r"\{.*\}", text, re.S)
        got = _json.loads(m.group(0)) if m else {}
    except Exception:   # noqa: BLE001 - the question's own words stand
        log.warning("query rewrite failed", exc_info=True)
        got = {}
    printed = [str(x).strip() for x in got.get("printed") or []][:12]
    parts = [" ".join(str(x).split()) for x in got.get("parts") or []][:4]
    _rewrites[q] = {"printed": [x for x in printed if 2 <= len(x) <= 60], "parts": [x for x in parts if len(x) >= 4]}
    return _rewrites[q]


def _by_part(project_id: str, whole: dict, parts: list[str], printed: list[str], limit: int, **where) -> dict:
    """A question about several things searched part by part: each part's passages taken in turn with the whole
    question's, so one part never crowds out another ("construction type + sprinklered?")."""
    from agent_v2.record import subject_terms
    lanes = [whole["passages"]]
    for part in parts:
        sub = subject_terms(part, {"op": "text_search", "arg": part, "args": {}}, project_id)
        sub = {**sub, "text": part, "rewritten": True,
               "concepts": [*(sub.get("concepts") or []), {"term": "printed as", "concept": "the set's own words",
                                                           "printed": printed}]}
        got = search(project_id, sub, limit=limit, **where)
        lanes.append(got["passages"])
        whole["terms"] = list(dict.fromkeys([*whole["terms"], *got["terms"]]))
    kept, have, used = [], set(), 0
    for n in range(max(len(x) for x in lanes)):
        for lane in lanes:
            if n < len(lane) and lane[n]["unit"] not in have and len(kept) < limit and used < HANDOFF_CHARS:
                have.add(lane[n]["unit"])
                used += len(lane[n]["text"])
                kept.append(lane[n])
    whole.update(passages=kept, count=len(kept))
    return whole


def search(project_id: str, subject: dict, *, project_dir: Path | None = None, rec: dict | None = None,
           limit: int = MAX_PASSAGES, reword: bool = False, windows: bool = True) -> dict:
    """The top units printing the subject across every indexed text of the project (see the module doc). windows=False:
    printed lines only, never the page windows joining them (a claim judged line by line)."""
    import store
    d = Path(project_dir) if project_dir else store.PROJECTS_DIR / project_id
    if rec is None:
        if project_dir:
            from project_record import storage
            rec = storage.load(d) or {}
        else:
            from agent_v2.record import _record_doc
            rec = _record_doc(project_id)
    if reword and REWRITE_ON and subject.get("text") and not subject.get("rewritten"):
        got = rewrite(subject["text"], project_id)
        printed = got["printed"]
        subject = {**subject, "rewritten": True, "concepts": [*(subject.get("concepts") or []),
                   *([{"term": "printed as", "concept": "the set's own words", "printed": printed}] if printed else [])]}
        if len(got["parts"]) >= 2:
            whole = search(project_id, subject, project_dir=project_dir, rec=rec, limit=limit)
            return _by_part(project_id, whole, got["parts"], printed, limit, project_dir=project_dir, rec=rec)
    q, terms = query(subject)
    out = {"terms": terms, "searched": [], "not_searched": [], "passages": [], "count": 0, "matched_total": 0,
           "partial": False}
    if subject.get("concepts"):
        out["expanded"] = [{"term": x["term"], "concept": x["concept"], "searched": list(x.get("printed") or [])}
                           for x in subject["concepts"]]
    if not q:
        out["say"] = "the question names no subject term to search for"
        return out
    ix = _index(d, rec or {})
    out["searched"], out["not_searched"] = list(ix["searched"]), list(ix["not_searched"])
    finishing = search_finishing(d)
    if finishing:
        # the sheets are read but the Plan Indexer's search index (OCR words, record) is not in yet: never a full-index answer
        out["partial"] = True
        out["still_indexing"] = finishing
        out["not_searched"].insert(0, "the plan set's search index: " + (
            "still indexing for search" if finishing == "indexing" else "not built (the Plan Indexer stopped after reading the sheets)"))
    try:
        rows = ix["db"].execute(f"SELECT rowid FROM u WHERE u MATCH ? ORDER BY bm25(u, {CODE_W}, {TEXT_W}) LIMIT ?",
                                (q, CANDIDATES)).fetchall()
    except sqlite3.OperationalError as error:
        log.warning("agent v2: retrieval query %r failed: %s", q, error)
        rows = []
    glued = [f for _w, fs in _groups(subject, need_only=True) for f in fs if len(f) >= 6 and not f.startswith("#")]
    if glued:
        seen_ids = {r for (r,) in rows}
        rows += [r for r in ix["db"].execute("SELECT rowid FROM g WHERE g MATCH ? LIMIT ?",
                                             (" OR ".join(f'"{f}"' for f in dict.fromkeys(glued)), CANDIDATES)).fetchall()
                 if r[0] not in seen_ids]
    out["matched_total"] = len(rows)
    # coordination first (how many of the subject's terms a unit prints), BM25 within it
    groups = _groups(subject)
    rows = [r for _c, _n, r in sorted((-_coverage(ix["units"][r], groups), n, r) for n, (r,) in enumerate(rows))]
    vecs = vectors(d, ix, wait=False) if subject.get("text") and EMBED_ON else None
    if vecs is not None:
        # the units nearest the question by meaning ("panel LR info" → the panel schedule's rows), fused by rank
        try:
            sims = vecs @ _embed([str(subject["text"])], query=True)[0]
            dense = [int(i) for i in sims.argsort()[::-1][:DENSE]]
            score: dict = {}
            for weight, ranked in ((TERMS_W, rows), (DENSE_W, dense)):
                for n, r in enumerate(ranked):
                    score[r] = score.get(r, 0.0) + weight / (60 + n)
            rows = sorted(score, key=lambda r: -score[r])
            out["searched"].append("the same units by meaning (embedding search)")
        except Exception:   # noqa: BLE001 - the term-ranked units stand
            log.warning("agent v2: embedding search failed", exc_info=True)
    look = [w.upper() for w in re.findall(r"[A-Za-z0-9]{3,}", " ".join(terms))]
    kept, seen = [], []
    used = 0
    for rid in rows:
        if len(kept) >= limit or used >= HANDOFF_CHARS:
            break
        u = ix["units"][rid]
        if u.get("window") and not windows:
            continue
        own = _norm(u["text"])
        # printed twice (a general note on every plan, a record row also read as sheet text): handed once
        if not own or any(own == s or (len(own) >= 40 and own in s) for s in seen):
            continue
        if u.get("window") and all(any(_norm(x) in s for s in seen) for x in u["text"].split(" / ") if _norm(x)):
            continue        # a window of lines already handed adds nothing
        p = {k: u[k] for k in ("kind", "sheet", "title", "sheet_id", "page", "section", "bbox_norm") if u.get(k)}
        p["unit"] = rid
        text = (f"{u['head']}: " if u.get("head") else "") + u["text"]
        if u.get("more"):
            text += " / " + " / ".join(" ".join(x.split()) for x in u["more"])
        p["text"] = _window(text, look, UNIT_CHARS)
        if u.get("block"):
            p["block"] = {"heading": u.get("block_head") or u["head"], "notes": u["block"]}
        elif u.get("near"):
            p["block"] = {"heading": "printed with it on the sheet", "notes": u["near"]}
            if len(u["text"]) < 55:
                p["nearby"] = " / ".join(u["near"][:4])     # a short callout's neighbours, for the reply checks
        seen.append(own + _norm(" ".join(u.get("block") or u.get("more") or u.get("near") or ())))
        used += len(p["text"]) + (min(BLOCK_CHARS, len(" | ".join(p["block"]["notes"]))) if p.get("block") else 0)
        kept.append(p)
    _followed(ix, rows, kept)
    out["passages"] = kept
    out["count"] = len(kept)
    if not kept:
        out["say"] = ("still indexing for search: the sheets are read, their text is not all searchable yet; "
                      "nothing found so far prints " if out.get("still_indexing") == "indexing"
                      else "no indexed text prints ") + " / ".join(terms[:6])
    return out


def search_finishing(project_dir: Path) -> str:
    """"indexing" while the plan set's search index is still being built after its sheets were read, "unavailable" when
    it never came (plan_indexer_client.search_state), "" otherwise."""
    try:
        import plan_indexer_client
        return plan_indexer_client.search_state(Path(project_dir))
    except Exception:  # noqa: BLE001 - never stops a search
        return ""


REF_PASSAGES = 3            # passages of the sheets the handed passages refer to ("SEE 5/A-501"), added after them


def _followed(ix: dict, rows: list, kept: list) -> None:
    """The best-ranked passage of each sheet a handed passage refers to (a sheet number or detail reference printed in
    it, "REFER TO A-602", "5/A-501"), after the passages: the value is often on the sheet the note sends you to."""
    sheets = {}
    for u in ix["units"]:
        if u.get("sheet"):
            sheets.setdefault(code(u["sheet"]), u["sheet"])
    have = {p["unit"] for p in kept}
    own = {code(p.get("sheet") or "") for p in kept[:10]}
    refs = []
    for p in kept[:10]:
        for m in _CODE.findall(p["text"].upper()):
            c = code(m.split("/")[-1])
            if c in sheets and c not in own and c not in refs:
                refs.append(c)
    added = 0
    for c in refs:
        rid = next((r for r in rows if r not in have and code(ix["units"][r].get("sheet") or "") == c), None)
        if rid is None or added >= REF_PASSAGES:
            continue
        u = ix["units"][rid]
        kept.append({**{k: u[k] for k in ("kind", "sheet", "title", "sheet_id", "page", "bbox_norm") if u.get(k)},
                     "unit": rid, "via": f"referred to as {sheets[c]}",
                     "text": _window((f"{u['head']}: " if u.get("head") else "") + u["text"], [], UNIT_CHARS)})
        have.add(rid)
        added += 1


def expansion_line(expanded, limit: int = 8) -> str:
    """"searched HEAT TRACE / HEAT TAPE / … for freeze protection" for each expanded concept, or ""."""
    bits = []
    for x in expanded or []:
        forms = list(x.get("searched") or [])
        if forms:
            bits.append(f"searched {' / '.join(forms[:limit])}{' / …' if len(forms) > limit else ''} for {x['term']}")
    return "; ".join(bits)


def passage_lines(ts: dict) -> list[str]:
    """The passages as hand-off lines in rank order within HANDOFF_CHARS, grouped by sheet or section (its number,
    title and page once, then each passage with its kind and, for a note, the rest of its block)."""
    groups: dict = {}
    used = shown = 0
    ps = ts.get("passages") or []
    for p in ps:
        line = f"    · ({p['kind']}) \"{p['text']}\""
        if p.get("block"):
            line += (f"\n      the rest of its block \"{p['block']['heading']}\": "
                     + " | ".join(p["block"]["notes"]))[:BLOCK_CHARS]
        if shown and used + len(line) > HANDOFF_CHARS:
            continue
        used += len(line)
        shown += 1
        where = " ".join(x for x in (p.get("sheet") or "", f"\"{p['title']}\"" if p.get("title") else "") if x)
        head = f"{where or p.get('sheet_id') or '?'}" + (f", page {p['page']}" if p.get("page") else "")
        groups.setdefault(head, []).append(line)
    out = [f"  - [{h}]\n" + "\n".join(ls) for h, ls in groups.items()]
    if shown < len(ps):
        out.append(f"  - ({len(ps) - shown} more matching passage(s) not shown)")
    return out
