"""Schedule changes an addendum makes, and the quantities that follow them (revisions plan 3.4).

An addendum often changes a schedule and nothing on the plans: "104 FLOOR VCT-1 → LVT-1", "door 112B added", "door 106
HW-3 → HW-5". Those move money although no linework moved, so the Addenda record lists them with what follows:

* Room-finish schedules — FREE: read by the open-source sheet graph (``os_reading.graph``, the verbatim
  ``frontend/src/lib/os`` readers: room-finish tables and room tags). A finish cell that changed names the takeoff in
  that room drawn with the old finish ("416 SF of VCT-1 in room 104"), and one click re-tags it to the new finish (the
  shapes move to that condition: one is made from the old one when the takeoff has none). A row added says which room
  has nothing measured yet.
* Door schedules — FREE: read by the open-source Doors Suite (``doorSuite.ts`` readDoorSchedule, run by
  ``mcp/scripts/os_read_cli.mjs`` "door-docs"). Rows added and removed are doors (+1 / −1 EA) and hardware-set changes
  move one opening from one set to another (HW-3 −1, HW-5 +1).
* Every other trade's schedule (plumbing fixtures, equipment, windows, …) is the Plan Indexer's (AGENTS.md): the free
  answer names WHICH schedules changed on the addendum's sheets, never their rows, and ``other`` reads them only through
  ``plan_reading.require()`` — 402 ``paid_feature_locked`` without access, never a smaller answer passed off as whole.

Nothing on the free path calls the Plan Indexer or Kentucky AI.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from deps import current_user, require_auth

router = APIRouter(dependencies=[Depends(require_auth)])

DOOR_FIELDS = (("fromRoom", "FROM"), ("toRoom", "TO"), ("width", "WIDTH"), ("height", "HEIGHT"), ("doorType", "TYPE"),
               ("material", "MATL"), ("finish", "FINISH"), ("glass", "GLASS"), ("frameType", "FRAME TYPE"),
               ("frameMaterial", "FRAME MATL"), ("frameFinish", "FRAME FINISH"), ("rating", "RATING"),
               ("hwSet", "HDW SET"), ("remarks", "REMARKS"))
# the finish columns whose change moves a measured quantity, and which quantity
FINISH_COLUMNS = (("FLOOR", "floor", "area_sf", "SF"), ("BASE", "base", "perimeter_lf", "LF"),
                  ("WALL", "walls", "wall_sf", "SF"), ("CEIL", "ceiling", "area_sf", "SF"))
_DOOR_V = 1


def _n(v) -> str:
    return " ".join(str(v or "").split()).upper()


def _key(k: str) -> str:
    return str(k or "").strip().removesuffix("#1")


def linked_pairs(rec: dict) -> list[tuple[str, str]]:
    return [(_key(p["revises"]), _key(p["sheet_id"])) for p in rec.get("pages") or []
            if p.get("status") == "linked" and p.get("revises")]


def _record(project_id: str, addendum_id: str) -> tuple[dict, dict]:
    import addenda
    import store
    if not store.is_safe_id(project_id):
        raise HTTPException(404, "not found")
    project = store.get_project(project_id)
    if project is None:
        raise HTTPException(404, "project not found")
    rec = next((a for a in addenda.records(project) if a.get("id") == addendum_id), None)
    if rec is None:
        raise HTTPException(404, "addendum record not found")
    return project, rec


# ── room-finish schedules: the open-source sheet graph ─────────────────────────────────────────────────────────────
def _tables_by_sheet(graph: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for t in graph.get("tables") or []:
        out.setdefault(_key(t.get("sheet")), []).append(t)
    return out


def _title(t: dict) -> str:
    tt = t.get("title")
    return str(tt.get("text") if isinstance(tt, dict) else tt or "").strip()


def _rows(t: dict) -> dict[str, dict[str, str]]:
    out = {}
    for r in t.get("rows") or []:
        k = _n(r.get("key"))
        if k:
            out[k] = {str(h): str((c or {}).get("text") if isinstance(c, dict) else c or "").strip()
                      for h, c in (r.get("cells") or {}).items()}
    return out


def _pair_tables(bts: list[dict], its: list[dict]) -> list[tuple[dict, dict]]:
    out, used = [], set()
    for it in its:
        best = None
        for bt in bts:
            if id(bt) in used:
                continue
            same_title = _n(_title(bt)) == _n(_title(it))
            share = len(set(_rows(bt)) & set(_rows(it))) / max(1, min(len(_rows(bt)), len(_rows(it))))
            score = (2 if same_title else 0) + share
            if score >= 0.5 and (best is None or score > best[0]):
                best = (score, bt)
        if best:
            used.add(id(best[1]))
            out.append((best[1], it))
    return out


def _diff_rows(b: dict, i: dict, key_cols: set[str]) -> list[dict]:
    changes = []
    for k, cells in i.items():
        if k not in b:
            changes.append({"type": "row_added", "key": k, "cells": {h: v for h, v in cells.items() if h not in key_cols and v}})
            continue
        for h in sorted(set(cells) | set(b[k])):
            if h in key_cols:
                continue
            bv, iv = b[k].get(h, ""), cells.get(h, "")
            if _n(bv) != _n(iv):
                changes.append({"type": "cell", "key": k, "column": h, "before": bv or None, "after": iv or None})
    for k, cells in b.items():
        if k not in i:
            changes.append({"type": "row_removed", "key": k, "cells": {h: v for h, v in cells.items() if h not in key_cols and v}})
    return changes


def room_finish(pairs: list[tuple[str, str]], graph: dict) -> list[dict]:
    by = _tables_by_sheet(graph)
    out = []
    for base, inc in pairs:
        bts = [t for t in by.get(base, []) if t.get("kind") == "room-finish"]
        its = [t for t in by.get(inc, []) if t.get("kind") == "room-finish"]
        for bt, it in _pair_tables(bts, its):
            headers = [str(h) for h in it.get("headers") or []]
            changes = _diff_rows(_rows(bt), _rows(it), {headers[0]} if headers else set())
            if changes:
                out.append({"kind": "room_finish", "title": _title(it) or "ROOM FINISH SCHEDULE", "base": base, "incoming": inc,
                            "headers": headers, "changes": changes})
    return out


def _title_above(lines: list[dict], bbox) -> str:
    """The schedule's own title: the nearest line above the table that says SCHEDULE (or else the nearest line)."""
    above = [ln for ln in lines if ln["y1"] <= bbox[1] + 2 and bbox[1] - ln["y1"] < 120 and ln["x0"] < bbox[2] and ln["x1"] > bbox[0] - 40]
    named = [ln for ln in above if "SCHEDULE" in _n(ln.get("text"))]
    pick = max(named or above, key=lambda ln: ln["y1"], default=None)
    return str(pick.get("text") or "").strip() if pick else ""


def is_revision_table(title: str, header: dict | None) -> bool:
    """The title block's revision table (REVISIONS · NO. / DESCRIPTION / DATE) or the cover's sheet index (SHEET NO. /
    SHEET TITLE / issue columns): the set's issue history, which Compare lists on its own — not a trade's schedule
    (H07 verify)."""
    t = _n(title)
    heads = [_n(v) for v in (header or {}).values()]
    if re.search(r"\bREVISIONS?\b", t) and "SCHEDULE" not in t:
        return True
    has = lambda w: any(re.search(rf"\b{w}\b", h) for h in heads)     # noqa: E731
    if has("DESCRIPTION") and has("DATE") and (has("REV") or has("NO") or has("REVISION")):
        return True
    # the cover's sheet (drawing) index: which sheets the set holds and in which issue — also issue history
    if re.search(r"\b(SHEET|DRAWING) (INDEX|LIST)\b|\bLIST OF DRAWINGS\b", t) or re.search(r"\bSHEET NO\b", t):
        return True
    return any(re.search(r"\bSHEET\b", h) for h in heads) and (has("TITLE") or has("NO") or has("NUMBER"))


def other_tables(project_id: str, pairs: list[tuple[str, str]], rows: bool = False) -> list[dict]:
    """Schedules on the pair's sheets that are neither room-finish nor door schedules, and changed: the compare's own
    free row diff of the pages' text (what Compare already lists), here only NAMED with a count of rows changed. Their
    rows come back only when the caller passed the paid gate (``rows``)."""
    import revision_api
    import revision_classify as rcl
    import revision_compare as rc
    src = revision_api._source_dir(project_id)
    pages = revision_api._prefetch_text(project_id, [k for p in pairs for k in p])
    out = []
    for base, inc in pairs:
        try:
            br, _ = revision_api._text_runs(project_id, src, base, revision_api._page_px(src, base), pages)
            ir, _ = revision_api._text_runs(project_id, src, inc, revision_api._page_px(src, inc), pages)
        except Exception:   # noqa: BLE001 - a page that cannot be read names no schedule (the record says so)
            continue
        if not br or not ir:
            continue
        bl, il = rc.coalesce_text_lines(br), rc.coalesce_text_lines(ir)
        changes, _, used_i = rcl.diff_tables(rcl.find_tables(bl), rcl.find_tables(il))
        for t in used_i:
            title = _title_above(il, t["bbox"])
            heads = " ".join(_n(v) for v in (t.get("header") or {}).values())
            if re.search(r"\bDOOR\b", _n(title)) or "ROOM FINISH" in _n(title) or ("FLOOR" in heads and "ROOM" in heads):
                continue    # the free readers' own: door and room-finish schedules
            if is_revision_table(title, t.get("header")):
                continue    # the title block's revision table: issue history, not a schedule
            mine = [c for c in changes if rcl._overlap(c["bounds"], t["bbox"]) > 0]
            if not mine:
                continue
            entry = {"kind": "other", "title": title or None, "base": base, "incoming": inc,
                     "rows_changed": len({c.get("key") or c.get("column") for c in mine})}
            if rows:
                entry.update(headers=[t["header"].get(k) for k in sorted(t.get("header") or {})],
                             changes=[{"type": "row_added" if c["type"] == "row_added" else "row_removed" if c["type"] == "row_removed"
                                       else c["type"], "key": c.get("key"), "column": c.get("column"),
                                       "before": c.get("before"), "after": c.get("after")} for c in mine])
            out.append(entry)
    return out


# ── door schedules: the open-source Doors Suite ───────────────────────────────────────────────────────────────────
def _door_schedule(project_id: str, name: str) -> dict | None:
    """The door schedule readDoorSchedule finds in one file (the first DOOR SCHEDULE page), cached by the file's hash."""
    import os_reading
    f = next((x for x in os_reading.files(project_id) if x["name"] == name), None)
    if f is None:
        return None
    path = os_reading._cache_dir(project_id) / f"door_schedule.v{_DOOR_V}.{f['sha256'][:24]}.json"
    got = os_reading._read(path)
    if got is None:
        got = os_reading.run("door-docs", {"files": [{"path": f["path"], "name": f["name"]}]})
        got = {"schedule": got.get("schedule")}
        os_reading._write(path, got)
    return got.get("schedule")


def doors(project_id: str, pairs: list[tuple[str, str]]) -> list[dict]:
    out = []
    cache: dict[str, dict | None] = {}
    for base, inc in pairs:
        sch = []
        for k in (base, inc):
            name = k.split("#", 1)[0]
            if name not in cache:
                cache[name] = _door_schedule(project_id, name)
            s = cache[name]
            sch.append(s if s and _key(s.get("key")) == k else None)
        if not (sch[0] and sch[1]):
            continue
        b = {_n(r.get("mark")): r for r in sch[0].get("rows") or [] if r.get("mark")}
        i = {_n(r.get("mark")): r for r in sch[1].get("rows") or [] if r.get("mark")}
        changes = []
        for m, r in i.items():
            if m not in b:
                changes.append({"type": "row_added", "key": m, "cells": {lab: r.get(f) for f, lab in DOOR_FIELDS if r.get(f)},
                                "follow": {"doors": 1, **({"hardware": {r["hwSet"]: 1}} if r.get("hwSet") else {})}})
                continue
            for f, lab in DOOR_FIELDS:
                if _n(b[m].get(f)) != _n(r.get(f)):
                    ch = {"type": "cell", "key": m, "column": lab, "before": b[m].get(f) or None, "after": r.get(f) or None}
                    if f == "hwSet":
                        hw = {}
                        if b[m].get(f):
                            hw[b[m][f]] = hw.get(b[m][f], 0) - 1
                        if r.get(f):
                            hw[r[f]] = hw.get(r[f], 0) + 1
                        ch["follow"] = {"hardware": hw}
                    changes.append(ch)
        for m, r in b.items():
            if m not in i:
                changes.append({"type": "row_removed", "key": m, "cells": {lab: r.get(f) for f, lab in DOOR_FIELDS if r.get(f)},
                                "follow": {"doors": -1, **({"hardware": {r["hwSet"]: -1}} if r.get("hwSet") else {})}})
        if changes:
            hw: dict[str, int] = {}
            n = 0
            for c in changes:
                n += (c.get("follow") or {}).get("doors", 0)
                for k, v in ((c.get("follow") or {}).get("hardware") or {}).items():
                    hw[k] = hw.get(k, 0) + v
            out.append({"kind": "door", "title": "DOOR SCHEDULE", "base": base, "incoming": inc, "changes": changes,
                        "follow": {"doors": n, "hardware": {k: v for k, v in sorted(hw.items()) if v}}})
    return out


# ── the quantities that follow a finish change ────────────────────────────────────────────────────────────────────
def _inside(pt, poly) -> bool:
    x, y = pt
    inside = False
    for k in range(len(poly)):
        x1, y1 = poly[k]
        x2, y2 = poly[(k + 1) % len(poly)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            inside = not inside
    return inside


def _cond_tag(c: dict) -> str:
    return _n(c.get("finish_tag") or c.get("name") or c.get("label"))


def follow_finishes(project_id: str, project: dict, schedules: list[dict], graph: dict, ann: dict) -> None:
    """Each room-finish cell change in a finish column gets ``takeoff``: the shapes in that room drawn with the old
    finish (current sheets only: an issue an addendum replaced is history), their quantity, and the target condition."""
    import addenda
    import os_reading
    lin = addenda.lineage(project)
    dims = os_reading._dims(project_id)
    tags: dict[str, list[tuple[str, tuple[float, float]]]] = {}
    for r in graph.get("rooms") or []:
        sheet = _key(r.get("sheet"))
        wh = dims.get(sheet)
        b = r.get("bbox")
        if not wh or not isinstance(b, list) or len(b) != 4 or (lin.get(sheet) or {}).get("superseded_by"):
            continue
        tags.setdefault(_n(r.get("tag")), []).append((sheet, ((b[0] + b[2]) / 2 / wh[0], (b[1] + b[3]) / 2 / wh[1])))
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    by_tag = {}
    for c in conds.values():
        by_tag.setdefault(_cond_tag(c), c)
    shapes = [s for s in ann.get("shapes") or [] if isinstance(s, dict) and s.get("verts_norm") and len(s["verts_norm"]) >= 3
              and (s.get("origin") or {}).get("reviewed") is not False]
    for sch in schedules:
        if sch["kind"] != "room_finish":
            continue
        for ch in sch["changes"]:
            if ch["type"] == "row_added":
                where = tags.get(ch["key"]) or []
                ch["follow"] = {"room": ch["key"], "measured": False, "on_sheets": sorted({w[0] for w in where})}
                continue
            if ch["type"] != "cell":
                continue
            col = next((fc for fc in FINISH_COLUMNS if _n(ch["column"]).startswith(fc[0])), None)
            if col is None or not ch.get("before"):
                continue
            where = tags.get(ch["key"]) or []
            hit = []
            for s in shapes:
                c = conds.get(s.get("condition_id")) or {}
                if _cond_tag(c) != _n(ch["before"]):
                    continue
                sheet = _key(s.get("sheet_id"))
                if any(w[0] == sheet and _inside(w[1], s["verts_norm"]) for w in where):
                    hit.append(s)
            qty = round(sum(float((s.get("computed") or {}).get(col[2]) or 0) for s in hit), 2)
            target = by_tag.get(_n(ch["after"])) if ch.get("after") else None
            ch["follow"] = {"room": ch["key"], "what": col[1], "shape_ids": [s.get("id") for s in hit], "qty": qty,
                            "unit": col[3], "from_condition": (conds.get(hit[0].get("condition_id")) or {}).get("finish_tag") if hit else ch["before"],
                            "to_condition": ch.get("after"), "to_exists": target is not None,
                            "retag": bool(hit and ch.get("after"))}


def compute(project_id: str, addendum_id: str, *, paid: bool = False) -> dict:
    import os_reading
    project, rec = _record(project_id, addendum_id)
    pairs = linked_pairs(rec)
    out = {"project_id": project_id, "addendum_id": addendum_id, "pairs": len(pairs), "schedules": [], "other": [],
           "reader": "open-source"}
    if not pairs:
        return out
    graph = os_reading.graph(project_id)
    schedules = room_finish(pairs, graph) + doors(project_id, pairs)
    import main
    follow_finishes(project_id, project, schedules, graph, main._read_annotations(project_id))
    out["schedules"] = schedules
    out["other"] = other_tables(project_id, pairs, rows=paid)
    out["other_locked"] = bool(out["other"]) and not paid
    return out


@router.get("/api/projects/{project_id}/addenda/{addendum_id}/schedule-changes")
def schedule_changes(project_id: str, addendum_id: str, request: Request) -> dict:
    """FREE: the door and room-finish schedule rows this addendum added, removed or changed on the sheets it paired, with
    the quantities that follow; other trades' changed schedules are NAMED only (``other``, ``other_locked``)."""
    current_user(request)
    return compute(project_id, addendum_id)


@router.get("/api/projects/{project_id}/addenda/{addendum_id}/schedule-changes/other")
def schedule_changes_other(project_id: str, addendum_id: str, request: Request) -> dict:
    """PAID: every other trade's schedule rows that changed (plumbing fixtures, equipment, …). The Plan Indexer's read:
    402 ``paid_feature_locked`` without it."""
    current_user(request)
    import plan_reading
    plan_reading.require()
    return compute(project_id, addendum_id, paid=True)


class RetagBody(BaseModel):
    shape_ids: list[str] = Field(min_length=1, max_length=500)
    from_tag: str = Field(min_length=1, max_length=120)
    to_tag: str = Field(min_length=1, max_length=120)
    room: str = Field(default="", max_length=40)


@router.post("/api/projects/{project_id}/addenda/{addendum_id}/schedule-changes/retag")
def retag(project_id: str, addendum_id: str, body: RetagBody, request: Request) -> dict:
    """Move the named takeoff from the old finish's condition to the new finish's (made from the old one when the
    takeoff has none): the schedule's "104 FLOOR VCT-1 → LVT-1" as one click. The estimator's act: an agent gets 403."""
    u = current_user(request)
    if u.get("role") == "agent":
        raise HTTPException(403, "re-tagging takeoff to a new finish is the estimator's call")
    _record(project_id, addendum_id)
    import main
    want = set(body.shape_ids)
    now = datetime.now(timezone.utc).isoformat()
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
        conds = ann.setdefault("conditions", [])
        shapes = [s for s in ann.get("shapes") or [] if isinstance(s, dict) and s.get("id") in want]
        if len(shapes) != len(want):
            raise HTTPException(409, "some of that takeoff changed or is gone — reload and try again")
        by_id = {c.get("id"): c for c in conds if isinstance(c, dict)}
        if any(_cond_tag(by_id.get(s.get("condition_id")) or {}) != _n(body.from_tag) for s in shapes):
            raise HTTPException(409, f"that takeoff is no longer on {body.from_tag} — reload and try again")
        target = next((c for c in conds if isinstance(c, dict) and _cond_tag(c) == _n(body.to_tag)), None)
        made = False
        if target is not None:
            # a takeoff moves only to a condition that measures it (W2): never a floor into an LF-only base
            from shape_measure import refuse_move
            why = refuse_move(shapes, target)
            if why:
                raise HTTPException(409, why)
        if target is None:
            src = by_id.get(shapes[0].get("condition_id")) or {}
            drop = {"id", "committed_fp", "committed_at", "edits", "scope_item_id", "variant_of", "origin_keys", "buildup",
                    "created_via", "finish_tag", "name", "label"}
            cid = "cnd" + hashlib.sha1(f"{project_id}|{body.to_tag}|{now}".encode()).hexdigest()[:10]
            target = {**{k: v for k, v in src.items() if k not in drop}, "id": cid, "finish_tag": body.to_tag.strip(),
                      "created_via": "schedule_retag", "flooring_type": src.get("flooring_type") or "unknown"}
            conds.append(target)
            made = True
        qty = 0.0
        for s in shapes:
            s["condition_id"] = target["id"]
            o = s["origin"] if isinstance(s.get("origin"), dict) else {}
            s["origin"] = o
            o["retagged"] = {"from": body.from_tag, "to": body.to_tag, "room": body.room, "addendum_id": addendum_id,
                             "at": now, "by": u.get("name") or "estimator"}
            qty += float((s.get("computed") or {}).get("area_sf") or 0)
        rev = main._write_annotations(project_id, ann, server_state=True)
    return {"project_id": project_id, "moved": [s.get("id") for s in shapes], "to_condition": target["id"],
            "to_tag": target.get("finish_tag"), "made_condition": made, "area_sf": round(qty, 2), "rev": rev}
