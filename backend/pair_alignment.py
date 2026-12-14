"""A person's two-point alignment of a sheet pair, kept with the project (revisions plan 1.4, bug B13).

Aligning a scan by two points used to live in the Compare overlay's state only: reopening Compare, the ledger and a carry
from Documents › Addenda all went back to the automatic alignment (H03: one whole-sheet region, "84937 changed lines",
room 101 carried 0.7 ft off). Now the alignment a person picks is stored on the project under ``pair_alignments``, keyed
by the pair (earlier sheet → new sheet), and ``revision_api.compare`` uses it whenever no alignment is passed — so
Compare, the delta ledger and the slip-sheet carry (which all run that compare) agree. "Use the frame" removes it.

``check`` measures, before a carry, how well each pair lines up (the same compare, without text or ledger) and names
the pairs that may be misaligned, so the Addenda record warns before carrying over them.

Free: nothing here reads text or calls the Plan Indexer; it is the user's own drawings compared on this computer.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from deps import current_user, require_auth

router = APIRouter(dependencies=[Depends(require_auth)])
FIELD = "pair_alignments"
CHECK_MAX_PAIRS = 40
METHODS = ("manual", "manual_two_point")


def _canon(key: str) -> str:
    return str(key or "").strip().removesuffix("#1")


def pair_key(base: str, incoming: str) -> str:
    return f"{_canon(base)}|{_canon(incoming)}"


def saved(record: dict | None, base: str, incoming: str) -> dict | None:
    """The stored entry for this pair ({alignment, at, by, quality?}) or None."""
    table = (record or {}).get(FIELD)
    entry = table.get(pair_key(base, incoming)) if isinstance(table, dict) else None
    if not isinstance(entry, dict) or not isinstance(entry.get("alignment"), dict):
        return None
    return entry


def load(project_id: str, base: str, incoming: str) -> dict | None:
    import store
    try:
        return saved(store.get_project(project_id), base, incoming)
    except Exception:   # noqa: BLE001 - a missing or unreadable record means no stored alignment, never a failed compare
        return None


def _project(project_id: str) -> dict:
    import store
    if not store.is_safe_id(project_id):
        raise HTTPException(404, "not found")
    rec = store.get_project(project_id)
    if rec is None:
        raise HTTPException(404, "project not found")
    return rec


class PairAlignment(BaseModel):
    base: str = Field(min_length=1, max_length=600)
    incoming: str = Field(min_length=1, max_length=600)
    dx: float = 0.0
    dy: float = 0.0
    # what the compare accepts (finite, positive scale): a bad pick is kept too, and the compare and the pre-carry check
    # say it is misaligned
    scale: float = Field(default=1.0, gt=0.001, lt=1000.0)
    rotation: float = Field(default=0.0, ge=-360.0, le=360.0)
    method: str = Field(default="manual_two_point", max_length=40)
    # the two points on each sheet, in canvas px (kept so the person can see what they picked)
    points: dict | None = None


@router.put("/api/projects/{project_id}/sheet-pairs/alignment")
def put_alignment(project_id: str, body: PairAlignment, request: Request) -> dict:
    """Keep a person's alignment for this pair: Compare, the ledger and the carry use it from now on."""
    u = current_user(request)
    if u.get("role") == "agent":
        raise HTTPException(403, "aligning two sheets is the estimator's call")
    record = _project(project_id)
    if pair_key(body.base, body.incoming).split("|")[0] == pair_key(body.base, body.incoming).split("|")[1]:
        raise HTTPException(422, "pick two different sheets")
    import math
    if not all(math.isfinite(v) for v in (body.dx, body.dy, body.scale, body.rotation)):
        raise HTTPException(400, "the alignment must be finite numbers")
    import addenda
    names = {e.get("name") for e in record.get("source_files") or [] if isinstance(e, dict) and addenda.is_sheet_file(e)}
    for k in (body.base, body.incoming):
        if _canon(k).split("#", 1)[0] not in names:
            raise HTTPException(400, f"{k}: not a plan page of this project")
    points = None
    if body.points is not None:
        if not isinstance(body.points, dict):
            raise HTTPException(400, "points must be {base: [[x, y], …], incoming: [[x, y], …]}")
        points = {}
        for side in ("base", "incoming"):
            got = body.points.get(side)
            if got is None:
                continue
            if not isinstance(got, list) or len(got) > 2:
                raise HTTPException(400, f"points.{side}: at most two [x, y] points")
            pts = []
            for p in got:
                if not (isinstance(p, list) and len(p) >= 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                                     and math.isfinite(v) for v in p[:2])):
                    raise HTTPException(400, f"points.{side}: each point is [x, y] in finite numbers")
                pts.append([float(p[0]), float(p[1])])
            points[side] = pts
    al = {"dx": body.dx, "dy": body.dy, "scale": body.scale, "rotation": body.rotation,
          "method": body.method if body.method in METHODS else "manual_two_point"}
    entry = {"alignment": al, "at": datetime.now(timezone.utc).isoformat(), "by": u.get("name") or "estimator"}
    if points is not None:
        entry["points"] = points
    import main
    import store

    def write(cur: dict) -> None:
        table = cur.get(FIELD) if isinstance(cur.get(FIELD), dict) else {}
        table[pair_key(body.base, body.incoming)] = entry
        cur[FIELD] = table

    with main.project_write_lock(project_id):
        store.mutate_project(project_id, write)
    return {"project_id": project_id, "pair": pair_key(body.base, body.incoming), **entry}


@router.delete("/api/projects/{project_id}/sheet-pairs/alignment")
def delete_alignment(project_id: str, request: Request, base: str = Query(..., max_length=600),
                     incoming: str = Query(..., max_length=600)) -> dict:
    """Forget the person's alignment for this pair ("Use the frame"): the automatic alignment applies again."""
    u = current_user(request)
    if u.get("role") == "agent":
        raise HTTPException(403, "aligning two sheets is the estimator's call")
    _project(project_id)
    import main
    import store
    gone = {}

    def write(cur: dict) -> None:
        table = cur.get(FIELD) if isinstance(cur.get(FIELD), dict) else {}
        gone["entry"] = table.pop(pair_key(base, incoming), None)
        cur[FIELD] = table

    with main.project_write_lock(project_id):
        store.mutate_project(project_id, write)
    return {"project_id": project_id, "pair": pair_key(base, incoming), "removed": gone.get("entry") is not None}


class CheckBody(BaseModel):
    pairs: list[dict] = Field(min_length=1, max_length=CHECK_MAX_PAIRS)


@router.post("/api/projects/{project_id}/sheet-pairs/check")
def check(project_id: str, body: CheckBody, request: Request) -> dict:
    """How well each pair lines up before a carry: the compare's measured alignment (the stored two-point alignment when
    there is one). ``pairs`` lists every pair with ``warning`` (``misaligned`` | ``redrawn`` | null), ``confidence``
    and ``saved``; ``misaligned`` names the pairs to align first. Read-only."""
    current_user(request)
    record = _project(project_id)
    import revision_api
    jobs = []
    for p in body.pairs:
        b, i = _canon(p.get("base")), _canon(p.get("incoming"))
        if not b or not i or b == i:
            raise HTTPException(422, "each pair names two different sheets")
        jobs.append((b, i, None))
    ann = revision_api._main()._read_annotations(project_id)
    cmps = revision_api._run_compares(project_id, jobs, False, ann, None)
    out = []
    for (b, i, _), c in zip(jobs, cmps):
        al = (c or {}).get("alignment") or {}
        out.append({"base": b, "incoming": i, "method": (c or {}).get("method"), "warning": al.get("warning"),
                    "confidence": al.get("confidence"), "saved": saved(record, b, i) is not None})
    return {"project_id": project_id, "pairs": out, "misaligned": [p for p in out if p["warning"] == "misaligned"]}
