"""Stitched sheets for the Assistant: stitch_sheets and align_stitch (OpenTakeoff #161/#200 MCP tools, phase 5 port).

A stitch is the canvas's composite working surface (frontend/src/lib/stitches.js): 2..4 member sheets placed at
offsets in canvas px (2 px per PDF point of the page as shown), persisted in the annotations document's `stitches`
and opened as one panel. Shapes drawn on it are keyed `sheet_id: "stitch:<uid>"`.

  stitch_sheets   members butt flush left to right (lib/stitches.js autoButt); the stitch inherits the members'
                  scale when they all agree; the seam check runs at once and is returned.
  align_stitch    the canvas's two-click joiner: the same feature at (u, v) on one member and at (u, v) on another
                  (each in ITS OWN sheet's 0..1 frame, as view_sheet reports it); the second member moves so the two
                  coincide. Or an explicit {sheet_id, dx, dy} nudge in canvas px. Refused while takeoff lives on the
                  stitch — moving members under committed shapes would shift their ink.

The seam check is lib/stitches.js checkSeamLinework run through the shared Node bridge (reading/tools.run_node) on
each member's linework from electrical_cache.sheet_ink, so the Assistant and the canvas grade a match line with the
same code. A check that cannot be graded (no scale, no linework across the seam) is WITHHELD, never passed.
"""
from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

import page_tools
import store

log = logging.getLogger("otp.stitch_tools")
MAX_GROUP = 4          # lib/sheets.js MAX_GROUP
PX = 2.0               # canvas px per PDF point (RENDER_SCALE)


def _canon(key: str) -> str:
    return page_tools.sheet_key(*page_tools.parse_key(key))


def member_dims(project_id: str, keys: list[str]) -> dict[str, dict]:
    """{key: {w, h}} in canvas px of the page as shown, for live (not superseded) plan files."""
    from pypdf import PdfReader
    record = store.get_project(project_id) or {}
    files = {s.get("name"): s for s in record.get("source_files") or [] if isinstance(s, dict)}
    source = store.PROJECTS_DIR / project_id / "source"
    out, readers = {}, {}
    for k in keys:
        f, p = page_tools.parse_key(k)
        row = files.get(f)
        if row is None or row.get("kind") == "attachment" or not f.lower().endswith(".pdf"):
            raise HTTPException(404, detail=f"{k}: no such plan sheet in this project")
        if row.get("superseded_by"):
            raise HTTPException(409, detail=f"{k}: {f} has a newer revision ({row['superseded_by']}); stitch that one")
        if f not in readers:
            from collab import workspace as shared_workspace
            path = source / f
            if shared_workspace.enabled():
                path = shared_workspace.materialize(path)
            readers[f] = PdfReader(str(path))
        pages = readers[f].pages
        if p < 1 or p > len(pages):
            raise HTTPException(404, detail=f"{k}: {f} has {len(pages)} page(s)")
        pg = pages[p - 1]
        w, h = float(pg.cropbox.width), float(pg.cropbox.height)
        if int(pg.get("/Rotate", 0) or 0) % 180:
            w, h = h, w
        out[k] = {"w": w * PX, "h": h * PX}
    return out


def auto_butt(keys: list[str], dims: dict) -> list[dict]:
    x, out = 0.0, []
    for k in keys:
        out.append({"key": k, "dx": x, "dy": 0.0})
        x += dims[k]["w"]
    return out


def normalize(members: list[dict]) -> list[dict]:
    mx = min(m["dx"] for m in members)
    my = min(m["dy"] for m in members)
    return [{**m, "dx": m["dx"] - mx, "dy": m["dy"] - my} for m in members]


def _upp(ann: dict, key: str):
    for s in ann.get("sheets") or []:
        if isinstance(s, dict) and isinstance(s.get("sheet_id"), str) and _canon(s["sheet_id"]) == _canon(key):
            v = s.get("units_per_px")
            return v if isinstance(v, (int, float)) and v > 0 else None
    return None


def seam_check(project_id: str, stitch: dict, upp: float | None) -> dict:
    """checkSeamLinework on the members' linework. Never raises: an unreadable sheet withholds the check."""
    from reading.tools import run_node
    import electrical_cache
    source = store.PROJECTS_DIR / project_id / "source"
    keys = [m["key"] for m in stitch["members"]]
    try:
        dims = member_dims(project_id, keys)
        segs = {}
        for k in keys:
            ink = electrical_cache.sheet_ink(source, k)
            arr, flags = ink["segs"], ink.get("flags")
            segs[k] = {"segs": [round(float(v), 2) for v in arr.reshape(-1)],
                       "meta": [int(v) for v in flags] if flags is not None else None}
        return run_node("seam-check", {"members": stitch["members"], "dims": dims, "segs": segs, "upp": upp or 0},
                        timeout_s=90)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - the stitch stands; only its grade is unknown
        log.warning("seam check failed for %s/%s", project_id, stitch.get("id"), exc_info=True)
        return {"passed": False, "withheld": True, "withheld_reasons": [f"The seam check could not read the sheets ({type(e).__name__})."],
                "note": "Seam check withheld: the sheets could not be read. Inspect the match line on the canvas.",
                "sample_count": 0, "discrepancies": []}


def _write(project_id: str, mutate) -> dict:
    import main
    from project_lock import project_write_lock
    with project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
        result = mutate(ann)
        ann["rev"] = main._write_annotations(project_id, ann, server_state=True)
    return result


def create(project_id: str, sheet_ids: list[str], name: str | None = None) -> dict:
    keys = list(dict.fromkeys(_canon(k) for k in sheet_ids or [] if isinstance(k, str) and k))
    if len(keys) < 2 or len(keys) > MAX_GROUP:
        raise HTTPException(422, detail=f"A stitch joins 2 to {MAX_GROUP} sheets.")
    if any(k.startswith("stitch:") for k in keys):
        raise HTTPException(422, detail="A stitch cannot contain another stitch.")
    import main
    twin = next((st for st in main._read_annotations(project_id).get("stitches") or []
                 if isinstance(st, dict) and {_canon(str(m.get("key"))) for m in st.get("members") or []} == set(keys)), None)
    if twin is not None:   # the same sheets again: the composite they already have, not a second empty one to split takeoff across
        ann = main._read_annotations(project_id)
        return {"stitch_id": twin["id"], "name": twin.get("name"), "members": twin["members"], "existing": True,
                "units_per_px": _upp(ann, twin["id"]), "seam_check": twin.get("seam_check"),
                "next": "These sheets are already stitched; this is that stitch."}
    dims = member_dims(project_id, keys)
    members = auto_butt(keys, dims)
    sid = "stitch:" + uuid.uuid4().hex
    stitch = {"id": sid, "name": (name or "").strip()[:120] or " + ".join(keys), "members": members,
              "created_at": datetime.now(timezone.utc).isoformat()}

    def add(ann):
        upps = [_upp(ann, k) for k in keys]
        upp = upps[0] if all(u is not None and abs(u - upps[0]) < 1e-12 for u in upps) else None
        ann.setdefault("stitches", []).append(stitch)
        if upp is not None:
            ann.setdefault("sheets", []).append({"sheet_id": sid, "units_per_px": upp})
        tabs = ann.setdefault("sheet_tabs", [])
        if sid not in tabs:
            tabs.append(sid)
        return upp

    upp = _write(project_id, add)
    check = seam_check(project_id, stitch, upp)
    _store_check(project_id, sid, check, aligned=False)
    return {"stitch_id": sid, "name": stitch["name"], "members": members, "units_per_px": upp,
            "seam_check": check, "next": ("Butted flush left to right. If the match line does not line up, call "
                                           "align_stitch with the same feature's point on two members.")}


def _verified_seams(check: dict, members: list) -> list[float] | None:
    """Where the seam check found the linework meeting (#642), one per joint — only from a passed check, so a
    withheld grade never moves the seam off the page-overlap midline."""
    coords = check.get("seam_coords") if isinstance(check, dict) and check.get("passed") else None
    if not (isinstance(coords, list) and 0 < len(coords) < len(members)
            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in coords)):
        return None
    return [float(v) for v in coords]


def _store_check(project_id: str, sid: str, check: dict, *, aligned: bool) -> None:
    def put(ann):
        for st in ann.get("stitches") or []:
            if isinstance(st, dict) and st.get("id") == sid:
                st["seam_check"] = check
                st["aligned"] = bool(aligned)
                seams = _verified_seams(check, st.get("members") or [])
                if seams:
                    st["seams"] = seams
                else:
                    st.pop("seams", None)
    _write(project_id, put)


def align(project_id: str, stitch_id: str, *, anchor: dict | None = None, moving: dict | None = None,
          nudge: dict | None = None) -> dict:
    import main
    ann = main._read_annotations(project_id)
    st = next((s for s in ann.get("stitches") or [] if isinstance(s, dict) and s.get("id") == stitch_id), None)
    if st is None:
        raise HTTPException(404, detail=f"{stitch_id}: no such stitch")
    live = sum(1 for coll in ("shapes", "markups") for r in ann.get(coll) or [] if isinstance(r, dict) and r.get("sheet_id") == stitch_id)
    if live:
        raise HTTPException(409, detail={"code": "stitch_has_takeoff", "message": (
            f"Not aligned: {live} takeoff item(s) already live on this stitch; moving its sheets would shift them off "
            "their ink. Align a fresh stitch, or delete those items first.")})
    members = [dict(m) for m in st["members"]]
    by_key = {_canon(m["key"]): i for i, m in enumerate(members)}
    dims = member_dims(project_id, [m["key"] for m in members])
    if nudge is not None:
        k = _canon(str(nudge.get("sheet_id") or ""))
        if k not in by_key:
            raise HTTPException(422, detail=f"{nudge.get('sheet_id')} is not a member of this stitch")
        i = by_key[k]
        members[i]["dx"] += float(nudge.get("dx") or 0)
        members[i]["dy"] += float(nudge.get("dy") or 0)
        moved = members[i]["key"]
    else:
        pts = []
        for side in (anchor, moving):
            k = _canon(str((side or {}).get("sheet_id") or ""))
            pt = (side or {}).get("point_norm")
            if k not in by_key or not (isinstance(pt, (list, tuple)) and len(pt) == 2):
                raise HTTPException(422, detail="anchor and moving each need a member sheet_id and point_norm [u, v]")
            m = members[by_key[k]]
            d = dims[m["key"]]
            pts.append((by_key[k], m["dx"] + float(pt[0]) * d["w"], m["dy"] + float(pt[1]) * d["h"]))
        (ai, ax, ay), (bi, bx, by) = pts
        if ai == bi:
            raise HTTPException(422, detail="Both points are on the same sheet; give the matching point on the other sheet.")
        members[bi]["dx"] += ax - bx
        members[bi]["dy"] += ay - by
        moved = members[bi]["key"]
    members = normalize(members)

    def put(a):
        for s in a.get("stitches") or []:
            if isinstance(s, dict) and s.get("id") == stitch_id:
                s["members"] = members
                s.pop("seam_check", None)
                s.pop("seams", None)   # the old placement's seam; the check re-derives it
                s["aligned"] = True
    _write(project_id, put)
    check = seam_check(project_id, {**st, "members": members}, _upp(ann, stitch_id))
    _store_check(project_id, stitch_id, check, aligned=True)
    return {"stitch_id": stitch_id, "moved": moved, "members": members, "seam_check": check}
