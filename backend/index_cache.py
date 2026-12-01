"""The workspace's index outputs by content: a plan file uploaded again (a new project, a copy, the same set re-sent)
recalls what an earlier project already read from the same bytes instead of reading every page again (live
2026-10-29: the same Office Building set indexed from scratch three times in one hour on one workspace). Every output kept
here is a pure function of the file's bytes and name at the version its own file name carries (pages, titles, text
coverage) or its record states (legends), so a recalled output is the one a fresh read would write."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
from pathlib import Path

log = logging.getLogger("spline")
MAX_ENTRIES = int(os.environ.get("OTP_INDEX_CACHE_ENTRIES", "48"))


def _root() -> Path:
    import store
    return Path(store.PROJECTS_DIR).parent / ".index_cache"


def _key(sha: str, name: str) -> str:
    return f"{sha}-{hashlib.sha1(Path(name).name.encode()).hexdigest()[:12]}"


def _place(src: Path, dst: Path) -> None:
    """dst as a copy of src, atomically; a hard link where the volume allows (every writer replaces, never edits)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        os.link(src, tmp)
    except OSError:
        shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def recall(sha: str, name: str, target: Path) -> bool:
    """Place the kept output named like ``target`` (its file name carries the version) at ``target``."""
    if not sha or os.environ.get("OTP_INDEX_CACHE", "on") == "off":
        return False
    src = _root() / _key(sha, name) / Path(target).name
    if not src.is_file():
        return False
    try:
        _place(src, Path(target))
        os.utime(src.parent)
        return True
    except OSError:
        log.warning("index cache: %s not recalled", src, exc_info=True)
        return False


def keep(sha: str, name: str, source: Path) -> None:
    """Keep an output just written for the next project with these bytes. Never raises."""
    if not sha or os.environ.get("OTP_INDEX_CACHE", "on") == "off":
        return
    try:
        folder = _root() / _key(sha, name)
        _place(Path(source), folder / Path(source).name)
        _prune()
    except OSError:
        log.warning("index cache: %s not kept", source, exc_info=True)


def forget(sha: str, name: str, filename: str) -> None:
    """Drop one kept output (a re-read must not be answered with the read it replaces). Never raises."""
    if not sha:
        return
    try:
        (_root() / _key(sha, name) / Path(filename).name).unlink(missing_ok=True)
    except OSError:
        log.warning("index cache: %s of %s not forgotten", filename, name, exc_info=True)


def recall_json(sha: str, name: str, label: str) -> dict | None:
    if not sha or os.environ.get("OTP_INDEX_CACHE", "on") == "off":
        return None
    try:
        return json.loads((_root() / _key(sha, name) / f"{label}.json").read_text())
    except (OSError, ValueError):
        return None


def keep_json(sha: str, name: str, label: str, doc: dict) -> None:
    if not sha or os.environ.get("OTP_INDEX_CACHE", "on") == "off":
        return
    try:
        folder = _root() / _key(sha, name)
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f".{label}.{os.getpid()}.{threading.get_ident()}.tmp"
        tmp.write_text(json.dumps(doc, separators=(",", ":")))
        os.replace(tmp, folder / f"{label}.json")
        _prune()
    except OSError:
        log.warning("index cache: %s of %s not kept", label, name, exc_info=True)


def _prune() -> None:
    """The MAX_ENTRIES most recently used files' outputs are kept; older ones go."""
    try:
        entries = sorted((p for p in _root().iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return
    for old in entries[MAX_ENTRIES:]:
        shutil.rmtree(old, ignore_errors=True)
