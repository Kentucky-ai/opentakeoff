"""Reads the stores the record is built from. Every reader returns (value, status): a source that could not be read
is named in the coverage, never treated as empty."""
from __future__ import annotations

import gzip
import json
import logging
import re
from pathlib import Path

log = logging.getLogger("spline.project_record")


def _json(path: Path, default=None, gz: bool = False):
    try:
        raw = path.read_bytes()
        return json.loads(gzip.decompress(raw) if gz else raw)
    except (OSError, ValueError, EOFError):
        return default


def _workspace_json(path: Path, default=None):
    try:
        from collab import workspace
        if workspace.enabled():
            return workspace.read_json(path, default)
    except Exception:   # noqa: BLE001 - a bare host without the collab layer reads the file
        pass
    return _json(path, default)


def project(project_dir: Path) -> dict:
    record = _json(project_dir / "project.json")
    if not record:
        try:
            import store
            if project_dir.parent == store.PROJECTS_DIR:
                record = store.get_project(project_dir.name)
        except Exception:   # noqa: BLE001
            record = None
    return record or {}


def _newest(paths) -> Path | None:
    paths = [p for p in paths if p.is_file()]
    return max(paths, key=lambda p: p.stat().st_mtime_ns) if paths else None


def graph(project_dir: Path) -> tuple[dict | None, str]:
    """The stored sheet graph: plan_index's current path first, then the newest stored graph (an index written under
    another reading mode is still the set's graph, stated as such)."""
    try:
        import plan_index
        g = plan_index.graph(project_dir)
        if g:
            return g, "read"
    except Exception:   # noqa: BLE001
        log.warning("project record: plan_index.graph failed for %s", project_dir, exc_info=True)
    path = _newest((project_dir / "index").glob("graph.v*.json.gz"))
    if path is None:
        return None, "missing"
    doc = _json(path, gz=True)
    return ((doc or {}).get("graph"), f"read ({path.name}, not the current reading mode's file)") if doc else (None, "unreadable")


def pages(project_dir: Path, sha: str) -> list | None:
    try:
        import plan_index
        got = plan_index.pages_for(project_dir, sha)
        if got is not None:
            return got
    except Exception:   # noqa: BLE001
        pass
    if not re.fullmatch(r"[0-9a-f]{16,64}", sha or ""):
        return None
    path = _newest(p for p in (project_dir / "index" / "pages").glob(f"{sha}.v*.json.gz") if ".error" not in p.name)
    doc = _json(path, gz=True) if path else None
    return (doc or {}).get("pages")


def plan_files(project_dir: Path, record: dict) -> list[dict]:
    rows = [f for f in record.get("source_files") or [] if isinstance(f, dict)]
    out = []
    for f in rows:
        if f.get("kind") == "attachment" or not str(f.get("name", "")).lower().endswith(".pdf"):
            continue
        try:
            from specifications.roles import describe
            if describe(f)["role"] == "specification":
                continue
        except Exception:   # noqa: BLE001
            if f.get("kind") == "spec":
                continue
        out.append(f)
    return out


def sheet_titles(project_dir: Path, sha: str) -> dict[int, dict]:
    try:
        import sheet_index
        hit = sheet_index.cached_index(project_dir, sha)
    except Exception:   # noqa: BLE001
        hit = None
    if hit is None:
        path = _newest((project_dir / "sheet_index").glob(f"{sha}*.json"))
        hit = _json(path) if path else None
    return {int(p["page"]): p for p in hit or [] if isinstance(p, dict) and p.get("page")}


def scale_reads(project_dir: Path) -> tuple[dict, str]:
    doc = _json(project_dir / "index" / "scale_reads.json")
    if not isinstance(doc, dict):
        return {}, "missing"
    try:
        import scale_reads as module
        current = doc.get("version") == module._VERSION
    except Exception:   # noqa: BLE001
        current = False
    return (doc.get("reads") or {}), ("read" if current else "read (written under older scale rules)")


def legends(project_dir: Path) -> tuple[list[dict], str]:
    """backend/legend_index.py, when it exists (built by another workstream): {sheet_id, legend_title, kind, code,
    description, swatch_bbox_norm, signature, text_bbox_norm} per entry."""
    try:
        import legend_index
    except ImportError:
        return [], "not built"
    try:
        rows = legend_index.read(project_dir)
    except Exception as error:   # noqa: BLE001
        log.warning("project record: legend index unreadable for %s", project_dir, exc_info=True)
        return [], f"failed: {type(error).__name__}"
    if rows is None:
        return [], "not built"
    return [r for r in rows if isinstance(r, dict)], "read"


def spec_books(project_dir: Path, record: dict) -> tuple[list[dict], list[dict], str]:
    """(books for specifications.crossref: [{source_sha256, name, revision, generation_id, sections, source_read_complete,
    clauses}], pending sources, status). Read from the stored generations directly: content-addressed, already
    verified when published."""
    root = project_dir / "specifications"
    pointers = _workspace_json(root / "active.json", {})
    if not isinstance(pointers, dict):
        return [], [], "unreadable (active.json)"
    current = {f.get("sha256"): f for f in record.get("source_files") or []
               if isinstance(f, dict) and f.get("sha256") and not f.get("superseded_by")}
    books, pending = [], []
    for sha, row in current.items():
        try:
            from specifications.roles import describe
            role = describe(row)["role"]
        except Exception:   # noqa: BLE001
            role = "specification" if row.get("kind") == "spec" else "drawing"
        pointer = pointers.get(sha)
        if not pointer:
            if role in ("specification", "mixed"):
                pending.append({"source_sha256": sha, "name": row.get("name"), "reason": "not indexed"})
            continue
        gid = str(pointer.get("generation_id") or "")
        wrapper = _workspace_json(root / "generations" / sha / f"{gid}.json")
        generation = (wrapper or {}).get("generation") if isinstance(wrapper, dict) else None
        if not isinstance(generation, dict):
            pending.append({"source_sha256": sha, "name": row.get("name"), "reason": "generation unreadable"})
            continue
        pages = {b["id"]: (b.get("citations") or [{}])[0].get("page_ordinal") for b in generation.get("blocks") or []}
        boxes = {b["id"]: ((b.get("citations") or [{}])[0].get("bbox") or {}).get("coordinates")
                 for b in generation.get("blocks") or []}
        sections = []
        for s in generation.get("sections") or []:
            ordinals = [pages[b] for b in s.get("block_ids") or [] if pages.get(b)]
            sections.append({"section_id": s["id"], "number": s.get("number"), "title": str(s.get("title") or "")[:160],
                             "boundary_status": s.get("boundary_status"), "blocks": len(s.get("block_ids") or []),
                             "first_page": min(ordinals) if ordinals else None,
                             "last_page": max(ordinals) if ordinals else None})
        clauses = [{"id": c["id"], "section_id": c.get("section_id"), "text": str(c.get("text_raw") or "")[:1200],
                    "path": list(c.get("path") or []), "page": pages.get((c.get("block_ids") or [None])[0]),
                    "parent": c.get("parent_id"), "bbox": boxes.get((c.get("block_ids") or [None])[0]),
                    "references": [{"kind": r.get("kind"), "identifier": r.get("identifier"),
                                    "targets": list(r.get("target_section_ids") or [])} for r in c.get("references") or []]}
                   for c in generation.get("clauses") or []]
        coverage = pointer.get("coverage") or {}
        books.append({"source_sha256": sha, "name": row.get("name"), "revision": row.get("rev", 1),
                      "generation_id": gid, "sections": sections, "clauses": clauses,
                      "source_read_complete": bool(coverage.get("source_read_complete"))})
    status = "read" if books else ("pending" if pending else "none uploaded")
    return books, pending, status


def canvas_path(project_dir: Path) -> Path:
    """The canvas doc (read only here: main._write_annotations is its only writer)."""
    return project_dir / "takeoff_canvas" / "annotations.json"


def canvas(project_dir: Path) -> tuple[dict, str]:
    project_id = project_dir.name
    try:
        from collab.config import read_enabled
        if read_enabled(project_id):
            from collab.projection import annotations
            return annotations(project_id) or {}, "read"
    except Exception:   # noqa: BLE001 - a bare host has no collab layer
        pass
    path = canvas_path(project_dir)
    if not path.exists():
        return {}, "none"
    doc = _json(path)
    return (doc, "read") if isinstance(doc, dict) else ({}, "unreadable")


def schedule_review(project_dir: Path) -> dict:
    data = _workspace_json(project_dir / "schedule_review.json", None)
    return data if isinstance(data, dict) else {}


def title_block(project_dir: Path, *, read_pdfs: bool) -> tuple[dict, str]:
    """title_block.from_plans when its cache is present (or when the index process may open the PDFs)."""
    if not read_pdfs and not (project_dir / "index" / "plans_info.json").exists():
        return {}, "not read (no plans_info cache)"
    try:
        import title_block as module
        return module.from_plans(project_dir) or {}, "read"
    except Exception as error:   # noqa: BLE001
        return {}, f"failed: {type(error).__name__}"
