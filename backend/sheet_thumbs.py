"""Gallery thumbnails rendered on the server.

The plan-set gallery drew every thumbnail in the browser: it downloaded the whole source PDF (often hundreds of MB)
before the first card could paint, then rasterized each sheet with pdf.js at the card's device pixels. Here a page is
drawn once, at the width the gallery asks for, by the same pdf.js with the same options and WebP encoding
(mcp/scripts/sheet_thumbs.mjs), stored beside the index by the file's content hash, and served as a small immutable
image. Drawing runs in long-lived Node processes, off the API's interpreter.
"""
from __future__ import annotations

import json
import os
import queue
import re
import platform_compat
import subprocess
import sys
import threading
from pathlib import Path

MIN_W, MAX_W = 64, 2048
RENDER_TIMEOUT_S = 90.0
_SCRIPT = Path(__file__).resolve().parent.parent / "mcp" / "scripts" / "sheet_thumbs.mjs"
_KEY = re.compile(r"[0-9a-f]{16,64}")
# A renderer that has drawn a scanned sheet holds the page's decoded image for as long as it lives (one reached 1 GB on a
# 12-page set of photographed sheets, three of them 3 GB). Past this size it is ended after the reply and the next draw
# starts a fresh one; the picture is the same, only the idle memory is given back. OTP_THUMB_RECYCLE_MB=0 never recycles.
RECYCLE_BYTES = int(float(os.environ.get("OTP_THUMB_RECYCLE_MB", "600") or 0) * 1024 * 1024)
# Renderer processes. Two left a 100-page set queueing behind a few cold pages while the gallery's three requests
# timed out (Office Building, 2026-10-27: most cards ended on "No preview"). OTP_THUMB_WORKERS sizes it per deployment.
_WORKERS = max(1, min(8, int(os.environ.get("OTP_THUMB_WORKERS", "3") or 3)))


class ThumbnailUnavailable(RuntimeError):
    """The renderer could not draw this page (no Node, a crash, a timeout): the gallery draws it itself."""


class _Renderer:
    def __init__(self, *command: str):
        self.proc = subprocess.Popen(list(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def draw(self, path: Path, page: int, width: int, out: Path) -> dict:
        self.proc.stdin.write(json.dumps({"path": str(path), "page": page, "width": width, "out": str(out)}) + "\n")
        self.proc.stdin.flush()
        ready = platform_compat.wait_readable(self.proc.stdout, RENDER_TIMEOUT_S)   # no select() on Windows pipes
        line = self.proc.stdout.readline() if ready else ""
        if not line:
            self.close()
            raise ThumbnailUnavailable("renderer did not answer")
        reply = json.loads(line)
        grown = reply.pop("rss", 0) or 0   # the renderer's size, not part of the reply the callers see
        if RECYCLE_BYTES and grown > RECYCLE_BYTES:
            self.close()   # alive() is now False: _draw puts the slot back and the next draw starts a new process
        return reply

    def close(self) -> None:
        try:
            self.proc.kill()
            self.proc.wait(timeout=5)
        except Exception:   # noqa: BLE001
            pass


_PDFIUM_SCRIPT = Path(__file__).resolve().parent / "sheet_thumbs_pdfium.py"
# PDFium draws first: it decodes a scanned sheet's JPEG at thumbnail size, where pdf.js decodes it whole in JavaScript
# (105 pages of the public sets: 63 s of drawing in pdf.js, 10 s in PDFium). A page PDFium cannot draw goes to pdf.js.
# OTP_THUMB_ENGINE=pdfjs draws everything in pdf.js, as before.
_USE_PDFIUM = os.environ.get("OTP_THUMB_ENGINE", "pdfium").strip().lower() != "pdfjs"
_IDLE: "queue.Queue[_Renderer | None]" = queue.Queue()        # PDFium workers
_IDLE_NODE: "queue.Queue[_Renderer | None]" = queue.Queue()   # pdf.js workers (the fallback)
for _ in range(_WORKERS):
    _IDLE.put(None)   # a slot; its process starts on first use
    _IDLE_NODE.put(None)


def _run(pool: "queue.Queue[_Renderer | None]", command: tuple, path: Path, page: int, width: int, out: Path) -> dict:
    renderer = pool.get()
    try:
        if renderer is None or not renderer.alive():
            renderer = _Renderer(*command)
        return renderer.draw(path, page, width, out)
    except (OSError, ValueError, ThumbnailUnavailable) as error:
        if renderer is not None:
            renderer.close()
        renderer = None
        raise ThumbnailUnavailable(str(error)) from error
    finally:
        pool.put(renderer)


def _draw(path: Path, page: int, width: int, out: Path) -> dict:
    if _USE_PDFIUM and _PDFIUM_SCRIPT.is_file():
        try:
            reply = _run(_IDLE, (sys.executable, str(_PDFIUM_SCRIPT)), path, page, width, out)
            if reply.get("ok") or reply.get("missing"):
                return reply
        except ThumbnailUnavailable:
            pass   # PDFium's worker could not run: pdf.js draws it
    import plan_index
    node = plan_index.node_bin()
    if not node or not _SCRIPT.is_file():
        raise ThumbnailUnavailable("node unavailable")
    return _run(_IDLE_NODE, (node, str(_SCRIPT)), path, page, width, out)


def source_key(record: dict, name: str, st: os.stat_result) -> str:
    """The cache key for a source file: its upload hash, else its size and mtime."""
    sha = next((str(f.get("sha256") or "") for f in record.get("source_files") or []
                if isinstance(f, dict) and f.get("name") == name), "")
    return sha if _KEY.fullmatch(sha) else f"{st.st_size:016x}{st.st_mtime_ns:016x}"


def cache_path(project_dir: Path, key: str, page: int, width: int) -> Path:
    return project_dir / "index" / "thumbs" / f"{key}.p{page}.w{width}.webp"


def thumbnail(project_dir: Path, source: Path, key: str, page: int, width: int) -> bytes:
    """The cached thumbnail, drawing (and storing) it on a miss. ``key`` names the source's bytes. Raises
    FileNotFoundError / IndexError for a missing file or page, ThumbnailUnavailable when it cannot be drawn."""
    if not _KEY.fullmatch(key):
        raise ValueError("bad source key")
    width = max(MIN_W, min(MAX_W, int(width)))
    cached = cache_path(project_dir, key, page, width)
    try:
        return cached.read_bytes()
    except OSError:
        pass
    if not source.is_file():
        raise FileNotFoundError(str(source))
    import plan_index
    if not plan_index._project_exists(project_dir):   # never re-create a deleted project's folder
        raise FileNotFoundError(str(project_dir))
    # one draw per page: a second request for a page being drawn (the gallery's retry, a second viewer) waits for the
    # first one's file instead of taking another renderer for the same picture
    with _DRAWING_LOCK:
        mine = cached not in _DRAWING
        done = _DRAWING.setdefault(cached, threading.Event())
    if not mine:
        done.wait(RENDER_TIMEOUT_S)
        try:
            return cached.read_bytes()
        except OSError:
            raise ThumbnailUnavailable("the page is still being drawn") from None
    try:
        return _draw_once(source, page, width, cached)
    finally:
        with _DRAWING_LOCK:
            _DRAWING.pop(cached, None)
        done.set()


_DRAWING: dict = {}
_DRAWING_LOCK = threading.Lock()


def _draw_once(source: Path, page: int, width: int, cached: Path) -> bytes:
    cached.parent.mkdir(parents=True, exist_ok=True)
    out = cached.with_name(f"{cached.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        reply = _draw(source, page, width, out)
        if not reply.get("ok"):
            if reply.get("missing"):
                raise IndexError(reply.get("error") or "page not found")
            raise ThumbnailUnavailable(reply.get("error") or "render failed")
        data = out.read_bytes()
        os.replace(out, cached)
        return data
    finally:
        out.unlink(missing_ok=True)


# With OTP_THUMB_PREWARM=1, after an index pass the set's thumbnails are drawn in the background at the widths the
# gallery asks for (a 1x and a 2x screen), so even the first gallery visit after an upload paints from the cache. One
# page at a time, in drawing order, leaving the other renderer free for a gallery that is open now. Off by default
# (release review 2026-10-26): two renders of every page after every index pass is background CPU and disk on every
# tenant for sets nobody may open; without it a page is drawn once, the first time a gallery shows it, then cached.
PREWARM_WIDTHS = (640, 1280)
_PREWARMING: set[str] = set()
_PREWARM_LOCK = threading.Lock()


def prewarm(project_id: str) -> None:
    if os.environ.get("OTP_THUMB_PREWARM", "0") != "1":
        return
    with _PREWARM_LOCK:
        if project_id in _PREWARMING:
            return
        _PREWARMING.add(project_id)
    threading.Thread(target=_prewarm, args=(project_id,), name=f"thumbs-{project_id}", daemon=True).start()


def _prewarm(project_id: str) -> None:
    import logging
    import plan_index
    import store
    try:
        project_dir = store.PROJECTS_DIR / project_id
        record = store.get_project(project_id) or {}
        for width in PREWARM_WIDTHS:
            for f in plan_index.plan_files(project_dir, record):
                if f.get("superseded_by"):
                    continue
                source = project_dir / "source" / Path(f["name"]).name
                pages = plan_index.pages_for(project_dir, f["sha256"]) or []
                key = source_key(record, source.name, source.stat())
                for page in range(1, len(pages) + 1):
                    if not plan_index._project_exists(project_dir):
                        return
                    try:
                        thumbnail(project_dir, source, key, page, width)
                    except (IndexError, ValueError):
                        continue
    except ThumbnailUnavailable:
        pass   # no renderer here: the gallery draws its own
    except Exception:   # noqa: BLE001 - a warm-up never fails the index
        logging.getLogger("spline.thumbs").warning("thumbnail warm-up stopped for %s", project_id, exc_info=True)
    finally:
        with _PREWARM_LOCK:
            _PREWARMING.discard(project_id)
