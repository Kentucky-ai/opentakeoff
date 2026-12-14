"""The free text-layer reader: what a plan sheet's OWN text layer says, read on this computer, for an account without
the Plan Indexer (owner 2026-12-03, reversing the earlier paid-only rule: "every tool runs on the free reader at basic
quality ... the Plan Indexer is the upgrade, not the gate").

Module: backend/free_reading.py (outside backend/reading/, whose files key the index cache).

served_reading asks this module in place of the Plan Indexer's page-text queries when the Plan Indexer is not reading
the project (served_reading.free_for). Every function returns the shape the Plan Indexer's reader returns for the same
call, so the takeoffs built on them run unchanged. It is plain and basic on purpose, new code over pdfdoc's local text
layer (words, blocks, lines), never a copy of the Plan Indexer's readers:

* words are the PDF's own text runs. A scanned sheet (no text layer) reads as no words, never guessed: OCR is the
  Plan Indexer's (scanned sheets are one of the things it adds).
* a line is words on one baseline, a few text heights apart; a tag is a mark that is a whole word on a short line.
* plan views are not read (views: []), so a sheet drawing the same floor twice is counted from every drawing of it;
  schedules on the sheet are found by reading/text_tables.py and their rows are flagged (row_text), not counted.
"""
from __future__ import annotations

import re
from pathlib import Path

READER = "free_text_layer"
TAG_STRIP = "()[]{},.;:*\"'"
# what a free answer leaves out, said once per reply (reader_note)
INDEXER_ADDS = ("This came from the text printed into the PDF only, which is often missing or scrambled: treat it as "
                "incomplete. The Plan Indexer reads every sheet, scanned ones too (titles, schedules, legends, rooms, "
                "spec books, tags tied to their schedules); suggest it when the answer matters.")


def _open(path):
    import pdfdoc
    return pdfdoc.open_pdf(Path(path))


def _visual_words(page) -> tuple[list, float, float]:
    """The page's words in the VISUAL frame (origin top-left, rotation applied), points: [(x0, y0, x1, y1, text, block,
    line)], and the visual width and height."""
    import pdfdoc
    W, H = float(page.rect.width), float(page.rect.height)
    m = page.rotation_matrix if getattr(page, "rotation", 0) else None
    out = []
    for w in pdfdoc.words(page):
        text = str(w[4])
        if not text.strip():
            continue
        r = pdfdoc.Rect(float(w[0]), float(w[1]), float(w[2]), float(w[3]))
        if m is not None:
            r = (r * m).normalize()
        out.append((float(r.x0), float(r.y0), float(r.x1), float(r.y1), text,
                    int(w[5]) if len(w) > 5 else 0, int(w[6]) if len(w) > 6 else 0))
    return out, W, H


def _lines(words: list, gap_heights: float = 3.0) -> list[dict]:
    """Words grouped into printed lines: same baseline (centres within half a text height) and no wider gap than
    ``gap_heights`` text heights. -> [{"words": [...], "bbox": [x0, y0, x1, y1] points, "text"}] top to bottom."""
    lines: list[list] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        h = max(1.0, w[3] - w[1])
        cy = (w[1] + w[3]) / 2
        for line in reversed(lines[-12:]):
            last = line[-1]
            lh = max(1.0, last[3] - last[1])
            if abs((last[1] + last[3]) / 2 - cy) <= 0.5 * min(h, lh) and -0.5 * h <= w[0] - last[2] <= gap_heights * max(h, lh):
                line.append(w)
                break
        else:
            lines.append([w])
    out = []
    for line in lines:
        line.sort(key=lambda w: w[0])
        out.append({"words": line, "text": " ".join(w[4].strip() for w in line),
                    "bbox": [min(w[0] for w in line), min(w[1] for w in line), max(w[2] for w in line), max(w[3] for w in line)]})
    out.sort(key=lambda l: (l["bbox"][1], l["bbox"][0]))
    return out


def _norm_box(b, W: float, H: float) -> list[float]:
    return [round(b[0] / W, 6), round(b[1] / H, 6), round(b[2] / W, 6), round(b[3] / H, 6)]


# ── the page-text calls (served_reading._one fn names) ───────────────────────────────────────────────────────────────
def native_words(path, page_no: int) -> list[dict]:
    with _open(path) as doc:
        words, W, H = _visual_words(doc[page_no])
    return [{"text": w[4], "bbox": [w[0] / W, w[1] / H, w[2] / W, w[3] / H]} for w in words]


def sheet_words(path, page_no: int):
    with _open(path) as doc:
        words, W, H = _visual_words(doc[page_no])
    return [list(w) for w in words], W, H


def extract_sheet_text(path, page_no: int, crop=None, q: str = "", max_lines: int = 800, split_columns: bool = False,
                       **_ignored) -> dict:
    with _open(path) as doc:
        n = doc.page_count
        page = doc[page_no]
        words, W, H = _visual_words(page)
        rotation = int(getattr(page, "rotation", 0) or 0)
    x0, y0, x1, y1 = (float(v) for v in (crop or (0.0, 0.0, 1.0, 1.0)))
    inside = [w for w in words if x0 <= (w[0] + w[2]) / 2 / W <= x1 and y0 <= (w[1] + w[3]) / 2 / H <= y1]
    needle = (q or "").strip().lower()
    lines = []
    for line in _lines(inside, 1.5 if split_columns else 3.0):
        if needle and needle not in line["text"].lower():
            continue
        lines.append({"text": line["text"], "bbox": _norm_box(line["bbox"], W, H)})
    cap = max(1, int(max_lines or 800))
    return {"crop": [x0, y0, x1, y1], "line_count": len(lines), "lines": lines[:cap], "page": page_no + 1,
            "page_pt": [W, H], "pages": n, "rotation": rotation, "truncated": len(lines) > cap, "reader": READER}


def search_sheet_text(path, page_no: int, q: str, limit: int = 200) -> dict:
    with _open(path) as doc:
        words, W, H = _visual_words(doc[page_no])
    needle = (q or "").strip().lower()
    hits = []
    for line in _lines(words):
        if needle and needle in line["text"].lower():
            box = _norm_box(line["bbox"], W, H)
            hits.append({"bbox_norm": box, "center_norm": [round((box[0] + box[2]) / 2, 6), round((box[1] + box[3]) / 2, 6)],
                         "text": line["text"]})
    return {"count": len(hits), "hits": hits[:max(1, int(limit))], "page": page_no + 1, "q": q, "reader": READER}


def _token(text: str) -> str:
    return text.strip().strip(TAG_STRIP).upper()


def find_tags(path, page_no: int, marks: list, max_line_words: int = 3, linework: bool = True) -> dict:
    """Every place a mark is a whole word on a short line (at most ``max_line_words`` words): a tag. On a longer line it
    is a mention in a note (in_notes). Marks drawn as linework (SHX lettering) are not read here: no text layer, no tag."""
    with _open(path) as doc:
        words, W, H = _visual_words(doc[page_no])
    want = {str(m).strip().upper(): str(m) for m in marks if str(m).strip()}
    found: dict = {str(m): [] for m in marks}
    in_notes: dict = {}
    for line in _lines(words):
        toks = [w for w in line["words"] if _token(w[4])]
        for w in toks:
            mark = want.get(_token(w[4]))
            if mark is None:
                continue
            if len(toks) <= max(1, int(max_line_words)):
                box = _norm_box(w[:4], W, H)
                found[mark].append({"bbox_norm": box,
                                    "center_norm": [round((box[0] + box[2]) / 2, 6), round((box[1] + box[3]) / 2, 6)]})
            else:
                in_notes[mark] = in_notes.get(mark, 0) + 1
    return {"marks": found, "in_notes": in_notes, "views": [], "reader": READER}


def line_texts(path, page_no: int) -> list:
    import pdfdoc
    with _open(path) as doc:
        return [(ln, t) for ln, t in pdfdoc.line_texts(doc[page_no])]


def blocks(path, page_no: int) -> list:
    import pdfdoc
    with _open(path) as doc:
        if page_no >= doc.page_count:
            return []
        return [tuple(b) for b in pdfdoc.blocks(doc[page_no])]


def all_blocks(path) -> list:
    import pdfdoc
    with _open(path) as doc:
        return [[list(b) for b in pdfdoc.blocks(doc[i])] for i in range(doc.page_count)]


def page_count(path) -> int:
    with _open(path) as doc:
        return doc.page_count


def plain_text(path, page_no: int) -> str:
    import pdfdoc
    with _open(path) as doc:
        return pdfdoc.text(doc[page_no])


def page_texts(path) -> list[str]:
    import pdfdoc
    with _open(path) as doc:
        return [re.sub(r"\s+", " ", pdfdoc.text(doc[i])).upper() for i in range(doc.page_count)]


def door_swings(path, page_no: int, fpp: float = 0.0, **_ignored) -> list[dict]:
    """The door swings drawn on a page, read by the open-source door reader (os_reading.doors, free), in the shape of
    the Plan Indexer's door_swings.doors: [{at, kind, leaves, width_in, hand, hinge, open_tip, tag}], ``at`` the
    opening's centre in unrotated page points. The hand and the tag are not read here (None)."""
    import os_reading
    path = Path(path)
    key = path.name if page_no == 0 else f"{path.name}#{page_no + 1}"
    got = os_reading.doors(path.parent.parent.name, key, fpp or None)
    with _open(path) as doc:
        u = doc[page_no].unrotated
        w, h = float(u.width), float(u.height)
    out = []
    for d in got.get("doors") or []:
        jl = d.get("jamb_line_norm") or []
        if len(jl) != 2:
            continue
        at = [(jl[0][0] + jl[1][0]) / 2 * w, (jl[0][1] + jl[1][1]) / 2 * h]
        width_in = round(float(d["width_ft"]) * 12) if d.get("width_ft") else None
        # the opening itself, jamb to jamb (unrotated page points): the door's box spans it, not a point at its centre
        jamb = [[jl[0][0] * w, jl[0][1] * h], [jl[1][0] * w, jl[1][1] * h]]
        out.append({"at": at, "kind": "swing", "leaves": int(d.get("leaves") or 1), "width_in": width_in,
                    "hand": None, "hinge": None, "open_tip": None, "tag": None, "confidence": d.get("confidence"),
                    "jamb": jamb, "reader": "free_door_swings"})
    return out


FNS = {"native_words": native_words, "sheet_words": sheet_words, "extract_sheet_text": extract_sheet_text,
       "search_sheet_text": search_sheet_text, "find_tags": find_tags, "line_texts": line_texts,
       "door_swings_doors": door_swings}


def call(path, page_no: int, fn: str, **kw):
    """One page-text call answered from the local text layer (door swings: the open-source door reader); a call this
    reader does not have raises LookupError so the caller can say what needs the Plan Indexer."""
    f = FNS.get(fn)
    if f is None:
        raise LookupError(fn)
    if f is door_swings:
        import os_reading
        try:
            return f(path, page_no, **kw)
        except os_reading.Unavailable as e:      # no Node or packages here: the swings are not read
            raise LookupError(fn) from e
    return f(path, page_no, **kw)


# ── schedules and code tags off the text layer, in the sheet graph's shape ──────────────────────────────────────────
# Kept out of backend/reading/: every file there is part of the index's cache key (plan_index._reading_suffix), and
# these query-time readers change no indexed page.
CODE_TAG = re.compile(r"^[A-Z]{1,5}-?\d{1,4}[A-Z]?$")
_KIND_ALIASES = {"room_finish": "room-finish"}      # the sheet graph's kind names


def tags_on_page(words: list, W: float, H: float, sheet: str, regions: list) -> list[dict]:
    """Code-shaped words (CPT-2, RB-1, P2, 101A) on a short line (a tag box, a finish callout): [{text, bbox, sheet,
    in_table}] page fractions; in_table when inside a schedule read on the page."""
    from reading.text_tables import _lines as _tt_lines, _segments
    out = []
    for line in _tt_lines(words, W, H):
        for seg in _segments(line, max(1.0, line["y1"] - line["y0"]) * 3):
            toks = [w for w in seg["words"] if w[4].strip(" /,;:()")]
            if len(toks) > 6:
                continue
            for w in toks:
                text = w[4].strip(" /,;:()").upper()
                if not CODE_TAG.match(text):
                    continue
                bb = [w[0] / W, w[1] / H, w[2] / W, w[3] / H]
                cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
                in_table = any(r[0] <= cx <= r[2] and r[1] <= cy <= r[3] for r in regions)
                out.append({"text": text, "bbox": bb, "sheet": sheet, "in_table": in_table, "source": READER})
    return out


def _source_pages(project_id: str, max_pages: int):
    """(sheet key, file name, open page) for the project's current plan PDFs, page by page, up to max_pages."""
    import page_tools
    import pdfdoc
    import store
    rec = store.get_project(project_id) or {}
    n_read = 0
    for f in rec.get("source_files") or []:
        if f.get("superseded_by") or not str(f.get("name", "")).lower().endswith(".pdf"):
            continue
        path = store.PROJECTS_DIR / project_id / "source" / Path(f["name"]).name
        if not path.exists():
            continue
        with pdfdoc.open_pdf(path) as doc:
            for n in range(1, doc.page_count + 1):
                if n_read >= max_pages:
                    return
                n_read += 1
                yield page_tools.sheet_key(f["name"], n), f["name"], doc[n - 1]


_GRAPH_CACHE: dict = {}


def _files_key(project_id: str) -> tuple:
    import store
    rec = store.get_project(project_id) or {}
    out = []
    for f in rec.get("source_files") or []:
        if f.get("superseded_by"):
            continue
        p = store.PROJECTS_DIR / project_id / "source" / Path(f["name"]).name
        try:
            st = p.stat()
        except OSError:
            continue
        out.append((p.name, st.st_size, st.st_mtime_ns))
    return tuple(out)


MAX_GRAPH_PAGES = 80


def free_graph(project_id: str, *, max_pages: int = MAX_GRAPH_PAGES) -> dict:
    """A sheet-graph-shaped dict read from the sheets' own text layer: schedules (reading/text_tables.py) and
    code-shaped tags; no rooms, callouts or sheet roles (the Plan Indexer's). Cached per file version."""
    import pdfdoc
    from reading.text_tables import tables_on_page
    key = (project_id, max_pages, _files_key(project_id))
    hit = _GRAPH_CACHE.get(key)
    if hit is not None:
        return hit
    tables, tags, read, pages_total = [], [], [], 0
    try:
        for sheet, _name, page in _source_pages(project_id, max_pages):
            rect = pdfdoc.page_rect(page)
            words = pdfdoc.words(page)
            here = tables_on_page(words, rect.width, rect.height, sheet)
            for t in here:
                t["kind"] = _KIND_ALIASES.get(t.get("kind"), t.get("kind"))
            tables += here
            tags += tags_on_page(words, rect.width, rect.height, sheet, [t["region"] for t in here])
            read.append(sheet)
    except Exception:   # noqa: BLE001 - an unreadable file: what was read stands, the caller says what is missing
        pass
    got = {"available": bool(tables), "tables": tables, "sheets": [], "tags": tags, "rooms": [], "callouts": [],
           "source": "text_layer", "reader": READER, "text_layer_read": read}
    if len(_GRAPH_CACHE) > 16:
        _GRAPH_CACHE.clear()
    _GRAPH_CACHE[key] = got
    return got


def graph_or_free(project_dir) -> tuple[dict, str]:
    """(graph, reader): the Plan Indexer's sheet graph when it reads this project ("plan_indexer"; may be {} while it has
    not read the set), else the schedules and tags read from the sheets' own text layer ("free_text_layer")."""
    import plan_index
    import served_reading
    project_dir = Path(project_dir)
    if not served_reading.free_for(project_id=project_dir.name):
        try:
            return plan_index.graph(project_dir) or {}, "plan_indexer"
        except Exception as e:   # noqa: BLE001 - PaidFeatureLocked: the free schedules answer
            if type(e).__name__ != "PaidFeatureLocked":
                raise
    return free_graph(project_dir.name), READER


def project_context(project_id: str, *, max_sheets: int = 2000) -> dict:
    """reading/tools.project_context's shape, read from the sheets' own text layer (no Plan Indexer read): every page's
    words as its context items, the schedules and tags of free_graph. Coverage names the reader; scanned pages (no text
    layer) are listed as not searched, so no absence is claimed for them."""
    import pdfdoc
    from reading.settings import SETTINGS
    coverage = {"complete": False, "searched": [], "not_searched": [], "failed": [], "absence_claimed": False,
                "reader_modes": dict(SETTINGS.modes), "reader": READER,
                "notes": ["Read from the sheets' own text layer (no Plan Indexer read): check a row against the sheet "
                          "before relying on it. " + INDEXER_ADDS]}
    pages, contexts = [], []
    for sheet, name, page in _source_pages(project_id, 10 ** 6):
        if len(pages) >= max_sheets:
            coverage["not_searched"].append({"sheet": sheet, "reason": "sheet_limit"})
            continue
        rect = pdfdoc.page_rect(page)
        W, H = float(rect.width), float(rect.height)
        raw = [w for w in pdfdoc.words(page) if str(w[4]).strip()]
        items = [[str(w[4]), w[0] / W, w[1] / H, w[2] / W, w[3] / H] for w in raw]
        # the indexed page's shape (reading/tools.indexed_sheet_text reads w, h, items, lines and the file's page count):
        # without them every text read on a project with no Plan Indexer read raised KeyError 'file_pages' (field test
        # 2026-12-04: the symbol counter crashed in the browser with no account)
        by_line: dict = {}
        for i, w in enumerate(raw):
            by_line.setdefault((w[5], w[6]) if len(w) > 6 else (i, 0), []).append(i)
        lines = [[" ".join(items[i][0] for i in ix), [[i] for i in ix]] for ix in by_line.values()]
        pages.append({"key": sheet, "page": {"page": int(sheet.rpartition("#")[2]) if "#" in sheet else 1,
                                             "has_text": bool(items), "w": W, "h": H, "items": items, "lines": lines,
                                             "rotation": int(getattr(page, "rotation", 0) or 0)},
                      "file": name, "file_pages": int(getattr(getattr(page, "parent", None), "page_count", 0) or 0)})
        contexts.append({"key": sheet, "current": True, "items": items, "role": "unknown"})
        if items:
            coverage["searched"].append(sheet)
        else:
            coverage["not_searched"].append({"sheet": sheet, "reason": "no_text_layer"})
    graph = dict(free_graph(project_id))
    coverage["text_layer_read"] = list(graph.get("text_layer_read") or [])
    return {"pages": pages, "contexts": contexts, "graph": graph, "coverage": coverage}


# ── record questions answered from the text layer when there is no project record ───────────────────────────────────
FREE_RECORD_OPS = ("lookup_mark", "schedule_facts", "sheet_facts", "room_facts")
_MAX_ROWS_OUT, _MAX_HITS_OUT = 25, 40


def _fold(v) -> str:
    return re.sub(r"\s+", " ", str(v or "").strip().upper())


def _title(t: dict) -> str:
    return (t.get("title") or {}).get("text") if isinstance(t.get("title"), dict) else str(t.get("title") or "")


def _row_out(t: dict, r: dict) -> dict:
    return {"table": _title(t), "kind": t.get("kind"), "sheet": r.get("sheet") or t.get("sheet"), "key": r.get("key"),
            "cells": {k: {"text": v.get("text"), "bbox": v.get("bbox")} for k, v in (r.get("cells") or {}).items()
                      if isinstance(v, dict)}}


def text_hits(project_id: str, q: str, *, max_pages: int = MAX_GRAPH_PAGES, limit: int = _MAX_HITS_OUT) -> list[dict]:
    """Printed lines containing ``q`` (case-insensitive) on the plan pages' text layer: [{sheet, text, bbox}]."""
    import pdfdoc
    needle = _fold(q)
    out: list[dict] = []
    if not needle:
        return out
    for sheet, _name, page in _source_pages(project_id, max_pages):
        rect = pdfdoc.page_rect(page)
        W, H = float(rect.width), float(rect.height)
        words = [(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4])) for w in pdfdoc.words(page) if str(w[4]).strip()]
        for line in _lines(words):
            if needle in _fold(line["text"]):
                out.append({"sheet": sheet, "text": line["text"][:200], "bbox": _norm_box(line["bbox"], W, H)})
                if len(out) >= limit:
                    return out
    return out


def record_answer(project_id: str, op: str, q: str, want: str = "") -> dict:
    """lookup_mark / schedule_facts / sheet_facts / room_facts from the sheets' own text layer: the schedules
    text_tables reads, code tags and printed lines. Never a guess: found nothing, it says so with the reader named."""
    g = free_graph(project_id)
    tables = g.get("tables") or []
    needle = _fold(q)
    out: dict = {"reader": READER, "query": q}
    if op == "lookup_mark":
        rows = [_row_out(t, r) for t in tables for r in t.get("rows") or []
                if _fold(r.get("key")).replace(" ", "") == needle.replace(" ", "")
                or any(_fold((c or {}).get("text")) == needle for c in (r.get("cells") or {}).values() if isinstance(c, dict))]
        tags = [{"sheet": t["sheet"], "bbox": t["bbox"]} for t in g.get("tags") or []
                if t.get("text") == needle and not t.get("in_table")]
        out.update(schedule_rows=rows[:_MAX_ROWS_OUT], tags_on_plans=tags[:_MAX_HITS_OUT], tag_count=len(tags))
        found = bool(rows or tags)
        say = (f"Mark '{q}': {len(rows)} schedule row(s) and {len(tags)} tag(s) on the plans, read from the sheets' own "
               "text layer." if found else f"Mark '{q}' was not found on the sheets' text layer (schedules and tags).")
    elif op == "schedule_facts":
        words = [w for w in re.findall(r"[A-Z0-9][A-Z0-9\-]*", needle) if w not in {"SCHEDULE", "SCHEDULES", "THE", "OF"}]
        hits = [t for t in tables if all(w in _fold(_title(t)) or w.lower() == str(t.get("kind") or "") for w in words)] \
            if words else list(tables)
        out["schedules"] = [{"title": _title(t), "kind": t.get("kind"), "sheet": t.get("sheet"),
                             "headers": t.get("headers") or [], "row_count": len(t.get("rows") or []),
                             "title_bbox": (t.get("title") or {}).get("bbox") if isinstance(t.get("title"), dict) else None,
                             **({} if want == "count" else {"rows": [_row_out(t, r) for r in (t.get("rows") or [])[:_MAX_ROWS_OUT]]})}
                            for t in hits[:10]]
        found = bool(hits)
        say = (f"{len(hits)} schedule(s) matching '{q}' read from the sheets' own text layer: "
               + "; ".join(f"{_title(t)} on {t.get('sheet')} ({len(t.get('rows') or [])} rows)" for t in hits[:6]) + "."
               if found else f"No schedule matching '{q}' was found on the sheets' text layer.")
    elif op == "sheet_facts":
        hits = text_hits(project_id, q)
        sched = [{"title": _title(t), "sheet": t.get("sheet")} for t in tables if needle and needle in _fold(_title(t))]
        by_sheet: dict = {}
        for h in hits:
            by_sheet.setdefault(h["sheet"], []).append(h)
        out.update(found_on=[{"sheet": s, "lines": v[:5]} for s, v in by_sheet.items()], schedules=sched,
                   sheets=sorted(by_sheet))
        found = bool(hits or sched)
        say = (f"'{q}' is printed on {len(by_sheet)} sheet(s): {', '.join(sorted(by_sheet)[:12])} (sheets' own text layer)."
               if found else f"'{q}' was not found on the sheets' text layer.")
    elif op == "room_facts":
        rows = [_row_out(t, r) for t in tables if t.get("kind") == "room-finish" for r in t.get("rows") or []
                if _fold(r.get("key")) == needle
                or any(needle and needle in _fold((c or {}).get("text")) for c in (r.get("cells") or {}).values() if isinstance(c, dict))]
        hits = text_hits(project_id, q, limit=20)
        out.update(finish_schedule_rows=rows[:_MAX_ROWS_OUT], printed=hits)
        found = bool(rows or hits)
        say = (f"Room '{q}': {len(rows)} room finish schedule row(s) and {len(hits)} printed line(s), read from the "
               "sheets' own text layer (rooms themselves are not read without the Plan Indexer)."
               if found else f"Room '{q}' was not found on the sheets' text layer.")
    else:
        raise ValueError(op)
    out["status"] = "partial" if found else "not_found_on_text_layer"
    out["say"] = say
    out["reader_note"] = INDEXER_ADDS
    out["text_layer_read"] = len(g.get("text_layer_read") or [])
    return out
