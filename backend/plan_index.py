"""The plan-set index — every page of every discipline read once, when plans arrive.

Plans used to be stored at upload and read later, piecemeal: the set-wide
search re-walked every page on every query (and stopped at its time budget on a
large or SHX-heavy set), sheet numbers were read the first time a search or an
addendum needed them, and schedules came only from the priced AI parse.

Now an upload starts one background pass over the whole set (no page cap, no
size cap, no trade filter — every sheet of every discipline):

- per source file, keyed by its content hash: every page's text layer plus the
  labels AutoCAD drew as linework, in the canvas's frame; the printed lines
  those make (what search matches against, so a phrase split across text runs
  is still found); the sheet number (the canvas's reader); the drawn scale
  note; whether the page has text at all (a scan is named, never skipped
  silently). The Plan Indexer reads them (its result is stored here: plan_indexer_client.store_result) with
  pdf.js and the frontend's own readers, so the server and the canvas read a sheet the same way.
- per project, over the whole set: the sheet graph — schedules as logical
  tables, rooms, drawn tags, detail callouts, revision markers — and the
  project record. These are the Plan Indexer, a paid Kentucky AI feature
  (plan_indexer_client.py): the set is sent once with the signed-in account's
  token and the answer is stored in ``<project>/index/``.

There is no free indexing (owner rule): the whole pass, page reading included, runs only for an account with the
Plan Indexer (plan_reading.py). Without it nothing reads the plans, the summary says ``locked`` with each page
listed by file name and page number, and every reading feature shows "Add Plan Indexer".

Storage is the project's folder (``<project>/index/``); a deleted page index is
rebuilt from the plans — it is a pure function of the bytes.

A host without Node or the frontend packages (a bare self-host, CI's backend
job) reports ``unavailable`` and every reader falls back to what it did before.
"""
from __future__ import annotations

import gzip
import platform_compat
from platform_compat import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import index_cache
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import store

log = logging.getLogger("spline.plan_index")

INDEX_VERSION = 1
_ROOT = Path(__file__).resolve().parent.parent
_SHA_RE = re.compile(r"[0-9a-f]{16,64}")

# Postgres native reads: one pass per project, two projects per process.
# File storage uses the durable workspace queue below. Uploads do not wait.
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="plan-index")
_RUNNING: set[str] = set()
_AGAIN: set[str] = set()
_GUARD = threading.Lock()
_PROJECT_LOCKS: dict[str, threading.Lock] = {}

# Stall watch (live 2026-10-19, Set G: the index stood at "32 of 32 schedule pages checked" twice with
# nothing logged and 0 CPU). Every step of a build marks itself; a build that marks nothing for STALL_DUMP_S
# logs the step it is in and the stack of every thread, so the log names the line it waits on.
STALL_DUMP_S = float(os.environ.get("OTP_INDEX_STALL_DUMP_S", "45"))
TITLES_TIMEOUT_S = float(os.environ.get("OTP_INDEX_TITLES_TIMEOUT_S", "90"))
_STEPS: dict[int, tuple[str, str, float]] = {}   # build thread id → (project, step, since)
_STEPS_LOCK = threading.Lock()
_WATCH: list[threading.Thread] = []


def _thread_stacks() -> str:
    import sys
    import traceback
    names = {t.ident: t.name for t in threading.enumerate()}
    out = []
    for ident, frame in sys._current_frames().items():
        out.append(f"--- thread {names.get(ident, ident)} ---\n" + "".join(traceback.format_stack(frame, limit=25)))
    return "\n".join(out)


def _watch_loop():
    dumped: set[tuple[int, float]] = set()
    while True:
        time.sleep(5)
        now = time.monotonic()
        with _STEPS_LOCK:
            steps = dict(_STEPS)
        for ident, (project, step, since) in steps.items():
            if now - since >= STALL_DUMP_S and (ident, since) not in dumped:
                dumped.add((ident, since))
                log.warning("plan index STALL: %s has been in step %r for %.0f s; every thread's stack follows\n%s",
                            project, step, now - since, _thread_stacks())


def _step(project_id: str, step: str) -> None:
    """Marks (and logs) the step this build thread is in, for the stall watch. Each step is a safe point to stop at when
    the process is ending (shutdown.check)."""
    import shutdown
    shutdown.check()
    with _STEPS_LOCK:
        _STEPS[threading.get_ident()] = (project_id, step, time.monotonic())
        if not _WATCH:
            t = threading.Thread(target=_watch_loop, name="plan-index-stall-watch", daemon=True)
            t.start()
            _WATCH.append(t)
    log.warning("plan index: %s — %s", project_id, step)


def _step_alive(ident: int, project_id: str, step: str) -> None:
    """Quietly restarts build thread `ident`'s stall clock (progress may arrive on a reader pool thread):
    a long step that is still reporting progress is not stalled."""
    with _STEPS_LOCK:
        if ident in _STEPS:
            _STEPS[ident] = (project_id, step, time.monotonic())


def _step_done() -> None:
    with _STEPS_LOCK:
        _STEPS.pop(threading.get_ident(), None)




_PREWARMING: set[str] = set()
_PREWARM_GUARD = threading.Lock()


def _start_prewarm(project_id: str, project_dir: Path, files: list[dict]) -> None:
    """Each sheet's linework (geometry, free: legends' swatches, room outlines, the floor takeoff), read at low priority
    once the set is indexed. One prewarm per project at a time: each one runs its own pool of worker processes, and a
    pass started while one runs skips it (flooring trade check 2026-11-21: passes retried every few seconds on a
    rate-limited Plan Indexer each started another, 98 workers in 26 s, and the app was killed for memory)."""
    with _PREWARM_GUARD:
        if project_id in _PREWARMING:
            return
        _PREWARMING.add(project_id)

    def run():
        try:
            _prewarm(project_id, project_dir, files)
        finally:
            with _PREWARM_GUARD:
                _PREWARMING.discard(project_id)

    threading.Thread(target=run, name=f"prewarm-{project_id[:40]}", daemon=True).start()


_PREWARMING: set[str] = set()


def _prewarm(project_id: str, project_dir: Path, files: list[dict]) -> None:
    import electrical_cache
    import page_workers
    import pdfdoc
    t0 = time.monotonic()
    keys = []
    for f in files:
        try:
            with pdfdoc.open_pdf(project_dir / "source" / f["name"]) as doc:
                keys += [sheet_key(f["name"], n) for n in range(1, doc.page_count + 1)]
        except Exception:   # noqa: BLE001 — a prewarm only saves time; the step that needs it reads it then
            log.warning("plan index: %s prewarm of %s failed", project_id, f["name"], exc_info=True)
    try:
        electrical_cache.prewarm(project_dir / "source", keys, page_workers.count(len(keys), share=0.5))
    except Exception:   # noqa: BLE001
        log.warning("plan index: %s ink prewarm failed", project_id, exc_info=True)
    log.warning("plan index: %s prewarmed %d sheet(s) in %.0f s", project_id, len(keys), time.monotonic() - t0)



_PAGES_CACHE: dict[tuple, list] = {}
_PAGES_CACHE_MAX = 12
_PAGES_CACHE_MAX_PAGES = 3000   # parsed pages are ~0.4 MB each on a text-heavy set: bound by pages, not files


def node_bin() -> str:
    return platform_compat.node_bin()   # OTP_NODE, PATH, Homebrew


def available() -> bool:
    """Indexing is the Plan Indexer's (plan_indexer_client): nothing local is needed to ask it."""
    return True


def _index_dir(project_dir: Path) -> Path:
    return project_dir / "index"


_IMPORT = re.compile(r"""(?:import|export)\s[^'"]*?from\s*['"]([^'"]+)['"]|import\s*\(\s*['"]([^'"]+)['"]\s*\)"""
                     r"""|import\s+['"]([^'"]+)['"]|require\(\s*['"]([^'"]+)['"]\s*\)""")


def _reader_library_files(root: Path) -> list[Path]:
    """frontend/src/lib files reachable through relative imports from the index reader (mcp/scripts/plan_index.mjs and
    mcp/src). Unresolvable or non-relative imports are skipped; any failure falls back to every library file."""
    library_root = (root / "frontend/src/lib").resolve()
    every = sorted(p for p in library_root.rglob("*") if p.is_file() and p.suffix in {".js", ".ts", ".mjs", ".json"})
    try:
        stack = [*sorted((root / "mcp/src").glob("*.mjs")), *sorted((root / "mcp/src").glob("*.ts"))]
        seen: set = set()
        while stack:
            f = stack.pop().resolve()
            if f in seen or not f.is_file():
                continue
            seen.add(f)
            if f.suffix == ".json":
                continue
            for m in _IMPORT.finditer(f.read_text(errors="ignore")):
                spec = next(g for g in m.groups() if g)
                if not spec.startswith("."):
                    continue
                p = (f.parent / spec).resolve()
                for cand in (p, *(p.with_suffix(s) for s in (".js", ".mjs", ".ts", ".json")), p / "index.js", p / "index.mjs"):
                    if cand.is_file():
                        stack.append(cand)
                        break
        reached = sorted(p for p in seen if library_root in p.parents)
        return reached or every
    except Exception:   # noqa: BLE001 - a missing reader tree hashes everything rather than serving stale reads
        return every


@lru_cache(maxsize=1)
def _reading_suffix() -> str:
    """Off keeps historical cache names; a mode/source change cannot serve stale reads."""
    from reading.settings import SETTINGS
    if all(mode == "off" for mode in SETTINGS.modes.values()) and os.environ.get("OTP_READ_ODL", "off") == "off":
        return ""
    digest = hashlib.sha256(json.dumps(dict(SETTINGS.modes), sort_keys=True).encode())
    digest.update(os.environ.get("OTP_READ_ODL", SETTINGS.modes["vectorgrid"]).encode())
    digest.update(SETTINGS.python.encode())
    template_path = Path(SETTINGS.ink_templates)
    digest.update(str(template_path).encode())
    digest.update(template_path.read_bytes() if template_path.is_file() else b"missing")
    reading_root = Path(__file__).parent / "reading"
    # API-only evidence/tool schemas do not change extracted page observations.
    # source_links/legend_entries run after extraction and have a separate graph
    # fingerprint below; their changes should reuse the existing word cache.
    api_only = {"evidence.py", "legend_entries.py", "tool_specs.py", "source_links.py"}
    for path in sorted(reading_root.rglob("*")):
        if path.relative_to(reading_root).as_posix() not in api_only and path.is_file() and path.suffix in {".py", ".json", ".cs", ".csproj"} and not any(
                part in {"bin", "obj", "publish", "__pycache__"} for part in path.relative_to(reading_root).parts):
            digest.update(str(path.relative_to(reading_root)).encode())
            digest.update(path.read_bytes())
    root = Path(__file__).parent.parent
    library_root = root / "frontend/src/lib"
    # Only the library files the reader actually imports (owner 2026-10-18: fast and inexpensive). Hashing every
    # frontend/src/lib file made each canvas-only change (#450 touched 20+) re-read every page of every project after
    # the deploy, and runs in that window saw "34 source read(s) failed".
    for path in _reader_library_files(root):
        digest.update(str(path.relative_to(library_root)).encode())
        digest.update(path.read_bytes())
    digest.update(b"served")          # the page reader is the Plan Indexer's (its service), not code in this app
    for path in sorted((root / "mcp/src").glob("*")):
        if path.suffix in {".mjs", ".ts"}:
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    digest.update((root / "mcp/package-lock.json").read_bytes())
    return ".reading-" + digest.hexdigest()[:16]


def _cad_import(record: dict, name: str):
    """The DWG conversion report of an uploaded drawing file: its pages carry this project's conversion, never recalled."""
    entry = next((item for item in record.get("source_files", []) if isinstance(item, dict) and item.get("name") == name), {})
    return entry.get("cad", {}).get("dwg")


def _pages_path(project_dir: Path, sha: str) -> Path:
    return _index_dir(project_dir) / "pages" / f"{sha}.v{INDEX_VERSION}{_reading_suffix()}.json.gz"


def _err_path(project_dir: Path, sha: str) -> Path:
    """A file the reader could not open (corrupt, encrypted): recorded once per
    content hash, so it is reported — and not retried on every status call."""
    return _index_dir(project_dir) / "pages" / f"{sha}.v{INDEX_VERSION}{_reading_suffix()}.error.json"


def file_error(project_dir: Path, sha: str) -> str:
    doc = _read_json(_err_path(project_dir, sha)) if sha else None
    return (doc or {}).get("error") or ""


def _graph_path(project_dir: Path) -> Path:
    """The sheet graph the Plan Indexer returned for this set (plan_indexer_client.py writes it)."""
    return _index_dir(project_dir) / f"graph.v{INDEX_VERSION}.plan-indexer.json.gz"


def _state_path(project_dir: Path) -> Path:
    return _index_dir(project_dir) / "state.json"


class ProjectGone(Exception):
    """The project was deleted while a pass was running."""


def _project_exists(project_dir: Path) -> bool:
    """The project's record exists. In postgres mode the record lives in the database and
    project.json is never written, so a pass for a real project must not read as "gone"."""
    if (project_dir / "project.json").exists():
        return True
    from collab.config import mode
    return mode() == "postgres" and project_dir.parent == store.PROJECTS_DIR and store.get_project(project_dir.name) is not None


def _project_root(path: Path) -> Path:
    """The project folder an index file lives under (<project>/index/...)."""
    for parent in path.parents:
        if parent.name == "index":
            return parent.parent
    return path.parent


def _write_atomic(path: Path, data: bytes) -> None:
    # never re-create a deleted project's folder: a pass still running when the
    # project is deleted would otherwise leave its index (plan text) behind
    if not _project_exists(_project_root(path)):
        raise ProjectGone(str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _read_json(path: Path, gz: bool = False):
    try:
        raw = path.read_bytes()
        return json.loads(gzip.decompress(raw) if gz else raw)
    except (OSError, ValueError, EOFError):
        return None


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def plan_files(project_dir: Path, record: dict) -> list[dict]:
    """The PDFs the canvas lists as sheets (plan_search.plan_files), each with a
    content hash (an old record without one is hashed from the file)."""
    import plan_search
    from specifications.roles import describe
    sources = {row.get("name"): row for row in record.get("source_files", []) if isinstance(row, dict)}
    out = []
    for f in plan_search.plan_files(record, project_dir / "source"):
        # Classification, never discipline or filename, chooses the reader lane.
        # A human drawing classification overrides an older filename hint.
        if describe(sources.get(f["name"], {}))["role"] == "specification":
            continue
        sha = f.get("sha256") or ""
        if not _SHA_RE.fullmatch(sha):
            try:
                sha = _file_sha(project_dir / "source" / f["name"])
            except OSError:
                continue
        out.append({**f, "sha256": sha})
    return out


def plan_pdf_names(project_dir: Path) -> set[str]:
    """Names of the job's drawing PDFs, spec books left out (an empty set when the record is unknown: callers then read
    every PDF). A tag scan over every page of every PDF read an 826-page spec book too (mo004 2026-10-18: 6-8 minutes a
    trade, and a door tag "found" on spec page 815)."""
    project_dir = Path(project_dir)
    try:
        record = store.get_project(project_dir.name) if project_dir.parent == store.PROJECTS_DIR else None
        return {f["name"] for f in plan_files(project_dir, record or {})} if record else set()
    except Exception:   # noqa: BLE001 - unknown: every PDF is read, as before
        log.warning("plan files unavailable for %s", project_dir, exc_info=True)
        return set()


def sheet_key(name: str, page: int) -> str:
    return name if page == 1 else f"{name}#{page}"


# ── reading ─────────────────────────────────────────────────────────────────

def pages_for(project_dir: Path, sha: str) -> list | None:
    """The indexed pages of one file (None = not indexed yet): text, sheet numbers, scales, labels. Reading them is the
    Plan Indexer (plan_reading.py): without it this raises kentucky_ai.PaidFeatureLocked, never an empty answer."""
    import plan_reading
    plan_reading.require()
    return _pages_for(project_dir, sha)


def _pages_for(project_dir: Path, sha: str) -> list | None:
    """The indexed pages of one file (None = not indexed yet), ungated: the index's own bookkeeping. Cached in memory
    by file name + size + mtime: a search reads them on every query."""
    if not sha or not _SHA_RE.fullmatch(sha):
        return None
    p = _pages_path(project_dir, sha)
    try:
        st = p.stat()
    except OSError:
        return None
    # By the pages file's name (plan hash, index version, reading mode), size and mtime, not its folder: a
    # copied project (each sandbox visitor gets a copy of the demo, mtimes preserved) shares one parsed copy
    # instead of ~23 MB each.
    key = (p.name, st.st_size, st.st_mtime_ns)
    hit = _PAGES_CACHE.get(key)
    if hit is not None:
        return hit
    doc = _read_json(p, gz=True)
    pages = (doc or {}).get("pages")
    if pages is None:
        return None
    # evict the oldest until this file fits (one file bigger than the cap is still kept alone)
    while _PAGES_CACHE and (len(_PAGES_CACHE) >= _PAGES_CACHE_MAX
                            or sum(len(v) for v in _PAGES_CACHE.values()) + len(pages) > _PAGES_CACHE_MAX_PAGES):
        _PAGES_CACHE.pop(next(iter(_PAGES_CACHE)))
    _PAGES_CACHE[key] = pages
    return pages


def sheet_numbers(project_dir: Path, sha: str) -> dict[int, str]:
    """page → sheet number from the index (the canvas's reader), where read."""
    return {int(p["page"]): p["sheet_no"] for p in (pages_for(project_dir, sha) or []) if p.get("sheet_no")}


_GRAPH_CACHE: dict = {}
GRAPH_CACHE_MAX = 8


def graph(project_dir: Path) -> dict | None:
    """The project's sheet graph (schedules, rooms, tags, callouts, revisions): the Plan Indexer. Without it this raises
    kentucky_ai.PaidFeatureLocked."""
    import plan_reading
    plan_reading.require()
    return _graph(project_dir)


def _graph(project_dir: Path) -> dict | None:
    """Ungated: the project's stored sheet graph, read once per file version: a chat turn asks for it 10-20 times (room numbers,
    schedule rows, ceiling text, panel text, mark-to-trade), 0.12 s of gzip JSON each (held-out set 37: 1-5 s before the
    first model round, against 0.5-1.3 s on the live release). Callers read it; none may change it."""
    path = _graph_path(project_dir)
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key in _GRAPH_CACHE:
        return _GRAPH_CACHE[key]
    doc = _read_json(path, gz=True)
    result = (doc or {}).get("graph")
    if len(_GRAPH_CACHE) >= GRAPH_CACHE_MAX:
        _GRAPH_CACHE.pop(next(iter(_GRAPH_CACHE)))
    _GRAPH_CACHE[key] = result
    return result


def state(project_dir: Path) -> dict:
    return _read_json(_state_path(project_dir)) or {}


# ── building ────────────────────────────────────────────────────────────────

_PAGE_READERS = ("OTP_READ_VECTORGRID", "OTP_READ_OCR", "OTP_READ_INK", "OTP_READ_VISIBLE", "OTP_READ_ODL")




_PROGRESS_PHASES = frozenset({"file", "visible", "page_start", "native_text", "ink_done",
    "base_done", "grid_queued", "grid_done", "grid_failed", "file_done", "graph_start",
    "graph_loaded", "graph_sheet", "graph_built", "graph_vector", "graph_notes", "graph_done", "odl_start", "odl_done", "odl_batch"})






def _cgroup_limits() -> "tuple[float, float]":
    """(vCPUs, memory GB) this container may use: the cgroup's limits (container hosts set them), else the host's."""
    cpus, memory = float(os.cpu_count() or 1), 0.0
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        if quota != "max":
            cpus = min(cpus, int(quota) / int(period))
    except (OSError, ValueError):
        pass
    try:
        raw = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        if raw != "max":
            memory = int(raw) / 2**30
    except (OSError, ValueError):
        pass
    if not memory:
        try:
            memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
        except (OSError, ValueError, AttributeError):
            memory = 4.0
    return cpus, memory


def _reader_slots() -> int:
    """Page readers this workspace runs at once, across every index pass. One reader process holds a Node main
    thread plus its table and ink workers (about two cores) and peaks near 3 GB on dense sheets (live 2026-10-19:
    3.5 GB with the web app at 4 GB, OOM-killed); a 1 vCPU / 4 GB workspace keeps the single reader it always had.
    OTP_INDEX_READERS overrides."""
    try:
        forced = int(os.environ.get("OTP_INDEX_READERS", "0"))
    except ValueError:
        forced = 0
    if forced > 0:
        return min(forced, 16)
    cpus, memory = _cgroup_limits()
    # 8 at most unless set: the cgroup may not show a host's limit, and the host's cores and memory would then start
    # more readers than the workspace's own share of CPU can run without every reader timing out. Live 2026-10-29: a
    # 16 vCPU / 22 GB workspace held to 4 read 52 pages in 114 s, and each 13-page range ran past the visibility budget.
    return max(1, min(int(cpus // 2), int((memory - 1) // 3), 8))


_SLOTS = threading.BoundedSemaphore(_reader_slots())
log.warning("plan index: %d page reader(s) at once (detected %.1f vCPU, %.1f GB)", _reader_slots(), *_cgroup_limits())
GRAPH_STALL_S = float(os.environ.get("OTP_INDEX_GRAPH_STALL_S", "60"))
# A range shorter than this is not worth a second reader process (each pays pdf.js and worker start-up).
_MIN_RANGE_PAGES = 4


def _page_ranges(total: int, readers: int) -> list[str]:
    """Contiguous 1-based "first-last" ranges covering 1..total, at most `readers` of them, none shorter than
    _MIN_RANGE_PAGES unless the file is."""
    count = max(1, min(readers, total // _MIN_RANGE_PAGES))
    size, extra = divmod(total, count)
    out, first = [], 1
    for i in range(count):
        last = first + size - 1 + (1 if i < extra else 0)
        out.append(f"{first}-{last}")
        first = last + 1
    return out




def _save_state(project_dir: Path, st: dict) -> None:
    st["updated_at"] = time.time()
    _write_atomic(_state_path(project_dir), json.dumps(st).encode())


def _record(project_dir: Path) -> dict:
    """The project record read from ITS folder — a pass started for one
    workspace never reads (or writes) another."""
    record = _read_json(project_dir / "project.json")
    if not record and project_dir.parent == store.PROJECTS_DIR:
        from collab.config import mode
        if mode() == "postgres":
            record = store.get_project(project_dir.name)
    return record or {}


@contextmanager
def _project_build_lock(project_dir: Path):
    """Serialize source passes across server workers sharing this workspace.

    Each waiter rechecks cached pages under the lock. Keep the lock inode in
    place so waiting processes cannot acquire different locks for one project.
    """
    if not _project_exists(project_dir):
        yield False
        return
    try:
        directory = _index_dir(project_dir)
        directory.mkdir(exist_ok=True)
        stream = (directory / '.build.lock').open('a+b')
    except FileNotFoundError:
        yield False
        return
    with stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield _project_exists(project_dir)
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def build(project_id: str, project_dir: Path | None = None) -> dict:
    """Index every plan file not indexed yet, then the sheet graph over the set
    if the set changed. Safe to call repeatedly; each step is cached by content."""
    _step(project_id, "waiting for the project's build lock")
    try:
        result = _build(project_id, project_dir)
        if result and result.get("state") != "error" and (project_dir or store.PROJECTS_DIR / project_id) == store.PROJECTS_DIR / project_id:
            import sheet_thumbs
            sheet_thumbs.prewarm(project_id)   # the gallery's thumbnails, drawn before anyone opens it
        return result
    finally:
        _step_done()
        # an index build is the heaviest work a workspace does in-process: give its freed heap back
        # (memory_release.py; measured on a demo set: 695 MB kept after a build, 293 MB trimmed)
        import memory_release
        memory_release.release("plan index build")


# Plan sheets first: the architectural / interior / finish sets the takeoff reads, then the rest, each in filename order
# (live 2026-11-05, Coffee Shop: 56 pages in several files read in upload order, the architectural file last, so the
# assistant answered from the civil and MEP sheets while the floor plans were still queued).
_FIRST_FILES = re.compile(r"(?<![a-z])(arch(itect(ural)?)?|interiors?|finish(es)?|floor|id|a[-_ ]?\d)(?![a-z])", re.I)
_LATE_FILES = re.compile(r"(?<![a-z])(civil|site|landscape|struct(ural)?|mep|mech(anical)?|elec(trical)?|plumb(ing)?|"
                         r"fire|survey|geotech)(?![a-z])", re.I)




_METRICS_LOCK = threading.Lock()     # reading metrics append to one events file; files are read at once






def _build(project_id: str, project_dir: Path | None = None) -> dict:
    project_dir = project_dir or store.PROJECTS_DIR / project_id
    with _GUARD:
        lock = _PROJECT_LOCKS.setdefault(str(project_dir), threading.Lock())
    with lock, _project_build_lock(project_dir) as present:
        if not present or not _project_exists(project_dir):
            return {}
        _step(project_id, "listing plan files")
        record = _record(project_dir)
        files = plan_files(project_dir, record)
        st = state(project_dir)
        st.update({"version": INDEX_VERSION, "state": "indexing", "error": "",
                   "files_total": len(files), "started_at": time.time()})
        st.setdefault("files", {})
        rebuilt = ""
        # Count the actual source PDFs once, before reading their contents.
        # A cached old file must not make a new upload look 100% complete.
        for f in files:
            if _pages_for(project_dir, f["sha256"]) is not None:
                continue
            entry = st["files"].setdefault(f["sha256"], {"name": f["name"]})
            try:
                import pdfdoc
                with pdfdoc.open_pdf(project_dir / "source" / f["name"]) as pdf:
                    entry["pages"] = pdf.page_count
            except Exception:  # the page reader records the actual failure below
                entry.pop("pages", None)
            entry["pages_read"] = len(_pages_for(project_dir, f["sha256"]) or [])
        import plan_reading
        if files and not plan_reading.allowed():
            # No free indexing (owner rule): without the Plan Indexer nothing reads the plans' content. The sheet list
            # is the file names and page numbers, and every reading feature shows "Add Plan Indexer".
            import plan_indexer_client
            plan_indexer_client.mark_locked(project_dir)
            st.update({"state": "locked", "progress": {"stage": "locked", "done": 0, "total": 0},
                       "finished_at": time.time()})
            _save_state(project_dir, st)
            return st
        st["progress"] = {"stage": "pages", "done": 0, "total": 0}
        _save_state(project_dir, st)
        try:
            # The Plan Indexer reads the set and returns the pages, titles, scales, legends, text coverage, graph and
            # record; plan_indexer_client.store_result writes them where the app's readers look. Nothing is read here:
            # a file the service has not answered is said, never read locally (owner rule).
            import plan_indexer_client
            st["progress"] = {"stage": "indexer", "done": 0, "total": 0}
            _step(project_id, "sending the set to the Plan Indexer")
            _save_state(project_dir, st)
            t0 = time.monotonic()
            context = {"st": st, "record": record}
            g = plan_indexer_client.index_plans(project_id, project_dir, files, index_version=INDEX_VERSION,
                                                graph_path=_graph_path(project_dir), context=context)
            key = ",".join(sorted(f["sha256"] for f in files))
            served = plan_indexer_client.status(project_dir, files) if files else {"state": "ready"}
            if g is not None:
                st["graph_key"] = key
                st["graph_ms"] = int((time.monotonic() - t0) * 1000)
                rebuilt = key
            elif files and _graph_path(project_dir).exists() and served["state"] == "ready":
                st["graph_key"] = key
            for f in files:
                pages = _pages_for(project_dir, f["sha256"])
                entry = st["files"].setdefault(f["sha256"], {"name": f["name"]})
                if pages is not None:
                    entry.update(pages=len(pages), pages_read=len(pages))
                    entry.pop("error", None)
                elif served["state"] == "needs_card":
                    entry.pop("error", None)     # not sent for want of a card: nothing failed (the summary offers it)
                elif not file_error(project_dir, f["sha256"]) and served["state"] == "stopped":
                    entry["error"] = "indexing stopped before this file was read (not charged); index the set again to read it"
                elif not file_error(project_dir, f["sha256"]) and served["state"] != "pending":
                    # the platform's own reason when it refused the set, so the estimator reads why (plan_indexer_client)
                    entry["error"] = (served.get("message") if served["state"] == "error" and served.get("message")
                                      else "not indexed: the Plan Indexer has not read this file; index the set again")
            # only once the Plan Indexer answered (doors trade check: a refused set has nothing to warm, and every retry
            # of it started a pool)
            # never for the sample (40 sheets read at once while the tour opens; its sheets read on demand)
            if os.environ.get("OTP_INDEX_PREWARM", "1") != "0" and served["state"] == "ready" \
                    and project_id != plan_indexer_client.SAMPLE_PROJECT_ID:
                _start_prewarm(project_id, project_dir,
                               [f for f in files if (project_dir / "source" / f["name"]).exists()])
            legends = context.get("legends") or {}
            if files:
                import legend_index
                if "error" in legends:
                    st["legends_error"] = legends["error"]
                    # this set's legends failed: is_stale does not re-run the whole index for them again and again
                    st["legends_failed_key"] = key
                else:
                    st["legends"] = legends.get("status") or legend_index.status(project_dir)
                    st.pop("legends_error", None)
                    st.pop("legends_failed_key", None)
            if served["state"] == "pending":
                st["state"] = "indexing"
                if (st.get("progress") or {}).get("stage") != "indexer":   # keep the job's last progress (plan_indexer_client)
                    st["progress"] = {"stage": "indexer", "done": 0, "total": 0}
                _save_state(project_dir, st)
                return st
            _step(project_id, "finishing")
            st["state"] = "ready"
            st["progress"] = {"stage": "ready", "done": 0, "total": 0}
            st["finished_at"] = time.time()
        except ProjectGone:
            log.info("plan index for %s stopped: the project was deleted", project_id)
            return {}
        except Exception as e:   # noqa: BLE001 — reported in the state, never raised into an upload
            log.warning("plan index failed for %s: %s", project_id, e)
            st["state"] = "error"
            st["error"] = str(e)[:300]
            st["failed_at"] = time.time()   # the status route waits PASS_RETRY_S before another pass (summary retry_in)
        try:
            _save_state(project_dir, st)
        except ProjectGone:
            return {}
        if rebuilt and st.get("state") == "ready":
            # The plans were (re)read: the automatic floor takeoff queues in the background for this index version
            # (owner 2026-10-18: "make sure it should be happened when plans are first read/parsed"). It never
            # raises and never waits; a graph that did not change does not re-run it.
            try:
                import floor_auto
                floor_auto.on_index_ready(project_id, rebuilt)
            except Exception:   # noqa: BLE001
                log.warning("automatic floor takeoff not queued for %s", project_id, exc_info=True)
            # the electrical and door takeoffs are worked out now, so the first question about them answers at once
            import takeoff_warm
            takeoff_warm.on_index_ready(project_id)
        return st


def schedule(project_id: str) -> bool:
    """Start (or queue another) index pass in the background. False when this
    host can't index (no Node / no frontend packages)."""
    if not available() or not store.is_safe_id(project_id):
        return False
    import background_jobs
    if background_jobs.local_enabled():
        import jobs
        background_jobs.enqueue(jobs._run_index, project_id, initial={'message': 'Indexing documents'}, wake=True)
        return True
    project_dir = store.PROJECTS_DIR / project_id   # captured now: the pass works on this folder
    with _GUARD:
        if project_id in _RUNNING:
            _AGAIN.add(project_id)     # files arrived mid-pass: run once more after
            return True
        _RUNNING.add(project_id)

    def _job():
        try:
            while True:
                build(project_id, project_dir)
                with _GUARD:
                    if project_id not in _AGAIN:
                        _RUNNING.discard(project_id)
                        return
                    _AGAIN.discard(project_id)
        except Exception:   # noqa: BLE001
            log.exception("plan index pass failed")
            with _GUARD:
                _RUNNING.discard(project_id)

    _POOL.submit(_job)
    return True


def reread(project_id: str, shas: list[str] | None = None) -> list[str]:
    """Ask the Plan Indexer to read these plan files again ("Re-read these pages", UX audit #9): their stored pages,
    their recorded "could not be read" error and the shared cache's copy are dropped, the set's job is forgotten, then
    a pass is scheduled. ``shas`` empty = every file with a failed read, a scanned page or a helper failure. Returns the files
    queued (names); [] when nothing needed it. The reader works a file at a time, so a page is re-read with its file."""
    project_dir = store.PROJECTS_DIR / project_id
    record = store.get_project(project_id) or {}
    files = [f for f in plan_files(project_dir, record) if not f.get("superseded_by")]
    import plan_indexer_client
    if plan_indexer_client.clear_wait(project_dir):   # a set the platform refused is asked for again now
        schedule(project_id)
    wanted = {s for s in (shas or []) if isinstance(s, str) and _SHA_RE.fullmatch(s)}
    if not wanted:
        for f in files:
            pages = _pages_for(project_dir, f["sha256"])
            troubled = pages is None and bool(file_error(project_dir, f["sha256"])) or any(
                not p.get("has_text") or any(e.get("status") in {"failed", "partial"}
                                             for e in (p.get("reading") or {}).get("engines", []))
                for p in pages or [])
            if troubled:
                wanted.add(f["sha256"])
    queued = []
    for f in files:
        if f["sha256"] not in wanted:
            continue
        for path in (_pages_path(project_dir, f["sha256"]), _err_path(project_dir, f["sha256"])):
            index_cache.forget(f["sha256"], f["name"], path.name)
            try:
                path.unlink(missing_ok=True)
            except OSError:
                log.warning("plan index: %s not cleared for a re-read", path, exc_info=True)
        queued.append(f["name"])
    if queued:
        st = state(project_dir)
        for f in files:
            if f["name"] in queued:
                st.setdefault("files", {}).pop(f["sha256"], None)
        _save_state(project_dir, st)
        import plan_indexer_client
        plan_indexer_client.forget_set(project_dir)     # the Plan Indexer reads the set again
        schedule(project_id)
    return queued


def running(project_id: str) -> bool:
    import background_jobs
    if background_jobs.local_enabled():
        saved = background_jobs.status(project_id, index=True)
        if saved and saved['state'] == 'running':
            return True
    with _GUARD:
        return project_id in _RUNNING


def recover_pending():
    """Requeue incomplete source indexes after startup without rebuilding ready ones."""
    if not available():
        return
    records = store.list_projects()
    for record in records:
        pid = record.get('id')
        if record.get('archived'):
            continue   # off the board: read when it is opened again, never ahead of live uploads after a restart
        if pid and store.is_safe_id(pid) and is_stale(store.PROJECTS_DIR / pid, record):
            schedule(pid)


def _indexer_stopped(project_dir: Path, files: list[dict]) -> bool:
    try:
        import plan_indexer_client
        return plan_indexer_client.status(project_dir, files)["state"] == "stopped"
    except Exception:  # noqa: BLE001 - an unreadable ledger is not a stop
        return False
def indexer_failed(project_dir: Path, files: list[dict]) -> str:
    """The Plan Indexer's message when it refused or failed this set's job ("" otherwise), in the person's words."""
    import plan_indexer_client
    got = plan_indexer_client.status(project_dir, files)
    if got.get("state") != "error":
        return ""
    msg = str(got.get("message") or "")
    import kentucky_ai
    if got.get("code") in kentucky_ai.MONEY_REFUSALS:
        # the company's monthly spending limit (or card): the platform's own words; nothing is tried again on its own
        return f"{msg} Then use Index again."
    if "429" in msg:
        return "The Plan Indexer is busy for your company right now (too many new jobs this minute). It tries again in a minute."
    return f"The Plan Indexer could not read the set ({msg}). It tries again in a minute, or use Index again."


# The Plan Indexer's states in which it has not read the set and is not reading it: refused (no card, a missing feature, the
# monthly limit), failed, stopped, or waiting for a card. The free open-source readers then answer, as without it.
_NOT_READING = ("needs_card", "needs_ok", "locked", "error", "stopped")


def free_reading(project_dir: Path, files: list[dict]) -> bool:
    """True when the free open-source readers (os_reading.py) answer this set: the account has no Plan Indexer, or the Plan
    Indexer has read none of it: it is not reading it (_NOT_READING), or its job was sent and has not answered yet (pending
    with a job: the list stays while it reads, never "No drawing sheets yet"). A refused or failed paid job never takes away
    what is read free (launch blocker 2026-12-02: a set refused for no card read "No drawing sheets yet", lost its sheet
    numbers, and its scale and page text answered 503). Once the Plan Indexer has read any of the set, it answers, as before."""
    import plan_reading
    if not plan_reading.allowed():
        return True
    live = [f for f in files or [] if not f.get("superseded_by")]
    if not live or any(_pages_path(project_dir, f["sha256"]).exists() for f in live if f.get("sha256")):
        return False
    try:
        import plan_indexer_client
        got = plan_indexer_client.status(project_dir, live)
        return got["state"] in _NOT_READING or (got["state"] == "pending" and bool(got.get("job") or got.get("was_locked")))
    except Exception:  # noqa: BLE001 - an unreadable ledger: the free readers answer rather than nothing
        log.warning("plan index: indexer state unreadable for %s", project_dir, exc_info=True)
        return True


def free_reading_for(project_id: str) -> bool:
    """free_reading() for a project by id (os_reading.use(project_id))."""
    if not store.is_safe_id(project_id):
        return False
    project_dir = store.PROJECTS_DIR / project_id
    record = store.get_project(project_id) or {}
    try:
        files = plan_files(project_dir, record)
    except Exception:  # noqa: BLE001
        return False
    return free_reading(project_dir, files)


def is_stale(project_dir: Path, record: dict) -> bool:
    import plan_reading
    if not plan_reading.allowed():
        return False   # nothing is read without the Plan Indexer: a locked set is said in the summary, never re-run
    files = plan_files(project_dir, record)
    if files and _indexer_stopped(project_dir, files):
        return False   # the person stopped the Plan Indexer (billed per page): never re-run until they index again
    import plan_indexer_client
    if files and plan_indexer_client.status(project_dir, files)["state"] == "locked":
        return False   # the Plan Indexer's refusal still stands (plan_indexer_client._lock_holds): a pass reads nothing
    if files and plan_indexer_client.waiting_for_card(project_dir, files):
        return False   # no card on file: nothing is sent on its own; the summary offers the set's price with "Add a card"
    if files and plan_indexer_client.waiting_for_cost_ok(project_dir, files):
        return False   # its price not yet agreed: nothing is sent on its own; the summary asks once, with the price
    if files and plan_indexer_client.blocked(project_dir, files):
        # refused for good, or waiting out its back-off: not stale, so a status read never starts another pass (live
        # 2026-11-21: a refused set re-ran on every poll, 122 rejected jobs in two minutes, then 429 for everything)
        return False
    # a superseded file is never sent to the Plan Indexer (plan_indexer_client.index_plans): one replaced before its first
    # read finished has no pages and never will, and must not keep the set "stale" (an endless re-index) for it
    import plan_indexer_client
    if files and plan_indexer_client.refused_recently(project_dir, [f for f in files if not f.get("superseded_by")]):
        # a set the service just refused or failed is said in the summary, not sent again on every status read (plumbing
        # trade check 2026-11-21: about once a second, by its pages and then by its legends); it is retried after a
        # while, or when the person indexes again
        return False
    if any(_pages_for(project_dir, f["sha256"]) is None and not file_error(project_dir, f["sha256"])
           for f in files if not f.get("superseded_by")):
        return True
    key = ",".join(sorted(f["sha256"] for f in files))
    if bool(files) and (state(project_dir).get("graph_key") != key or not _graph_path(project_dir).exists()):
        # the paid graph is stale only while the Plan Indexer could still answer: a locked or failed set is said in
        # the summary (indexer.state), never re-run on every status read
        import plan_indexer_client
        if plan_indexer_client.status(project_dir, files)["state"] == "pending":
            return True
    if state(project_dir).get("legends_failed_key") == key:
        return False   # this exact set's legends already failed; a new upload or a deploy retries them
    try:
        import legend_index
        return bool(files) and legend_index.stale(project_dir, files)
    except Exception:   # noqa: BLE001 - an unreadable legend index is rebuilt by the next pass, not a stale set
        return False


# ── the summary the API, the gallery and the agents read ─────────────────────

def _graph_summary(g: dict | None) -> dict | None:
    if not g:
        return None
    kinds: dict[str, int] = {}
    types: dict[str, int] = {}
    for t in g.get("tables") or []:
        kinds[t.get("kind") or "other"] = kinds.get(t.get("kind") or "other", 0) + 1
        # what each table schedules: the indexer files a door schedule as kind "reference", schedule_type "door"; by kind
        # alone the summary read {"reference": 10, ...} and a door schedule looked missing (doors trade check, SET04)
        st = str(t.get("schedule_type") or t.get("kind") or "other")
        types[st] = types.get(st, 0) + 1
    return {
        "available": bool(g.get("available")),
        "tables": len(g.get("tables") or []), "tables_by_kind": kinds, "schedules_by_type": types,
        "rooms": len(g.get("rooms") or []), "unmatched_tags": len(g.get("unmatched_tags") or []),
        "tags": len(g.get("tags") or []), "callouts": len(g.get("callouts") or []),
        "revisions": len(g.get("revisions") or []), "buildings": g.get("buildings") or [],
        "notes": g.get("notes") or [],
        "source_links": (g.get("source_links") or {}).get("counts") or {},
    }


def _indexer_summary(project_dir: Path, files: list[dict]) -> dict:
    """The paid half (plan_indexer_client.status): ready | pending | locked | error | empty."""
    try:
        import plan_indexer_client
        return plan_indexer_client.status(project_dir, files)
    except Exception as e:   # noqa: BLE001 - said, never silent
        return {"state": "error", "feature": "plan_indexer", "message": f"{type(e).__name__}"}


def _legends_summary(project_dir: Path, st: dict) -> dict:
    """The legend index's counts and failures (legend_index.status), with the index step's own error if it failed."""
    try:
        import legend_index
        out = legend_index.status(project_dir)
    except Exception as e:   # noqa: BLE001 - said, never an empty legends block
        out = {"error": f"legend index unreadable: {type(e).__name__}"}
    if st.get("legends_error"):
        out["error"] = st["legends_error"]
    return out


def _resolved_identities(project_id: str, rows: list[dict]) -> None:
    """Each sheet row named by the project record's resolved identity (project_record.inventory.identity): a page
    whose number the reader missed carries the number the drawing index gives it, and a misread title the index's
    title, with the basis said (identity) and the read values kept (sheet_no_read, title_read). The record as last
    built is read (never built here), keyed by its file, so a rebuilt record relabels at once."""
    try:
        from project_record import api as record_api
        from project_record.inventory import display_label
        # without the names people gave: sheet_names.apply_to_rows lays a name over the row once, after this, and keeps
        # the number and title the row showed before it (a name laid over here would hide them)
        ids = record_api.sheet_identities(project_id, named=False)
    except Exception:   # noqa: BLE001 - the rows keep the reader's own labels
        log.warning("plan index: sheet identities unreadable for %s", project_id, exc_info=True)
        return
    if not ids:
        return
    for row in rows:
        key = record_api._key_of(ids, row.get("sheet_id"))
        ident = ids.get(key) if key else None
        if not ident:
            continue
        number, title = ident.get("number") or "", ident.get("title") or ""
        if number and number != row.get("sheet_no"):
            row["sheet_no_read"] = row.get("sheet_no") or ""
            row["sheet_no"] = number
        # the title has its own basis (title_basis): a printed sheet NUMBER says nothing about a title the record
        # corrected (flooring trade check 2026-11-21: set 011's resolved "LEVEL 2 - FLOOR PLAN - FLOOR FINISH", from
        # the view title, was dropped for the title block's repeated "Administration" because basis was "printed")
        title_basis = ident.get("title_basis") or ident.get("basis")
        if title and title != row.get("title") and (title_basis not in ("printed", "none") or not row.get("title")):
            row["title_read"] = row.get("title") or ""
            row["title"] = title
        if ident.get("title_added") and ident.get("title_note"):
            row["title_note"] = str(ident["title_note"])      # a title added by hand: the row keeps its number (sheet_names)
        untitled = not title and bool(ident.get("title_note"))
        if untitled:
            # The Plan Indexer read no title (title "" with title_note "title not read (...)"): the only candidate was
            # a string every title block repeats (the agency or project name) or a generic label ("GENERAL NOTES"). The
            # row says the number and offers "Add a title"; the dropped text is kept as title_read, never shown as the title.
            if row.get("title"):
                row["title_read"] = row["title"]
            row["title"] = ""
            row["title_note"] = str(ident["title_note"])
        row["discipline"] = ident.get("discipline") or ""
        row["identity"] = {k: ident[k] for k in ("basis", "confidence", "note", "discipline_basis") if ident.get(k) is not None}
        row["sheet_label"] = display_label(ident) if not untitled else (row.get("sheet_no") or "")


def _page_lineage(record: dict, rows: list[dict]) -> None:
    """The addendum records' PAGE lineage on the sheet list (revisions plan 1.3, B06): a page an addendum replaced is
    ``superseded_by`` its successor (so the Plan set counts and groups the current sheets only), each row says which
    issue it is (``rev``, ``addendum_label``) and a superseded one names the current tip of its chain (``current``) and
    the issue that replaced it. Derived from project.json alone (addenda.lineage): no reading."""
    import addenda
    lin = addenda.lineage(record)
    if not lin:
        return
    labels = {a["id"]: a.get("label") for a in addenda.records(record)}
    dates = {a["id"]: a.get("date") or "" for a in addenda.records(record)}
    for row in rows:
        node = lin.get(row.get("sheet_id"))
        if not node:
            continue
        if node.get("status") == "document":
            row["addendum_document"] = True     # an addendum's narrative or form page: not a sheet of the set (B47)
        if node.get("rev"):
            row["rev"] = int(node["rev"])
        if node.get("status"):
            row["addendum_status"] = node["status"]    # linked / new / suggested / … : a suggested pair is not "new"
        if node.get("addendum_id"):
            row["addendum_id"] = node["addendum_id"]
            row["addendum_label"] = node.get("addendum_label")
            if dates.get(node["addendum_id"]):
                row["addendum_date"] = dates[node["addendum_id"]]
        if node.get("revises"):
            row["revises"] = node["revises"]
        if node.get("superseded_by") and not row.get("superseded_by"):
            row["superseded_by"] = node["superseded_by"]
            row["superseded_in"] = labels.get(node.get("superseded_in")) or node.get("superseded_in")
            tip, seen = node["superseded_by"], set()
            while (lin.get(tip) or {}).get("superseded_by") and tip not in seen:
                seen.add(tip)
                tip = lin[tip]["superseded_by"]
            row["current"] = tip


def possible_revisions(record: dict, rows: list[dict]) -> list[dict]:
    """Pages of a plan file uploaded into the set as plain sheets whose sheet number (normalised: A101 == A-101) is a
    live sheet of another file: likely a revision nobody recorded (live 2026-12-14: a one-page A101.pdf added to an
    indexed 45-page set became an unlinked 46th sheet "A101" beside A-101, and no addendum was offered). Only files that
    are not the base set, not delivered by an addendum record, not waiting to be recorded (staged), not added as new
    sheets on purpose and not replaced; matches are sheets of other files that nothing superseded. Documents offers to
    record such a file as an addendum: [{file, sheet_id, sheet_no, matches: [{sheet_id, sheet_no, file}]}]."""
    import addenda
    import sheet_index
    entries = {e.get("name"): e for e in record.get("source_files") or [] if isinstance(e, dict)}
    owners = addenda.owner_of(record)
    base = addenda.base_files(record)
    live = [r for r in rows or [] if r.get("file") and not r.get("superseded_by") and not r.get("addendum_document")
            and sheet_index.norm_sheet_no(r.get("sheet_no"))]
    by_no: dict[str, list[dict]] = {}
    for r in live:
        by_no.setdefault(sheet_index.norm_sheet_no(r["sheet_no"]), []).append(r)
    out = []
    for r in live:
        name = r["file"]
        e = entries.get(name) or {}
        if (name in base or owners.get(name) or r.get("addendum_id") or r.get("revises") or e.get("staged")
                or e.get("revision_choice") or e.get("superseded_by") or e.get("kind") in ("spec", "attachment")):
            continue
        matches = [{"sheet_id": m["sheet_id"], "sheet_no": m.get("sheet_no") or "", "file": m["file"]}
                   for m in by_no[sheet_index.norm_sheet_no(r["sheet_no"])] if m["file"] != name]
        if matches:
            out.append({"file": name, "sheet_id": r["sheet_id"], "sheet_no": r.get("sheet_no") or "", "matches": matches})
    return out


def name_rows(project_id: str, rows: list[dict], *, keep_numbers: bool = False) -> None:
    """Sheet rows anywhere the app shows a sheet (plan search, addenda) named as the Documents list names them: the
    project record's resolved number and title (by title_basis; a sheet whose title was not read says its number, with
    title_note), then the names people gave (sheet_names). Rows read from drawings.sheet_index stay the reader's raw
    output there; these rules live here and in sheet_names only. ``keep_numbers`` leaves each row's sheet_no as read
    (an addendum matches by the printed number)."""
    if not rows:
        return
    try:
        import sheet_names
        view = [dict(r) for r in rows]
        _resolved_identities(project_id, view)
        sheet_names.apply_to_rows(project_id, view)
    except Exception:   # noqa: BLE001 - the rows keep the reader's own labels
        log.warning("plan index: sheet names unreadable for %s", project_id, exc_info=True)
        return
    for row, named in zip(rows, view):
        number = row.get("sheet_no")
        row.update(named)
        if keep_numbers and (number or not row.get("sheet_no")):
            row["sheet_no"] = number      # the printed number as read; never None over a number resolved since (B02)


_PAGE_COUNTS: dict = {}     # (path, sha) -> page count of a file not read yet (summary only; the build counts its own)


def _page_count(path: Path, sha: str) -> int:
    """A PDF's page count, opened once per file version; 0 when it cannot be opened (the reader then names the error)."""
    key = (str(path), sha)
    if key not in _PAGE_COUNTS:
        try:
            import pdfdoc
            with pdfdoc.open_pdf(path) as pdf:
                _PAGE_COUNTS[key] = int(pdf.page_count)
        except Exception:   # noqa: BLE001 - unknown stays unknown (pages_total_known false)
            return 0
        if len(_PAGE_COUNTS) > 4096:
            _PAGE_COUNTS.pop(next(iter(_PAGE_COUNTS)))
    return _PAGE_COUNTS[key]


def _uploaded_pages(project_dir: Path, record: dict, plan_pages: dict) -> dict:
    """The pages of every PDF document the person uploaded (drawings and spec books; not attachments), counted from
    the upload manifest or the PDF itself, whether or not the reader has reached the file. The overview shows this as
    the set's size, beside how many are read (live 2026-11-06: "DOCUMENTS 44 pages" with 56 pages in 7 files uploaded,
    the files still queued for reading left out). pages_drawings is the part the plan reader reads."""
    total = drawings = files = 0
    known = True
    for entry in record.get("source_files") or []:
        if not isinstance(entry, dict):
            continue
        name = Path(str(entry.get("name") or "")).name
        if entry.get("kind") == "attachment" or not name.lower().endswith(".pdf"):
            continue
        # a page edit's old file is the same upload as its revision, not a second one (retest G17: 43 -> 86 after Rotate)
        if entry.get("superseded_reason") == "page_edit":
            continue
        if not (project_dir / "source" / name).exists():
            continue
        files += 1
        n = plan_pages.get(name) or 0
        if n:
            drawings += n
        n = n or int(entry.get("pages") or 0) or _page_count(project_dir / "source" / name, str(entry.get("sha256") or ""))
        known = known and n > 0
        total += n
    return {"pages_uploaded": total, "pages_uploaded_known": known and files > 0, "files_uploaded": files,
            "pages_drawings": drawings}


def _new_pages(project_dir: Path, files: list[dict], pages_total: int) -> int:
    """The drawing pages a new Plan Indexer job reads and bills: the pages of the files no job has read yet (a page added
    to a read set is quoted as that page, not the set again); every page when none was read."""
    try:
        import plan_indexer_client
        fresh = plan_indexer_client.new_files(project_dir, files)
    except Exception:  # noqa: BLE001 - the whole set, as before
        return pages_total
    live = [f for f in files if not f.get("superseded_by")]
    if len(fresh) == len(live):
        return pages_total
    n = 0
    for f in fresh:
        name = Path(str(f.get("name") or "")).name
        n += int(f.get("pages") or 0) or _page_count(project_dir / "source" / name, str(f.get("sha256") or ""))
    return n


def _card_detail(pages: int, indexer: dict) -> dict:
    """The locked card's detail when the Plan Indexer waits for a card: what indexing THIS set costs (ka_stacks.indexer_quote,
    the platform's own prices when it sent them) and the Billing page where the card is added. Worded in the frontend."""
    import ka_account
    import ka_stacks
    got = None
    try:
        got = ka_account.billing()
    except Exception:  # noqa: BLE001 - the built-in prices then
        pass
    quote = ka_stacks.indexer_quote(pages, (got or {}).get("indexer"))
    return {"code": "card_required", "feature": "plan_indexer", "title": "Index this set with the Plan Indexer",
            "message": "Add a card to start the Plan Indexer. Until then the app has only the text printed into each PDF, which is often missing or scrambled.",
            "quote": quote, "billing_path": "/ka/billing/", "signed_in": True,
            **({"platform_message": indexer["message"]} if indexer.get("message") else {})}


def _set_quote(pages: int) -> dict:
    """What reading ``pages`` with the Plan Indexer costs (ka_stacks.indexer_quote at the platform's prices when it sent them)."""
    import ka_account
    import ka_stacks
    try:
        got = ka_account.billing()
    except Exception:  # noqa: BLE001 - the built-in prices then
        got = None
    quote = ka_stacks.indexer_quote(pages, (got or {}).get("indexer"))
    # no card on file: the starter's free pages the platform says are left (ka_account.free_pages_of), which a read uses first
    free = ka_account.free_pages_of(got) if isinstance(got, dict) and got.get("card_on_file") is False else None
    return {**quote, "free_pages_left": free} if free else quote


def _cost_ok_detail(pages: int, project_id: str = "") -> dict:
    """The ask before the first paid read: what indexing THIS set costs (ka_stacks.indexer_quote, the platform's own prices
    when it sent them) and the free pages left, if any. Agreed once (POST .../plan-index/cost-ok), never asked again."""
    import ka_account
    import ka_stacks
    got = None
    try:
        got = ka_account.billing()
    except Exception:  # noqa: BLE001 - the built-in prices then
        pass
    try:
        quote = ka_stacks.indexer_quote(pages, (got or {}).get("indexer")) if pages > 0 else None
    except Exception:  # noqa: BLE001 - not priced: the ask still stands, without a price (frontend costOkWords)
        quote = None
    return {"code": "cost_ok_required", "feature": "plan_indexer",
            "title": "This set costs more than $10 to read" if quote else "Read this set with the Plan Indexer?",
            "message": "The Plan Indexer is billed per page to your company's card. Reads over $10 wait for your OK; "
                       "nothing is read or charged until you click.",
            "quote": quote, "signed_in": True, "project_id": project_id}


def _locked_detail() -> dict:
    import kentucky_ai
    meta = kentucky_ai.FEATURES["plan_indexer"]
    return {"code": "paid_feature_locked", "feature": "plan_indexer", "title": meta["title"],
            "message": meta["message"], "add_url": kentucky_ai.add_url("plan_indexer"),
            "signed_in": kentucky_ai.signed_in_now()}


def _hand_scales(project_dir: Path) -> dict:
    """{sheet_id: {"label", "set_by": "hand"}} for the scales the estimator set on the canvas (a standard pick or a
    calibration): without the Plan Indexer no scale is read, but a sheet whose scale was set is not "Scale not read"
    (concrete trade check 2026-11-21; the roofing trade check found the same, its copy is this one)."""
    import json
    try:
        ann = json.loads((Path(project_dir) / "takeoff_canvas" / "annotations.json").read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for s in ann.get("sheets") or []:
        if not isinstance(s, dict) or not s.get("units_per_px") or not s.get("sheet_id"):
            continue
        origin = s.get("scale_origin") if isinstance(s.get("scale_origin"), dict) else {}
        label = origin.get("selected_label") or ("calibrated" if origin else "set by hand")
        out[s["sheet_id"]] = {"label": label, "set_by": "hand"}
    return out


# A pass that failed (state "error") is not run again by the status route before this long (summary retry_in).
PASS_RETRY_S = 60


def summary(project_id: str, *, sheets: bool = True) -> dict:
    """Where the index stands for this project, and what it found."""
    project_dir = store.PROJECTS_DIR / project_id
    record = store.get_project(project_id) or {}
    files = plan_files(project_dir, record)
    st = state(project_dir)
    out_files, out_sheets, scanned, unread, titles_unread = [], [], [], [], []
    pages_total = pages_indexed = pages_read = shx = queued = 0
    totals_known = True
    import plan_reading
    indexer = _indexer_summary(project_dir, files)
    # locked: the account has no Plan Indexer, or the Plan Indexer itself says it is locked for this project (a refusal
    # that still stands, plan_indexer_client._lock_holds): nothing more is read, so no pass is run for it
    locked = bool(files) and (not plan_reading.allowed() or indexer.get("state") == "locked")
    # the free readers answer: no Plan Indexer, or one that refused, failed or waits for a card (free_reading)
    free_mode = bool(files) and (locked or free_reading(project_dir, files))
    hand_scales = _hand_scales(project_dir) if sheets and free_mode else {}
    free_pending = False
    # the Plan Indexer refused or failed this set: when it is tried again (doors), on the one back-off
    import plan_indexer_client
    indexer_wait = 0 if locked else plan_indexer_client.retry_in(project_dir, files)
    for f in files:
        pages = _pages_for(project_dir, f["sha256"])
        titles = {}
        try:
            if sheets and not free_mode:   # titles only label the per-sheet list (read titles are the Plan Indexer)
                import sheet_index
                hit = sheet_index.cached_index(project_dir, f["sha256"]) or []
                titles = {int(p["page"]): p for p in hit}
        except Exception:   # noqa: BLE001 - the sheets list without titles, said (titles_unread), never silent
            log.warning("plan index: sheet titles unreadable for %s %s", project_id, f.get("name"), exc_info=True)
            titles_unread.append(f["name"])
        n = len(pages) if pages is not None else int((st.get("files") or {}).get(f["sha256"], {}).get("pages") or 0)
        entry = (st.get("files") or {}).get(f["sha256"], {})
        if pages is None and not n:
            # a file uploaded after the running pass started is queued with no count yet: its pages still count toward
            # the set's total, so a partial total is never shown as the whole set (live 2026-11-05, Coffee Shop: "33 pages"
            # and "31 of 33" with 56 uploaded)
            n = _page_count(project_dir / "source" / f["name"], f["sha256"])
            queued += 0 if f.get("superseded_by") else 1
        read = len(pages) if pages is not None else min(n, int(entry.get("pages_read") or 0))
        if pages is None and f.get("superseded_by"):
            n = read = 0       # replaced before it was read, and never read now: not part of what is waiting
        # a superseded file (a page edit's old file, an earlier issue) is not part of the set's count: a rotated 43-sheet
        # file read 86 (retest G17). It is still listed, with superseded_by, as before.
        if not f.get("superseded_by"):
            pages_total += n
            pages_read += read
        totals_known = totals_known and (n > 0 or bool(f.get("superseded_by")))
        err = file_error(project_dir, f["sha256"]) if pages is None else ""
        out_files.append({"name": f["name"], "sha256": f["sha256"], "indexed": pages is not None, "pages": n,
                          "pages_read": read, **({"error": err} if err else {}),
                          **({"reading_degraded": entry["reading_degraded"]} if entry.get("reading_degraded") else {}),
                          **({"superseded_by": f["superseded_by"]} if f.get("superseded_by") else {})})
        if pages is None:
            if sheets and free_mode and n:
                # no reading without the Plan Indexer: each page is listed by its file name and page number, with the
                # scale the estimator set on the canvas (roofing trade check 2026-11-21: a hand-set 1/8" sheet read
                # "Scale not read" in Documents)
                stem = Path(f["name"]).stem
                # The free open-source readers (os_reading.py, owner decision 2026-11-24) read each page's title-block
                # number and printed scale note, as the open-source app does; the summary only shows what they have
                # read already and starts them in the background otherwise. Titles stay the Plan Indexer's.
                import os_reading
                import sheet_classifier
                # the full read, else the light read the addenda flow / upload made (sheet_identity): never read here
                full_pages = os_reading.peek_file_pages(project_id, f["name"], f["sha256"])
                got_pages = full_pages or os_reading.file_overview(
                    project_id, {"name": f["name"], "path": str(project_dir / "source" / f["name"]), "sha256": f["sha256"]}, read=False) or []
                free = {p["page"]: p for p in got_pages}
                if not full_pages:
                    free_pending = os_reading.warm(project_id) or free_pending
                for page in range(1, n + 1):
                    key = sheet_key(f["name"], page)
                    got = free.get(page) or {}
                    printed = got.get("detected_scale")
                    spans = got.get("spans") or []
                    cls = {}
                    if got:
                        raw_txt = " ".join(str(s.get("text") or "") for s in spans)
                        cls = sheet_classifier.classify_sheet(sheet_no=got.get("sheet_number") or "", title="", text=raw_txt)
                    out_sheets.append({"sheet_id": key, "file": f["name"], "page": page,
                                       "sheet_no": got.get("sheet_number") or "", "title": f"{stem} p.{page}",
                                       "named_from_file": True,
                                       "scale": hand_scales.get(sheet_key(f["name"], page)) or (
                                           {"label": printed["label"], "upp": printed["upp"], "multi": bool(printed.get("multi")),
                                            "set_by": "printed", "source": os_reading.SOURCE} if printed else None),
                                       "has_text": bool(spans or got.get("has_text")), "shx_labels": 0,
                                       **cls,
                                       **({"read_by": os_reading.SOURCE} if got else {}),
                                       **({"superseded_by": f["superseded_by"]} if f.get("superseded_by") else {})})
            continue
        if not f.get("superseded_by"):
            pages_indexed += len(pages)
        for p in pages:
            key = sheet_key(f["name"], int(p["page"]))
            shx += int(p.get("shx_labels") or 0)
            if not p.get("has_text"):
                scanned.append(key)
            failures = [engine for engine in (p.get("reading") or {}).get("engines", [])
                        if engine.get("status") in {"failed", "partial"}]
            if failures:
                unread.append({"sheet_id": key, "failures": failures})
            if sheets:
                t = titles.get(int(p["page"])) or {}
                out_sheets.append({
                    "sheet_id": key, "file": f["name"], "page": int(p["page"]),
                    "sheet_no": p.get("sheet_no") or t.get("sheet_no") or "",
                    "title": t.get("title") or "",
                    "scale": p.get("scale"), "has_text": bool(p.get("has_text")),
                    "shx_labels": int(p.get("shx_labels") or 0),
                    **({"reading": p["reading"]} if p.get("reading") else {}),
                    **({"superseded_by": f["superseded_by"]} if f.get("superseded_by") else {}),
                })
    uploaded = _uploaded_pages(project_dir, record, {f["name"]: f["pages"] for f in out_files})
    if out_sheets:
        _page_lineage(record, out_sheets)
        _resolved_identities(project_id, out_sheets)
        import sheet_index
        for row in out_sheets:
            row["sheet_no"] = sheet_index.full_sheet_no(row.get("sheet_no"), row.get("file"))
        import sheet_names
        sheet_names.apply_to_rows(project_id, out_sheets)   # a name a person gave wins (the canvas shows the same)
    # a plain upload whose sheet numbers the set already has: Documents offers to record it as an addendum
    try:
        maybe_revisions = possible_revisions(record, out_sheets) if sheets else []
    except Exception:   # noqa: BLE001 - the offer is a hint; the sheet list stands without it
        log.warning("plan index: possible revisions unreadable for %s", project_id, exc_info=True)
        maybe_revisions = []
    # the sheets are stored from the job's early result while its final result (search index, record) is still coming
    sheets_read_early = bool(files) and indexer.get("state") == "pending" and bool(indexer.get("sheets_ready")) \
        and _graph_path(project_dir).exists() \
        and all(f["indexed"] or f.get("superseded_by") for f in out_files)
    card = None
    if not files:
        status = "empty"
    elif locked and not any(f["indexed"] for f in out_files):
        status = "locked"
    elif free_mode and indexer.get("state") == "needs_card" and plan_indexer_client.waiting_for_card(project_dir, files):
        # the company has the Plan Indexer but no card: read free, like a set without it, with this set's price and
        # "Add a card" in place of the refusal (the frontend's locked card, code card_required)
        status = "locked"
        card = _card_detail(_new_pages(project_dir, files, pages_total), indexer)
    elif free_mode and indexer.get("state") == "needs_ok" and plan_indexer_client.waiting_for_cost_ok(project_dir, files):
        # billed per page with a card on file, and the person has not been told the price: read free meanwhile, and ask
        # once (the frontend's locked card, code cost_ok_required: the price, then "Read it"), for the new pages only
        status = "locked"
        card = _cost_ok_detail(_new_pages(project_dir, files, pages_total), project_id)
    elif not available():
        status = "unavailable"
    elif files and _indexer_stopped(project_dir, files):
        status = "stopped"       # Stop indexing: shown at once, even while the pass that was polling winds down
    elif sheets_read_early:
        # the Plan Indexer handed back the sheets (its early result) and is building its search index: the plans are read
        # (owner 2026-12-11: the reading screen closes here), and "search" says the search is still finishing
        status = "ready"
    elif running(project_id):
        status = "indexing"
    elif st.get("state") == "error":
        status = "error"
        # a pass that failed is tried again after a while, never on every status poll (each poll answered "indexing" with
        # the error, for good): the set's own refusal or failure says it in the Plan Indexer's words when it has one
        failed = indexer_failed(project_dir, files) if files and not locked else ""
        st = {**st, "error": failed or st.get("error") or "Reading the plans failed. It tries again in a minute."}
        indexer_wait = indexer_wait or max(0, int(float(st.get("failed_at") or 0) + PASS_RETRY_S - time.time() + 0.999))
    elif files and not locked and any(not f["indexed"] and not f.get("superseded_by") for f in out_files) \
            and indexer_failed(project_dir, files):
        # the Plan Indexer refused or failed the set: said, never an endless "Reading sheets", also when part of it was
        # read before (e2e 2026-11-25: a second plan file over the monthly limit read "93 of 164 pages read" for good)
        status = "error"
        st = {**st, "error": indexer_failed(project_dir, files)}
    elif not locked and (any(not f["indexed"] and not f.get("error") and not f.get("superseded_by") for f in out_files)
                         or is_stale(project_dir, record)):
        # a locked set is never "stale": a pass could read nothing of it, and each status poll ran one (live 2026-12-15)
        status = "stale"
    else:
        status = "ready"
    return {
        "state": status,
        **({"error": st.get("error")} if status == "error" and st.get("error") else {}),
        **({"retry_in": indexer_wait} if status == "error" and indexer_wait else {}),
        **({"locked": card or _locked_detail()} if locked or card else {}),
        # locked: the free open-source readers stand in for what the open-source app reads (os_reading.py)
        **({"free_reading": {"source": "open_source_reader", "state": "reading" if free_pending else "ready",
                             "reads": ["page text", "search", "sheet numbers", "printed scales", "sheet graph",
                                       "room-finish schedules", "room labels", "door swings"]}} if free_mode and sheets else {}),
        "files": out_files, "files_indexed": sum(1 for f in out_files if f["indexed"]),
        "pages_indexed": pages_indexed, "pages_total": pages_total,
        # the pages a new Plan Indexer job would read and bill: only the files no job read yet (B16, live test 2026-12-14)
        "pages_new": _new_pages(project_dir, files, pages_total) if files else 0,
        # the Plan Indexer did not run (stopped, or it failed or was refused): "Read this set" offers it again with this
        # price (live test 2026-12-14: nothing in a project offered to run it)
        **({"quote": _set_quote(_new_pages(project_dir, files, pages_total))} if files and status in ("stopped", "error") else {}),
        # the Plan Indexer is reading the upload: what this read costs, or the free pages it uses, said as it starts (QA
        # 2026-12-15: a 1-page upload was billed the $2.00 minimum and the screen named no price)
        **({"read_quote": _set_quote(_new_pages(project_dir, files, pages_total))}
           if files and status == "indexing" and (st.get("progress") or {}).get("stage") == "indexer" else {}),
        "pages_read": pages_read, "pages_total_known": totals_known, **uploaded,
        "files_total": len(out_files), "files_queued": queued if status in ("indexing", "stale") else 0,
        "progress": st.get("progress") if status == "indexing" else None,
        # the plans are read, their search index is still being built (plan_indexer_client.search_state)
        **({"search": "indexing"} if sheets_read_early else {}),
        # when this pass started (epoch s): the bar shows how long the Plan Indexer has been reading
        **({"started_at": st.get("started_at")} if status == "indexing" and st.get("started_at") else {}),
        # when the Plan Indexer's progress last moved (epoch s): the bar says a job that stopped moving has stalled
        **({"progress_at": st.get("progress_at")} if status == "indexing" and st.get("progress_at") else {}),
        "graph_degraded": bool(st.get("graph_degraded")),
        "scanned_pages": scanned, "shx_labels": shx,
        **({"titles_unread": titles_unread} if titles_unread else {}),
        **({"unread_pages": unread} if _reading_suffix() else {}),
        "graph": _graph_summary(_graph(project_dir)) if not free_mode else None,
        "indexer": indexer,
        "legends": _legends_summary(project_dir, st) if not free_mode else None,
        "source_read_recovery": {
            "index_completion_required": False,
            "tools": ["read_sheet_text", "get_sheet_image"],
            "files": [{"name": f["name"], "pages_known": f["pages"],
                       "original_available": (project_dir / "source" / Path(f["name"]).name).is_file()}
                      for f in out_files if not f.get("superseded_by")],
            "instruction": "An incomplete index is not a missing original. Read referenced uploaded pages directly with file.pdf#page (one-based). Native text may be empty on scans; use a legible source crop. Index coverage and source-reading coverage remain separate.",
        },
        **({"sheets": out_sheets, "possible_revisions": maybe_revisions} if sheets else {}),
    }


# ── search over the index ───────────────────────────────────────────────────

def _compact(s: str) -> tuple[str, list[int]]:
    """The line without spaces, with each kept character's index in the line."""
    chars, idx = [], []
    for i, ch in enumerate(s):
        if not ch.isspace():
            chars.append(ch)
            idx.append(i)
    return "".join(chars), idx


def search_pages(pages: list, needle: str, page_cap: int):
    """Hits per page: (page, [(bbox_norm, line text, start, end)…], count).
    A match is a run of characters on one printed line, case-insensitive,
    whitespace-tolerant (so "M-121A" drawn as three runs, or "MENS RESTROOM"
    split across two text items, is one hit)."""
    n = re.sub(r"\s+", " ", needle).strip().upper()
    nc = n.replace(" ", "")
    grouped = any(c.isdigit() for c in nc)      # a grouped mark's members all carry digits (grouped_marks.matches)
    for p in pages:
        items = p.get("items") or []
        found = []
        count = 0
        lines = p.get("lines") or []
        for li, line in enumerate(lines):
            text, cover = line[0], line[1]
            nxt = line[2] if len(line) > 2 else -1
            up = text.upper()
            spans = []
            at = up.find(n)
            while at != -1:
                spans.append((at, at + len(n)))
                at = up.find(n, at + max(1, len(n)))
            if not spans and nc and nc != n and nc in "".join(up.split()):   # the index map only for a line that holds it
                comp, idx = _compact(up)
                at = comp.find(nc)
                while at != -1:
                    spans.append((idx[at], idx[at + len(nc) - 1] + 1))
                    at = comp.find(nc, at + len(nc))
            from grouped_marks import matches as grouped_matches
            for start,end in (grouped_matches(text,needle) if grouped else ()):
                spans=[(a,b) for a,b in spans if not (a<end and b>start)]
                spans.append((start,end))
            # a phrase broken onto the line printed directly under this one
            if 0 <= nxt < len(lines) and " " in n:
                joined = up + " " + lines[nxt][0].upper()
                at = joined.find(n)
                while at != -1:
                    if at < len(up) < at + len(n):
                        spans.append((at, at + len(n)))
                    at = joined.find(n, at + 1)
                if any(e > len(up) for _, e in spans):
                    off = len(up) + 1
                    cover = list(cover) + [(i, a + off, b + off) for i, a, b in lines[nxt][1]]
                    text = text + " " + lines[nxt][0]
            for s, e in spans:
                count += 1
                if len(found) >= page_cap:
                    continue
                boxes = [items[i][1:5] for i, a, b in cover if a < e and b > s and i < len(items)]
                if not boxes:
                    continue
                bbox = [min(b[0] for b in boxes), min(b[1] for b in boxes),
                        max(b[2] for b in boxes), max(b[3] for b in boxes)]
                found.append((bbox, text, s, e))
        if count:
            yield p, found, count
