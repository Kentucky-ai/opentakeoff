"""Storage, version key and refresh of `projects/<id>/index/record.json.gz`.

The project record is built by the Plan Indexer, a paid Kentucky AI feature (plan_indexer_client.py): the free app
stores what it returns and reads it here. Nothing in this build composes a record. When the person's own inputs that
feed the record change (the canvas, the schedule review, record corrections) the stored record is marked stale and the
Plan Indexer is asked to rebuild those parts in the background; without the Plan Indexer the stored record stays as
it was, and a project that never had one has none (every reader treats that as "Add Plan Indexer").
"""
from __future__ import annotations
import durable

import gzip
import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import inputs

log = logging.getLogger("spline.project_record")

SCHEMA = "opentakeoff.project_record.v1"
PARTS = ("plans", "specs", "canvas")
_LOCKS: dict[str, threading.RLock] = {}
_GUARD = threading.Lock()
_CACHE: dict[str, tuple[tuple, dict]] = {}
_STAMPS: dict[str, tuple] = {}


def record_path(project_dir: Path) -> Path:
    return Path(project_dir) / "index" / "record.json.gz"


def corrections_path(project_dir: Path) -> Path:
    return Path(project_dir) / "record_corrections.json"


def _lock(project_dir: Path):
    with _GUARD:
        return _LOCKS.setdefault(str(project_dir), threading.RLock())


# ── key ─────────────────────────────────────────────────────────────────────

def _stat(path: Path):
    try:
        st = path.stat()
        return [st.st_size, st.st_mtime_ns]
    except OSError:
        return None


def _canvas_rev(project_dir: Path) -> int:
    path = inputs.canvas_path(project_dir)
    stamp = _stat(path)
    try:
        from collab.config import read_enabled
        if read_enabled(project_dir.name):
            doc, _ = inputs.canvas(project_dir)
            return int(doc.get("rev") or 0)
    except Exception:   # noqa: BLE001
        pass
    if stamp is None:
        return 0
    cached = _STAMPS.get(str(path))
    if cached and cached[0] == tuple(stamp):
        return cached[1]
    doc = inputs._json(path) or {}
    rev = int(doc.get("rev") or 0) if isinstance(doc, dict) else 0
    _STAMPS[str(path)] = (tuple(stamp), rev)
    return rev


def current_key(project_dir: Path, project: dict | None = None) -> dict:
    """The local inputs the stored record was built against: a change marks those parts stale."""
    project_dir = Path(project_dir)
    pointers = inputs._workspace_json(project_dir / "specifications" / "active.json", {}) or {}
    spec_generation = {sha: (p or {}).get("generation_id") for sha, p in sorted(pointers.items())} if isinstance(pointers, dict) else {}
    return {"sources": {"spec_generation": spec_generation, "canvas_rev": _canvas_rev(project_dir),
                        "schedule_review": _stat(project_dir / "schedule_review.json"),
                        "corrections": _stat(corrections_path(project_dir))}}


def stale_parts(record: dict | None, key: dict) -> list[str]:
    """The parts of a stored record whose local inputs changed since the Plan Indexer built it."""
    if not record:
        return []
    old, new = (record.get("local_key") or {}).get("sources") or {}, key["sources"]
    if not old:
        return []
    out = []
    if old.get("spec_generation") != new["spec_generation"]:
        out.append("specs")
    if old.get("canvas_rev") != new["canvas_rev"]:
        out.append("canvas")
    if old.get("schedule_review") != new["schedule_review"] or old.get("corrections") != new["corrections"]:
        out.append("derive")
    return out


# ── read / write ────────────────────────────────────────────────────────────

def load(project_dir: Path) -> dict | None:
    path = record_path(project_dir)
    stamp = _stat(path)
    if stamp is None:
        return None
    hit = _CACHE.get(str(path))
    if hit and hit[0] == tuple(stamp):
        return hit[1]
    record = inputs._json(path, gz=True)
    if not isinstance(record, dict):
        return None
    if len(_CACHE) > 8:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[str(path)] = (tuple(stamp), record)
    return record


def _write(project_dir: Path, record: dict) -> None:
    path = record_path(project_dir)
    if not Path(project_dir).is_dir():
        return          # the project was deleted meanwhile: never re-create its folder
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(gzip.compress(json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode(), 6))
    durable.replace(tmp, path)
    stamp = _stat(path)
    if stamp:
        _CACHE[str(path)] = (tuple(stamp), record)


def corrections(project_dir: Path) -> list[dict]:
    data = inputs._workspace_json(corrections_path(project_dir), None)
    rows = (data or {}).get("corrections") if isinstance(data, dict) else None
    return [r for r in rows or [] if isinstance(r, dict)]


def save_corrections(project_dir: Path, rows: list[dict]) -> None:
    payload = {"version": 1, "corrections": rows}
    try:
        from collab import workspace
        workspace.write_json(corrections_path(project_dir), payload)
        return
    except ImportError:
        pass
    path = corrections_path(project_dir)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False))
    durable.replace(tmp, path)


# ── build ───────────────────────────────────────────────────────────────────

def save(project_dir: Path, record: dict, *, inputs_sent: bool = True) -> None:
    """Store a record the Plan Indexer returned, stamped with the local inputs it answered for. An index job's record
    (inputs_sent False) answered for none: the job carries the plans only, never the canvas, schedule review or
    corrections, so it is stamped as built without them and a project that has them reads stale and is refreshed with
    them (flooring trade check 2026-11-21: a set indexed after its takeoff had no conditions in its record, and the
    Assistant said CPT1, CPT2, LVT1 and LVT2 did not exist)."""
    key = current_key(Path(project_dir))
    if not inputs_sent:
        key = {"sources": {**key["sources"], "canvas_rev": 0, "schedule_review": None, "corrections": None}}
    with _lock(Path(project_dir)):
        record = {**keep_other_parts(Path(project_dir), load(Path(project_dir)), record), "local_key": key}
        _write(Path(project_dir), record)


# the source keys each part of a record was built from (the record's key.sources)
_PART_SOURCES = {"plans": ("plan_sha256s", "graph", "legends", "doors", "door_reader", "windows", "walls"),
                 "specs": ("spec_generation",)}


def _sources_present(project_dir: Path, entities: dict) -> bool:
    """Every file an entity was read from is still one of the project's uploads."""
    names = {str(sid).split("#", 1)[0] for e in entities.values() if isinstance(e, dict) for sid in e.get("sheet_ids") or []}
    return all((project_dir / "source" / n).is_file() for n in names if n)


def keep_other_parts(project_dir: Path, stored: dict | None, new: dict) -> dict:
    """A Plan Indexer job answers for the documents IT was sent: the drawings job's record has no spec part ("none
    uploaded") and a spec book's job has no plans part ("no plan graph", state "failed"). Storing one must not throw
    away the other's part (platform e2e 2026-11-24, X2534: the spec book's record, stored last, replaced the drawings'
    ready record, and every room, door and schedule answer said "not in the project record"). A part the new record
    left empty keeps the stored one, with its entities and links, while the files it was read from are still uploaded."""
    if not isinstance(stored, dict) or not isinstance(new, dict):
        return new
    new_parts, old_parts = dict(new.get("parts") or {}), stored.get("parts") or {}
    entities, links = dict(new.get("entities") or {}), dict(new.get("links") or {})
    sources = dict(((new.get("key") or {}).get("sources")) or {})
    old_sources = ((stored.get("key") or {}).get("sources")) or {}
    kept = []
    for part, fields in _PART_SOURCES.items():
        np, op = new_parts.get(part) or {}, old_parts.get(part) or {}
        if np.get("entities") or not op.get("entities") or not isinstance(op.get("entities"), dict):
            continue
        if not _sources_present(project_dir, op["entities"]):
            continue                      # its files were removed: the part goes with them
        new_parts[part] = op
        for eid, e in op["entities"].items():
            entities.setdefault(eid, e)
        for lid, link in (op.get("links") or {}).items():
            links.setdefault(lid, link)
        for f in fields:
            if not sources.get(f) and old_sources.get(f):
                sources[f] = old_sources[f]
        kept.append(part)
    if not kept:
        return new
    out = {**new, "parts": new_parts, "entities": entities, "links": links}
    if new.get("key"):
        out["key"] = {**new["key"], "sources": sources}
    if out.get("state") == "failed" and not any(isinstance(p, dict) and (p.get("report") or {}).get("failed")
                                                for p in new_parts.values()):
        out["state"] = stored.get("state") or "ready"
    log.info("project record: kept the stored %s part(s) the new record did not carry", ", ".join(kept))
    return out


def build(project_dir: Path, *, parts=PARTS, trigger: str = "", **_ignored) -> dict | None:
    """Ask the Plan Indexer to rebuild ``parts`` now (a correction, a review); returns the stored record either way."""
    project_dir = Path(project_dir)
    with _lock(project_dir):
        try:
            import plan_indexer_client
            # the person's own inputs, each document as it is stored (the service's derive and canvas parts read them)
            payload = {"schedule_review": inputs._json(project_dir / "schedule_review.json"),
                       "corrections": inputs._workspace_json(corrections_path(project_dir), None),
                       "canvas": inputs._json(inputs.canvas_path(project_dir))}
            fresh = plan_indexer_client.refresh_record(project_dir, set(parts) or {"derive"}, payload)
        except Exception:   # noqa: BLE001 - the stored record keeps serving
            log.warning("project record: refresh failed for %s", project_dir.name, exc_info=True)
            fresh = None
        return fresh or load(project_dir)


def not_built() -> dict:
    """What a project whose record the Plan Indexer has not built yet reads as: an empty record, state "not_built"."""
    return {"entities": {}, "links": {}, "conflicts": [], "unresolved": [], "resolved": [], "parts": {}, "state": "not_built"}


def ensure_or_empty(project_dir: Path) -> dict:
    """ensure(), or not_built() before the first record: a reader answers "not in the record" instead of failing
    (every /record-answer op raised on None and returned 500 to the Assistant, integration journey 2026-11-20)."""
    return ensure(project_dir) or not_built()


def ensure(project_dir: Path) -> dict | None:
    """The stored record. Parts whose local inputs changed are refreshed in the background, never waited on."""
    project_dir = Path(project_dir)
    record = load(project_dir)
    stale = stale_parts(record, current_key(project_dir))
    if stale:
        refresh_dir(project_dir, stale[0])
        for part in stale[1:]:
            refresh_dir(project_dir, part)
    return record


# ── refresh hooks ───────────────────────────────────────────────────────────

_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="project-record")
_DIRTY: dict[str, set] = {}
_DIRTY_GUARD = threading.Lock()
DEBOUNCE_S = float(os.environ.get("OTP_RECORD_DEBOUNCE_S", "1.5"))


def refresh(project_id: str, part: str) -> bool:
    """Mark `part` (specs | review | canvas | takeoff | plans) dirty and ask the Plan Indexer to rebuild it in the
    background. A project without a stored record is left alone."""
    try:
        import store
        if not store.is_safe_id(project_id):
            return False
        project_dir = store.PROJECTS_DIR / project_id
    except Exception:   # noqa: BLE001
        return False
    return refresh_dir(project_dir, part)


def refresh_dir(project_dir: Path, part: str) -> bool:
    """refresh() for a project's directory."""
    if not record_path(project_dir).exists() or os.environ.get("OTP_RECORD_REFRESH", "background") == "off":
        return False
    name = {"review": "derive", "schedule": "derive", "takeoff": "canvas", "conditions": "canvas"}.get(part, part)
    with _DIRTY_GUARD:
        first = str(project_dir) not in _DIRTY
        _DIRTY.setdefault(str(project_dir), set()).add(name)
    if os.environ.get("OTP_RECORD_REFRESH") == "sync":
        _drain(str(project_dir), delay=0)
        return True
    if first:
        _POOL.submit(_drain, str(project_dir), DEBOUNCE_S)
    return True


def _drain(path: str, delay: float) -> None:
    if delay:
        time.sleep(delay)
    with _DIRTY_GUARD:
        parts = _DIRTY.pop(path, set())
    if not parts:
        return
    try:
        if not Path(path, "index").exists():
            return
        build(Path(path), parts=tuple(sorted(parts)), trigger="refresh:" + ",".join(sorted(parts)))
    except Exception:   # noqa: BLE001 - a refresh never breaks the write that triggered it
        log.warning("project record refresh failed for %s", path, exc_info=True)
