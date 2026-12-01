"""Each plan sheet's printed scale as the Plan Indexer read it with the set (its result's drawings.scale_reads: the
printed note, then the dimensions measured against their lines), kept per source file content and page, so a takeoff
and a chat turn answer from it without reading the sheet. A re-uploaded file or a change to the reading rules
(RULES_VERSION) needs the set indexed again; nothing is read here."""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

import store


# The reading rules' version, set by hand: bump it when a change to plan_scale, glazing or electrical_cache's ink changes what a
# sheet's scale read gives, so every sheet is read again. Not a hash of the source files: any edit to them (a comment,
# an unrelated fix) threw away every project's reads on deploy and sent each turn and canvas load back to the PDF
# (latency audit 2026-10-27).
RULES_VERSION = "2026-11-08-1"   # plan_scale: a printed note is never overruled by measured dimensions
_VERSION = RULES_VERSION
_LOCK = threading.Lock()
SHEET_LIMIT = 200               # sheets one precompute reads at most (the scaled plans first)


def _path(project_id: str) -> Path:
    return store.PROJECTS_DIR / project_id / "index" / "scale_reads.json"


def _doc(project_id: str) -> dict:
    try:
        doc = json.loads(_path(project_id).read_text())
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) and doc.get("version") == _VERSION else {}


def _load(project_id: str) -> dict:
    """The reads made with the index's text for the sheet (the ones indexing keeps)."""
    return _doc(project_id).get("reads") or {}


def _sha(project_id: str, sheet_id: str) -> str:
    from canvas_export import _parse_key
    name = Path(_parse_key(sheet_id)[0]).name
    record = store.get_project(project_id) or {}
    row = next((f for f in record.get("source_files") or [] if isinstance(f, dict) and f.get("name") == name), {})
    return str(row.get("sha256") or "")


def _key(project_id: str, sheet_id: str) -> str | None:
    from canvas_export import _parse_key
    sha = _sha(project_id, sheet_id)
    return f"{sha}:{_parse_key(sheet_id)[1]}" if sha else None


def lookup(project_id: str, sheet_id: str) -> tuple[bool, dict | None]:
    """(found, the read or None for "no scale could be read") for this sheet as its file now is. A read made before the
    index had the sheet's text answers too, until an indexed read replaces it."""
    # free: a scale read off the sheet's own text is local work (owner 2026-11-21), not the Plan Indexer
    key = _key(project_id, sheet_id)
    doc = _doc(project_id) if key else {}
    reads, unindexed = doc.get("reads") or {}, doc.get("unindexed") or {}
    if key in reads:
        got = reads[key]
    elif key in unindexed:
        got = unindexed[key]
    else:
        return False, None
    return True, ({**got, "sheet_id": sheet_id} if isinstance(got, dict) else None)


def remember(project_id: str, sheet_id: str, got: dict | None, *, indexed: bool = True) -> None:
    """Keep a read, per file content and page. indexed: made with the index's text for the sheet. A read made without
    it is kept apart, only until an indexed read supersedes it (pending() still lists the sheet once it is indexed)."""
    key = _key(project_id, sheet_id)
    if not key:
        return
    with _LOCK:
        doc = _doc(project_id)
        reads, unindexed = doc.get("reads") or {}, doc.get("unindexed") or {}
        value = {k: v for k, v in got.items() if k != "sheet_id"} if isinstance(got, dict) else None
        if indexed:
            reads[key] = value
            unindexed.pop(key, None)
        elif key in reads:
            return      # an indexed read is never replaced by one made without the index's text
        else:
            unindexed[key] = value
        path = _path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"version": _VERSION, "reads": reads, "unindexed": unindexed}))
        os.replace(tmp, path)


def pending(project_id: str) -> list[str]:
    """The indexed sheets with a printed scale note and no read yet: floor and finish plans first, then other plans."""
    import plan_index
    sheets = (plan_index.summary(project_id, sheets=True) or {}).get("sheets") or []
    reads = _load(project_id)

    def rank(s):
        title = str(s.get("title") or "").upper()
        return (0 if "FLOOR" in title or "FINISH" in title else 1 if "PLAN" in title else 2, s["sheet_id"])
    out = []
    for s in sorted((s for s in sheets if s.get("scale") and not s.get("superseded_by")), key=rank):
        key = _key(project_id, s["sheet_id"])
        if key and key not in reads:
            out.append(s["sheet_id"])
    return out[:SHEET_LIMIT]


