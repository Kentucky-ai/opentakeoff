"""POST /api/projects/{id}/canvas/page-tools — rotate, reorder, delete, extract, merge and insert pages of a plan file.

The open-source app edits the PDF in the browser and keeps it there; Premium keeps plan files on its server, so the
edit runs here (pdf_page_tools.py, pypdf) and the takeoff is remapped here (page_tools.py) in the same request:

  1. the edited bytes are added the way any upload is (main.ingest_source_bytes), under the original's name, so they
     land as a NEW REVISION of that file (A101.pdf -> A101-2.pdf, revises A101.pdf). The original's bytes are never
     touched and it stays in the project as the superseded revision: nothing is lost and the edit can be undone by
     opening the old revision;
  2. every shape, markup, approval, scale, stitch membership, tab and agent candidate on the old file's pages moves to
     the new file's pages; on a turned page the geometry turns with it. One annotations write, under the project lock;
  3. a page that still carries takeoff is never deleted (409 with the counts), and a page that is a member of a
     stitch is never turned (409: remove it from the stitch first) — both would put measured work on the wrong ink.

Extract makes a new, separate file (no revision link, no takeoff copied: copying would count it twice). Merge makes a
revision of the first file that also supersedes the others; their takeoff moves onto the merged pages.
"""
from __future__ import annotations

import hashlib
import io
import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

import page_tools
import pdf_page_tools
import store
from deps import current_user, is_read_only, require_auth

log = logging.getLogger("otp.page_tools")
router = APIRouter()


class PageToolBody(BaseModel):
    model_config = {"extra": "forbid"}
    op: Literal["rotate", "reorder", "delete", "extract", "merge", "insert"]
    file: str = Field(min_length=1, max_length=400)
    pages: list[int] | None = Field(default=None, max_length=5000)        # rotate / delete / extract
    angle: int | None = None                                              # rotate (90 | 180 | 270 clockwise)
    order: list[int] | None = Field(default=None, max_length=5000)        # reorder: old page numbers, new order
    files: list[str] | None = Field(default=None, max_length=50)          # merge: the other files, in order
    source_file: str | None = Field(default=None, max_length=400)         # insert: the file whose pages go in
    insert_after: int | None = None                                       # insert: 0 = before page 1
    base_rev: int | None = None                                           # the canvas's annotations rev (409 if moved)
    drop_takeoff: bool = False                                            # delete: the person confirmed losing the pages' takeoff


def _entry(saved: list, name: str) -> dict:
    row = next((s for s in saved if isinstance(s, dict) and s.get("name") == name), None)
    if row is None or not name.lower().endswith(".pdf"):
        raise HTTPException(404, detail=f"{name} is not a PDF in this project")
    if row.get("kind") == "attachment":
        raise HTTPException(409, detail=f"{name} is an attachment, not a plan file")
    if row.get("superseded_by"):
        raise HTTPException(409, detail={"code": "superseded", "current": row["superseded_by"],
                                         "message": f"{name} has a newer revision ({row['superseded_by']}); edit that one."})
    return row


def _read_bytes(project_id: str, name: str) -> bytes:
    from collab import workspace as shared_workspace
    path = store.PROJECTS_DIR / project_id / "source" / Path(name).name
    try:
        if shared_workspace.enabled():
            path = shared_workspace.materialize(path)
        return path.read_bytes()
    except (OSError, FileNotFoundError):
        raise HTTPException(404, detail=f"{name}: the file is missing from the project") from None


def _shown_dims(data: bytes) -> list[tuple[float, float]]:
    """Each page's shown (w, h) in points, after /Rotate and the crop box."""
    from pypdf import PdfReader
    out = []
    for pg in PdfReader(io.BytesIO(data)).pages:
        box = pg.cropbox
        w, h = float(box.width), float(box.height)
        out.append((h, w) if int(pg.get("/Rotate", 0) or 0) % 180 else (w, h))
    return out


def _mark_page_edit(project_id: str, names: set[str], new_name: str) -> None:
    """A file a page edit superseded takes no new takeoff (its work moved to the revision); the gallery says so."""
    from project_lock import project_write_lock

    def mark(rec):
        for s in rec.get("source_files") or []:
            if isinstance(s, dict) and s.get("name") in names:
                s["superseded_by"] = new_name
                s["superseded_reason"] = "page_edit"
    with project_write_lock(project_id):
        store.mutate_project(project_id, mark)


def superseded_by_edit(project_id: str) -> dict[str, str]:
    """{file name: the revision that replaced it} for files a page edit superseded."""
    rec = store.get_project(project_id) or {}
    return {s["name"]: s.get("superseded_by") or "" for s in rec.get("source_files") or []
            if isinstance(s, dict) and s.get("superseded_reason") == "page_edit" and s.get("name")}


def refuse_new_takeoff_on_superseded(project_id: str, previous: dict, body: dict) -> None:
    """The annotations write seam's guard: no NEW shape or markup on a file a page edit superseded (HTTP 409)."""
    gone = superseded_by_edit(project_id)
    if not gone:
        return
    for coll in ("shapes", "markups"):
        before = {r.get("id") for r in previous.get(coll) or [] if isinstance(r, dict)}
        for r in body.get(coll) or []:
            if not isinstance(r, dict) or r.get("id") in before or not isinstance(r.get("sheet_id"), str):
                continue
            f, _ = page_tools.parse_key(r["sheet_id"])
            if f in gone:
                raise HTTPException(409, detail={"code": "sheet_superseded", "sheet_id": r["sheet_id"], "current": gone[f],
                                                 "message": f"{f} was superseded by {gone[f]} (a page edit); its takeoff moved there. Draw on {gone[f]}."})


def _add_revision(main, project_id: str, name: str, data: bytes) -> str:
    """Add `data` as a revision of `name`; returns the new file's name."""
    sha = hashlib.sha256(data).hexdigest()
    # named after the chain's FIRST file, so revisions read plan-2, plan-3 … (not plan-2-2); the upload's revision
    # linking still attaches it to the chain's current tip, which is `name`
    record = store.get_project(project_id) or {}
    root = main._chain_names(record.get("source_files") or [], name)
    res = main.ingest_source_bytes(project_id, [(root[-1] if root else name, data)])
    row = next((s for s in res["source_files"] if isinstance(s, dict) and s.get("sha256") == sha), None)
    if row is None or not res.get("added"):
        same = row.get("name") if row else "another file"
        raise HTTPException(409, detail={"code": "same_as_existing", "message": (
            f"The edited pages are identical to {same}, which is already in the project; nothing was changed.")})
    return row["name"]


@router.post("/api/projects/{project_id}/canvas/page-tools")
def page_tool(project_id: str, body: PageToolBody, request: Request, _: None = Depends(require_auth)) -> dict:
    import main
    from project_access import can_access
    from project_lock import project_write_lock

    user = current_user(request)
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, detail="project not found")
    if is_read_only(user) or not can_access(project_id, user, "edit"):
        raise HTTPException(403, detail="project editing permission required")
    record = store.get_project(project_id)
    saved = list(record.get("source_files") or [])
    name = Path(body.file).name
    _entry(saved, name)
    data = _read_bytes(project_id, name)
    total = pdf_page_tools.page_count(data)
    ann = main._read_annotations(project_id)
    if body.base_rev is not None and int(ann.get("rev") or 0) != body.base_rev:
        raise HTTPException(409, detail={"code": "annotations_changed", "current_rev": ann.get("rev", 0),
                                         "message": "The takeoff changed since this page view loaded; reload and try again."})
    dims_before = _shown_dims(data)
    rotations_old: dict[int, int] = {}
    dropped: dict[str, int] = {}
    others: list[tuple[str, bytes, int]] = []
    try:
        if body.op == "rotate":
            pages = body.pages or []
            angle = pdf_page_tools.normalize_angle(body.angle)
            if not pages or not angle:
                raise HTTPException(422, detail="Rotate needs pages and an angle of 90, 180 or 270.")
            stitched = _stitched(ann, [page_tools.sheet_key(name, p) for p in pages])
            if stitched:
                raise HTTPException(409, detail={"code": "stitched", "sheets": stitched, "message": (
                    f"{', '.join(stitched)} is part of a stitched sheet; remove it from the stitch before turning it, "
                    "or the measured composite would no longer match its ink.")})
            rotations_old = {p: angle for p in pages}
            new = pdf_page_tools.rotate_pages(data, rotations_old)
            mapping = {p: p for p in range(1, total + 1)}
        elif body.op == "reorder":
            order = body.order or []
            new = pdf_page_tools.reorder_pages(data, order)
            mapping = {old: i + 1 for i, old in enumerate(order)}
        elif body.op == "delete":
            pages = sorted(set(body.pages or []))
            for p in pages:
                pdf_page_tools._check_page(p, total)
            keys = [page_tools.sheet_key(name, p) for p in pages]
            busy = page_tools.touched_keys(ann, keys)
            # the open-source app asks before deleting a page with takeoff on it (OpenTakeoff #647's delete-page dialog)
            # and deletes both; here the person's confirmation is drop_takeoff — never a stitch member's page, whose
            # composite would lose its ink
            stitched = _stitched(ann, keys) if body.drop_takeoff else []
            if stitched:
                raise HTTPException(409, detail={"code": "stitched", "sheets": stitched, "message": (
                    f"{', '.join(stitched)} is part of a stitched sheet; remove it from the stitch before deleting it.")})
            if body.drop_takeoff:
                dropped = busy
            if busy and not body.drop_takeoff:
                raise HTTPException(409, detail={"code": "page_has_takeoff", "sheets": busy, "message": (
                    "Not deleted: " + ", ".join(f"{k} carries {n} takeoff item{'s' if n != 1 else ''}" for k, n in busy.items())
                    + ". Move or delete that work first; deleting the page would lose it.")})
            new = pdf_page_tools.delete_pages(data, pages)
            kept = [p for p in range(1, total + 1) if p not in set(pages)]
            mapping = {p: (kept.index(p) + 1 if p in kept else None) for p in range(1, total + 1)}
        elif body.op == "extract":
            pages = body.pages or []
            new = pdf_page_tools.extract_pages(data, pages)
            stem = name[:-4]
            import page_sort   # "p1-3" for a run, "p1+3" for pages that are not: the name says which pages are in it
            label = f"{stem} p{page_sort.ranges(pages).replace(', ', '+')}.pdf"
            res = main.ingest_source_bytes(project_id, [(label, new)])
            sha = hashlib.sha256(new).hexdigest()
            row = next((s for s in res["source_files"] if isinstance(s, dict) and s.get("sha256") == sha), None)
            return {"op": "extract", "file": name, "new_file": row and row.get("name"), "pages": pages,
                    "moved": {}, "source_files": res["source_files"]}
        elif body.op in ("merge", "insert"):
            names = [Path(n).name for n in (body.files or ([body.source_file] if body.source_file else []))]
            if not names:
                raise HTTPException(422, detail="Choose the file to bring in.")
            if name in names or len(set(names)) != len(names):
                raise HTTPException(422, detail="A file can be merged once, and not into itself.")
            for n in names:
                _entry(saved, n)
                b = _read_bytes(project_id, n)
                others.append((n, b, pdf_page_tools.page_count(b)))
            if body.op == "merge":
                new = pdf_page_tools.merge_documents([data] + [b for _, b, _ in others])
                mapping = {p: p for p in range(1, total + 1)}
                at = total
            else:
                if len(others) != 1:
                    raise HTTPException(422, detail="Insert brings in one file.")
                at = max(0, min(total, int(body.insert_after if body.insert_after is not None else total)))
                new, _ = pdf_page_tools.insert_pages(data, others[0][1], at)
                n_in = others[0][2]
                mapping = {p: (p if p <= at else p + n_in) for p in range(1, total + 1)}
        else:   # pragma: no cover - Literal guards it
            raise HTTPException(422, detail="unknown page tool")
    except pdf_page_tools.PageToolError as e:
        raise HTTPException(422, detail=str(e)) from None

    new_name = _add_revision(main, project_id, name, new)
    _mark_page_edit(project_id, {name} | {n for n, _, _ in others}, new_name)
    km = page_tools.key_map(name, mapping, total, new_file=new_name)
    if others:
        offset = at
        for n, _b, cnt in others:
            km.update(page_tools.key_map(n, {q: offset + q for q in range(1, cnt + 1)}, cnt, new_file=new_name))
            offset += cnt
        with project_write_lock(project_id):   # the other files are superseded by the merged one too
            def mark(rec):
                for s in rec.get("source_files") or []:
                    if isinstance(s, dict) and s.get("name") == new_name:
                        s["merged_from"] = [name] + [n for n, _, _ in others]
            store.mutate_project(project_id, mark)
    rotations_new = {page_tools.sheet_key(new_name, mapping[p]): a for p, a in rotations_old.items()}
    dims_new = {page_tools.sheet_key(new_name, mapping[p]): dims_before[p - 1] for p in rotations_old}
    with project_write_lock(project_id), main._ANN_LOCK:
        current = main._read_annotations(project_id)
        moved = page_tools.remap_document(current, km)
        moved = page_tools.rotate_document(moved, rotations_new, dims_new)
        moved, roll_review = page_tools.rotate_rolls(moved, rotations_new, dims_new)
        rev = main._write_annotations(project_id, moved, server_state=True)
    record = store.get_project(project_id) or {}
    log.info("page tool %s on %s/%s -> %s", body.op, project_id, name, new_name)
    return {"op": body.op, "file": name, "new_file": new_name, "rev": rev,
            "moved": {k: v for k, v in km.items() if v and not k.endswith("#1")},
            "rotated": rotations_new, "review": roll_review, "source_files": record.get("source_files", []),
            **({"dropped": dropped} if dropped else {})}


def _stitched(ann: dict, keys: list[str]) -> list[str]:
    members = {page_tools.sheet_key(*page_tools.parse_key(m["key"]))
               for st in ann.get("stitches") or [] if isinstance(st, dict)
               for m in st.get("members") or [] if isinstance(m, dict) and isinstance(m.get("key"), str)}
    return [k for k in keys if page_tools.sheet_key(*page_tools.parse_key(k)) in members]


# ── stitched sheets (stitch_tools.py): the Assistant's stitch_sheets / align_stitch ──

class StitchBody(BaseModel):
    model_config = {"extra": "forbid"}
    sheet_ids: list[str] = Field(min_length=2, max_length=4)
    name: str | None = Field(default=None, max_length=120)


class StitchPoint(BaseModel):
    model_config = {"extra": "forbid"}
    sheet_id: str = Field(min_length=1, max_length=400)
    point_norm: list[float] = Field(min_length=2, max_length=2)


class StitchNudge(BaseModel):
    model_config = {"extra": "forbid"}
    sheet_id: str = Field(min_length=1, max_length=400)
    dx: float = Field(ge=-100000, le=100000)
    dy: float = Field(ge=-100000, le=100000)


class AlignBody(BaseModel):
    model_config = {"extra": "forbid"}
    anchor: StitchPoint | None = None
    moving: StitchPoint | None = None
    nudge: StitchNudge | None = None
    check_only: bool = False


def _editor(project_id: str, request: Request) -> None:
    from project_access import can_access
    user = current_user(request)
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, detail="project not found")
    if is_read_only(user) or not can_access(project_id, user, "edit"):
        raise HTTPException(403, detail="project editing permission required")


@router.post("/api/projects/{project_id}/canvas/stitches")
def stitch_sheets(project_id: str, body: StitchBody, request: Request, _: None = Depends(require_auth)) -> dict:
    import stitch_tools
    _editor(project_id, request)
    return stitch_tools.create(project_id, body.sheet_ids, body.name)


@router.post("/api/projects/{project_id}/canvas/stitches/{stitch_id}/align")
def align_stitch(project_id: str, stitch_id: str, body: AlignBody, request: Request, _: None = Depends(require_auth)) -> dict:
    import main
    import stitch_tools
    _editor(project_id, request)
    if body.check_only:
        ann = main._read_annotations(project_id)
        st = next((s for s in ann.get("stitches") or [] if isinstance(s, dict) and s.get("id") == stitch_id), None)
        if st is None:
            raise HTTPException(404, detail=f"{stitch_id}: no such stitch")
        check = stitch_tools.seam_check(project_id, st, stitch_tools._upp(ann, stitch_id))
        stitch_tools._store_check(project_id, stitch_id, check, aligned=bool(st.get("aligned")))
        return {"stitch_id": stitch_id, "members": st["members"], "seam_check": check}
    if body.nudge is None and (body.anchor is None or body.moving is None):
        raise HTTPException(422, detail="Give anchor and moving points, or a nudge.")
    return stitch_tools.align(project_id, stitch_id,
                              anchor=body.anchor.model_dump() if body.anchor else None,
                              moving=body.moving.model_dump() if body.moving else None,
                              nudge=body.nudge.model_dump() if body.nudge else None)
