"""Plan text served by the Plan Indexer: the page-text and page-ocr queries and the result's page blocks, in place of
the app's own PDF text readers (owner rule: nothing in the public app reads what a plan says).

Every function returns exactly what the app's reader returned (the service runs that reader on the page it indexed):
    native_words(path, page_no)               -> [{text, bbox}]  page fractions, visual frame
    sheet_words(path, page_no)                -> ([(x0, y0, x1, y1, text, block, line)], W, H)  visual-frame points
    extract_sheet_text(path, page_no, **kw)   -> sheet_image.extract_sheet_text's dict
    find_tags(path, page_no, marks, **kw)     -> sheet_image.find_tags's dict
    line_texts(path, page_no)                 -> [(line_dict, text)]  unrotated text frame
    ocr_floor_codes(path, page_no, rooms)     -> [(code, (x, y))]
    blocks(path, page_no)                     -> get_text("blocks") rows, from the result's page_blocks
    plain_text(path, page_no)                 -> get_text(): the page's block texts joined
    words(path, page_no, frame="unrotated")   -> get_text("words") rows rebuilt from native_words

``path`` is the project's source PDF (<project>/source/<name>), ``page_no`` 0-based. A page is asked once per file
version: answers are kept under <project>/index/served/. Calls go to the platform's indexer routes
(``POST /api/ka/v1/indexer/jobs/{uid}/query/{reader}``) on the job that indexed the file.

Errors are said, never answered as an empty page: PaidFeatureLocked without the Plan Indexer, PaidServiceError when
the set is not indexed yet, the job expired, or Kentucky AI cannot be reached."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from pathlib import Path

import kentucky_ai
from kentucky_ai import PaidServiceError

log = logging.getLogger("spline")

FEATURE = "plan_indexer"
QUERY_TIMEOUT_S = 90.0
# Tests set this to the indexer stand-in: f(path, page_no, reader, body) -> the reader's reply, run on the local file.
# A test's child process (bounded analysis) finds it through OTP_TEST_INDEXER_STANDIN, the path of the tests' answer
# module (tests/served_answers.py: recorded answers, or the private stand-in); the app's own runs never set it.
STANDIN = None
JOB_STANDIN = None
if os.environ.get("OTP_TEST_INDEXER_STANDIN", "").endswith(".py"):
    try:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location("_otp_test_standin", os.environ["OTP_TEST_INDEXER_STANDIN"])
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        STANDIN = _mod.answer
        JOB_STANDIN = getattr(_mod, "job_answer", None)
    except (ImportError, OSError, AttributeError):
        pass
_MEM: dict = {}
_MEM_MAX = 512
_LOCK = threading.Lock()


class NotIndexed(PaidServiceError):
    """The Plan Indexer has not indexed this page (or the set) yet."""


# A page the job did not index answers 402 page_not_indexed for every reader: said once per (job, file, page) and
# remembered for the app's run, so a takeoff's many reads of that page do not each ask the platform (2026-12: page after
# page answered 402 in rapid succession). A new job (the set indexed again) has a new uid and asks afresh.
_NOT_INDEXED: dict = {}


def _refused(r, where: str, not_indexed_key=None):
    """The error a 402 query answer stands for: NotIndexed for page_not_indexed (remembered under ``not_indexed_key``),
    else the platform's refusal (spending limit, card) as PaidFeatureLocked, held so the next pages do not ask again."""
    code = ""
    try:
        err = (r.json() or {}).get("error")
        code = str(err.get("code") or "") if isinstance(err, dict) else ""
    except (ValueError, AttributeError):
        pass
    if code in ("page_not_indexed", ""):
        error = NotIndexed(f"The Plan Indexer has not indexed {where}. Index the set again.")
        if not_indexed_key is not None:
            with _LOCK:
                if len(_NOT_INDEXED) > 4096:
                    _NOT_INDEXED.clear()
                _NOT_INDEXED[not_indexed_key] = str(error)
        return error
    kentucky_ai.forget()
    return kentucky_ai.refusal_from(FEATURE, r)


# ── the free text-layer reader (owner 2026-12-03: the Plan Indexer is the upgrade, not the gate) ─────────────────────
# Without the Plan Indexer on the account, the page-text calls are answered from the sheet's own text layer on this
# computer (free_reading.py): basic quality, same shapes. OCR stays the Plan Indexer's (scanned sheets).
FREE_READER = "free_text_layer"


def free_for(path: Path | None = None, project_id: str = "") -> bool:
    """True when the free text-layer reader answers for this project: the account has no Plan Indexer, or (outside the
    tests' recorded answers) the Plan Indexer refused, failed or was stopped on this project (os_reading.use)."""
    import plan_reading
    if not plan_reading.allowed():
        return True
    if STANDIN is not None:
        return False
    pid = project_id or (_project_dir(Path(path)).name if path is not None else "")
    if not pid:
        return False
    import time
    now = time.monotonic()
    hit = _FREE_FOR.get(pid)
    if hit is not None and now - hit[0] < _FREE_FOR_TTL_S:     # a takeoff asks once per page: the state is read once
        return hit[1]
    try:
        import plan_index
        value = bool(plan_index.free_reading_for(pid))
    except Exception:  # noqa: BLE001 - unknown state: the Plan Indexer answers as before
        value = False
    if len(_FREE_FOR) > 256:
        _FREE_FOR.clear()
    _FREE_FOR[pid] = (now, value)
    return value


_FREE_FOR: dict = {}
_FREE_FOR_TTL_S = 10.0


def reader_for(project_id: str, free: str = FREE_READER) -> str:
    """The "reader" a tool's reply names: "plan_indexer", or the free reader that answered (``free``)."""
    return free if free_for(project_id=project_id) else "plan_indexer"


def reader_fields(project_id: str, free: str = FREE_READER, note: str = "") -> dict:
    """{"reader": ..., "reader_note": ...} for a tool reply: the note (only when free) says what the Plan Indexer adds."""
    reader = reader_for(project_id, free)
    if reader == "plan_indexer":
        return {"reader": reader}
    from free_reading import INDEXER_ADDS
    return {"reader": reader, "reader_note": (note + " " if note else "") + INDEXER_ADDS}


def of_page(page) -> tuple[Path, int]:
    """(source path, 0-based page number) of an open pdfdoc page."""
    source = getattr(page.parent, "source", None)
    if not isinstance(source, (str, Path)):
        raise PaidServiceError("this page was opened from bytes: it has no project source to read through the Plan "
                               "Indexer")
    return Path(source), int(page.number)


def sheet_id(path: Path, page_no: int) -> str:
    name = Path(path).name
    return name if page_no == 0 else f"{name}#{page_no + 1}"


def _project_dir(path: Path) -> Path:
    return Path(path).parent.parent


def _sha(path: Path) -> str:
    """The source file's content hash, as the project lists it (else hashed once per file version)."""
    path = Path(path)
    try:
        rows = json.loads((_project_dir(path) / "project.json").read_text()).get("source_files") or []
        for r in rows:
            if isinstance(r, dict) and Path(str(r.get("name") or "")).name == path.name and r.get("sha256"):
                return str(r["sha256"])
    except (OSError, ValueError, AttributeError):
        pass
    st = path.stat()
    key = ("sha", str(path), st.st_size, st.st_mtime_ns)
    if key not in _MEM:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        _MEM[key] = h.hexdigest()
    return _MEM[key]


def _job(project_dir: Path, sha: str) -> str:
    import plan_indexer_client as pic
    led = pic.ledger(project_dir)
    spec = (led.get("files") or {}).get(sha) or {}
    if spec.get("specs_published") and spec.get("specs_uid"):
        return str(spec["specs_uid"])
    ready = [v for v in (led.get("sets") or {}).values() if v.get("state") == "ready" and v.get("uid")]
    if not ready:
        if any(v.get("state") == "expired" for v in (led.get("sets") or {}).values()):
            raise NotIndexed("The Plan Indexer's copy of this plan set expired. Index the set again to read its text.")
        raise NotIndexed("This plan set is not indexed yet. The Plan Indexer reads it first; try again when the index "
                         "is ready.")
    import plan_indexer_client as pic
    if ready[-1]["uid"] == pic.SAMPLE_UID:
        raise NotIndexed("The sample project reads only what its saved index holds. Upload your own plans to read more "
                         "from them.")
    return str(ready[-1]["uid"])


def _cache_path(project_dir: Path, sha: str, page_no: int, reader: str, body: dict) -> Path:
    digest = hashlib.sha256(json.dumps([reader, body], sort_keys=True, default=str).encode()).hexdigest()[:24]
    return project_dir / "index" / "served" / sha / f"p{page_no + 1}" / f"{reader}.{digest}.json"


def query_job(project_dir: Path, reader: str, body: dict | None = None, *, timeout_s: float | None = None,
              tables: dict | None = None):
    """A job-wide query (no page: ``query-table`` reads every stored table of the set's latest index). ``tables`` is
    only for the tests' recorded answers (JOB_STANDIN); the Plan Indexer reads its own stored copy."""
    project_dir, body = Path(project_dir), dict(body or {})
    if JOB_STANDIN is not None:
        return JOB_STANDIN(project_dir, reader, body, tables)
    kentucky_ai.require(FEATURE)
    uid = _job(project_dir, "")
    digest = hashlib.sha256(json.dumps([reader, body], sort_keys=True, default=str).encode()).hexdigest()[:24]
    cache = project_dir / "index" / "served" / "job" / uid / f"{reader}.{digest}.json"
    with _LOCK:
        if str(cache) in _MEM:
            return _MEM[str(cache)]
    try:
        got = json.loads(cache.read_text())
    except (OSError, ValueError):
        got = None
    if got is None:
        try:
            r = kentucky_ai.call(FEATURE, "POST", f"/v1/indexer/jobs/{uid}/query/{reader}", json_body=body,
                                 timeout=timeout_s or QUERY_TIMEOUT_S, passthrough=(402,))
        except PaidServiceError as error:
            raise PaidServiceError(f"Kentucky AI could not be reached to read the plan set: {error}") from error
        import plan_indexer_client as pic
        if r.status_code in pic.GONE:
            pic.mark_gone(project_dir, uid)
            raise NotIndexed("The Plan Indexer's copy of this plan set expired. Index the set again to read its text.")
        if r.status_code == 402:
            raise _refused(r, "this plan set")
        if r.status_code == 409:
            raise NotIndexed("The Plan Indexer has not finished indexing this plan set. Try again when it is ready.")
        if r.status_code != 200:
            detail = ""
            try:
                detail = str((r.json() or {}).get("detail") or "")[:200]
            except ValueError:
                pass
            raise PaidServiceError(f"The Plan Indexer answered {r.status_code} to {reader}" + (f": {detail}" if detail else ""))
        got = r.json()
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_name(f".{cache.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(got))
            os.replace(tmp, cache)
        except OSError:
            pass
    with _LOCK:
        if len(_MEM) > _MEM_MAX:
            _MEM.clear()
        _MEM[str(cache)] = got
    return got


def query(path: Path, page_no: int, reader: str, body: dict | None = None, *, timeout_s: float | None = None):
    """One page query. ``body`` holds the reader's own fields; the page identity is added here."""
    path, body = Path(path), dict(body or {})
    if STANDIN is not None:
        return STANDIN(path, page_no, reader, body)
    project_dir = _project_dir(path)
    sha = _sha(path)
    cache = _cache_path(project_dir, sha, page_no, reader, body)
    with _LOCK:
        if str(cache) in _MEM:
            return _MEM[str(cache)]
    try:
        got = json.loads(cache.read_text())
    except (OSError, ValueError):
        got = None
    if got is None:
        kentucky_ai.require(FEATURE)
        uid = _job(project_dir, sha)
        said = _NOT_INDEXED.get((uid, sha, page_no))
        if said is not None:
            raise NotIndexed(said)
        import document_split
        payload = {"sha256": document_split.indexer_sha(_project_dir(path), sha), "page": page_no + 1, "sheet_id": sheet_id(path, page_no), **body}
        try:
            r = kentucky_ai.call(FEATURE, "POST", f"/v1/indexer/jobs/{uid}/query/{reader}", json_body=payload,
                                 timeout=timeout_s or QUERY_TIMEOUT_S, passthrough=(402,))
        except PaidServiceError as error:
            raise PaidServiceError(f"Kentucky AI could not be reached to read {sheet_id(path, page_no)}: {error}") \
                from error
        import plan_indexer_client as pic
        if r.status_code in pic.GONE:
            pic.mark_gone(project_dir, uid)
            raise NotIndexed("The Plan Indexer's copy of this plan set expired. Index the set again to read its text.")
        if r.status_code == 402:
            raise _refused(r, sheet_id(path, page_no), (uid, sha, page_no))
        if r.status_code != 200:
            detail = ""
            try:
                detail = str((r.json() or {}).get("detail") or "")[:200]
            except ValueError:
                pass
            raise PaidServiceError(f"The Plan Indexer answered {r.status_code} reading {sheet_id(path, page_no)}"
                                   + (f": {detail}" if detail else ""))
        got = r.json()
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_name(f".{cache.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(got))
            os.replace(tmp, cache)
        except OSError:
            pass
    with _LOCK:
        if len(_MEM) > _MEM_MAX:
            _MEM.clear()
        _MEM[str(cache)] = got
    return got


def page_text(path: Path, page_no: int, calls: list[dict], *, timeout_s: float | None = None) -> list:
    """Up to 32 page-text calls on one page: [{fn, ...kwargs}] -> each fn's value."""
    if free_for(path):
        return [_free_call(path, page_no, dict(c)) for c in calls]
    out = []
    for i in range(0, len(calls), 32):
        reply = query(path, page_no, "page-text", {"calls": calls[i:i + 32]}, timeout_s=timeout_s)
        out += list((reply or {}).get("results") or [])
    return out


def _free_call(path: Path, page_no: int, call: dict):
    import free_reading as free_text
    fn = call.pop("fn")
    if fn == "ocr_page_text":
        return ""                       # no OCR without the Plan Indexer: a scanned sheet reads as no words
    if fn == "ocr_spans":
        return []
    try:
        return free_text.call(path, page_no, fn, **call)
    except LookupError:
        kentucky_ai.require(FEATURE)    # a read only the Plan Indexer has (its door-swing reader): paid, as before
        raise


def _one(path: Path, page_no: int, fn: str, *, timeout_s: float | None = None, **kw):
    return page_text(path, page_no, [{"fn": fn, **kw}], timeout_s=timeout_s)[0]


# ── the readers ──────────────────────────────────────────────────────────────

def native_words(path: Path, page_no: int) -> list:
    return [dict(w) for w in _one(path, page_no, "native_words") or []]


def sheet_words(path: Path, page_no: int) -> tuple[list, float, float]:
    words, W, H = _one(path, page_no, "sheet_words")
    return [tuple(w) for w in words], float(W), float(H)


def extract_sheet_text(path: Path, page_no: int, **kw) -> dict:
    if kw.get("crop") is not None:
        kw["crop"] = list(kw["crop"])
    return _one(path, page_no, "extract_sheet_text", **{k: v for k, v in kw.items() if v is not None})


def find_tags(path: Path, page_no: int, marks: list, max_line_words: int = 3, linework: bool = True) -> dict:
    got = _one(path, page_no, "find_tags", marks=[str(m) for m in marks], max_line_words=max_line_words,
               linework=linework)
    # the reply is keyed by each mark as text: map back to the caller's own mark objects
    by_text = {str(m): m for m in marks}
    got["marks"] = {by_text.get(k, k): v for k, v in (got.get("marks") or {}).items()}
    got["in_notes"] = {by_text.get(k, k): v for k, v in (got.get("in_notes") or {}).items()}
    return got


def search_sheet_text(path: Path, page_no: int, q: str, limit: int = 200) -> dict:
    return _one(path, page_no, "search_sheet_text", q=str(q), limit=int(limit))


def line_texts(path: Path, page_no: int) -> list:
    return [(ln, t) for ln, t in _one(path, page_no, "line_texts") or []]


def ocr_floor_codes(path: Path, page_no: int, rooms: list) -> list:
    if free_for(path):
        return []                       # OCR is the Plan Indexer's: the free reader reads the text layer only
    reply = query(path, page_no, "page-ocr", {"rooms": rooms})
    return [(str(c), tuple(p)) for c, p in (reply or {}).get("codes") or []]


def blocks(path: Path, page_no: int) -> list:
    """The page's get_text("blocks") rows, from the result's page_blocks (fetched from the job when not stored)."""
    if free_for(path):
        import free_reading as free_text
        return free_text.blocks(path, page_no)
    pages = _result_blocks(Path(path))
    if page_no >= len(pages):
        return []
    return [tuple(b) for b in pages[page_no]]


def plain_text(path: Path, page_no: int) -> str:
    """get_text(): every block's text in order (each block's text ends with its newline)."""
    return "".join(str(b[4]) for b in blocks(path, page_no) if len(b) > 4 and (len(b) < 7 or b[6] == 0))


def lines_text(path: Path, page_no: int) -> str:
    """The page's text lines joined by newlines (extract_sheet_text): any billed page, specification books included,
    where the result keeps no page blocks."""
    got = extract_sheet_text(path, page_no, max_lines=800)
    return "\n".join(str(ln.get("text") or "") for ln in got.get("lines") or [])


PAGE_FETCH_WORKERS = 8


def page_texts(path: Path) -> list[str]:
    """Every page's text as doc_locate keeps it (whitespace collapsed, upper case): the result's drawings.page_text,
    stored in doc_locate's cache (fetched from the job when not stored). A specification book, which the result keeps
    no page text for, is read through extract_sheet_text."""
    import re
    path = Path(path)
    if free_for(path):
        import free_reading as free_text
        return free_text.page_texts(path)
    if STANDIN is not None:
        return STANDIN(path, 0, "page_text", {})
    from modules.estimator_guide import doc_locate
    cache = doc_locate._texts_cache(path)
    try:
        return json.loads(cache.read_text())
    except (OSError, ValueError):
        pass
    import plan_indexer_client as pic
    kentucky_ai.require(FEATURE)
    pic.fetch_result(_project_dir(path), _job(_project_dir(path), _sha(path)))
    try:
        return json.loads(cache.read_text())
    except (OSError, ValueError):
        pass
    import pdfdoc
    with pdfdoc.open_pdf(path) as doc:
        n = doc.page_count
    # one query a page: asked several at a time (a 597-page book one by one took about 17 minutes; platform e2e O1)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=PAGE_FETCH_WORKERS, thread_name_prefix="served-pages") as pool:
        texts = [re.sub(r"\s+", " ", t).upper() for t in pool.map(lambda p: lines_text(path, p), range(n))]
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(texts))
    except OSError:
        pass
    return texts


def page_count(path: Path) -> int:
    if free_for(path):
        import free_reading as free_text
        return free_text.page_count(path)
    return len(_result_blocks(Path(path)))


def words(path: Path, page=None, page_no: int | None = None) -> list:
    """get_text("words") rows (x0, y0, x1, y1, text, block, line, word) rebuilt from native_words: boxes scaled to the
    visual page and, given the open ``page``, derotated into the text frame get_text("words") uses. Block and line
    numbers are not served (0, 0); the word number is its order."""
    import pdfdoc
    if page is not None:
        page_no = page.number
        W, H = float(page.rect.width), float(page.rect.height)
        back = page.derotation_matrix if page.rotation else None
    else:
        W, H = _visual_size(path, page_no)
        back = None
    out = []
    for i, w in enumerate(native_words(path, page_no)):
        x0, y0, x1, y1 = w["bbox"]
        r = pdfdoc.Rect(x0 * W, y0 * H, x1 * W, y1 * H)
        if back is not None:
            r = (r * back).normalize()
        out.append((r.x0, r.y0, r.x1, r.y1, str(w["text"]), 0, 0, i))
    return out


def _visual_size(path: Path, page_no: int) -> tuple[float, float]:
    import pdfdoc
    with pdfdoc.open_pdf(path) as doc:
        page = doc[page_no]
        return float(page.rect.width), float(page.rect.height)


def _result_blocks(path: Path) -> list:
    if free_for(path):
        import free_reading as free_text
        return free_text.all_blocks(path)
    if STANDIN is not None:
        return STANDIN(path, 0, "page_blocks", {})
    import sheet_image
    cache = sheet_image._blocks_file(path)
    try:
        return json.loads(cache.read_text())
    except (OSError, ValueError):
        pass
    import plan_indexer_client as pic
    project_dir = _project_dir(path)
    kentucky_ai.require(FEATURE)
    uid = _job(project_dir, _sha(path))
    pic.fetch_result(project_dir, uid)
    try:
        return json.loads(cache.read_text())
    except (OSError, ValueError):
        raise NotIndexed(f"The Plan Indexer has no text blocks for {path.name}. Index the set again.") from None


# ── OCR of stroke lettering, door swings (the app's own functions, run by the service) ─────────────────────

OCR_TIMEOUT_S = 240.0       # a large sheet's six tiles take about a minute on the service


def ocr_page_text(path: Path, page_no: int) -> str:
    """linear_networks' page OCR: every word RapidOCR reads on the page, tile by tile, joined by newlines."""
    return str(_one(path, page_no, "ocr_page_text", timeout_s=OCR_TIMEOUT_S) or "")


def ocr_spans(path: Path, page_no: int, box_norm) -> list[dict]:
    """electrical_symbols' region OCR: [{text, x0, y0, x1, y1}] in canvas px, confidence 0.5 and up."""
    box = [float(v) for v in box_norm]
    return [dict(w) for w in _one(path, page_no, "ocr_spans", box_norm=box, timeout_s=OCR_TIMEOUT_S) or []]


def door_swings_swings(path: Path, page_no: int, fpp: float) -> list[dict]:
    """door_swings.swings(page, fpp): every swing, points in unrotated page space as the function returns them."""
    return [dict(sw) for sw in _one(path, page_no, "door_swings_swings", fpp=float(fpp)) or []]


def door_swings_doors(path: Path, page_no: int, fpp: float, lines: list | None = None) -> list[dict]:
    """door_swings.doors(page, fpp[, words]): ``lines`` given, the page's words with those lines ({text, bbox}) as the
    doors-windows takeoff passes them (_page_words); none, no words (the hand read)."""
    call: dict = {"fpp": float(fpp)}
    if lines is not None:
        call.update(with_words=True, lines=[{"text": str(ln.get("text") or ""), "bbox": [float(v) for v in ln.get("bbox") or ()]}
                                            for ln in lines])
    return [dict(d) for d in _one(path, page_no, "door_swings_doors", **call) or []]


# ── the placed readers' pages (doors, walls) ─────────────────────────────────

PLACED = {"doors": "door_reader", "walls": "wall_reader"}


def _placed_pages(project_dir: Path, sha: str, part: str) -> dict | None:
    """The result's drawings.<part>[sha] read as plan_indexer_client.store_result keeps it
    (index/<reader>/<sha>.v<N>.json, the newest version): {1-based page: read}, or None when the result holds none
    (the service reads doors and walls only on files with a floor-plan sheet)."""
    import re
    best = None
    for p in (Path(project_dir) / "index" / PLACED[part]).glob(f"{sha}.v*.json"):
        m = re.fullmatch(re.escape(sha) + r"\.v(\d+)\.json", p.name)
        if m and (best is None or int(m.group(1)) > best[0]):
            best = (int(m.group(1)), p)
    if best is None:
        return None
    try:
        doc = json.loads(best[1].read_text())
        return {int(k): v for k, v in (doc.get("pages") or {}).items()}
    except (OSError, ValueError, AttributeError):
        return None


def placed(path: Path, page_no: int, part: str, fpp: float | None = None) -> dict | None:
    """One page of the Plan Indexer's placed read of ``part`` ("doors" or "walls"), positions in page fractions of the
    visual page: walls {runs: [{p_norm, q_norm, thickness_in, openings, ...}], fpp, page_pt}, doors {doors: [{kind,
    leaves: [{hinge_norm, ends_norm, tip_norm}]}], fpp, page_pt}. None when the page was not read (skipped for size, no
    scale, not a floor plan). The set's result is fetched once when it is not stored; a set not indexed raises NotIndexed.
    ``fpp`` is the caller's scale, for the tests' stand-in only (the service reads at its own)."""
    path = Path(path)
    if part not in PLACED:
        raise ValueError(part)
    if free_for(path):                          # the placed doors and walls are the Plan Indexer's read: none free
        raise kentucky_ai.PaidFeatureLocked(FEATURE, signed_in=kentucky_ai.signed_in_now())
    if STANDIN is not None:
        return STANDIN(path, page_no, f"placed_{part}", {"fpp": fpp})
    kentucky_ai.require(FEATURE)
    project_dir, sha = _project_dir(path), _sha(path)
    pages = _placed_pages(project_dir, sha, part)
    if pages is None:
        import plan_indexer_client as pic
        pic.fetch_result(project_dir, _job(project_dir, sha))
        pages = _placed_pages(project_dir, sha, part)
    if pages is None:                           # indexed, and no floor-plan sheet in this file: nothing read
        return None
    read = pages.get(int(page_no) + 1)          # the result's page keys are 1-based ("1".."N")
    if not isinstance(read, dict) or read.get("skipped") or read.get("failed"):
        return None                             # not read (not a plan sheet, out of budget), skipped or failed
    return read
