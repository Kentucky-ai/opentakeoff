"""Locate a document source on its sheet — the click-through half of a cited row.

``doc_conditions`` hands every row a ``source`` (kind, written ref, the file/page
the parser stamped, and a few ``needles``: the tag, the product words, the color).
This turns that into a Decisions ``Citation`` region: ``sheet_id`` (the canvas
sheet key ``file.pdf#page``), ``bbox_norm`` (the region to frame) and
``highlights`` (the words to paint), in the same top-left, y-down page-fraction
frame ``find_text`` / ``read_sheet_text`` use — so the canvas opens it with no
conversion (``lib/decisionFocus.js``).

The parser's ``source_page`` is NOT trusted as-is: the extraction reads a
Division-9 SUBSET of a planset, so its page numbers can be subset indexes (an A801
schedule can be stamped page 11 while it is page 20 of the compiled PDF).
The stated page is tried first and kept only when it actually contains the
needles; otherwise every page of every source PDF is ranked by needle hits.
Page texts are cached per (file, mtime). No match = no region, never a guess:
the row keeps its written ref and simply has nothing to click through to.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from .extract_merge import norm_tag


def _clean_file(name: str) -> str:
    # "Urology-Center-Bloomington-Div9-diet.pdf (p1-8)" -> the file name
    name = re.sub(r"\s*\(.*\)\s*$", "", (name or "").strip())
    return Path(name).name


def _key(file: str, page0: int) -> str:
    return file if page0 == 0 else f"{file}#{page0 + 1}"


def _read_texts(path_str: str, numbers: list[int]) -> list[str]:
    """The given 1-based pages' text, normalised (one worker's share)."""
    import pdfdoc as fitz
    doc = fitz.open_pdf(path_str)
    try:
        return [re.sub(r"\s+", " ", doc[n - 1].get_text()).upper() for n in numbers]
    finally:
        doc.close()


def _texts_cache(path: Path) -> Path:
    st = path.stat()
    return path.parent.parent / "index" / "page_texts" / f"{path.name}.{st.st_size}.{st.st_mtime_ns}.json"


def page_texts(path_str: str, workers: int = 1) -> tuple[str, ...]:
    """Every page's text, read once per file and kept beside the index (live 2026-10-29, Office Building: the first floor
    condition re-read all 52 pages, 24 s, inside a floor takeoff). The index prewarm fills it with several workers."""
    import json
    import os
    path = Path(path_str)
    cache = _texts_cache(path)
    try:
        return tuple(json.loads(cache.read_text()))
    except (OSError, ValueError):
        pass
    import pdfdoc as fitz
    if fitz._is_plan_source(path):
        # a plan or spec source: its page text comes from the Plan Indexer (drawings.page_text), never read here
        import served_reading
        return tuple(served_reading.page_texts(path))
    import page_workers
    with fitz.open_pdf(path_str) as doc:
        numbers = list(range(1, doc.page_count + 1))
    parts = page_workers.run("modules.estimator_guide.doc_locate:_read_texts",
                             [(path_str, r) for r in page_workers.ranges(numbers, workers)], workers)
    out = tuple(t for part in parts for t in part)
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(f".{cache.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(out))
        os.replace(tmp, cache)
    except OSError:
        pass
    return out


@lru_cache(maxsize=64)
def _page_texts(path_str: str, mtime_ns: int) -> tuple[str, ...]:
    return page_texts(path_str)


def _tokens(needle: str) -> list[str]:
    """The distinctive tokens of a needle: model numbers first, then the longest words."""
    toks = [t for t in re.findall(r"[A-Z0-9][A-Z0-9#&'.\-]*", (needle or "").upper()) if len(t) >= 3]
    stop = {"THE", "AND", "FOR", "WITH", "TILE", "FLOOR", "FLOORING", "BASE", "CARPET", "COLOR", "SIZE", "TBD",
            "INSTALL", "TYPE", "ALL", "PER", "SEE", "NOTE", "NOTES", "FINISH"}
    toks = [t.strip(".'-") for t in toks if t.strip(".'-") not in stop]
    digits = sorted([t for t in toks if re.search(r"\d", t)], key=len, reverse=True)
    words = sorted([t for t in toks if not re.search(r"\d", t)], key=len, reverse=True)
    return (digits + words)[:3]


class Locator:
    """``Locator(source_dir)(source) -> {sheet_id, bbox_norm, highlights} | {}``."""

    def __init__(self, source_dir: Path, documents: Optional[list[str]] = None):
        """``documents``: the file names the parser actually read (model.source_inputs).
        When given, only those are searched — an uploaded proposal or bid sheet in the
        same folder is the bidder's own output, never a source to cite."""
        self.dir = Path(source_dir)
        self.documents = {_clean_file(d) for d in (documents or []) if d}
        self._lines: dict[str, list[dict]] = {}

    # ── pages ────────────────────────────────────────────────────────────────
    def _pdfs(self) -> list[Path]:
        try:
            pdfs = sorted(p for p in self.dir.iterdir() if p.suffix.lower() == ".pdf")
        except OSError:
            return []
        return [p for p in pdfs if p.name in self.documents] if self.documents else pdfs

    def _texts(self, path: Path) -> tuple[str, ...]:
        try:
            return _page_texts(str(path), path.stat().st_mtime_ns)
        except Exception:
            return ()

    def _lines_of(self, file: str, page0: int) -> list[dict]:
        k = _key(file, page0)
        if k not in self._lines:
            from sheet_image import extract_sheet_text
            try:
                self._lines[k] = extract_sheet_text(self.dir, k, max_lines=50000).get("lines") or []
            except Exception:
                self._lines[k] = []
        return self._lines[k]

    def _best_page(self, source: dict, needles: list[str]) -> Optional[tuple[str, int]]:
        schedule = source.get("kind") == "schedule"
        toks = [t for n in needles for t in _tokens(n)[:1]] if schedule else _tokens(needles[0])
        anchor = (needles[0] or "").upper() if schedule else ""
        if not toks:
            return None
        want = _clean_file(source.get("file") or "")
        files = self._pdfs()
        stated = next((p for p in files if p.name == want), None)
        page = source.get("page") if isinstance(source.get("page"), int) else None
        label = (source.get("sheet_label") or "").upper()
        need = min(2, len(toks))
        best, best_score, best_has_label = None, 0.0, False
        for p in files:
            for i, t in enumerate(self._texts(p)):
                if anchor and anchor not in t:
                    continue
                hits = sum(tok in t for tok in toks)
                if hits < need:
                    continue                # bonuses rank eligible pages; they never make one eligible
                has_label = bool(label and len(label) >= 3 and label in t)
                score = hits + (0.5 if has_label else 0.0)
                if p == stated:
                    score += 0.75          # the file the parser read it from outranks a look-alike
                    if page is not None and i == page - 1:
                        score += 0.25      # its page breaks a tie, never outvotes the words
                if score > best_score:
                    best, best_score, best_has_label = (p.name, i), score, has_label
        if best is not None and label and not best_has_label and self._stated_sheet(source):
            return None                     # words found only on ANOTHER sheet: open the cited sheet instead
        return best

    def _stated_sheet(self, source: dict) -> dict:
        """No words to find (a raster schedule): open the page the parser named — but
        only when that page's title block carries the sheet label, since a stated page
        can be a subset index. The whole page is the region."""
        want = _clean_file(source.get("file") or "")
        page, label = source.get("page"), (source.get("sheet_label") or "").upper()
        stated = next((p for p in self._pdfs() if p.name == want), None)
        if stated is None or not isinstance(page, int) or page < 1 or len(label) < 3:
            return {}
        texts = self._texts(stated)
        if page - 1 < len(texts) and label in texts[page - 1]:
            return {"sheet_id": _key(stated.name, page - 1), "bbox_norm": [0.0, 0.0, 1.0, 1.0], "highlights": []}
        return {}

    # ── regions ──────────────────────────────────────────────────────────────
    def __call__(self, source: dict) -> dict:
        needles = [n for n in (source.get("needles") or []) if n and n.strip()]
        if not needles:
            return {}
        hit = self._best_page(source, needles)
        if hit is None:
            return self._stated_sheet(source)
        file, page0 = hit
        lines = self._lines_of(file, page0)
        if not lines:
            return {"sheet_id": _key(file, page0)}
        if source.get("kind") == "schedule":
            region = _schedule_region(lines, needles)
        else:
            region = _text_region(lines, needles)
        if not region:
            return {"sheet_id": _key(file, page0)}
        return {"sheet_id": _key(file, page0), **region}


def _cy(b):
    return (b[1] + b[3]) / 2


def _union(boxes, pad=0.004):
    return [round(max(0.0, min(b[0] for b in boxes) - pad), 6), round(max(0.0, min(b[1] for b in boxes) - pad), 6),
            round(min(1.0, max(b[2] for b in boxes) + pad), 6), round(min(1.0, max(b[3] for b in boxes) + pad), 6)]


def _schedule_region(lines: list[dict], needles: list[str]) -> Optional[dict]:
    """A schedule row: anchor on the TAG cell, then the product / color cells in the
    same row band (or, for a column-per-tag schedule, below it)."""
    tag_key = norm_tag(needles[0])
    anchors = [l for l in lines if any(norm_tag(tok) == tag_key for tok in re.split(r"[\s,;:()]+", l["text"]) if tok)]
    others = [(_tokens(n)) for n in needles[1:]]
    best, best_score = None, -1
    for a in anchors:
        ab = a["bbox"]
        h = max(ab[3] - ab[1], 0.004)
        for mode in ("row", "column"):
            got = []
            for toks in others:
                for l in lines:
                    lb = l["bbox"]
                    if l is a:
                        continue
                    if mode == "row":
                        near = abs(_cy(lb) - _cy(ab)) <= 2.2 * h and -0.02 <= lb[0] - ab[0] <= 0.45
                    else:
                        near = abs((lb[0] + lb[2]) / 2 - (ab[0] + ab[2]) / 2) <= 0.05 and 0 <= lb[1] - ab[1] <= 0.2
                    if near and toks and any(t in l["text"].upper() for t in toks):
                        got.append(l)
                        break
            score = len({id(x) for x in got})
            if score > best_score:
                best, best_score = (a, got), score
    if best is None:
        return None
    a, got = best
    boxes = [a["bbox"]] + [g["bbox"] for g in got]
    return {"bbox_norm": _union(boxes), "highlights": [list(b) for b in boxes]}


def _text_region(lines: list[dict], needles: list[str]) -> Optional[dict]:
    """A note / spec line / legend callout: the line sharing the most distinctive
    words with the needle, plus its immediate continuation lines."""
    want = set()
    for n in needles:
        want.update(w for w in re.findall(r"[A-Z0-9][A-Z0-9\-]{2,}", n.upper()))
    if not want:
        return None
    scored = []
    for i, l in enumerate(lines):
        words = set(re.findall(r"[A-Z0-9][A-Z0-9\-]{2,}", l["text"].upper()))
        s = len(words & want)
        if s:
            scored.append((s, i))
    if not scored:
        return None
    s, i = max(scored)
    if s < min(2, len(want)):
        return None
    base = lines[i]["bbox"]
    boxes = [base]
    for l in lines[i + 1:i + 4]:
        lb = l["bbox"]
        if 0 <= lb[1] - boxes[-1][3] <= 0.012 and abs(lb[0] - base[0]) <= 0.02:
            boxes.append(lb)
    return {"bbox_norm": _union(boxes), "highlights": [list(base)]}


def locator_for(source_dir: Any, model: Any = None) -> Locator:
    docs = [getattr(si, "path", "") for si in (getattr(model, "source_inputs", None) or [])] if model is not None else None
    return Locator(Path(source_dir), docs)


# ── a scope item's citation -> where its tag is defined ─────────────────────
# The Scope tab cites each item as "file.pdf p.17"; this finds, on that page, the
# finish-schedule row or legend line that DEFINES the tag, so the citation opens
# the canvas framed on it. The cited page is searched first; only when the tag is
# not on it at all (a subset page index, see the module docstring) does the
# build-up's whole-set schedule search run. A bare tag word is the last resort, and
# only on the cited page. Nothing found = no region, never a guess.

_SPLIT = re.compile(r"[\s,;:()]+")
_TAG_ROLES = {"finish", "base", "transition"}   # the product the tag names, not its adhesive or primer


def _tag_lines(lines: list[dict], key: str) -> list[dict]:
    """Lines carrying the tag as a whole token (LVT-1, not LVT-10), in reading order."""
    hits = [l for l in lines if any(norm_tag(t) == key for t in _SPLIT.split(l["text"]) if t)]
    return sorted(hits, key=lambda l: (round(l["bbox"][1], 3), l["bbox"][0]))


def _row_band(lines: list[dict], cells: list[list[float]], gap: float = 0.1) -> list[list[float]]:
    """A row-mode schedule hit (tag cell first, every matched cell on its band)
    widened to the row's other cells: lines centred on the tag's band, chained
    left/right with no more than ``gap`` of page width between neighbours, so the
    box spans the printed row and stops at the table's edge. Column-per-tag hits
    (cells below the tag) are returned as they are."""
    tag = cells[0]
    lo, hi = tag[1], tag[3]
    if not all(lo <= _cy(c) <= hi for c in cells):
        return cells
    band = sorted((l["bbox"] for l in lines if lo <= _cy(l["bbox"]) <= hi), key=lambda b: b[0])
    x0, x1 = min(c[0] for c in cells), max(c[2] for c in cells)
    grown = True
    while grown:
        grown = False
        for b in band:
            if b[0] < x0 and x0 - b[2] <= gap or b[2] > x1 and b[0] - x1 <= gap:
                x0, x1, grown = min(x0, b[0]), max(x1, b[2]), True
    return cells + [b for b in band if x0 <= b[0] and b[2] <= x1]


def _defining_region(lines: list[dict], needles: list[str]) -> Optional[dict]:
    """The row / legend entry that defines needles[0]: the tag cell plus at least one
    of its own cells (product, color, maker) in the row band, or one text run that
    carries the tag and a description word. None when the tag only stands bare."""
    anchors = _tag_lines(lines, norm_tag(needles[0]))
    if not anchors:
        return None
    # whole words of 3+ characters only: "IN." must not match TRANSITION
    toks = {t for n in needles[1:] for t in _tokens(n) if len(t) >= 3}
    names = lambda text: any(re.search(rf"(?<![A-Z0-9]){re.escape(t)}(?![A-Z0-9])", text.upper()) for t in toks)  # noqa: E731
    one = next((a for a in anchors if names(a["text"])), None)
    if one is not None:                  # the tag and its description on one text run (a legend line)
        return {"bbox_norm": _union([one["bbox"]]), "highlights": [list(one["bbox"])]}
    region = _schedule_region(lines, needles)
    if not region:
        return None
    by_box = {tuple(l["bbox"]): l["text"] for l in lines}
    cells = region["highlights"][:1] + [b for b in region["highlights"][1:] if names(by_box.get(tuple(b), ""))]
    if len(cells) < 2:
        return None
    return {"bbox_norm": _union(_row_band(lines, cells)), "highlights": cells}


def _cited_page(locator: Locator, si: Any) -> Optional[tuple[str, int]]:
    """(file, page0) a scope item cites: ONE file present in the project's sources
    and a page that exists in it (a one-page file needs no page number)."""
    raw = (getattr(si, "source_file", "") or "").strip()
    if not raw or "," in raw:
        return None                      # a canvas item traced across several plansets
    name = _clean_file(raw)
    texts = locator._texts(locator.dir / name)
    if not texts:
        return None
    page = getattr(si, "source_page", None)
    if not isinstance(page, int):
        return (name, 0) if len(texts) == 1 else None
    return (name, page - 1) if 1 <= page <= len(texts) else None


def locate_scope_item(locator: Locator, model: Any, si: Any) -> dict:
    """``{sheet_id, bbox_norm, highlights, kind}`` for where a scope item's tag is
    defined (kind: schedule | legend | tag); ``{sheet_id, kind: "sheet"}`` when only
    the cited page is known; ``{}`` when there is nothing to open."""
    tag = str(getattr(si, "finish_tag", "") or "").split(" — ")[0].strip()
    key = norm_tag(tag)
    cited = _cited_page(locator, si)
    sheet_only = {"sheet_id": _key(*cited), "kind": "sheet"} if cited else {}
    if not key:
        return sheet_only
    row = next((r for r in getattr(model, "finish_schedule", None) or [] if norm_tag(r.tag) == key), None)
    prod = next((p for p in getattr(model, "products", None) or []
                 if norm_tag(p.finish_tag) == key and (p.role or "finish") in _TAG_ROLES and p.name), None)
    asks = []                            # (kind, needles): the schedule row outranks a legend line
    if row is not None:
        asks.append(("schedule", [tag] + [x[:40] for x in (row.product, row.color, row.manufacturer, row.description) if x]))
    if prod is not None:
        asks.append(("legend", [tag] + [x[:48] for x in (prod.name, prod.manufacturer) if x]))
    hits = []
    if cited:
        lines = locator._lines_of(*cited)
        hits = _tag_lines(lines, key)
        for kind, needles in asks:
            region = _defining_region(lines, needles) if hits and len(needles) > 1 else None
            if region:
                return {"sheet_id": _key(*cited), **region, "kind": kind}
    if not hits and row is not None and len(asks[0][1]) > 1:
        # the cited page never shows the tag: the parser's page can be a subset index,
        # so find the schedule row across the project's documents (the build-up's search)
        found = locator({"kind": "schedule", "file": row.source_file or "", "page": row.source_page,
                         "sheet_label": (row.source_sheet or "").split(" ")[0], "needles": asks[0][1]})
        if found.get("bbox_norm") and len(found.get("highlights") or []) > 1:
            file, _, pg = found["sheet_id"].rpartition("#")
            at = (file, int(pg) - 1) if file and pg.isdigit() else (found["sheet_id"], 0)
            return {"sheet_id": found["sheet_id"], "highlights": found["highlights"], "kind": "schedule",
                    "bbox_norm": _union(_row_band(locator._lines_of(*at), found["highlights"]))}
    if hits:
        # no row or legend line names it here: the tag's own text, every occurrence painted
        return {"sheet_id": _key(*cited), "bbox_norm": _union([hits[0]["bbox"]]),
                "highlights": [list(h["bbox"]) for h in hits[:40]], "kind": "tag"}
    return sheet_only
