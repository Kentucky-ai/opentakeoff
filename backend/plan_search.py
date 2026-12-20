"""Search the whole plan set's text layer — "where else does CPT-2 appear?"

The per-sheet search (sheet_image.search_sheet_text) answers for ONE page an
agent already chose. An estimator's question is set-wide: every sheet a finish
code, room name or note shows up on, so a schedule row can be checked against
the plans and a callout chased to its detail. This walks every plan PDF the
canvas can open, page by page, and returns each match in the canvas's own
frame (visual space, page fractions, origin top-left — the frame the Decisions
focus view frames and highlights), with the line it sits in for context.

Indexed first: a file the plan-set index (plan_index.py) has read is searched
from its stored lines — every page, the SHX labels included, in milliseconds,
no time budget needed. A file not indexed yet (just uploaded, or a host that
can't index) is walked page by page as before.

Honest about what it could not read: a scanned page has no text layer, so it
is counted in ``no_text_pages`` rather than silently reported as "no match";
a set too large for the time budget comes back ``partial`` with how many pages
were searched. Matching is case-insensitive and whitespace-tolerant, exact
characters otherwise (PyMuPDF's ``search_for`` on the fallback walk).
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path

import pdfdoc as fitz

import shx_text

import plan_index
import sheet_index

log = logging.getLogger("spline.plan_search")

MAX_Q = 120
DEFAULT_LIMIT = 300
PAGE_CAP = 60          # matches kept per page — a code printed 400 times on one sheet is one fact
TIME_BUDGET_S = 12.0   # wall clock for one search; past it the reply is partial, never a timeout
SNIPPET_MAX = 140
THEN_LINES = 2
NEAR_LINES = 3
NEAR_MAX = 4
NEAR_CHARS = 300


def plan_files(record: dict, source_dir: Path, include_staged: bool = False) -> list[dict]:
    """The PDFs the canvas lists as sheets (same rule as /canvas/sheets):
    non-attachment PDF sources that exist on disk, in upload order."""
    out = []
    for entry in record.get("source_files") or []:
        name = entry.get("name") if isinstance(entry, dict) else entry
        kind = entry.get("kind") if isinstance(entry, dict) else ""
        if kind == "attachment" or not name or not str(name).lower().endswith(".pdf"):
            continue
        base = Path(str(name)).name
        if not (source_dir / base).exists():
            continue
        e = entry if isinstance(entry, dict) else {}
        if e.get("staged") and not include_staged:   # an addendum waiting to be recorded is not a sheet of the set yet (sheet_identity.stage)
            continue
        out.append({"name": base, "sha256": e.get("sha256", ""), "superseded_by": e.get("superseded_by") or ""})
    return out


def _labels(project_dir: Path, f: dict) -> dict[int, dict]:
    """page → {sheet_no, title} from the title-block read the addenda matcher
    caches by content hash. A file that cannot be read just has no labels."""
    try:
        return {int(p["page"]): p for p in sheet_index.index_file(project_dir, f["name"], f["sha256"])}
    except Exception:   # noqa: BLE001 — labels are a convenience, never a failure
        return {}


def _line_index(page) -> list[tuple]:
    """Every word on the page with its (block, line) — the text layer's own
    line structure, so a snippet is a whole printed line, never a cut word."""
    try:
        return shx_text.page_words(page)
    except Exception:   # noqa: BLE001
        return []


def _snippet(words: list[tuple], rect, needle: str) -> str:
    """The printed line(s) the match sits on — enough to tell 'CPT-2' in a
    schedule row from 'CPT-2' in a room tag. A long line is windowed around
    the match rather than cut at its end."""
    lines = {(w[5], w[6]) for w in words if fitz.Rect(w[:4]).intersects(rect)}
    if not lines:
        return ""
    picked = sorted((w for w in words if (w[5], w[6]) in lines), key=lambda w: (w[5], w[6], w[7]))
    txt = re.sub(r"\s+", " ", " ".join(w[4] for w in picked)).strip()
    if len(txt) <= SNIPPET_MAX:
        return txt
    at = max(0, txt.lower().find(needle.lower()))
    lo = max(0, min(at - SNIPPET_MAX // 3, len(txt) - SNIPPET_MAX))
    hi = lo + SNIPPET_MAX
    cut = txt[lo:hi]
    # drop a word the window sliced through at either end
    if lo and txt[lo - 1] != " ":
        cut = cut.split(" ", 1)[1] if " " in cut else cut
    if hi < len(txt) and txt[hi] != " ":
        cut = cut.rsplit(" ", 1)[0] if " " in cut else cut
    return ("…" if lo else "") + cut.strip() + ("…" if hi < len(txt) else "")


def _window(txt: str, at: int, end: int) -> str:
    """A printed line around a match, windowed like _snippet."""
    txt = re.sub(r"\s+", " ", txt).strip()
    if len(txt) <= SNIPPET_MAX:
        return txt
    lo = max(0, min(at - SNIPPET_MAX // 3, len(txt) - SNIPPET_MAX))
    hi = lo + SNIPPET_MAX
    cut = txt[lo:hi]
    if lo and txt[lo - 1] != " ":
        cut = cut.split(" ", 1)[1] if " " in cut else cut
    if hi < len(txt) and txt[hi] != " ":
        cut = cut.rsplit(" ", 1)[0] if " " in cut else cut
    return ("…" if lo else "") + cut.strip() + ("…" if hi < len(txt) else "")


def _then(lines: list, text: str, n: int = THEN_LINES) -> str:
    """The lines printed directly under a hit's line, as the index linked them (a note that wraps, the value under a
    label). A search hit alone was a fragment: the model read the whole sheet for the rest of the note, a round each
    (held-out benchmark 2026-10-26: 7-14 rounds of search then read_sheet_text on cover and notes questions)."""
    at = next((i for i, ln in enumerate(lines) if ln and ln[0] == text), None)
    if at is None:   # a hit joined across two printed lines continues after the second
        at = next((i for i, ln in enumerate(lines) if ln and text.startswith(ln[0] + " ")), None)
        if at is not None and len(lines[at]) > 2 and 0 <= lines[at][2] < len(lines):
            at = lines[at][2]
    out, seen = [], set()
    nxt = lines[at][2] if at is not None and len(lines[at]) > 2 else -1
    while 0 <= nxt < len(lines) and nxt not in seen and len(out) < n:
        seen.add(nxt)
        out.append(re.sub(r"\s+", " ", lines[nxt][0]).strip())
        nxt = lines[nxt][2] if len(lines[nxt]) > 2 else -1
    return _window(" / ".join(t for t in out if t), 0, 0) if out else ""


def _line_boxes(p: dict) -> list:
    """(bbox, text) of every indexed line on a page, from its items' boxes."""
    items = p.get("items") or []
    out = []
    for line in p.get("lines") or []:
        boxes = [items[i][1:5] for i, _a, _b in (line[1] if len(line) > 1 else ()) if i < len(items)]
        if boxes and str(line[0]).strip():
            out.append(([min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                         max(b[3] for b in boxes)], re.sub(r"\s+", " ", str(line[0])).strip()))
    return out


def _near(p: dict, bbox, text: str, cache: dict) -> str:
    """The lines printed beside a hit that has none under it: a legend's rating beside its assembly description, a
    detail's callouts around its title (held-out set 9: "RATING: 2 HR" on the wall-type legend, the stud sizes in the
    column beside it). Nearest first, within NEAR_LINES line heights, from the index's own boxes."""
    import math
    boxes = cache.get(id(p))
    if boxes is None:
        boxes = cache[id(p)] = _line_boxes(p)
    h = max(1e-6, bbox[3] - bbox[1])
    near = []
    for b, t in boxes:
        if t == text or text.startswith(t):
            continue
        gap = math.hypot(max(0.0, b[0] - bbox[2], bbox[0] - b[2]) / 3, max(0.0, b[1] - bbox[3], bbox[1] - b[3]))
        if gap <= NEAR_LINES * h:
            near.append((gap, b[1], b[0], t))
    joined = " / ".join(t for *_k, t in sorted(near)[:NEAR_MAX])
    return joined if len(joined) <= NEAR_CHARS else joined[:NEAR_CHARS - 1].rsplit(" ", 1)[0] + "…"


_TAG_LINE = re.compile(r"[A-Z]{1,4}-?\d{1,3}[A-Z]?")
CELL_LINES = 14
CELL_CHARS = 700


_BARE_CODE = re.compile(r"[A-Z]{1,4}-?\d{1,3}[A-Z]?|\d{1,2}\.\d{1,2}[A-Z]?")
ROW_WIDTHS = 14


def _row_text(p: dict, bbox, text: str, cache: dict) -> str:
    """For a code alone on its line (a glass type, keynote 9.12), the text printed to its right on the same row, nearest
    first: a row legend's description (A611's "GL-4 ... 1" INSULATED TINTED"; A101's "9.12 RAISED ACCESS FLOOR ...").
    The lines under such a code are the next codes' rows (held-out set 14: the prefetch gave GL-4 the next row's text)."""
    if not _BARE_CODE.fullmatch(text.strip()):
        return ""
    boxes = cache.get(id(p))
    if boxes is None:
        boxes = cache[id(p)] = _line_boxes(p)
    h = max(1e-6, bbox[3] - bbox[1])
    w = max(1e-6, bbox[2] - bbox[0])
    row = sorted((b[0], t) for b, t in boxes
                 if b[0] >= bbox[2] - w * 0.1 and b[0] - bbox[2] <= ROW_WIDTHS * w and t != text.strip()
                 and min(b[3], bbox[3]) - max(b[1], bbox[1]) >= 0.5 * min(h, b[3] - b[1]))
    words = []
    for _x, t in row:
        if _BARE_CODE.fullmatch(t):
            break           # the next code on the row starts its own entry
        words.append(t)
    joined = " ".join(words)
    return joined if re.search(r"[A-Za-z]{3,}", joined) else ""


def _cell(p: dict, bbox, text: str, cache: dict) -> str:
    """A legend cell under a tag that stands alone on its line (a wall type C8A, a glass type, a fixture mark): the lines
    below it up to the next tag in its column and short of the next tag on its row, top to bottom. A wall-type legend
    prints the tag over its drawing and the assembly to the lower right, five lines and more away (held-out set 13: "C8A"
    found, its "EXTERIOR SYNTHETIC STUCCO ... INSULATED CONCRETE FORM" never read)."""
    if not _TAG_LINE.fullmatch(text.strip()):
        return ""
    boxes = cache.get(id(p))
    if boxes is None:
        boxes = cache[id(p)] = _line_boxes(p)
    h = max(1e-6, bbox[3] - bbox[1])
    w = max(1e-6, bbox[2] - bbox[0])
    tags = [b for b, t in boxes if _TAG_LINE.fullmatch(t) and t != text.strip()]
    # codes stacked in this code's own column (GL-2 under GL-1); a neighbouring column's tag on a shared row is not one
    codes = [b for b, t in boxes if _BARE_CODE.fullmatch(t) and t != text.strip() and abs(b[0] - bbox[0]) < 2 * w]
    right = min([b[0] for b in tags if abs(b[1] - bbox[1]) < h and b[0] > bbox[2]] or [1.0])
    bottom = min([b[1] for b in tags if b[1] > bbox[3] and abs(b[0] - bbox[0]) < 3 * w] or [min(1.0, bbox[3] + 40 * h)])
    band = [(b, t) for b, t in boxes
            if b[1] >= bbox[3] - h * 0.2 and b[1] < bottom and b[0] >= bbox[0] - w and b[0] < right and t != text.strip()]
    # the cell ends at the first empty vertical gap of a tag's width: a notes column printed beside the legend is not it
    # (A601's GENERAL NOTES sit 54 pt past C8A's assembly text; S6A's assembly runs on without a gap)
    reach = bbox[2] + w         # the tag's own margin before its first words
    for b, _t in sorted(band, key=lambda bt: bt[0][0]):
        if b[0] > reach + w:
            right = min(right, b[0])
            break
        reach = max(reach, b[2])
    below = sorted((b[1], b[0], t, b) for b, t in band if b[0] < right)
    # a row legend's lines below a code each sit beside their own code (GL-2 under GL-1, keynote 9.13 under 9.12): they
    # are the next entries, not this one's cell (held-out set 14: the prefetch gave GL-4 the next row's "FIRE-RATED GLASS")
    beside_code = lambda b: any(c[2] <= b[0] + w * 0.1 and b[0] - c[2] <= ROW_WIDTHS * w
                                and min(c[3], b[3]) - max(c[1], b[1]) >= 0.5 * min(c[3] - c[1], b[3] - b[1]) for c in codes)
    if any(beside_code(b) for *_k, b in below[:CELL_LINES]):
        return ""
    below = [(y, x, t) for y, x, t, _b in below]
    joined = " / ".join(t for *_k, t in below[:CELL_LINES])
    return joined if len(joined) <= CELL_CHARS else joined[:CELL_CHARS - 1].rsplit(" ", 1)[0] + "…"


def _search_indexed(project_dir: Path, f: dict, pages: list, needle: str, limit: int,
                    hits: list, sheets: list, no_text: list, near: bool = False) -> bool:
    """One indexed file. True when the hit limit was reached."""
    titles = {}
    try:
        titles = {int(p["page"]): p for p in (sheet_index.cached_index(project_dir, f["sha256"]) or [])}
    except Exception:   # noqa: BLE001
        pass
    for p in pages:
        if not p.get("has_text"):
            no_text.append(sheet_index.sheet_key(f["name"], int(p["page"])))
    boxes_by_page: dict = {}
    for p, found, count in plan_index.search_pages(pages, needle, PAGE_CAP):
        key = sheet_index.sheet_key(f["name"], int(p["page"]))
        meta = titles.get(int(p["page"])) or {}
        n = 0
        for bbox, text, s, e in found:
            if len(hits) >= limit:
                break
            hit = {"sheet_id": key, "bbox_norm": [round(v, 6) for v in bbox], "text": _window(text, s, e)}
            then = _then(p.get("lines") or [], text)
            row = _row_text(p, bbox, text, boxes_by_page) if near else ""
            cell = _cell(p, bbox, text, boxes_by_page) if near else ""
            if row:
                hit["row"] = row            # a code's own entry, printed beside it
            if cell:
                hit["cell"] = cell          # a tag's legend cell says more than the two lines under it
            if row or cell:
                pass
            elif then:
                hit["then"] = then
            elif near:      # the server's question prefetch; a tool result stays within its size budget as before
                beside = _near(p, bbox, text, boxes_by_page)
                if beside:
                    hit["near"] = beside
            hits.append(hit)
            n += 1
        sheets.append({
            "sheet_id": key, "file": f["name"], "page": int(p["page"]),
            "sheet_no": p.get("sheet_no") or meta.get("sheet_no") or "", "title": meta.get("title") or "",
            "count": count, "shown": n,
            **({"superseded_by": f["superseded_by"]} if f.get("superseded_by") else {}),
        })
        if len(hits) >= limit:
            return True
    return False


_SUFFIXES = ("ATIONS", "ATION", "IONS", "ION", "INGS", "ING", "ERS", "ER", "ED", "ES", "S")


def named_sheets(project_id: str, sheets: list[dict]) -> None:
    """Search's sheet rows named as the Documents list names them: the project record's resolved number and title (by
    title_basis; a sheet whose title was not read says only its number), then the names people gave. sheet_index stays
    the reader's raw output; the rules live in plan_index._resolved_identities and sheet_names, not here."""
    plan_index.name_rows(project_id, sheets)


def word_stem(q: str) -> str:
    """The query with its last word cut to its stem, so a substring search finds the word's other forms: "INSULATION"
    finds INSULATED and INSULATING (held-out benchmark 2026-10-26: "what insulation goes in the exterior walls" missed
    "INSULATED CONCRETE FORMS" and the answer said the set is silent). Codes, numbers and short words stay as asked."""
    head, _, last = q.rpartition(" ")
    if len(last) < 7 or not last.isalpha():
        return q
    up = last.upper()
    for suffix in _SUFFIXES:
        if up.endswith(suffix) and len(last) - len(suffix) >= 5:
            stem = last[:len(last) - len(suffix)] + (("at" if last[-1].islower() else "AT") if suffix.startswith("ATION") else "")
            return (head + " " if head else "") + stem
    return q


def search_plan_set(project_dir: Path, record: dict, q: str, limit: int = DEFAULT_LIMIT, *, drawings_only=False,
                    near=False) -> dict:
    needle = re.sub(r"\s+", " ", (q or "")).strip()
    if not needle:
        raise ValueError("q required — a finish code, room name or note to find")
    if len(needle) > MAX_Q:
        raise ValueError(f"q too long — {MAX_Q} characters at most")
    asked, needle = needle, word_stem(needle)
    limit = max(1, min(1000, int(limit or DEFAULT_LIMIT)))
    source_dir = project_dir / "source"
    files = plan_files(record, source_dir)
    excluded = []
    if drawings_only:
        from specifications.roles import describe
        sources = {row.get('name'):row for row in record.get('source_files',[]) if isinstance(row,dict)}
        excluded = [{'file':f['name'],'reason':'classified_specification'} for f in files
                    if describe(sources.get(f['name'],{}))['role']=='specification']
        skipped = {row['file'] for row in excluded}
        files = [f for f in files if f['name'] not in skipped]
    t0 = time.monotonic()
    hits: list[dict] = []
    sheets: list[dict] = []
    pages_total = pages_searched = pages_indexed = 0
    no_text: list[str] = []
    truncated = partial = False
    for f in files:
        sha = f.get("sha256") or ""
        pages = plan_index.pages_for(project_dir, sha) if sha else None
        if pages is not None:
            pages_total += len(pages)
            pages_searched += len(pages)
            pages_indexed += len(pages)
            if _search_indexed(project_dir, f, pages, needle, limit, hits, sheets, no_text, near):
                truncated = True
                break
            continue
        try:
            doc = fitz.open_pdf(source_dir / f["name"])
        except Exception:   # noqa: BLE001 — an unreadable file is reported, not raised
            sheets.append({"file": f["name"], "error": "could not open"})
            continue
        try:
            pages_total += doc.page_count
            labels = None
            for i in range(doc.page_count):
                if partial or truncated:
                    break
                if time.monotonic() - t0 > TIME_BUDGET_S:
                    partial = True
                    break
                page = doc[i]
                pages_searched += 1
                key = sheet_index.sheet_key(f["name"], i + 1)
                shx = shx_text.search_shx(page, needle)
                if not page.get_text("text").strip() and not shx_text.shx_labels(page):
                    no_text.append(key)
                    continue
                # the text layer, then the labels AutoCAD drew as linework (shx_text.py)
                found = list(page.search_for(needle, quads=False)) + shx
                if not found:
                    continue
                if labels is None:
                    labels = _labels(project_dir, f)
                meta = labels.get(i + 1) or {}
                words = _line_index(page)
                W, H = page.rect.width, page.rect.height           # visual dims
                m = page.rotation_matrix if page.rotation else None  # real → visual
                n = 0
                for r in found[:PAGE_CAP]:
                    if len(hits) >= limit:
                        truncated = True
                        break
                    vis = fitz.Rect(r) * m if m else fitz.Rect(r)
                    vis.normalize()
                    hits.append({
                        "sheet_id": key,
                        "bbox_norm": [round(vis.x0 / W, 6), round(vis.y0 / H, 6),
                                      round(vis.x1 / W, 6), round(vis.y1 / H, 6)],
                        "text": _snippet(words, fitz.Rect(r), needle),
                    })
                    n += 1
                sheets.append({
                    "sheet_id": key, "file": f["name"], "page": i + 1,
                    "sheet_no": meta.get("sheet_no") or "", "title": meta.get("title") or "",
                    "count": len(found), "shown": n,
                    **({"superseded_by": f["superseded_by"]} if f["superseded_by"] else {}),
                })
        finally:
            doc.close()
        if partial or truncated:
            break
    named_sheets(project_dir.name, sheets)
    return {
        **({"search_scope":"drawing_sources","excluded_sources":excluded} if drawings_only else {}),
        "q": asked,
        **({"searched_as": needle} if needle != asked else {}),
        "hits": hits,
        "count": len(hits),
        "sheets": sheets,
        "files_total": len(files),
        "pages_total": pages_total,
        "pages_searched": pages_searched,
        "pages_indexed": pages_indexed,
        "no_text_pages": no_text,
        "truncated": truncated,
        "partial": partial,
        **_search_finishing(project_dir),
    }


def _search_finishing(project_dir: Path) -> dict:
    """While the Plan Indexer's search index is still being built after the sheets were read, scanned pages have no OCR
    words yet: said, so "no match" on them is never read as final."""
    try:
        import plan_indexer_client
        got = plan_indexer_client.search_state(Path(project_dir))
    except Exception:  # noqa: BLE001
        return {}
    return {"still_indexing": True, "note": "Still indexing for search: scanned pages are not searchable yet."} \
        if got == "indexing" else {}
