# SPDX-License-Identifier: AGPL-3.0-only — includes code ported from OpenTakeoff (Kentucky AI and contributors); see THIRD-PARTY-NOTICES.md
"""The takeoff side of the PDF page tools: which sheet keys move where, and what turns with a rotated page.

Ported from OpenTakeoff web/src/lib/pageTransforms.ts (#578) — remapWorkspaceState and rotateTakeoffOnSheet — and
widened to every per-sheet record Premium keeps in the annotations document. The canvas twin is
frontend/src/lib/pageTransforms.js; both use the same rotation math (tests pin them to each other's cases).

A sheet key is "file.pdf" for page 1 and "file.pdf#N" for page N >= 2 ("file.pdf#1" is page 1 too). Geometry is
normalized to the page as it is SHOWN (after /Rotate): (u, v) in 0..1 from the top-left, so a clockwise quarter turn
of the page is (u, v) -> (1 - v, u). Nothing here reads a PDF.

Rules the page tools rely on:
  - a record keyed to a sheet that moves goes with it; a record keyed to a sheet that is removed is dropped — the
    API refuses to remove a page that still carries takeoff, so only page bookkeeping (scales, tabs) can drop;
  - every field named sheet_id / src_sheet_id / sheet_key anywhere in the document moves (agent candidates, plans,
    scale reads and future keys included), as do the per-sheet maps and lists named below;
  - a rotated sheet's shapes, markups, approvals, candidates, calibration regions, fill aids and axis scales turn
    with it; quantities do not change (the turn is rigid in feet).
"""
from __future__ import annotations

import copy
from typing import Callable, Iterable

KEY_FIELDS = ("sheet_id", "src_sheet_id", "sheet_key", "source_sheet_id")
KEY_LIST_FIELDS = ("sheet_ids", "sheet_group", "last_group", "sheet_tabs", "sheetGroup", "lastGroup", "openTabs", "refSet")
KEYED_MAPS = ("sheet_levels", "sheet_names", "layer_overrides", "sheetLevels", "layerOverrides", "scales",
              "scaleSources", "scaleUnconfirmed", "detectedScales", "sheetRotations")
DOOR_ANSWERS = ("door_answers", "doorAnswers")


# ── keys ────────────────────────────────────────────────────────────────────

def sheet_key(file: str, page: int) -> str:
    return f"{file}#{page}" if page > 1 else file


def parse_key(key: str) -> tuple[str, int]:
    i = key.rfind("#")
    if i > 0 and key[i + 1:].isdigit():
        return key[:i], int(key[i + 1:])
    return key, 1


def key_map(file: str, old_to_new: dict[int, int | None] | Callable[[int], int | None], total_old: int,
            new_file: str | None = None) -> dict[str, str | None]:
    """{old key: new key or None (removed)} for every page of `file`. Both spellings of page 1 are listed."""
    new_file = new_file or file
    get = old_to_new if callable(old_to_new) else (lambda p: old_to_new.get(p))
    out: dict[str, str | None] = {}
    for p in range(1, total_old + 1):
        n = get(p)
        new = sheet_key(new_file, n) if n and n > 0 else None
        out[sheet_key(file, p)] = new
        if p == 1:
            out[f"{file}#1"] = new
    return out


def touched_keys(doc: dict, keys: Iterable[str]) -> dict[str, int]:
    """How many shapes, markups, approvals and stitch memberships ride each of `keys` — what a page removal would lose."""
    wanted = {k: parse_key(k) for k in keys}
    hits: dict[str, int] = {}

    def bump(k):
        if not isinstance(k, str):
            return
        pk = parse_key(k)
        for orig, w in wanted.items():
            if pk == w:
                hits[orig] = hits.get(orig, 0) + 1

    for coll in ("shapes", "markups", "approvals"):
        for r in doc.get(coll) or []:
            if isinstance(r, dict):
                bump(r.get("sheet_id"))
    for st in doc.get("stitches") or []:
        for m in (st or {}).get("members") or []:
            bump((m or {}).get("key"))
    return hits


# ── rotation (pageTransforms.ts, same cases) ────────────────────────────────

def normalize_angle(angle) -> int:
    try:
        a = int(round(float(angle))) % 360
    except (TypeError, ValueError):
        return 0
    return a if a in (90, 180, 270) else 0


def _is_pt(p) -> bool:
    return isinstance(p, (list, tuple)) and len(p) >= 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in p[:2])


def rotate_point(pt, angle: int):
    if not _is_pt(pt):
        return pt
    a = normalize_angle(angle)
    u, v = pt[0], pt[1]
    rest = list(pt[2:])
    if a == 90:
        out = [1 - v, u]
    elif a == 180:
        out = [1 - u, 1 - v]
    elif a == 270:
        out = [v, 1 - u]
    else:
        out = [u, v]
    return out + rest


def rotate_ring(ring, angle):
    return [rotate_point(p, angle) for p in ring] if isinstance(ring, list) else ring


def rotate_rect_pts(rect, angle):
    """[[x0, y0], [x1, y1]] -> the turned rect, re-ordered top-left / bottom-right."""
    if not (isinstance(rect, list) and len(rect) >= 2 and _is_pt(rect[0]) and _is_pt(rect[1])):
        return rect
    p0, p1 = rotate_point(rect[0], angle), rotate_point(rect[1], angle)
    return [[min(p0[0], p1[0]), min(p0[1], p1[1])], [max(p0[0], p1[0]), max(p0[1], p1[1])]]


def rotate_flat_rect(r, angle):
    """[x0, y0, x1, y1] -> the turned rect, same form."""
    if not (isinstance(r, list) and len(r) == 4 and all(isinstance(v, (int, float)) for v in r)):
        return r
    (a, b), (c, d) = rotate_rect_pts([[r[0], r[1]], [r[2], r[3]]], angle)
    return [a, b, c, d]


def rotate_shape(shape: dict, angle: int) -> dict:
    a = normalize_angle(angle)
    if not a or not isinstance(shape, dict):
        return shape
    s = dict(shape)
    if isinstance(s.get("verts_norm"), list):
        s["verts_norm"] = rotate_ring(s["verts_norm"], a)
    for holes_key in ("verts_norm_holes", "holes_norm"):
        if isinstance(s.get(holes_key), list):
            s[holes_key] = [rotate_ring(h, a) for h in s[holes_key]]
    if isinstance(s.get("islands"), list):
        s["islands"] = [rotate_ring(r, a) if isinstance(r, list) else r for r in s["islands"]]
    if isinstance(s.get("origin"), dict):
        o = dict(s["origin"])
        if _is_pt(o.get("seed_norm")):
            o["seed_norm"] = rotate_point(o["seed_norm"], a)
        if isinstance(o.get("proposed_verts_norm"), list):
            o["proposed_verts_norm"] = rotate_ring(o["proposed_verts_norm"], a)
        s["origin"] = o
    for pt_key in ("at", "label_at", "anchor_norm"):
        if _is_pt(s.get(pt_key)):
            s[pt_key] = rotate_point(s[pt_key], a)
    return s


def rotate_markup(markup: dict, angle: int, dims: tuple[float, float] | None = None) -> dict:
    """`dims` = the sheet's shown (w, h) BEFORE the turn, for an image markup's width fraction."""
    a = normalize_angle(angle)
    if not a or not isinstance(markup, dict):
        return markup
    m = dict(markup)
    for k in ("at", "target", "from", "to"):
        if _is_pt(m.get(k)):
            m[k] = rotate_point(m[k], a)
    if isinstance(m.get("pts"), list):
        m["pts"] = rotate_ring(m["pts"], a)
    if isinstance(m.get("quads"), list):
        m["quads"] = [rotate_ring(q, a) if isinstance(q, list) else q for q in m["quads"]]
    if isinstance(m.get("rect"), list):
        m["rect"] = rotate_rect_pts(m["rect"], a)
    if m.get("type") == "image" and a in (90, 270):
        try:
            w, aspect = float(m.get("w")), float(m.get("aspect"))
        except (TypeError, ValueError):
            w = aspect = 0
        if w > 0 and aspect > 0:
            m["aspect"] = 1 / aspect
            if dims and dims[0] > 0 and dims[1] > 0:
                m["w"] = w * dims[0] * aspect / dims[1]
    return m


def rotate_approval(approval: dict, angle: int) -> dict:
    a = normalize_angle(angle)
    if not a or not isinstance(approval, dict) or not _is_pt(approval.get("at")):
        return approval
    return {**approval, "at": rotate_point(approval["at"], a)}


def rotate_sheet_entry(entry: dict, angle: int) -> dict:
    """A `sheets[]` row: calibration regions and fill aids turn; axis scales swap on a quarter turn. The uniform
    units_per_px is per baseline pixel and pixels are square, so it stands."""
    a = normalize_angle(angle)
    if not a or not isinstance(entry, dict):
        return entry
    e = dict(entry)
    regions = e.get("calibration_regions")
    if isinstance(regions, list):
        e["calibration_regions"] = [
            {**r, "bounds_norm": rotate_flat_rect(r.get("bounds_norm"), a)} if isinstance(r, dict) else r for r in regions]
    axes = e.get("calibration_axes")
    if isinstance(axes, dict) and a in (90, 270) and "units_per_px_x" in axes and "units_per_px_y" in axes:
        e["calibration_axes"] = {**axes, "units_per_px_x": axes["units_per_px_y"], "units_per_px_y": axes["units_per_px_x"]}
    if isinstance(e.get("fills_splits"), list):
        e["fills_splits"] = [rotate_ring(seg, a) if isinstance(seg, list) else seg for seg in e["fills_splits"]]
    if isinstance(e.get("fills_excludes"), list):
        e["fills_excludes"] = [rotate_flat_rect(r, a) for r in e["fills_excludes"]]
    return e


# ── the whole document ──────────────────────────────────────────────────────

def _lookup(km: dict[str, str | None], k):
    """(found, new) for a key; page-1 spellings are equivalent."""
    if not isinstance(k, str):
        return False, k
    if k in km:
        return True, km[k]
    f, p = parse_key(k)
    canon = sheet_key(f, p)
    if canon in km:
        return True, km[canon]
    return False, k


def _remap_value(node, km, *, inside_stitches=False):
    """Walk the document, rewriting keys. Returns (new node, keep?) — keep is False for a record whose key was removed."""
    if isinstance(node, dict):
        for f in KEY_FIELDS:
            if f in node:
                found, new = _lookup(km, node[f])
                if found and new is None and f == "sheet_id":
                    return None, False
        out = {}
        for k, v in node.items():
            if k in KEY_FIELDS:
                found, new = _lookup(km, v)
                out[k] = new if found and new is not None else v
            elif k in KEY_LIST_FIELDS and isinstance(v, list):
                lst = []
                for x in v:
                    found, new = _lookup(km, x)
                    if found and new is None:
                        continue
                    lst.append(new if found else x)
                out[k] = list(dict.fromkeys(lst)) if all(isinstance(x, str) for x in lst) else lst
            elif k in ("refKey",) and isinstance(v, str):
                found, new = _lookup(km, v)
                out[k] = new if found and new else v
            elif k in KEYED_MAPS and isinstance(v, dict):
                m = {}
                for kk, vv in v.items():
                    found, new = _lookup(km, kk)
                    if found and new is None:
                        continue
                    m[new if found else kk] = vv
                out[k] = m
            elif k in DOOR_ANSWERS and isinstance(v, dict):
                m = {}
                for kk, vv in v.items():
                    if isinstance(kk, str) and kk.startswith("added:"):
                        found, new = _lookup(km, kk[len("added:"):])
                        if found and new is None:
                            continue
                        m[f"added:{new}" if found else kk] = vv
                    else:
                        m[kk] = vv
                out[k] = m
            elif k == "stitches" and isinstance(v, list):
                out[k] = [_remap_stitch(st, km) for st in v]
            else:
                nv, keep = _remap_value(v, km)
                out[k] = nv if keep else None
        return out, True
    if isinstance(node, list):
        out = []
        for x in node:
            nv, keep = _remap_value(x, km)
            if keep:
                out.append(nv)
        return out, True
    return node, True


def _remap_stitch(st, km):
    if not isinstance(st, dict):
        return st
    members = []
    for m in st.get("members") or []:
        if not isinstance(m, dict):
            continue
        found, new = _lookup(km, m.get("key"))
        if found and new is None:
            continue
        members.append({**m, "key": new} if found else m)
    out = {**st, "members": members}
    if len(members) != len(st.get("members") or []):
        out.pop("seam_check", None)
        out.pop("seams", None)
        out["aligned"] = False
    return out


def remap_document(doc: dict, km: dict[str, str | None]) -> dict:
    """A copy of the annotations document with every sheet key moved per `km`."""
    if not km:
        return copy.deepcopy(doc)
    out, _ = _remap_value(copy.deepcopy(doc), km)
    return out


ROTATED_COLLECTIONS = ("shapes", "markups", "approvals", "_agent_candidates", "sheets")


def rotate_document(doc: dict, rotations: dict[str, int], dims: dict[str, tuple[float, float]] | None = None) -> dict:
    """Turn the geometry of each sheet in `rotations` ({sheet key: clockwise angle}). `dims[key]` = that sheet's shown
    (w, h) before the turn (image markups only)."""
    rot = {}
    for k, a in (rotations or {}).items():
        f, p = parse_key(k)
        if normalize_angle(a):
            rot[sheet_key(f, p)] = normalize_angle(a)
    if not rot:
        return doc
    dims = dims or {}
    out = dict(doc)

    def angle_of(rec):
        if not isinstance(rec, dict) or not isinstance(rec.get("sheet_id"), str):
            return 0, None
        f, p = parse_key(rec["sheet_id"])
        k = sheet_key(f, p)
        return rot.get(k, 0), k

    for coll in ROTATED_COLLECTIONS:
        rows = doc.get(coll)
        if not isinstance(rows, list):
            continue
        new_rows = []
        for r in rows:
            a, k = angle_of(r)
            if not a:
                new_rows.append(r)
            elif coll == "markups":
                new_rows.append(rotate_markup(r, a, dims.get(k)))
            elif coll == "approvals":
                new_rows.append(rotate_approval(r, a))
            elif coll == "sheets":
                new_rows.append(rotate_sheet_entry(r, a))
            else:
                new_rows.append(rotate_shape(r, a))
        out[coll] = new_rows
    # A stitch member's offset is in its own sheet's frame; turning a member invalidates the alignment, never the
    # shapes drawn on the composite (they are keyed to the stitch). Say so instead of guessing a new placement.
    stitches = doc.get("stitches")
    if isinstance(stitches, list):
        out["stitches"] = [
            ({**st, "aligned": False, "needs_realign": True} if isinstance(st, dict) and any(
                isinstance(m, dict) and isinstance(m.get("key"), str) and sheet_key(*parse_key(m["key"])) in rot
                for m in st.get("members") or []) else st)
            for st in stitches]
        for st in out["stitches"]:
            if isinstance(st, dict) and st.get("needs_realign"):
                st.pop("seam_check", None)
                st.pop("seams", None)
    return out


# ── roll goods (a quarter turn must not change a quantity) ───────────────────
# roll_setup.direction ("ns" | "ew" | "auto", per condition) and a shape's roll_layout ({laneCount, laneAxis "x"|"y"|
# "bands", lanes: {i: {runMin, runMax}}}, run extents in FEET from the sheet's top-left) are page-relative. They turn
# with the page exactly: the run extent maps through the turn and the lane axis swaps on a quarter turn. The roll
# planner lays lanes from the LOW edge of the lane axis (the last lane takes the remainder), so a turn that reverses
# the lane axis would have the planner re-lay the lanes from the other wall: those layouts are carried over (indices
# reversed) and the condition is flagged for review instead of claimed equal. A direction shared with sheets that were
# not all turned the same way is left as it was and flagged.

ROLL_REVIEW = "roll_review"


def _ft_map(a: int, wf: float, hf: float, axis: str):
    """(new axis, f, reversed) for coordinate ``axis`` under a clockwise turn ``a`` of a wf x hf (feet) sheet."""
    if a == 90:
        return ("y", lambda c: c, False) if axis == "x" else ("x", lambda c: hf - c, True)
    if a == 180:
        return (axis, (lambda c: wf - c) if axis == "x" else (lambda c: hf - c), True)
    if a == 270:
        return ("y", lambda c: wf - c, True) if axis == "x" else ("x", lambda c: c, False)
    return axis, (lambda c: c), False


def rotate_roll_layout(layout: dict, a: int, wf: float, hf: float) -> tuple[dict, str | None]:
    """(turned layout, review reason or None)."""
    axis = layout.get("laneAxis")
    if axis not in ("x", "y"):
        return layout, "banded roll layout: its cuts run both ways and cannot be turned exactly"
    run_axis = "y" if axis == "x" else "x"
    new_lane_axis, _f_lane, reversed_lanes = _ft_map(a, wf, hf, axis)
    _new_run_axis, f_run, _ = _ft_map(a, wf, hf, run_axis)
    n = int(layout.get("laneCount") or 0)
    lanes = {}
    for k, v in (layout.get("lanes") or {}).items():
        try:
            i = int(k)
        except (TypeError, ValueError):
            continue
        j = (n - 1 - i) if reversed_lanes and n else i
        nv = dict(v) if isinstance(v, dict) else v
        if isinstance(v, dict) and isinstance(v.get("runMin"), (int, float)) and isinstance(v.get("runMax"), (int, float)):
            p, q = f_run(v["runMin"]), f_run(v["runMax"])
            nv["runMin"], nv["runMax"] = min(p, q), max(p, q)
        lanes[str(j)] = nv
    out = {**layout, "laneAxis": new_lane_axis, "lanes": lanes}
    why = ("the turn reverses the lane order: the roll planner lays lanes from the other wall now, so check the cuts"
           if reversed_lanes and n > 1 else None)
    return out, why


def rotate_rolls(doc: dict, rot: dict[str, int], dims: dict[str, tuple[float, float]]) -> tuple[dict, list[dict]]:
    """Turn roll_layout on the turned sheets' shapes and roll_setup.direction on their conditions.
    ``rot``/``dims`` are keyed by canonical sheet key (dims: shown points BEFORE the turn). Returns (doc, review)."""
    review: list[dict] = []
    shapes = doc.get("shapes")
    if not isinstance(shapes, list) or not rot:
        return doc, review
    upp = {}
    for s in doc.get("sheets") or []:
        if isinstance(s, dict) and isinstance(s.get("sheet_id"), str) and isinstance(s.get("units_per_px"), (int, float)):
            upp[sheet_key(*parse_key(s["sheet_id"]))] = float(s["units_per_px"])
    flagged: dict[str, set] = {}
    new_shapes = []
    for sh in shapes:
        k = sheet_key(*parse_key(sh["sheet_id"])) if isinstance(sh, dict) and isinstance(sh.get("sheet_id"), str) else None
        a = rot.get(k, 0) if k else 0
        if a and isinstance(sh.get("roll_layout"), dict):
            d, u = dims.get(k), upp.get(k)
            if d and u:
                lay, why = rotate_roll_layout(sh["roll_layout"], a, d[0] * 2 * u, d[1] * 2 * u)
                sh = {**sh, "roll_layout": lay}
            else:
                why = "no scale or page size to turn the roll layout with"
            if why:
                flagged.setdefault(sh.get("condition_id") or "", set()).add((k, why))
        new_shapes.append(sh)
    out = {**doc, "shapes": new_shapes}
    # the condition-wide direction: turned only when every sheet the condition is on turned the same way
    on_sheets: dict[str, dict[str, int]] = {}
    for sh in new_shapes:
        if isinstance(sh, dict) and isinstance(sh.get("sheet_id"), str) and sh.get("condition_id"):
            k = sheet_key(*parse_key(sh["sheet_id"]))
            on_sheets.setdefault(sh["condition_id"], {})[k] = rot.get(k, 0)
    conds = []
    for c in doc.get("conditions") or []:
        if not isinstance(c, dict) or c.get("id") not in on_sheets:
            conds.append(c)
            continue
        angles = set(on_sheets[c["id"]].values())
        direction = (c.get("roll_setup") or {}).get("direction") if isinstance(c.get("roll_setup"), dict) else None
        turned = {k for k, a in on_sheets[c["id"]].items() if a}
        nc = c
        if turned and direction in ("ns", "ew"):
            quarter = {a % 180 for a in angles}
            if len(quarter) == 1:                       # every sheet turned the same parity (or 180s only): exact
                if quarter == {90}:
                    nc = {**c, "committed_roll_setup": c.get("committed_roll_setup", c.get("roll_setup")),
                          "roll_setup": {**c["roll_setup"], "direction": "ew" if direction == "ns" else "ns"},
                          "roll_setup_revision": _new_revision()}
            else:
                flagged.setdefault(c["id"], set()).add((", ".join(sorted(turned)), (
                    f"the {direction.upper()} roll direction is shared with sheets that were not all turned the same "
                    "way; it was left as it was — check it on the turned sheets")))
        if c["id"] in flagged:
            items = sorted(flagged.pop(c["id"]))
            nc = {**nc, ROLL_REVIEW: [{"sheet_id": k, "reason": why} for k, why in items]}
            review += [{"condition_id": c["id"], "finish_tag": c.get("finish_tag") or "", "sheet_id": k, "reason": why}
                       for k, why in items]
        conds.append(nc)
    for cid, items in flagged.items():               # a flag whose condition is gone still reaches the person
        review += [{"condition_id": cid, "sheet_id": k, "reason": why} for k, why in sorted(items)]
    if doc.get("conditions") is not None:
        out["conditions"] = conds
    return out, review


def _new_revision() -> str:
    import uuid
    return str(uuid.uuid4())
