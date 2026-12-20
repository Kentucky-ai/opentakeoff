"""What the Windows and Walls panels show (2026-12-01): the plan models' finds, counted, linked and with their confidence.

The Door Suite's other two halves. The window & storefront detector and the wall detector (plan_models.py, the company's
Kentucky AI models) say WHERE windows and walls are drawn; this module counts them and, where the set is indexed, links
them to what the drawings SAY about them:

  windows   each window found on a plan is linked to the window schedule row whose mark is tagged beside it (the Plan
            Indexer's schedule tables and drawn tags, plan_index.graph). Counted per schedule mark / type, storefront
            apart from windows. Lists: found on plans, scheduled but not located yet, found with no tag.
  walls     each wall run found on a plan is linked to the wall type tagged on it (the Plan Indexer's wall types,
            project_record/wall_types.py, and its drawn tags); an untagged interior wall takes the type the set's
            "interior walls are TYPE X unless noted" note names. Linear feet per wall type; existing walls apart.

Every find keeps the model's own score (``score``, 0..1) and every link says how it was made (``via``: "tag" or "note").
Without the Plan Indexer nothing is linked: the counts are per kind (window / storefront, interior / exterior /
existing) and ``linking`` says why. Reads the stored model reads and the index only: no PDF opened, no model run.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

import durable

LOW_SCORE = 0.5          # under this a find is listed to check (it is still counted until the person leaves it out)
TAG_REACH_FT = 6.0       # a window tag this close to a window (centre to the box's edge) names it
WALL_TAG_REACH_FT = 5.0  # a wall type tag this close to a wall run's centreline names it
LEAVE_OUT = ("Not a window, leave out", "Not a wall, leave out", "Not a floor area, leave out", "Not in this phase, leave out", "Existing, leave out")
_norm = lambda v: re.sub(r"[^A-Z0-9]", "", str(v or "").upper())  # noqa: E731


# ── answers (kept beside the project, like the Door Suite's) ────────────────────────────────────────────────────────
def answers_path(project_dir, kind: str) -> Path:
    return Path(project_dir) / f"{kind}_suite_answers.json"


def read_answers(project_dir, kind: str) -> dict:
    try:
        got = json.loads(answers_path(project_dir, kind).read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save_answer(project_dir, kind: str, question: str, answer: str, by: str = "") -> dict:
    got = read_answers(project_dir, kind)
    if answer:
        got[str(question)[:200]] = {"answer": str(answer)[:500], "by": str(by)[:120]}
    else:
        got.pop(str(question)[:200], None)
    path = answers_path(project_dir, kind)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(got))
    durable.replace(tmp, path)
    return got


def _left_out(answer) -> bool:
    return bool(answer) and str(answer.get("answer") if isinstance(answer, dict) else answer) in LEAVE_OUT


# ── the Plan Indexer's side (None without it) ───────────────────────────────────────────────────────────────────────
def indexed_graph(project_dir):
    """The project's sheet graph, or None when the Plan Indexer is not on this account or has not indexed the set."""
    import plan_index
    try:
        return plan_index.graph(Path(project_dir))
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "PaidFeatureLocked":
            return None
        raise


def _tags_on(graph, sheet: str, keys: set[str]) -> list[dict]:
    out = []
    for t in (graph or {}).get("tags") or []:
        if t.get("sheet") != sheet or t.get("in_table"):
            continue
        k = _norm(t.get("key")) if _norm(t.get("key")) in keys else _norm(t.get("text"))
        b = t.get("bbox")
        if k in keys and isinstance(b, (list, tuple)) and len(b) == 4:
            out.append({"key": k, "text": str(t.get("text") or t.get("key") or ""), "at": [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]})
    return out


def _pt(read: dict, p) -> tuple[float, float]:
    """A page fraction in feet on the sheet (the read's page size and scale)."""
    W, H = read.get("page_pt") or [1.0, 1.0]
    f = float(read.get("fpp") or 1.0)
    return p[0] * W * f, p[1] * H * f


def _box_gap_ft(read, box, at) -> float:
    x0, y0 = _pt(read, box[:2])
    x1, y1 = _pt(read, box[2:])
    x, y = _pt(read, at)
    return math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1))


def _seg_gap_ft(read, pts, at) -> float:
    x, y = _pt(read, at)
    best = math.inf
    ps = [_pt(read, p) for p in pts]
    for (ax, ay), (bx, by) in zip(ps, ps[1:]):
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L))
        best = min(best, math.hypot(x - (ax + t * dx), y - (ay + t * dy)))
    return best


def _wall_gap_ft(read, w, at) -> float:
    """A tag's distance to a wall: to its outline when the model gave one (0 inside it), else to its centreline."""
    ring = w.get("outline_norm")
    if ring:
        if _inside(at, ring):
            return 0.0
        return min(_seg_gap_ft(read, ring + ring[:1], at), _seg_gap_ft(read, w["points_norm"], at))
    return _seg_gap_ft(read, w["points_norm"], at)


def _assign(items, tags, gap, reach) -> dict:
    """{item index: tag}: nearest pairs first, each tag naming one find and each find taking one tag."""
    pairs = sorted((gap(it, t["at"]), i, j) for i, it in enumerate(items) for j, t in enumerate(tags))
    used_i, used_j, out = set(), set(), {}
    for d, i, j in pairs:
        if d > reach:
            break
        if i in used_i or j in used_j:
            continue
        used_i.add(i)
        used_j.add(j)
        out[i] = {**tags[j], "gap_ft": round(d, 1)}
    return out


# ── windows ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _qty(cells: dict) -> int | None:
    for head, v in cells.items():
        if re.search(r"\b(QTY|QUANTITY|NO\.? REQ|COUNT)\b", head):
            m = re.match(r"\s*(\d{1,4})\b", str(v or ""))
            if m:
                return int(m.group(1))
    return None


def _type_cell(cells: dict) -> str:
    for head, v in cells.items():
        if re.search(r"\bTYPE\b", head) and "FRAME" not in head and str(v or "").strip():
            return str(v).strip()
    return ""


def _row_boxes(graph, test) -> dict:
    """{(sheet, MARK): [x0, y0, x1, y1]}: each schedule row's box on its sheet (its cells' boxes together, page fractions)."""
    import wall_openings
    out = {}
    for t in (graph or {}).get("tables") or []:
        if not test(t):
            continue
        for r in t.get("rows") or []:
            mark = wall_openings._mark(r, wall_openings._cells(r))
            boxes = [v.get("bbox") for v in (r.get("cells") or {}).values() if isinstance(v, dict) and isinstance(v.get("bbox"), list) and len(v["bbox"]) == 4]
            if mark and boxes:
                out.setdefault((t.get("sheet"), _norm(mark)), [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)])
    return out


def windows(project_dir, reads: dict, graph=None) -> dict:
    """The Windows panel: every window the model found, linked to the window schedule where the set is indexed."""
    import wall_openings
    answers = read_answers(project_dir, "windows")
    rows, schedules = wall_openings.schedule_rows(graph, "window") if graph else ([], [])
    boxes = _row_boxes(graph, wall_openings._is_window_table) if graph else {}
    marks = {}
    for r in rows:
        marks.setdefault(_norm(r["mark"]), r)
    found = []
    for sheet, read in sorted(reads.items()):
        ws = read.get("windows") or []
        tagged = _assign(ws, _tags_on(graph, sheet, set(marks)), lambda w, at: _box_gap_ft(read, w["box_norm"], at), TAG_REACH_FT) if marks else {}
        for i, w in enumerate(ws):
            wid = f"window:{sheet}:{i}"
            tag = tagged.get(i)
            row = marks.get(tag["key"]) if tag else None
            found.append({"id": wid, "sheet": sheet, "box": w["box_norm"], "kind": w.get("kind") or "window",
                          "score": w.get("score"), "width_ft": w.get("width_ft"), "mark": row["mark"] if row else None,
                          "via": "tag" if row else None, "tag_gap_ft": tag["gap_ft"] if tag else None,
                          "low": (w.get("score") or 0) < LOW_SCORE, "left_out": _left_out(answers.get(wid))})
    counted = [w for w in found if not w["left_out"]]
    types = []
    for key, r in marks.items():
        mine = [w for w in counted if w["mark"] and _norm(w["mark"]) == key]
        q = f"schedule:{r['mark']}"
        types.append({"mark": r["mark"], "type": _type_cell(r.get("cells") or {}), "size": r.get("size_text") or "",
                      "w_ft": r.get("w_ft"), "h_ft": r.get("h_ft"), "scheduled_qty": _qty(r.get("cells") or {}),
                      "row_sheet": r.get("sheet"), "row_title": r.get("title"), "location": r.get("location") or "",
                      # the schedule row as printed (HEIGHT, WIDTH, SILL, OPERATION, ...): the window's card shows it
                      "cells": {str(k): str(v) for k, v in (r.get("cells") or {}).items() if str(v or "").strip()},
                      "row_box": boxes.get((r.get("sheet"), key)),
                      "found": len(mine), "windows": [w["id"] for w in mine], "storefront": any(w["kind"] == "storefront" for w in mine),
                      "left_out": _left_out(answers.get(q)), "answer": (answers.get(q) or {}).get("answer")})
    untagged = [w for w in counted if not w["mark"]]
    by_kind = {}
    for w in counted:
        by_kind[w["kind"]] = by_kind.get(w["kind"], 0) + 1
    questions = []
    for t in types:
        if not t["found"] and not t["left_out"]:
            questions.append({"id": f"schedule:{t['mark']}", "kind": "schedule_only", "mark": t["mark"], "sheet": t["row_sheet"],
                              "text": f"Window {t['mark']} is on the schedule, but no window was found tagged {t['mark']} on the plans read.",
                              **({"answer": t["answer"]} if t["answer"] else {})})
        elif t["scheduled_qty"] is not None and t["found"] != t["scheduled_qty"]:
            questions.append({"id": f"qty:{t['mark']}", "kind": "qty", "mark": t["mark"],
                              "text": f"The schedule says {t['scheduled_qty']} of window {t['mark']}; {t['found']} found tagged on the plans read.",
                              **({"answer": answers[f"qty:{t['mark']}"]["answer"]} if f"qty:{t['mark']}" in answers else {})})
    # a sheet whose windows the person already added to the estimate (the panel's Add, answers["added:<sheet>"]) was
    # reviewed: a window the model scored well stays counted when the Plan Indexer's read lands later and finds no tag
    # beside it (live test 2026-12-15, item 14: kept and reviewed windows flipped back to "Needs a check", and the next
    # Update estimate dropped them). A low score asks as before; it was a question when they were added too.
    added = {str(k)[len("added:"):].removesuffix("#1") for k, v in answers.items() if str(k).startswith("added:") and v}
    for w in found:
        untagged_only = not w["low"] and str(w["sheet"]).removesuffix("#1") in added
        if (w["low"] or (marks and not w["mark"] and not untagged_only)) and (not w["left_out"] or w["id"] in answers):
            why = "has a low score from the model" if w["low"] else "has no window tag beside it"
            questions.append({"id": w["id"], "kind": "plan_only", "window_id": w["id"], "sheet": w["sheet"], "box": w["box"],
                              "text": f"A {w['kind']} found on the plan {why} ({round((w['score'] or 0) * 100)}%).",
                              **({"answer": answers[w["id"]]["answer"]} if w["id"] in answers else {})})
    return {"kind": "windows", "linking": "schedule" if graph is not None else "no_index",
            "schedules": schedules, "sheets": sorted(reads), "windows": found, "types": types,
            "totals": {"found": len(counted), "by_kind": by_kind, "linked": sum(1 for w in counted if w["mark"]),
                       "untagged": len(untagged), "low": sum(1 for w in counted if w["low"]),
                       "scheduled": len(types), "located": sum(1 for t in types if t["found"]),
                       "left_out": len(found) - len(counted)},
            "questions": questions}


# ── walls ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def wall_types(record) -> list[dict]:
    ents = (record or {}).get("entities") or {}
    ents = ents if isinstance(ents, dict) else {e["id"]: e for e in ents}
    out = []
    for e in ents.values():
        if e.get("kind") != "wall_type":
            continue
        f = e.get("facts") or {}
        src = next((x for x in e.get("sources") or [] if isinstance(x, dict) and x.get("bbox_norm")), {})
        out.append({"label": str(f.get("label") or e.get("key") or "").upper(), "text": f.get("text") or "",
                    "legend_box": src.get("bbox_norm"),
                    "legend_sheet": f.get("legend_sheet"), "legend_title": f.get("legend_title") or "",
                    "default_for": f.get("default_for"), "existing": bool(f.get("existing")), "height_ft": f.get("height_ft"),
                    "height_status": f.get("height_status") or ("read" if f.get("height_source") else None)})
    return sorted(out, key=lambda t: t["label"])


def _width_norm(read: dict, thickness_in) -> float | None:
    """A wall's drawn thickness as a fraction of the page's width (the units of points_norm's x), so a run can be drawn as
    a filled band between its two faces (owner 2026-12-03: "it could show both faces of the wall and fill it in")."""
    try:
        t, fpp, w = float(thickness_in or 0), float(read.get("fpp") or 0), float((read.get("page_pt") or [0])[0] or 0)
    except (TypeError, ValueError):
        return None
    if not (0 < t <= 48) or fpp <= 0 or w <= 0:
        return None
    return round(t / 12.0 / fpp / w, 6)


def walls(project_dir, reads: dict, graph=None, record=None) -> dict:
    """The Walls panel: every wall run the model found, linked to its wall type where the set is indexed; LF per type."""
    answers = read_answers(project_dir, "walls")
    types = wall_types(record) if graph is not None else []
    labels = {_norm(t["label"]): t for t in types}
    default = next((t for t in types if t.get("default_for") == "interior"), None)
    found = []
    for sheet, read in sorted(reads.items()):
        ws = read.get("walls") or []
        tagged = _assign(ws, _tags_on(graph, sheet, set(labels)), lambda w, at: _wall_gap_ft(read, w, at), WALL_TAG_REACH_FT) if labels else {}
        for i, w in enumerate(ws):
            wid = f"wall:{sheet}:{i}"
            tag = tagged.get(i)
            t = labels.get(tag["key"]) if tag else None
            via = "tag" if t else None
            if t is None and default and w.get("kind") == "interior":
                t, via = default, "note"
            found.append({"id": wid, "sheet": sheet, "points": w["points_norm"], "kind": w.get("kind") or "interior",
                          **({"outline": w["outline_norm"]} if w.get("outline_norm") else {}),
                          **({"branches": w["branches_norm"]} if w.get("branches_norm") else {}),
                          **({"model_length_ft": w["model_length_ft"]} if w.get("model_length_ft") else {}),
                          **({"faces": w["faces_norm"], "faces_ft": w.get("faces_ft")} if w.get("faces_norm") else {}),
                          **({"width_norm": _width_norm(read, w["thickness_in"])} if _width_norm(read, w.get("thickness_in")) else {}),
                          "score": w.get("score"), "length_ft": w.get("length_ft") or 0.0, "thickness_in": w.get("thickness_in"),
                          "type": t["label"] if t else None, "via": via, "low": (w.get("score") or 0) < LOW_SCORE,
                          "left_out": _left_out(answers.get(wid))})
    counted = [w for w in found if not w["left_out"]]
    new = [w for w in counted if w["kind"] != "existing_poche"]
    lf = lambda ws: round(sum(w["length_ft"] for w in ws), 1)  # noqa: E731
    by_type = []
    for t in types:
        mine = [w for w in new if w["type"] == t["label"]]
        by_type.append({**t, "lf": lf(mine), "runs": len(mine), "by_tag": lf([w for w in mine if w["via"] == "tag"]),
                        "by_note": lf([w for w in mine if w["via"] == "note"]), "walls": [w["id"] for w in mine]})
    untyped = [w for w in new if not w["type"]]
    by_kind = {}
    for w in counted:
        by_kind[w["kind"]] = round(by_kind.get(w["kind"], 0.0) + w["length_ft"], 1)
    questions = []
    for sheet in sorted({w["sheet"] for w in untyped}):
        mine = [w for w in untyped if w["sheet"] == sheet]
        qid = f"untyped:{sheet}"
        if types:
            questions.append({"id": qid, "kind": "untyped", "sheet": sheet, "walls": [w["id"] for w in mine],
                              "text": f"{lf(mine)} ft of wall on this sheet has no wall type tag and no default type applies.",
                              **({"answer": answers[qid]["answer"]} if qid in answers else {})})
    for w in found:
        if w["low"] and (not w["left_out"] or w["id"] in answers):
            questions.append({"id": w["id"], "kind": "plan_only", "wall_id": w["id"], "sheet": w["sheet"],
                              "text": f"A {w['length_ft']:g} ft {w['kind'].replace('_', ' ')} wall run has a low score from the model ({round((w['score'] or 0) * 100)}%).",
                              **({"answer": answers[w["id"]]["answer"]} if w["id"] in answers else {})})
    return {"kind": "walls", "linking": ("types" if types else "no_types") if graph is not None else "no_index",
            "sheets": sorted(reads), "walls": found, "types": by_type,
            "default_type": default["label"] if default else None,
            "totals": {"lf": lf(new), "runs": len(new), "typed_lf": lf([w for w in new if w["type"]]), "untyped_lf": lf(untyped),
                       "existing_lf": lf([w for w in counted if w["kind"] == "existing_poche"]), "by_kind": by_kind,
                       "low": sum(1 for w in counted if w["low"]), "left_out": len(found) - len(counted)},
            "questions": questions}


# ── floors ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _inside(pt, ring) -> bool:
    x, y, hit = pt[0], pt[1], False
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / ((y1 - y0) or 1e-12):
            hit = not hit
    return hit


def room_floor_finishes(graph) -> dict:
    """{ROOM KEY: floor finish code} from the room finish schedules the Plan Indexer read (a FLOOR column)."""
    out = {}
    for t in (graph or {}).get("tables") or []:
        title = str((t.get("title") or {}).get("text") if isinstance(t.get("title"), dict) else t.get("title") or "").upper()
        if "FINISH" not in title:
            continue
        for r in t.get("rows") or []:
            key = _norm(r.get("key"))
            cells = {str(k).upper(): (v or {}).get("text") if isinstance(v, dict) else v for k, v in (r.get("cells") or {}).items()}
            floor = next((str(v).strip() for k, v in cells.items() if "FLOOR" in k and "BASE" not in k and str(v or "").strip() not in ("", "-")), "")
            if key and floor:
                out.setdefault(key, floor.upper())
    return out


def floors(project_dir, reads: dict, graph=None) -> dict:
    """The Floors panel: every floor area the model found, typed by the floor finish of the room tagged inside it (the
    room finish schedule the Plan Indexer read); SF per finish type."""
    answers = read_answers(project_dir, "floors")
    finish = room_floor_finishes(graph) if graph is not None else {}
    found = []
    for sheet, read in sorted(reads.items()):
        tags = _tags_on(graph, sheet, set(finish)) if finish else []
        for i, a in enumerate(read.get("floors") or []):
            fid = f"floor:{sheet}:{i}"
            room = next((t for t in tags if _inside(t["at"], a["points_norm"])), None)
            found.append({"id": fid, "sheet": sheet, "points": a["points_norm"], "kind": a.get("kind") or "floor", "score": a.get("score"),
                          "area_sf": a.get("area_sf") or 0.0, "room": room["text"] if room else None,
                          "type": finish.get(room["key"]) if room else None, "via": "room" if room else None,
                          "low": (a.get("score") or 0) < LOW_SCORE, "left_out": _left_out(answers.get(fid))})
    counted = [f for f in found if not f["left_out"]]
    sf = lambda fs: round(sum(f["area_sf"] for f in fs), 1)  # noqa: E731
    keys = sorted({f["type"] for f in counted if f["type"]} | (set(finish.values()) if finish else set()))
    by_type = [{"label": k, "text": "", "sf": sf([f for f in counted if f["type"] == k]), "areas": sum(1 for f in counted if f["type"] == k),
                "floors": [f["id"] for f in counted if f["type"] == k]} for k in keys]
    questions = [{"id": f["id"], "kind": "plan_only", "floor_id": f["id"], "sheet": f["sheet"],
                  "text": f"A {f['area_sf']:g} SF floor area has a low score from the model ({round((f['score'] or 0) * 100)}%).",
                  **({"answer": answers[f["id"]]["answer"]} if f["id"] in answers else {})} for f in found if f["low"]]
    return {"kind": "floors", "linking": ("finishes" if finish else "no_types") if graph is not None else "no_index",
            "sheets": sorted(reads), "floors": found, "types": by_type,
            "totals": {"sf": sf(counted), "areas": len(counted), "typed_sf": sf([f for f in counted if f["type"]]),
                       "untyped_sf": sf([f for f in counted if not f["type"]]), "low": sum(1 for f in counted if f["low"]),
                       "left_out": len(found) - len(counted)},
            "questions": questions}


def build(project_dir, kind: str) -> dict:
    """GET plan-models/<kind>: the stored reads, linked. The model's own availability is added by the route."""
    import plan_models
    reads = plan_models.cached(project_dir, kind)
    graph = indexed_graph(project_dir)
    if kind == "windows":
        return windows(project_dir, reads, graph)
    if kind == "floors":
        return floors(project_dir, reads, graph)
    if kind != "walls":
        return finds(project_dir, kind, reads)
    record = None
    if graph is not None:
        import project_record
        record = project_record.load(Path(project_dir))
    # a read stored before the existing-walls rule or clean centrelines gets upgraded in place ($0, no model call)
    reads = {k: plan_models.apply_existing_rule(project_dir, k, plan_models.refresh_wall_centrelines(project_dir, k, r))
             for k, r in reads.items()}
    return walls(project_dir, reads, graph, record)


# ── any other model (owner 2026-12-03: "this should work whenever a new model is added") ───────────────────────────────
def finds(project_dir, kind: str, reads: dict) -> dict:
    """A plan model without a panel of its own: every find it made, by its class, with its quantity by the model's shape
    (a box is 1 EA, a line its LF, an area its SF). A catalogue model (shape "generic") is measured find by find
    (plan_models.measure_outline) and each class takes the unit most of its finds have. The procedure ties them to
    conditions."""
    import plan_models
    shape = plan_models.spec(kind)["shape"]
    answers = read_answers(project_dir, kind)
    found, src = [], []
    for sheet, read in sorted(reads.items()):
        for i, f in enumerate(read.get(kind) or []):
            fid = f"{kind}:{sheet}:{i}"
            src.append(f)
            if shape == "generic":
                m = f.get("measure") or "ea"
                qty = {"ea": 1} if m == "ea" else {"lf": f.get("length_ft") or 0.0} if m == "lf" else {"sf": f.get("area_sf") or 0.0}
            else:
                qty = ({"ea": 1} if shape == "boxes" else {"lf": f.get("length_ft") or 0.0} if shape == "lines"
                       else {"sf": f.get("area_sf") or 0.0})
            found.append({"id": fid, "sheet": sheet, "kind": f.get("kind") or kind, "score": f.get("score"), "qty": qty,
                          **({"box": f["box_norm"]} if f.get("box_norm") else {}),
                          **({"points": f["points_norm"]} if f.get("points_norm") else {}),
                          **({"line": f["line_norm"]} if f.get("line_norm") else {}),
                          "low": (f.get("score") or 0) < LOW_SCORE, "left_out": _left_out(answers.get(fid))})
    if shape == "generic":
        # one unit per class: the one most of its finds have (a duct class in LF even if one short piece read as a unit)
        from collections import Counter
        unit_of = {}
        for f in found:
            unit_of.setdefault(f["kind"], Counter())[next(iter(f["qty"]))] += 1
        unit_of = {k: c.most_common(1)[0][0] for k, c in unit_of.items()}
        for f, raw in zip(found, src):
            u = unit_of[f["kind"]]
            if u not in f["qty"]:
                f["qty"] = {"ea": 1} if u == "ea" else {"lf": raw.get("length_ft") or 0.0} if u == "lf" else {"sf": raw.get("area_sf") or 0.0}
    counted = [f for f in found if not f["left_out"]]
    by_class = {}
    for f in counted:
        u = next(iter(f["qty"]))
        row = by_class.setdefault(f["kind"], {"label": f["kind"], "unit": u.upper(), u: 0.0, "found": 0, "finds": []})
        row[u] = round(row[u] + f["qty"][u], 2)
        row["found"] += 1
        row["finds"].append(f["id"])
    units = sorted({next(iter(f["qty"])) for f in found}) or [{"boxes": "ea", "lines": "lf", "areas": "sf"}.get(shape, "ea")]
    totals = {u: round(sum(f["qty"].get(u, 0) for f in counted), 2) for u in units}
    return {"kind": kind, "shape": shape, "unit": units[0].upper() if len(units) == 1 else "/".join(u.upper() for u in units),
            "sheets": sorted(reads), "finds": found, "types": list(by_class.values()),
            "totals": {**totals, "found": len(counted), "left_out": len(found) - len(counted),
                       "low": sum(1 for f in counted if f["low"])}}
