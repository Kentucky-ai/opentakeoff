"""The open-source app's free plan readers, for an account without the Plan Indexer (owner decision 2026-11-24).

The merged app may lose nothing the open-source OpenTakeoff app does. That app reads every plan FREE on the person's
computer: the page text, text search and find_text, the printed scale, sheet numbers, the sheet graph (sheet roles,
schedule tables, room tags, detail callouts, revision markers) with resolve_tag and find_schedule, the room-finish
schedule in a marquee, room labels, and every door swing from the page's vectors. Free = exactly that, no more.

This module is that path. It runs the open-source code itself: ``mcp/scripts/os_read_cli.mjs`` over
``frontend/src/lib/os`` (the open-source web/src/lib files, verbatim), loading the PDF with pdf.js the way the
open-source MCP does. It never touches the Plan Indexer or Premium's own readers (no index pass, no stand-in, no
``reading`` sidecar, no project record, no spec books, no OCR, no legends, no placed doors or walls), so nothing paid is
reachable through it. When the account HAS the Plan Indexer the app keeps using the Plan Indexer exactly as before;
callers ask ``use()`` first.

Reads are cached under the project (``os_read/``): per file by its content hash (pages: spans, sheet number, detected
scale, search terms) and per set (the sheet graph), as the open-source MCP keeps its graph per loaded set.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import threading
from pathlib import Path

READER = "opentakeoff-os@5570658"
SOURCE = "open_source_reader"
_CLI = Path(__file__).resolve().parent.parent / "mcp" / "scripts" / "os_read_cli.mjs"
_TIMEOUT_S = float(os.environ.get("OTP_OS_READ_TIMEOUT_S", "600"))
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
log = logging.getLogger("otp.os_reading")


class Unavailable(RuntimeError):
    """The open-source readers cannot run on this computer (no Node, or the frontend packages are missing)."""


def use(project_id: str = "") -> bool:
    """True when the free readers answer: the account has no Plan Indexer, or (for ``project_id``) the Plan Indexer has not
    read that project's set and is not reading it: refused (no card), failed or stopped (plan_index.free_reading). A refused
    paid job never takes the free reading away. Otherwise the Plan Indexer answers."""
    import plan_reading
    if not plan_reading.allowed():
        return True
    if not project_id:
        return False
    import plan_index
    return plan_index.free_reading_for(project_id)


def _lock(key: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def _node() -> str:
    import platform_compat
    node = platform_compat.node_bin()
    if not node:
        raise Unavailable("the free plan readers need Node.js on this computer")
    return node


def run(mode: str, job: dict, timeout_s: float | None = None) -> dict:
    """One open-source reader run (os_read_cli.mjs <mode>): the job in on stdin, the answer out on stdout."""
    try:
        proc = subprocess.run([_node(), str(_CLI), mode], input=json.dumps(job).encode(), capture_output=True,
                              timeout=timeout_s or _TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired as error:
        raise Unavailable(f"the free plan reader timed out ({mode})") from error
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
        raise Unavailable(f"the free plan reader failed ({mode}): {' | '.join(tail)[:400]}")
    return json.loads(proc.stdout or b"{}")


# ── the project's plan files ───────────────────────────────────────────────────────────────────────────────────────
def _project_dir(project_id: str) -> Path:
    import store
    return Path(store.PROJECTS_DIR) / project_id


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def files(project_id: str, include_staged: bool = False) -> list[dict]:
    """The plan PDFs the canvas lists as sheets (plan_search.plan_files: the record's PDF sources on disk, in upload
    order), each with its path and content hash. Spec books are read by the paid spec reader, never here.
    ``include_staged``: also a re-issue waiting to be recorded, for a compare that names its page (H08 verify)."""
    import plan_search
    import store
    record = store.get_project(project_id) or {}
    source = _project_dir(project_id) / "source"
    try:
        from specifications.roles import describe
        roles = {row.get("name"): describe(row)["role"] for row in record.get("source_files") or [] if isinstance(row, dict)}
    except Exception:  # noqa: BLE001 - no classification: every PDF is a drawing
        roles = {}
    out = []
    for f in plan_search.plan_files(record, source, include_staged=include_staged):
        if roles.get(f["name"]) == "specification":
            continue
        path = source / f["name"]
        sha = f.get("sha256") or ""
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            try:
                sha = _sha(path)
            except OSError:
                continue
        out.append({"name": f["name"], "path": str(path), "sha256": sha})
    return out


def _cache_dir(project_id: str) -> Path:
    d = _project_dir(project_id) / "os_read"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write(path: Path, doc: dict) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(doc, separators=(",", ":")))
    os.replace(tmp, path)


_MEMO: dict[str, tuple[int, dict]] = {}     # path → (mtime_ns, doc): the summary is polled; a read is parsed once


def _read(path: Path) -> dict | None:
    try:
        mtime = path.stat().st_mtime_ns
        hit = _MEMO.get(str(path))
        if hit and hit[0] == mtime:
            return hit[1]
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not (isinstance(doc, dict) and doc.get("reader") == READER):
        return None
    if len(_MEMO) > 64:
        _MEMO.clear()
    _MEMO[str(path)] = (mtime, doc)
    return doc


_PAGES_V = 2   # 2: each page's index carries its unread pictures (pictures.ts), so a read without them is read again


READ_WORKERS = 4        # node readers at once on one big file
READ_CHUNK_MIN = 3      # pages: a file shorter than two chunks is read by one reader (a start-up costs more than the pages)


def _page_count(path: str) -> int:
    try:
        try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
        except ImportError: from backend import pdfium_guard  # noqa: F401
        import pypdfium2
        doc = pypdfium2.PdfDocument(path)
        try:
            return len(doc)
        finally:
            doc.close()
    except Exception:  # noqa: BLE001 - not countable here: one reader reads it all, as before
        return 0


def _read_pages(f: dict, quick: bool = False) -> dict:
    """One file's pages through the open-source reader. A big file is read in page ranges by a few readers at once (the
    page reads are independent), put back in page order: the answer is the one reader's, sooner."""
    one = {"path": f["path"], "name": f["name"]}
    extra = {"quick": True} if quick else {}
    n = _page_count(f["path"])
    workers = min(READ_WORKERS, os.cpu_count() or 1, n // READ_CHUNK_MIN)
    if workers < 2 or quick:    # the light read is a text read per page: one reader is as fast as several
        return run("read", {"files": [one], "graph": False, **extra})
    size = -(-n // workers)
    ranges = [(a, min(n, a + size - 1)) for a in range(1, n + 1, size)]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(ranges)) as pool:
        parts = list(pool.map(lambda r: run("read", {"files": [{**one, "page_from": r[0], "page_to": r[1]}], "graph": False, **extra}), ranges))
    return {"pages": [p for part in parts for p in part.get("pages") or []],
            "failed": [x for part in parts for x in part.get("failed") or []][:1]}


def overview(project_id: str) -> list[dict]:
    """Every page's size, title-block number and printed scale: what the sheet list and load_plan need. From the full
    read when that is cached, else a light read (no operator lists, no search index) cached beside it; the full read
    (pages) is for what searches the text."""
    out = []
    for f in files(project_id):
        out += file_overview(project_id, f)
    return out


def file_overview(project_id: str, f: dict, read: bool = True) -> list[dict] | None:
    """One file's pages as overview() lists them (size, title-block number, printed scale): from the full read when it
    is cached, else the light read cached beside it, read now unless ``read`` is False (then None when neither is
    cached). ``f`` is {name, path, sha256}: any PDF of the project, also one not in the sheet list yet (a file waiting
    to be recorded as an addendum)."""
    full = _read(_cache_dir(project_id) / f"file-{f['sha256']}.json")
    if full is not None and full.get("name") == f["name"] and full.get("v") == _PAGES_V:
        return [{**{k: p.get(k) for k in ("key", "file", "page", "width_pt", "height_pt", "sheet_number", "detected_scale")},
                 "has_text": bool(p.get("spans"))} for p in full["pages"]]
    path = _cache_dir(project_id) / f"quick-{f['sha256']}.json"
    doc = _read(path)
    if doc is not None and doc.get("name") == f["name"] and doc.get("v") == _PAGES_V:
        return doc["pages"]
    if not read:
        return None
    with _lock(str(path)):
        doc = _read(path)
        if doc is None or doc.get("name") != f["name"] or doc.get("v") != _PAGES_V:
            got = _read_pages(f, quick=True)
            doc = {"reader": READER, "v": _PAGES_V, "name": f["name"], "pages": got.get("pages") or [], "failed": got.get("failed") or []}
            _write(path, doc)
    return doc["pages"]


def file_pages(project_id: str, f: dict) -> list[dict]:
    """Every page of one plan file as the open-source readers read it (cached by the file's content), with what the
    open-source on-device OCR read on its scans and pictures in the browser (save_ocr) laid over it."""
    path = _cache_dir(project_id) / f"file-{f['sha256']}.json"
    with _lock(str(path)):
        doc = _read(path)
        if doc is None or doc.get("name") != f["name"] or doc.get("v") != _PAGES_V:
            got = _read_pages(f)
            doc = {"reader": READER, "v": _PAGES_V, "name": f["name"], "pages": got.get("pages") or [], "failed": got.get("failed") or []}
            _write(path, doc)
    return [_with_ocr(project_id, f, p) for p in doc["pages"]]


# ── text the open-source on-device OCR read in the browser ─────────────────────────────────────────────────────────
# The open-source app reads a scan (no text layer) and the pictures on a vector sheet with its on-device OCR
# (frontend/src/lib/os/ocr, PaddleOCR in the browser; the models from os_models). Its words feed the app's plan-set
# search, as the open-source app's own search index takes them. The browser sends a finished read here (PUT
# canvas/ocr-text): it is kept beside the file's read, under the file's sha256 (a revised file starts clean), and laid
# over that page's text runs for search, find_text and read_sheet_text. Free: the open-source app's own reader.
OCR_MAX_WORDS = 20000


def _ocr_path(project_id: str, sha256: str, page_no: int) -> Path:
    return _cache_dir(project_id) / f"ocr-{sha256}-{int(page_no)}.json"


def _with_ocr(project_id: str, f: dict, p: dict) -> dict:
    doc = _read(_ocr_path(project_id, f["sha256"], p.get("page") or 1))
    if not doc or doc.get("key") != p.get("key"):
        return p
    spans = [s for s in p.get("spans") or [] if s.get("source", "text") == "text"] if doc.get("what") == "picture" else []
    return {**p, "spans": spans + doc["spans"], "index": doc["index"], "ocr": {k: doc.get(k) for k in ("what", "words", "rev", "at")}}


def ocr_status(project_id: str, sheet: str) -> dict:
    """What a read of one sheet covers, for the canvas's Read page text / Read picture text: the sheet's search index
    entry (the open-source planIndex isScan / isHybrid decide from it) and the OCR read kept for it, if any."""
    p = page(project_id, sheet)
    if p is None:
        raise FileNotFoundError(sheet)
    ix = p.get("index") or {}
    return {"sheet": norm_key(sheet), "index": {k: ix.get(k) for k in ("key", "source", "lineCount", "tokenCount", "textLayer", "pictures") if k in ix},
            "text_runs": sum(1 for s in p.get("spans") or [] if s.get("source", "text") == "text"),
            "read": p.get("ocr"), "file_sha256": next((f["sha256"] for f in files(project_id) if f["name"] == p.get("file")), None),
            "source": SOURCE}


def save_ocr(project_id: str, sheet: str, lines: list, rs: float, what: str = "page", rev: str = "") -> dict:
    """Keep one sheet's on-device OCR read (the open-source reader's words, image px at render scale ``rs``, y the
    bottom of the word) and lay it over the page's text runs. -> ocr_status."""
    key = norm_key(sheet)
    name, _, no = key.partition("#")
    f = next((x for x in files(project_id) if x["name"] == name), None)
    if f is None:
        raise FileNotFoundError(sheet)
    base = next((q for q in _base_pages(project_id, f) if q["key"] == key), None)
    if base is None:
        raise FileNotFoundError(sheet)
    if not isinstance(rs, (int, float)) or not 0 < rs <= 16:
        raise ValueError("rs must be the render scale the words are in")
    if what not in ("page", "picture"):
        raise ValueError("what is page or picture")
    if not isinstance(lines, list) or len(lines) > OCR_MAX_WORDS:
        raise ValueError(f"lines must be a list of at most {OCR_MAX_WORDS} words")
    k = 2.0 / float(rs)                     # the readers' image px are 2 per PDF point
    spans = []
    for w in lines:
        try:
            s, x, y, ww, hh = str(w["str"]), float(w["x"]), float(w["y"]), float(w["w"]), float(w["h"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("each word is {str, x, y, w, h}") from None
        if not s.strip() or ww < 0 or hh < 0:
            continue
        spans.append({"str": s[:400], "x0": round(x * k, 2), "y0": round((y - hh) * k, 2), "x1": round((x + ww) * k, 2),
                      "y1": round(y * k, 2), "source": "ocr"})
    text = [{"str": s["str"]} for s in base.get("spans") or []] if what == "picture" else []
    index = run("index", {"key": key, "items": text + [{"str": s["str"]} for s in spans], "source": "ocr"})
    import time
    doc = {"reader": READER, "key": key, "what": what, "rev": str(rev or "")[:120], "words": len(spans), "spans": spans,
           "index": {**index, "pictures": []}, "at": round(time.time(), 3)}
    _write(_ocr_path(project_id, f["sha256"], int(no or 1)), doc)
    return ocr_status(project_id, key)


def _base_pages(project_id: str, f: dict) -> list[dict]:
    doc = _read(_cache_dir(project_id) / f"file-{f['sha256']}.json")
    if doc is None or doc.get("v") != _PAGES_V:
        file_pages(project_id, f)
        doc = _read(_cache_dir(project_id) / f"file-{f['sha256']}.json")
    return (doc or {}).get("pages") or []


def peek_file_pages(project_id: str, name: str, sha256: str) -> list[dict] | None:
    """One file's pages if they were read already, else None (never reads: the plan-index summary is polled)."""
    doc = _read(_project_dir(project_id) / "os_read" / f"file-{sha256}.json")
    return doc["pages"] if doc is not None and doc.get("name") == name and doc.get("v") == _PAGES_V else None


_WARMING: set[str] = set()


def warm(project_id: str) -> bool:
    """Read the set's pages in the background (sheet numbers and printed scales for the sheet list). True while that
    read is running."""
    if os.environ.get("OTP_OS_READ_BACKGROUND", "1") == "0":
        return False
    with _LOCKS_GUARD:
        if project_id in _WARMING:
            return True
        _WARMING.add(project_id)

    def work():
        try:
            pages(project_id)
        except Exception:  # noqa: BLE001 - the sheet list keeps its file-and-page names
            log.warning("free plan reading: pages not read for %s", project_id, exc_info=True)
        finally:
            with _LOCKS_GUARD:
                _WARMING.discard(project_id)
    threading.Thread(target=work, name=f"os-read-{project_id}", daemon=True).start()
    return True


def pages(project_id: str) -> list[dict]:
    out = []
    for f in files(project_id):
        out += file_pages(project_id, f)
    return out


def norm_key(sheet: str) -> str:
    return (sheet or "").removesuffix("#1")


def page(project_id: str, sheet: str) -> dict | None:
    """One page's read, by sheet key ("file.pdf" = page 1, "file.pdf#2")."""
    key = norm_key(sheet)
    name = key.split("#", 1)[0]
    for f in files(project_id):
        if f["name"] == name:
            return next((p for p in file_pages(project_id, f) if p["key"] == key), None)
    return None


_PAGE_MEMO: dict[tuple, dict | None] = {}


def page_text_runs(project_id: str, sheet: str) -> dict | None:
    """One page's text runs (spans, width_px, height_px) as the open-source reader reads them, for the revision
    compare's text diff (revision_api). From the file's full read when it is cached; else that one page is read
    (page_from = page_to), so comparing two sheets of a big addendum never waits on the whole set. Free: the same
    open-source reader, nothing paid."""
    key = norm_key(sheet)
    name, _, num = key.partition("#")
    page_no = int(num or 1)
    for f in files(project_id, include_staged=True):     # the compare names the page, staged or not
        if f["name"] != name:
            continue
        full = _read(_cache_dir(project_id) / f"file-{f['sha256']}.json")
        if full is not None and full.get("name") == f["name"] and full.get("v") == _PAGES_V:
            return next((p for p in full["pages"] if int(p.get("page") or 0) == page_no), None)
        memo = (f["sha256"], page_no)
        if memo not in _PAGE_MEMO:
            got = run("read", {"files": [{"path": f["path"], "name": f["name"], "page_from": page_no, "page_to": page_no}],
                               "graph": False})
            if len(_PAGE_MEMO) > 64:
                _PAGE_MEMO.clear()
            _PAGE_MEMO[memo] = next((p for p in got.get("pages") or [] if int(p.get("page") or 0) == page_no), None)
        return _PAGE_MEMO[memo]
    return None


def page_text_runs_many(project_id: str, sheets: list[str]) -> dict[str, dict | None]:
    """page_text_runs for several pages at once: the cached reads where there are some, and ONE reader run for the rest
    (the reader's start is most of a one-page read: two pages of a compare, or the 30 of a re-issued set's slip-sheet,
    cost one start, not one each). Free: the same open-source reader."""
    out: dict = {}
    need = []
    by_name = {f["name"]: f for f in files(project_id, include_staged=True)}
    for sheet in sheets:
        key = norm_key(sheet)
        name, _, num = key.partition("#")
        page_no = int(num or 1)
        f = by_name.get(name)
        if f is None:
            out[sheet] = None
            continue
        full = _read(_cache_dir(project_id) / f"file-{f['sha256']}.json")
        if full is not None and full.get("name") == f["name"] and full.get("v") == _PAGES_V:
            out[sheet] = next((p for p in full["pages"] if int(p.get("page") or 0) == page_no), None)
            continue
        memo = (f["sha256"], page_no)
        if memo in _PAGE_MEMO:
            out[sheet] = _PAGE_MEMO[memo]
            continue
        need.append((sheet, f, page_no))
    if need:
        uniq = {(f["name"], p): (f, p) for _, f, p in need}
        got = run("read", {"files": [{"path": f["path"], "name": f["name"], "page_from": p, "page_to": p} for f, p in uniq.values()],
                           "graph": False})
        found = {(p.get("file"), int(p.get("page") or 0)): p for p in got.get("pages") or []}
        if len(_PAGE_MEMO) + len(uniq) > 256:
            _PAGE_MEMO.clear()
        for sheet, f, page_no in need:
            p = found.get((f["name"], page_no))
            _PAGE_MEMO[(f["sha256"], page_no)] = p
            out[sheet] = p
    return out


def graph(project_id: str) -> dict:
    """The set's sheet graph (open-source sheetgraph.ts buildSheetGraph), boxes in image px (2 px per PDF point)."""
    fs = files(project_id)
    set_key = hashlib.sha256((READER + "|" + "|".join(f"{f['name']}:{f['sha256']}" for f in fs)).encode()).hexdigest()
    path = _cache_dir(project_id) / f"graph-{set_key}.json"
    with _lock(str(path)):
        doc = _read(path)
        if doc is None:
            got = run("read", {"files": [{"path": f["path"], "name": f["name"]} for f in fs], "pages": False})
            doc = {"reader": READER, "graph": got.get("graph") or {}, "failed": got.get("failed") or []}
            for old in path.parent.glob("graph-*.json"):
                if old != path:
                    old.unlink(missing_ok=True)
            _write(path, doc)
    return doc["graph"]


# ── frames: the open-source readers work in image px; the app's API speaks page fractions ────────────────────────────
def _dims(project_id: str) -> dict[str, tuple[float, float]]:
    return {p["key"]: (float(p["width_px"]), float(p["height_px"])) for p in pages(project_id)}


def _frac_box(b, wh):
    if not wh or not isinstance(b, (list, tuple)) or len(b) != 4 or not all(isinstance(v, (int, float)) for v in b):
        return b
    w, h = wh
    return [round(b[0] / w, 6), round(b[1] / h, 6), round(b[2] / w, 6), round(b[3] / h, 6)]


def to_fractions(value, dims: dict, sheet: str | None = None):
    """A graph entry with every bbox / region in page fractions of the sheet it cites (the nearest "sheet" above it)."""
    if isinstance(value, list):
        return [to_fractions(v, dims, sheet) for v in value]
    if not isinstance(value, dict):
        return value
    here = value.get("sheet") if isinstance(value.get("sheet"), str) else sheet
    out = {}
    for k, v in value.items():
        if k in ("bbox", "region", "tri") and here:
            out[k] = _frac_box(v, dims.get(norm_key(here)))
        else:
            out[k] = to_fractions(v, dims, here)
    return out


# ── the reads, in the app's shapes ──────────────────────────────────────────────────────────────────────────────────
def detected_scale(project_id: str, sheet: str) -> dict | None:
    """The printed scale note (open-source sheets.ts detectScale): {label, upp, multi} or None. A suggestion only."""
    p = page(project_id, sheet)
    return (p or {}).get("detected_scale")


def printed_scale_notes(p: dict) -> list[dict]:
    """Every standard scale the page's text prints, [{label, count, plan_views}], most printed first. ``plan_views``
    counts the notes that sit under a PLAN view title (not a detail, section or elevation): the main views' scale."""
    import scale_labels
    lines = _page_lines(p) if p else []
    titles = [l for l in lines if scale_labels.is_view_title(l["text"])]
    rows: dict[str, dict] = {}
    for line in lines:
        for label in scale_labels.scales_in(line["text"]):
            row = rows.setdefault(label, {"label": label, "count": 0, "plan_views": 0})
            row["count"] += 1
            # the view title this note belongs to: the nearest title line just above it (or on the same line)
            bx = line["bbox"]
            near = None
            if scale_labels.is_view_title(line["text"]):
                near = line
            else:
                best = None
                for t in titles:
                    tb = t["bbox"]
                    dy = bx[1] - tb[3]
                    overlap = min(bx[2], tb[2]) - max(bx[0], tb[0])
                    if -0.005 <= dy <= 0.04 and overlap > -0.02 and (best is None or dy < best[0]):
                        best = (dy, t)
                near = best[1] if best else None
            if near is not None and scale_labels.PLAN_TITLE.search(near["text"]) and not scale_labels.NOT_PLAN.search(near["text"]):
                row["plan_views"] += 1
    return sorted(rows.values(), key=lambda r: (-r["plan_views"], -r["count"]))


def _main_scale(notes: list[dict], detected_label: str | None) -> dict | None:
    """The main views' scale among the printed notes: one under a plan view title first, else the most printed; a tie goes
    to the open-source reader's own pick, else the smaller drawing scale (the main views; details are drawn larger)."""
    if not notes:
        return None
    import scale_labels
    top = max((r["plan_views"], r["count"]) for r in notes)
    tied = [r for r in notes if (r["plan_views"], r["count"]) == top]
    pick = next((r for r in tied if r["label"] == detected_label), None)
    return pick or max(tied, key=lambda r: scale_labels.label_upp(r["label"]) or 0)


def scale_suggestion(project_id: str, sheet: str) -> dict | None:
    """The printed scale to suggest: on a sheet that prints several (plans and details, elevations and enlarged plans),
    the main views' scale, not the first note found (Michael 2026-12-03: A200C prints 1/8" four times, 1/4" and 1/2" once
    each, and the suggestion was 1/2"). Every scale found comes back with its count (found_scales)."""
    p = page(project_id, sheet)
    got = (p or {}).get("detected_scale")
    notes = printed_scale_notes(p) if p and p.get("spans") else []
    main_note = _main_scale(notes, (got or {}).get("label"))
    if main_note is None and not got:
        return None
    label = main_note["label"] if main_note else got["label"]
    multi = len(notes) > 1 or bool((got or {}).get("multi"))
    why = "the scale note printed on the sheet (the open-source scale reader)"
    if len(notes) > 1 and main_note:
        why = (f"the main views' scale: printed {main_note['count']} of {sum(r['count'] for r in notes)} scale notes"
               + (f", {main_note['plan_views']} under a plan title" if main_note["plan_views"] else "")
               + " (the open-source scale reader)")
    return {"label": label, **({"multi": True} if multi else {}), "source": SOURCE, "why": why,
            **({"found_scales": notes} if notes else {})}


def sheet_numbers(project_id: str) -> dict[str, str]:
    """{sheet key: title-block sheet number} (open-source sheetName.ts readSheetNumber, else sheets.ts
    extractSheetNumber)."""
    return {p["key"]: p["sheet_number"] for p in pages(project_id) if p.get("sheet_number")}


def find_text(project_id: str, sheet: str, q: str, limit: int = 200) -> dict:
    """The open-source MCP's find_text: a case-insensitive substring match per text run, boxes in page fractions."""
    p = page(project_id, sheet)
    if p is None:
        raise FileNotFoundError(sheet)
    needle = (q or "").strip().lower()
    if not needle:
        raise ValueError("q must be a non-empty string")
    w, h = float(p["width_px"]), float(p["height_px"])
    found = [s for s in p["spans"] if needle in s["str"].lower()]
    hits = []
    for s in found[:max(1, limit)]:
        box = [round(s["x0"] / w, 6), round(s["y0"] / h, 6), round(s["x1"] / w, 6), round(s["y1"] / h, 6)]
        hits.append({"bbox_norm": box, "center_norm": [round((box[0] + box[2]) / 2, 6), round((box[1] + box[3]) / 2, 6)],
                     "text": s["str"], **({"text_source": "ocr"} if s.get("source") == "ocr" else {})})
    return {"sheet": norm_key(sheet), "page": p["page"], "q": q, "hits": hits, "count": len(found),
            "truncated": len(found) > len(hits), "text_source": "ocr" if p.get("ocr") else "text", "source": SOURCE}


def sheet_lines(project_id: str, sheet: str, crop=(0.0, 0.0, 1.0, 1.0), q: str = "", max_lines: int = 800) -> dict:
    """The open-source MCP's read_sheet_text: one page's text runs (pdf.js), here grouped into printed lines (runs on one
    baseline, a few text heights apart) in the shape GET /canvas/sheet-lines answers — page fractions, origin top-left.
    ``crop`` keeps runs whose centre falls inside it; ``q`` keeps lines containing it (case-insensitive)."""
    p = page(project_id, sheet)
    if p is None:
        raise FileNotFoundError(sheet)
    x0, y0, x1, y1 = (float(v) for v in crop)
    out = _page_lines(p, (x0, y0, x1, y1), q)
    cap = max(1, min(800, int(max_lines or 800)))
    return {"sheet": norm_key(sheet), "page": p["page"], "crop": [x0, y0, x1, y1], "lines": out[:cap], "count": len(out),
            "truncated": len(out) > cap, "text": " ".join(l["text"] for l in out[:cap]), "text_source": "ocr" if p.get("ocr") else "text",
            "no_text_layer": not any(s.get("source", "text") == "text" for s in p["spans"]), "source": SOURCE}


def _page_lines(p: dict, crop=(0.0, 0.0, 1.0, 1.0), q: str = "") -> list[dict]:
    """One page's text runs grouped into printed lines [{text, bbox (page fractions), source}], uncapped."""
    w, h = float(p["width_px"]), float(p["height_px"])
    x0, y0, x1, y1 = crop
    runs = []
    for s in p.get("spans") or []:
        if not str(s.get("str") or "").strip():
            continue
        cx, cy = (s["x0"] + s["x1"]) / 2 / w, (s["y0"] + s["y1"]) / 2 / h
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            runs.append(s)
    runs.sort(key=lambda s: ((s["y0"] + s["y1"]) / 2, s["x0"]))
    lines: list[list[dict]] = []
    for s in runs:
        hgt = max(1.0, s["y1"] - s["y0"])
        cy = (s["y0"] + s["y1"]) / 2
        for line in lines:
            last = line[-1]
            lh = max(1.0, last["y1"] - last["y0"])
            if abs((last["y0"] + last["y1"]) / 2 - cy) <= 0.5 * min(hgt, lh) and 0 <= s["x0"] - last["x1"] <= 3 * max(hgt, lh):
                line.append(s)
                break
        else:
            lines.append([s])
    out = []
    needle = (q or "").strip().lower()
    for line in lines:
        text = " ".join(str(s["str"]).strip() for s in line)
        if needle and needle not in text.lower():
            continue
        bx = [min(s["x0"] for s in line), min(s["y0"] for s in line), max(s["x1"] for s in line), max(s["y1"] for s in line)]
        out.append({"text": text, "bbox": [round(bx[0] / w, 6), round(bx[1] / h, 6), round(bx[2] / w, 6), round(bx[3] / h, 6)],
                    "source": "ocr" if any(s.get("source") == "ocr" for s in line) else "text"})
    return out


def one_click(project_id: str, sheet: str, seeds_px: list, upp: float | None = None, sensitivity: float | None = None) -> dict:
    """The open-source One-Click Area (its MCP one_click, vector path: oneclick.ts + detectRooms.ts floodAtSeed) at each
    seed, image px at render scale 2: {"status", "width_px", "height_px", "results": [{"status", "ring"?}]}."""
    key = norm_key(sheet)
    name, _, page_no = key.partition("#")
    f = next((x for x in files(project_id) if x["name"] == name), None)
    if f is None:
        raise FileNotFoundError(sheet)
    job = {"path": f["path"], "page": int(page_no or 1), "seeds": [[float(x), float(y)] for x, y in seeds_px]}
    if upp:
        job["upp"] = float(upp)
    if sensitivity is not None:
        job["sensitivity"] = float(sensitivity)
    return run("one-click", job)


def _tokens(text: str) -> set[str]:
    out = set()
    for raw in (text or "").split():
        t = re.sub(r"^[\W_]+|[\W_]+$", "", raw.upper())
        if not t:
            continue
        out.add(t)
        if "/" in t or "," in t:
            out.update(p for p in (re.sub(r"^[\W_]+|[\W_]+$", "", x) for x in re.split(r"[/,]+", t)) if p)
    return out


def search(project_id: str, q: str, limit: int = 300) -> dict:
    """Set-wide search (open-source planIndex.ts searchPlan: every sheet's terms, ranked), with each matching run's box
    on the sheet, in the shape GET /canvas/plan-search answers."""
    needle = re.sub(r"\s+", " ", q or "").strip()
    if not needle:
        raise ValueError("q required — a finish code, room name or note to find")
    limit = max(1, min(1000, int(limit or 300)))
    ps = pages(project_id)
    by_key = {p["key"]: p for p in ps}
    ranked = run("search", {"indexes": [p["index"] for p in ps], "q": needle}).get("hits") or []
    numbers = {p["key"]: p.get("sheet_number") or "" for p in ps}
    hits, sheets, truncated = [], [], False
    for r in ranked:
        p = by_key.get(r["key"])
        if p is None:
            continue
        terms = set(r.get("matched") or [])
        w, h = float(p["width_px"]), float(p["height_px"])
        spans = [s for s in p["spans"] if _tokens(s["str"]) & terms]
        shown = 0
        for s in spans:
            if len(hits) >= limit:
                truncated = True
                break
            hits.append({"sheet_id": p["key"], "text": s["str"], "source": s.get("source", "text"),
                         "bbox_norm": [round(s["x0"] / w, 6), round(s["y0"] / h, 6), round(s["x1"] / w, 6), round(s["y1"] / h, 6)]})
            shown += 1
        sheets.append({"sheet_id": p["key"], "file": p["file"], "page": p["page"], "sheet_no": numbers.get(p["key"], ""),
                       "title": "", "count": len(spans), "shown": shown, "score": r.get("score"), "matched": r.get("matched")})
        if truncated:
            break
    no_text = [p["key"] for p in ps if not p["spans"]]
    return {"q": q, "hits": hits, "count": len(hits), "sheets": sheets, "files_total": len(files(project_id)),
            "pages_total": len(ps), "pages_searched": len(ps), "pages_indexed": 0, "no_text_pages": no_text,
            "truncated": truncated, "partial": False, "source": SOURCE}


def graph_summary(g: dict) -> dict:
    """The open-source MCP's sheet_graph counts."""
    tables = g.get("tables") or []
    kinds: dict[str, int] = {}
    for t in tables:
        kinds[t.get("kind") or "unknown"] = kinds.get(t.get("kind") or "unknown", 0) + 1
    return {"available": bool(g.get("available")), "tables": len(tables), "tables_by_kind": kinds,
            "rooms": len(g.get("rooms") or []), "unmatched_tags": len(g.get("unmatched_tags") or []),
            "callouts": len(g.get("callouts") or []), "revisions": len(g.get("revisions") or []),
            "buildings": g.get("buildings") or [], "notes": g.get("notes") or [], "source": SOURCE}


def graph_fractions(project_id: str) -> dict:
    return to_fractions(graph(project_id), _dims(project_id))


def resolve_tag(project_id: str, tag: str) -> dict:
    """The open-source resolve_tag (sheetgraph.ts resolveTag): plan tag → room-finish row → each finish code's
    definition, every edge cited (sheet, literal text, bbox in page fractions). Refusal over guessing."""
    if not (tag or "").strip():
        raise ValueError('pass a room tag, e.g. "134"')
    g = graph(project_id)
    if not g.get("available"):
        return {"status": "unavailable", "tag": tag, "source": SOURCE,
                "reason": "This set has no text layer (a scan): the sheet graph is unavailable, not empty."}
    out = run("resolve-tag", {"graph": g, "tag": tag})
    return {**to_fractions(out, _dims(project_id)), "source": SOURCE}


_KINDS = (("room-finish", r"room"), ("equipment", r"equip|mechanical|mep|hvac|plumb|electr|fan|pump|heater|unit|valve|diffuser|grille|fixture|device"),
          ("finish", r"finish|material|product|code|mark"))


def schedule_kind(kind: str) -> str:
    """The open-source find_schedule's kind words → its table kind."""
    k = (kind or "").lower()
    for want, words in _KINDS:
        if re.search(words, k):
            return want
    return k


def find_schedule(project_id: str, title: str = "", kind: str = "", limit: int = 100, sheet_id: str = "") -> dict:
    """The schedule tables the open-source sheet graph found (room-finish, finish/material, equipment), in the shape
    GET /reading/find-schedule answers. The open-source graph reads those three kinds only; every other trade's
    schedules are the Plan Indexer's."""
    g = graph(project_id)
    dims = _dims(project_id)
    numbers = sheet_numbers(project_id)
    want, needle = schedule_kind(kind) if kind else "", (title or "").lower()
    found = []
    for t in g.get("tables") or []:
        t_title = (t.get("title") or {}).get("text") if isinstance(t.get("title"), dict) else (t.get("title") or "")
        if want and t.get("kind") != want:
            continue
        if needle and needle not in str(t_title).lower():
            continue
        if sheet_id and norm_key(t.get("sheet")) != norm_key(sheet_id):
            continue
        found.append((t, t_title))
    schedules = [{"kind": t.get("kind"), "title": t_title or None, "sheet": t.get("sheet"),
                  "sheet_no": numbers.get(norm_key(t.get("sheet") or "")),
                  "bbox": _frac_box(t.get("region"), dims.get(norm_key(t.get("sheet") or ""))),
                  "title_citation": to_fractions(t.get("title"), dims, t.get("sheet")) if isinstance(t.get("title"), dict) else None,
                  "headers": t.get("headers") or [], "rows": len(t.get("rows") or []),
                  "parts": to_fractions(t.get("parts") or [], dims), "confidence": None,
                  "confidence_basis": "reader_not_calibrated", "source": SOURCE}
                 for t, t_title in found[:limit]]
    searched = [p["key"] for p in pages(project_id)]
    return {"coverage": {"complete": True, "searched": searched, "not_searched": [], "failed": [], "absence_claimed": False,
                         "reader": SOURCE},
            "count": len(found), "schedules": schedules, "truncated": len(found) > limit,
            **({} if g.get("available") else {"note": "no text layer in the set (a scan): no schedule could be read"})}


def name_sheets(project_id: str, q: str = "", offset: int = 0, limit: int = 2000) -> dict:
    """Every sheet with its title-block number and local sheet-type/discipline classification."""
    import sheet_classifier
    ps = overview(project_id)
    def clean(v):
        return re.sub(r"[^A-Z0-9]", "", str(v or "").upper())
    rows = []
    for p in ps:
        no = p.get("sheet_number") or ""
        cls = sheet_classifier.classify_sheet(sheet_no=no, title="")
        rows.append({
            "sheet": p["key"], "number": no or None, "title": None, "file": p["file"], "page": p["page"],
            "status": "number_read" if no else ("no_text" if not p.get("has_text") else "number_not_found"),
            "source": SOURCE, "width_pt": p.get("width_pt"), "height_pt": p.get("height_pt"),
            "detected_scale": (p.get("detected_scale") or {}).get("label"),
            **cls,
        })
    if q:
        ql = q.strip().lower()
        rows = [
            r for r in rows
            if clean(q) in clean(r["number"])
            or clean(q) in clean(r["sheet"])
            or ql in (r.get("sheet_type") or "").lower()
            or ql in (r.get("discipline") or "").lower()
            or any(ql in t for t in (r.get("trades") or []))
        ]
    part = rows[offset:offset + limit]
    more = offset + len(part) < len(rows)
    return {"coverage": {"complete": True, "searched": [p["key"] for p in ps], "not_searched": [], "failed": [],
                         "absence_claimed": False, "reader": SOURCE},
            "sheets": part, "count": len(rows), "offset": offset, "has_more": more,
            "next_offset": offset + len(part) if more else None, "truncated": offset > 0 or more}


# the index fields Import from schedule's "on the plans?" check reads (codeUse.ts): never the spans
_INDEX_KEYS = ("key", "source", "terms", "tokenCount", "lineCount", "pictures", "textLayer", "stray", "seeded")


def schedule_import(project_id: str, sheet: str, crop: dict) -> dict:
    """Import from schedule on a marquee, as the open-source canvas reads it: the runs inside ``crop`` (page fractions of
    the sheet as shown) read by scheduleRead.ts and routed by scheduleRoute.ts — rows for the approval dialog, a message
    (a refused table, the re-drag hint), or ``ocr`` (a box with no text layer: the scanned-page reader) — and the plan
    set for each row's "on the plans?" line (codeUse.ts, #498): every sheet's search index (terms only), in set order,
    the schedule's own sheet and the box's own terms."""
    key = norm_key(sheet)
    pg = page(project_id, key)
    if pg is None:
        raise FileNotFoundError(sheet)
    w, h = float(pg["width_px"]), float(pg["height_px"])
    x0, x1 = sorted((float(crop["x0"]) * w, float(crop["x1"]) * w))
    y0, y1 = sorted((float(crop["y0"]) * h, float(crop["y1"]) * h))
    inside = [s for s in pg["spans"] if x0 <= (s["x0"] + s["x1"]) / 2 <= x1 and y0 <= (s["y0"] + s["y1"]) / 2 <= y1]
    got = run("schedule", {"spans": inside, "pageHasText": bool(pg["spans"])})
    ps = pages(project_id)
    indexes = [{k: p["index"][k] for k in _INDEX_KEYS if k in p["index"]} for p in ps]
    return {"sheet": key, "route": got.get("route") or {"kind": "message", "text": "No schedule found in that box."},
            "plan_set": {"keys": [p["key"] for p in ps], "indexes": indexes, "sourceKey": key, "boxTerms": got.get("boxTerms") or {}},
            "source": SOURCE}


def doors(project_id: str, sheet: str, fpp: float | None = None) -> dict:
    """Every door swing drawn on one sheet (the open-source door reader, engine/door-reader as WebAssembly), boxes in
    page fractions of the unrotated page. fpp: feet per PDF point at the sheet's scale, when known."""
    key = norm_key(sheet)
    name, _, no = key.partition("#")
    f = next((x for x in files(project_id) if x["name"] == name), None)
    if f is None:
        raise FileNotFoundError(sheet)
    got = run("doors", {"path": f["path"], "page": int(no or 1), **({"fpp": fpp} if fpp and fpp > 0 else {})})
    w, h = got.get("page_pt") or (1, 1)
    def frac(pt):
        return [round(pt[0] / w, 6), round(pt[1] / h, 6)]
    out = []
    for d in got.get("doors") or []:
        jl = d.get("jambLine") or [[0, 0], [0, 0]]
        width_ft = (((jl[1][0] - jl[0][0]) ** 2 + (jl[1][1] - jl[0][1]) ** 2) ** 0.5 * got["fpp"]) if got.get("fpp") else None
        out.append({"bbox_norm": _frac_box(d["box"], (w, h)), "jamb_line_norm": [frac(jl[0]), frac(jl[1])],
                    "pair": d.get("pair"), "stall": d.get("stall"), "dashed": d.get("dashed"),
                    "leaves": len(d.get("leaves") or []), "width_ft": round(width_ft, 2) if width_ft else None,
                    "confidence": d.get("confidence"), "doubts": d.get("doubts") or []})
    # review 2026-12-03: the reply said "fpp" 0.0556 beside a sheet scale of 0.0278 and "committed": 26 on a read-only
    # tool. Both numbers were right but named for the reader's internals: the reader works in feet per PDF POINT, the
    # canvas stores feet per canvas px (2 px per point), and "committed" meant "at or above the reader's confidence
    # cutoff" — nothing is saved. Named for what they are now, with the sheet's own scale beside the reader's.
    fpp_read = got.get("fpp")
    src = got.get("scaleSource")
    scale = {"ft_per_pdf_point": round(fpp_read, 6) if fpp_read else None,
             "units_per_px": round(fpp_read / 2.0, 6) if fpp_read else None,
             "from": {"given": "the sheet's scale", "arcs": "guessed from the door swings (sheet scale not set)"}.get(src, "none"),
             "note": "units_per_px is feet per canvas px, the sheet scale's own unit; ft_per_pdf_point = 2 x units_per_px"}
    return {"sheet": key, "doors": out, "count": len(out), "below_cutoff": got.get("withheld") or 0,
            "arcs": got.get("arcs"), "ft_per_pdf_point": scale["ft_per_pdf_point"], "scale": scale, "scale_source": src,
            "saved": False, "frame": "unrotated page fractions", "source": SOURCE}


# ── the Doors suite (the open-source canvas's doorDocs / doorReads, run here) ─────────────────────────────────────
# Owner 2026-12-01: the door schedule and the door hardware sets of spec 08 71 00 are what the open-source Doors suite
# reads free, so they are free here too (doors only: window schedules, wall-type legends, floor finishes, other trades'
# schedules and the rest of the spec books stay the Plan Indexer's). The hardware sets are read from every loaded PDF,
# the project manual included, as the open-source app reads every loaded file; nothing else of a spec book is read.
_DOOR_SUITE_V = 1


def _every_pdf(project_id: str) -> list[dict]:
    """Every loaded PDF (drawings and the project manual), current versions, in upload order, with its content hash."""
    import plan_search
    import store
    record = store.get_project(project_id) or {}
    source = _project_dir(project_id) / "source"
    out = []
    for f in plan_search.plan_files(record, source):
        if f.get("superseded_by"):
            continue
        path = source / f["name"]
        sha = f.get("sha256") or ""
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            try:
                sha = _sha(path)
            except OSError:
                continue
        out.append({"name": f["name"], "path": str(path), "sha256": sha})
    return out


def door_docs(project_id: str) -> dict:
    """The Doors suite's set-wide read: {schedule: {key, rows, box, w, h, types} | None, sets: [...], setsKey}. Read once
    per set of files (kept beside the project, keyed by the files' hashes)."""
    pdfs = _every_pdf(project_id)
    sig = hashlib.sha256(json.dumps([[f["name"], f["sha256"]] for f in pdfs]).encode()).hexdigest()[:24]
    path = _cache_dir(project_id) / f"door_docs.v{_DOOR_SUITE_V}.{sig}.json"
    with _lock(str(path)):
        got = _read(path)
        if got is not None:
            return got
        got = run("door-docs", {"files": [{"path": f["path"], "name": f["name"]} for f in pdfs]})
        got["reader"] = READER
        _write(path, got)
        return got


def door_sheet(project_id: str, sheet: str, fpp: float | None = None) -> dict:
    """One sheet's doors for the Doors suite: {doors, withheld, tone, marks, ambiguous, points, rot, w0, h0, fpp}, the
    marks matched against the door schedule's (door_docs). Unrotated page points, y down."""
    key = norm_key(sheet)
    name, _, no = key.partition("#")
    f = next((x for x in _every_pdf(project_id) if x["name"] == name), None)
    if f is None:
        raise FileNotFoundError(sheet)
    docs = door_docs(project_id)
    marks = sorted({str(r.get("mark") or "") for r in ((docs.get("schedule") or {}).get("rows") or []) if r.get("mark")})
    sig = hashlib.sha256(json.dumps([f["sha256"], no, marks, round(fpp, 9) if fpp else None]).encode()).hexdigest()[:24]
    path = _cache_dir(project_id) / f"door_sheet.v{_DOOR_SUITE_V}.{sig}.json"
    with _lock(str(path)):
        got = _read(path)
        if got is not None:
            return got
        got = run("door-sheet", {"path": f["path"], "page": int(no or 1), "marks": marks, **({"fpp": fpp} if fpp and fpp > 0 else {})})
        got.update(reader=READER, sheet=key)
        _write(path, got)
        return got
