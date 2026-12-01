"""One adapter from any detector or graph model's answer to canvas suggestions.

A catalogue model answers ``{"detections": [...]}`` (``detections`` may also be ``predictions``, ``objects``,
``results`` or ``items``). Each item has a ``class`` (or ``label``/``name``), a ``sheet`` (number or page id), an optional
``confidence`` and at most one geometry:

- ``point`` ``[x, y]`` or ``x``/``y``                → a count marker
- ``box``/``bbox`` ``[x0, y0, x1, y1]``              → a count marker at the box centre
- ``polygon`` ``[[x, y], ...]`` (3+ points)          → an area
- ``polyline``/``line``/``path`` ``[[x, y], ...]``   → a linear run
- ``length_lf`` / ``area_sf`` / ``count`` with no drawable geometry → a quantity reported, nothing placed

Coordinates are sheet-normalised (0..1, top-left origin), or pixels with the answer's ``image`` ``{width, height}``.
Suggestions are pending proposals (pencil): the person accepts them on the canvas. Nothing here knows a model by name.
"""
from __future__ import annotations

from collections import defaultdict

ITEM_KEYS = ("detections", "predictions", "objects", "results", "items", "features")


def _items(answer: dict) -> list[dict]:
    for k in ITEM_KEYS:
        v = answer.get(k)
        if isinstance(v, list):
            return [x for x in v if isinstance(x, dict)]
    return []


def _norm(pts, size):
    out = []
    w, h = (size or {}).get("width"), (size or {}).get("height")
    for p in pts:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            return None
        x, y = float(p[0]), float(p[1])
        if (x > 1 or y > 1) and w and h:
            x, y = x / float(w), y / float(h)
        if not (0 <= x <= 1 and 0 <= y <= 1):
            return None
        out.append([round(x, 6), round(y, 6)])
    return out


def suggestion(item: dict, size: dict | None = None, default_sheet: str = "") -> dict:
    cls = str(item.get("class") or item.get("label") or item.get("name") or "item")
    sheet = str(item.get("sheet") or item.get("sheet_id") or item.get("page") or default_sheet)
    s = {"class": cls, "sheet": sheet, "confidence": item.get("confidence", item.get("score")),
         "measure_role": "count", "verts_norm": None, "quantity": 1.0, "unit": "EA"}
    geom = item.get("geometry") if isinstance(item.get("geometry"), (list, dict)) else None
    if isinstance(geom, dict):
        item = {**item, **geom}
    if item.get("polygon"):
        s.update(measure_role="floor_area", verts_norm=_norm(item["polygon"], size), unit="SF",
                 quantity=float(item.get("area_sf") or 0) or None)
    elif any(item.get(k) for k in ("polyline", "line", "path")):
        pts = next(item[k] for k in ("polyline", "line", "path") if item.get(k))
        s.update(measure_role="linear", verts_norm=_norm(pts, size), unit="LF", quantity=float(item.get("length_lf") or 0) or None)
    elif item.get("box") or item.get("bbox"):
        b = item.get("box") or item.get("bbox")
        if isinstance(b, (list, tuple)) and len(b) == 4:
            pts = _norm([[(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]], size)
            s["verts_norm"] = pts
    elif item.get("point") or ("x" in item and "y" in item):
        p = item.get("point") or [item["x"], item["y"]]
        s["verts_norm"] = _norm([p], size)
    elif item.get("length_lf") is not None or item.get("geometry") == "polyline":
        s.update(measure_role="linear", unit="LF", quantity=float(item.get("length_lf") or 0))
    elif item.get("area_sf") is not None or item.get("geometry") == "polygon":
        s.update(measure_role="floor_area", unit="SF", quantity=float(item.get("area_sf") or 0) or None)
    elif item.get("count") is not None:
        s["quantity"] = float(item["count"])
    return s


def suggestions(answer: dict, default_sheet: str = "") -> list[dict]:
    size = answer.get("image") if isinstance(answer.get("image"), dict) else None
    return [suggestion(i, size, default_sheet) for i in _items(answer)]


def summarize(sugs: list[dict]) -> dict:
    """Totals per class and sheet, the way a person reads a count: {class: {"total", "unit", "by_sheet"}}."""
    out: dict = {}
    for s in sugs:
        row = out.setdefault(s["class"], {"total": 0.0, "unit": s["unit"], "by_sheet": defaultdict(float)})
        q = s["quantity"] if s["quantity"] is not None else (1.0 if s["unit"] == "EA" else 0.0)
        row["total"] += q
        row["by_sheet"][s["sheet"]] += q
    for row in out.values():
        row["total"] = round(row["total"], 2)
        row["by_sheet"] = {k: round(v, 2) for k, v in row["by_sheet"].items()}
    return out


def _project_sheets(project_id: str) -> dict:
    """alias (lower case) -> the project's own sheet id, for every sheet the plan index lists: the id as the canvas keys
    it (A101.pdf, set.pdf#9), the number as printed (A101), the file and page (A101.pdf#1) and the record key
    (sheet:A101.pdf). {} when the project has no index (nothing to check against)."""
    try:
        import plan_index
        rows = (plan_index.summary(project_id, sheets=True) or {}).get("sheets") or []
    except Exception:   # noqa: BLE001 - no index: the sheet ids stand as the model returned them
        return {}
    aliases: dict = {}
    for row in rows:
        sid = str(row.get("sheet_id") or "")
        if not sid:
            continue
        keys = {sid, f"sheet:{sid}", str(row.get("sheet_no") or ""), f"{row.get('file')}#{row.get('page')}"}
        if sid.endswith("#1"):
            keys.add(sid[:-2])
        for key in keys:
            if key and key.lower() not in aliases:
                aliases[key.lower()] = sid
    return aliases


def place(project_id: str, model_title: str, sugs: list[dict], run_tool) -> dict:
    """Put drawable suggestions on the canvas as pending proposals: one condition per (model, class), then the shapes,
    through the same tools the agent has (``run_tool(name, args) -> result``). Returns {"proposed", "unplaced"}."""
    drawable = [s for s in sugs if s["verts_norm"]]
    aliases = _project_sheets(project_id)
    if aliases:
        # shapes keyed to a sheet the project does not have (the number typed as "A101", a record key) would sit on a
        # page that never opens (live browser run, sweep 14): use the project's own id, or leave the shape unplaced
        drawable = [{**s, "sheet": aliases[str(s["sheet"]).lower()]} for s in drawable if str(s["sheet"]).lower() in aliases]
    if not drawable:
        return {"proposed": 0, "unplaced": len(sugs)}
    kinds = {"count": "count", "linear": "linear", "floor_area": "area"}
    conditions: dict = {}
    shapes = []
    for s in drawable:
        key = (s["class"], s["measure_role"])
        if key not in conditions:
            tag = f"{model_title} - {s['class'].replace('_', ' ')}"[:60]
            res = run_tool("add_condition", {"tag": tag, "trade": "general", "measure_kind": kinds[s["measure_role"]]})
            cid = ((res or {}).get("json") or {}).get("condition_id") if not (res or {}).get("is_error") else None
            if not cid:
                return {"proposed": 0, "unplaced": len(sugs), "error": "could not create the condition"}
            conditions[key] = cid
        shapes.append({"sheet_id": s["sheet"], "condition_id": conditions[key], "measure_role": s["measure_role"],
                       "verts_norm": s["verts_norm"], "label": (s["class"].replace("_", " ") + (f" · {round(float(s['confidence']) * 100)}%"
                                                                  if isinstance(s.get("confidence"), (int, float)) else ""))[:60]})
    proposed = 0
    for i in range(0, len(shapes), 200):
        res = run_tool("propose_takeoff", {"shapes": shapes[i:i + 200]})
        if not (res or {}).get("is_error"):
            proposed += len(shapes[i:i + 200])
    return {"proposed": proposed, "unplaced": len(sugs) - proposed}
