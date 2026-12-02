"""Windows and walls from the company's Kentucky AI plan models (2026-12-01, windows & walls lane).

The door model is Kentucky AI's door detector v2 (door_detect.py). The window & storefront detector and the wall detector do not
ship with the app: they are Kentucky AI models the company adds in My models, and every call goes through the platform
with the app's sign-in token, exactly like the hosted door path (``kentucky_ai.call("hosted_models", ...)``):

  discovery  GET  /api/ka/v1/tools                      the company's catalogue; the model must be in My models
  predict    POST /api/ka/v1/models/<slug>/predict       one rendered sheet in, the model's finds out

The app holds no model key, no model host and no price: the platform meters the call (charged per sheet, on an answer
only) and forwards it to wherever the model runs. The slugs are OTP_WINDOW_DETECT_MODEL (default ``window-detector``)
and OTP_WALL_DETECT_MODEL (default ``wall-detector``).

The contract the app sends and reads (the platform's adapter turns the model server's own answer into this shape):

  request   {"inputs": {"image_png_b64": <the sheet rendered at px_per_ft>, "px_per_ft": <the model's scale>}}
  windows   {"boxes": [[x0, y0, x1, y1, score, class], ...]}          render px; class 0 window, 1 storefront
            (also read: {"windows": [{"box"|"bbox": [...], "score", "class"|"subtype"}]})
  walls     {"walls": [{"points": [[x, y], ...], "score", "class"|"subtype", "thickness_px"?}]}   render px centrelines
  floors    {"floors": [{"points": [[x, y], ...], "score", "class"|"label"|"finish"?}]}   render px outlines (also read:
            {"polygons": [...]} / {"rooms": [...]}); the request also carries "pdf_page_b64", the sheet as a one-page PDF
            (also read: {"segments": [[x0, y0, x1, y1, score, class(, thickness_px)], ...]} and
             {"polygons": [{"points": [...], "score", "class"}]}: a wall's outline, reduced to its centreline here)
  either may be wrapped in {"outputs": {...}}; ``charged_credits`` beside it is passed on.

What a sheet's read holds is kept beside the project (index/plan_models/<kind>.json), so opening the panel again costs
nothing; "Find again" is the only thing that calls the model again. Nothing is written to the takeoff: the person
reviews the finds (project_record/model_suites.py links them to the window schedule and the wall types).
"""
from __future__ import annotations

import base64
import json
import logging
import math
import os
import threading
import time
from pathlib import Path

log = logging.getLogger("otp.plan_models")
BENT_RATIO = 1.15     # a centreline this much longer than the model's length: the wall turns a corner
TIMEOUT_S = 290.0     # the platform waits up to 240 s for a cold model; the web server allows 300 s
MAX_PIXELS = 60_000_000
STATUS_TTL_S = 60.0

MODELS: dict[str, dict] = {
    "windows": {"env": "OTP_WINDOW_DETECT_MODEL", "slug": "window-detector", "px_per_ft": 20.0, "shape": "boxes",
                "classes": ["window", "storefront"], "noun": "window detector"},
    # the wall model reads the vector page (its service: "pdf_b64 (recommended)"; 5 channels drawn from the linework, its walls
    # snapped to it): the sheet goes as a one-page PDF beside the picture and the platform sends the model the PDF (owner
    # 2026-12-01: "we are not doing something the right way for the wall model to work")
    "walls": {"env": "OTP_WALL_DETECT_MODEL", "slug": "wall-detector", "px_per_ft": 24.0, "shape": "lines",
              "classes": ["interior", "exterior", "existing_poche"], "noun": "wall detector", "pdf": True},
}
# Ready for a floors model, not offered (owner 2026-12-01: there is no floors model yet; nothing calls one and no
# Floors suite shows). Adding one is this entry back in MODELS, "floors" in main.PLAN_MODEL_KINDS and the trade in
# components/CvSuite.jsx suitesFor; the area reader (read_areas), the run's "areas" branch, model_suites.floors and the
# floors adapter (lib/cvSuite.js modelView) are already in place.
NOT_OFFERED = {
    # the floors model reads the vector page itself (its /v1/health: "input: vector PDF page only"): the sheet goes as a
    # one-page PDF beside the picture. Its areas' labels are the model's own (no fixed class list).
    "floors": {"env": "OTP_FLOOR_DETECT_MODEL", "slug": "floor-detector", "px_per_ft": 24.0, "shape": "areas",
               "classes": [], "noun": "floor detector", "pdf": True}
}
CACHE_VERSION = 1
# a kind's saved reads move on only when that kind's read changes: walls 2 carry their whole network (branches_norm) and
# faces (faces_norm, faces_ft); a windows read stays good (bumping one shared number made every saved window read stale,
# and reading them again is billed)
CACHE_VERSIONS = {"walls": 2}


def cache_version(kind: str) -> int:
    return CACHE_VERSIONS.get(kind, CACHE_VERSION)


class ModelError(Exception):
    def __init__(self, status: int, message: str, detail: dict | None = None):
        super().__init__(message)
        self.status = status
        self.detail = detail


def spec(kind: str) -> dict:
    if kind not in MODELS:
        raise ModelError(404, f"no plan model for {kind!r}")
    return MODELS[kind]


def slug(kind: str) -> str:
    m = spec(kind)
    return (os.getenv(m["env"], "") or m["slug"]).strip()


def tool_name(kind: str) -> str:
    return slug(kind).replace("-", "_") + "_predict"


def _ka():
    try:
        import kentucky_ai
        return kentucky_ai
    except ImportError:
        return None


# ── whether the model can run ───────────────────────────────────────────────────────────────────────────────────────
_status_cache: dict = {}
_status_lock = threading.Lock()


def _catalogue_row(ka, kind: str) -> dict | None:
    r = ka.call("hosted_models", "GET", "/v1/tools", timeout=30.0)
    if r.status_code == 404:
        return None
    try:
        js = r.json()
    except ValueError as e:
        raise ModelError(502, "Kentucky AI returned an unreadable tool catalogue") from e
    rows = js.get("tools") if isinstance(js, dict) else js
    for row in rows or []:
        if isinstance(row, dict) and {slug(kind), tool_name(kind)} & {row.get("slug"), row.get("id"), row.get("name")}:
            return row if row.get("in_my_models", row.get("added", row.get("enabled", True))) else None
    return None


def _not_added(ka, kind: str) -> dict:
    add = ""
    try:
        if ka.can_add_paid():
            add = ka.add_url("hosted_models")
    except Exception:  # noqa: BLE001
        pass
    noun = spec(kind)["noun"]
    if add:
        msg = f"The {noun} is not in your company's My models. Add it in My models, then try again."
    else:
        import door_detect
        msg = f"The {noun} is not in your company's My models. Ask {door_detect._owner()} to add this."
    return {"reason": "not_added", "message": msg, "model": slug(kind), **({"add_url": add} if add else {})}


def status(kind: str, fresh: bool = False) -> dict:
    """{available, reason?, message?, model}. Never raises. Signed out, or a company without Kentucky AI models, reads
    as ``signed_out`` / ``locked``: the panel then stays out of the way (no upsell on a free account)."""
    ka = _ka()
    if ka is None:
        return {"available": False, "reason": "off", "model": slug(kind), "message": "This build has no Kentucky AI client."}
    now = time.monotonic()
    with _status_lock:
        hit = _status_cache.get(kind)
        if hit and not fresh and now - hit[0] < STATUS_TTL_S:
            return hit[1]
    try:
        if not ka.signed_in_now():
            out = {"available": False, "reason": "signed_out", "model": slug(kind),
                   "message": f"The {spec(kind)['noun']} runs on your company's Kentucky AI models; sign in to use it."}
        else:
            row = _catalogue_row(ka, kind)
            if row is None:
                out = {"available": False, **_not_added(ka, kind)}
            else:
                m = row.get("model") if isinstance(row.get("model"), dict) else {}
                out = {"available": True, "model": slug(kind), "title": m.get("name") or row.get("title") or spec(kind)["noun"],
                       **({"price_usd": m["price_per_call_usd"]} if m.get("price_per_call_usd") not in (None, "") else {})}
    except Exception as e:  # noqa: BLE001 - locked or unreachable: say so, offer nothing
        locked = type(e).__name__ == "PaidFeatureLocked"
        out = {"available": False, "reason": "locked" if locked else "unreachable", "model": slug(kind),
               "message": str(e) or "Kentucky AI could not be reached; try again later."}
    with _status_lock:
        _status_cache[kind] = (now, out)
    return out


def forget_status() -> None:
    with _status_lock:
        _status_cache.clear()


# ── the model's answer, read into one shape ─────────────────────────────────────────────────────────────────────────
def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _class_index(v, classes: list[str]) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and float(v).is_integer():
        i = int(v)
        return i if 0 <= i < len(classes) else None
    s = str(v or "").strip().lower().replace(" ", "_").replace("-", "_")
    if s in classes:
        return classes.index(s)
    aliases = {"existing": "existing_poche", "poche": "existing_poche", "ext": "exterior", "int": "interior",
               "curtain_wall": "storefront", "curtainwall": "storefront"}
    return classes.index(aliases[s]) if aliases.get(s) in classes else None


def read_boxes(js, classes: list[str]) -> list[list]:
    """[[x0, y0, x1, y1, score, class], ...] from a detector answer; raises ModelError when it is not one."""
    out = (js.get("outputs") or js) if isinstance(js, dict) else {}
    rows = out.get("boxes") if isinstance(out, dict) else None
    if rows is None and isinstance(out, dict) and isinstance(out.get("windows"), list):
        rows = []
        for w in out["windows"]:
            if not isinstance(w, dict):
                raise ModelError(502, "the window detector returned an invalid answer")
            b = w.get("box") or w.get("bbox")
            rows.append([*(b or [])[:4], w.get("score", w.get("confidence")), w.get("class", w.get("subtype", w.get("label")))])
    if not isinstance(rows, list):
        raise ModelError(502, "the detector returned an invalid answer")
    boxes = []
    for b in rows:
        if not isinstance(b, (list, tuple)) or len(b) < 6:
            raise ModelError(502, "the detector returned an invalid answer")
        xy = [_num(v) for v in b[:4]]
        score, cls = _num(b[4]), _class_index(b[5], classes)
        if None in xy or score is None or cls is None:
            raise ModelError(502, "the detector returned an invalid answer")
        x0, y0, x1, y1 = min(xy[0], xy[2]), min(xy[1], xy[3]), max(xy[0], xy[2]), max(xy[1], xy[3])
        boxes.append([x0, y0, x1, y1, max(0.0, min(1.0, score)), cls])
    return boxes


def _centreline(points: list[list[float]]) -> tuple[list[list[float]], float]:
    """A wall outline's centreline (its long axis, end to end) and its thickness, both in the outline's units."""
    n = len(points)
    cx, cy = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    sxx = sum((p[0] - cx) ** 2 for p in points)
    syy = sum((p[1] - cy) ** 2 for p in points)
    sxy = sum((p[0] - cx) * (p[1] - cy) for p in points)
    ang = 0.5 * math.atan2(2 * sxy, sxx - syy)
    ux, uy = math.cos(ang), math.sin(ang)
    along = [(p[0] - cx) * ux + (p[1] - cy) * uy for p in points]
    across = [-(p[0] - cx) * uy + (p[1] - cy) * ux for p in points]
    a0, a1 = min(along), max(along)
    return [[cx + a0 * ux, cy + a0 * uy], [cx + a1 * ux, cy + a1 * uy]], max(across) - min(across)


def read_walls(js, classes: list[str]) -> list[dict]:
    """[{points: [[x, y], ...], score, cls, thickness_px}] in render px from a wall answer; raises ModelError."""
    out = (js.get("outputs") or js) if isinstance(js, dict) else {}
    if not isinstance(out, dict):
        raise ModelError(502, "the wall detector returned an invalid answer")
    walls = []

    def pts(v):
        if not isinstance(v, list) or len(v) < 2:
            return None
        got = [[_num(p[0]), _num(p[1])] for p in v if isinstance(p, (list, tuple)) and len(p) >= 2]
        return got if len(got) == len(v) and all(None not in p for p in got) else None

    if isinstance(out.get("walls"), list):
        for w in out["walls"]:
            if not isinstance(w, dict):
                raise ModelError(502, "the wall detector returned an invalid answer")
            if w.get("poly_pt") is not None:
                # the wall model's own answer (verified live 2026-12-01): each wall's outline "poly_pt" -- in the INPUT
                # IMAGE's pixels despite the name -- with "conf", "subtype" and its own length_ft / thickness_in / area_sf
                outline = pts(w.get("poly_pt"))
                score = _num(w.get("conf", w.get("score", w.get("confidence"))))
                cls = _class_index(w.get("subtype", w.get("class")), classes)
                if outline is None or len(outline) < 3 or score is None or cls is None:
                    raise ModelError(502, "the wall detector returned an invalid answer")
                line, thick = _centreline(outline)
                holes = [h for h in (pts(r) for r in (w.get("holes_pt") or []) if isinstance(r, list)) if h and len(h) >= 3]
                walls.append({"points": line, "outline": outline, "holes": holes, "score": score, "cls": cls, "thickness_px": thick,
                              "length_ft": _num(w.get("length_ft")), "thickness_in": _num(w.get("thickness_in")),
                              "area_sf": _num(w.get("area_sf"))})
                continue
            p = pts(w.get("points") or w.get("polyline") or w.get("line") or w.get("centerline"))
            score = _num(w.get("score", w.get("confidence")))
            cls = _class_index(w.get("class", w.get("subtype", w.get("label"))), classes)
            if p is None or score is None or cls is None:
                raise ModelError(502, "the wall detector returned an invalid answer")
            walls.append({"points": p, "score": score, "cls": cls, "thickness_px": _num(w.get("thickness_px"))})
    elif isinstance(out.get("segments"), list):
        for s in out["segments"]:
            if not isinstance(s, (list, tuple)) or len(s) < 6:
                raise ModelError(502, "the wall detector returned an invalid answer")
            xy = [_num(v) for v in s[:4]]
            score, cls = _num(s[4]), _class_index(s[5], classes)
            if None in xy or score is None or cls is None:
                raise ModelError(502, "the wall detector returned an invalid answer")
            walls.append({"points": [xy[:2], xy[2:]], "score": score, "cls": cls,
                          "thickness_px": _num(s[6]) if len(s) > 6 else None})
    elif isinstance(out.get("polygons"), list):
        for g in out["polygons"]:
            p = pts(g.get("points") if isinstance(g, dict) else g)
            score = _num(g.get("score", g.get("confidence"))) if isinstance(g, dict) else None
            cls = _class_index(g.get("class", g.get("subtype")), classes) if isinstance(g, dict) else None
            if p is None or len(p) < 3 or score is None or cls is None:
                raise ModelError(502, "the wall detector returned an invalid answer")
            line, thick = _centreline(p)
            walls.append({"points": line, "score": score, "cls": cls, "thickness_px": thick})
    else:
        raise ModelError(502, "the wall detector returned an invalid answer")
    for w in walls:
        w["score"] = max(0.0, min(1.0, w["score"]))
    return walls


# ── a wall's centreline from its outline ────────────────────────────────────────────────────────────────────────────
MATCH_TOL = 0.02          # a drawn line within 2 % of the model's length_ft is that length
MAX_SKELETON_CELLS = 600_000


def _thin(mask):
    """Zhang-Suen thinning of a boolean mask (numpy): one-cell-wide skeleton, connectivity kept."""
    import numpy as np
    img = mask.astype(np.uint8).copy()
    while True:
        changed = False
        for step in (0, 1):
            p = np.pad(img, 1)
            n = [p[:-2, 1:-1], p[:-2, 2:], p[1:-1, 2:], p[2:, 2:], p[2:, 1:-1], p[2:, :-2], p[1:-1, :-2], p[:-2, :-2]]   # P2..P9
            b = sum(x.astype(np.int16) for x in n)
            a = sum(((n[i] == 0) & (n[(i + 1) % 8] == 1)).astype(np.int16) for i in range(8))
            if step == 0:
                c1, c2 = n[0] * n[2] * n[4], n[2] * n[4] * n[6]
            else:
                c1, c2 = n[0] * n[2] * n[6], n[0] * n[4] * n[6]
            kill = (img == 1) & (b >= 2) & (b <= 6) & (a == 1) & (c1 == 0) & (c2 == 0)
            if kill.any():
                img[kill] = 0
                changed = True
        if not changed:
            return img.astype(bool)


def _longest_path(skel) -> list[tuple[int, int]]:
    """The longest path through a skeleton's cells (two breadth-first sweeps: a tree's diameter), as (row, col)."""
    from collections import deque
    import numpy as np
    cells = set(map(tuple, np.argwhere(skel)))
    if not cells:
        return []
    nbrs = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]

    def sweep(start):
        prev, far, q = {start: None}, start, deque([start])
        while q:
            c = q.popleft()
            far = c
            for dr, dc in nbrs:
                n = (c[0] + dr, c[1] + dc)
                if n in cells and n not in prev:
                    prev[n] = c
                    q.append(n)
        return far, prev
    a, _ = sweep(next(iter(cells)))
    b, prev = sweep(a)
    path, c = [], b
    while c is not None:
        path.append(c)
        c = prev[c]
    return path


def _simplify(pts, tol):
    """Douglas-Peucker."""
    if len(pts) < 3:
        return pts
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy) or 1e-12
    dists = [abs(dy * (x - x0) - dx * (y - y0)) / L for x, y in pts[1:-1]]
    i = max(range(len(dists)), key=dists.__getitem__)
    if dists[i] <= tol:
        return [pts[0], pts[-1]]
    return _simplify(pts[:i + 2], tol)[:-1] + _simplify(pts[i + 1:], tol)


def centreline(outline) -> list[list[float]]:
    """A wall's centreline from its outline (image px): the outline rasterised, thinned to its skeleton (medial axis),
    the skeleton's longest path, simplified. An L-shaped wall's line turns its corner. Falls back to the outline's long
    axis when the outline is too small to thin."""
    import numpy as np
    from PIL import Image, ImageDraw
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    area = polygon_area(outline)
    perim = polyline_length(list(outline) + [outline[0]])
    thick = 2 * area / perim if perim else 0
    if thick <= 0:
        return _centreline(outline)[0]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    cell = max(thick / 6.0, 0.5, math.sqrt(max(w * h, 1) / MAX_SKELETON_CELLS))
    W, H = int(w / cell) + 3, int(h / cell) + 3
    img = Image.new("1", (W, H), 0)
    ImageDraw.Draw(img).polygon([((x - min(xs)) / cell + 1, (y - min(ys)) / cell + 1) for x, y in outline], fill=1)
    path = _longest_path(_thin(np.array(img, dtype=bool)))
    if len(path) < 2:
        return _centreline(outline)[0]
    pts = [((c + 0.5 - 1) * cell + min(xs), (r + 0.5 - 1) * cell + min(ys)) for r, c in path]
    return [[float(p[0]), float(p[1])] for p in _simplify(pts, max(cell * 1.5, thick * 0.25))]


_N8 = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def _trace_all(skel) -> list[list[tuple[int, int]]]:
    """Every branch of a skeleton, as (row, col) cell paths between its ends and junctions (each edge once); a closed
    loop with no junction (a wall ring around a room) walked once (approach from Michael's demo_wall_geom, 2026-12-01)."""
    import numpy as np
    on = set(map(tuple, np.argwhere(skel)))
    nb = lambda q: [(q[0] + a, q[1] + b) for a, b in _N8 if (q[0] + a, q[1] + b) in on]  # noqa: E731
    nodes = {q for q in on if len(nb(q)) != 2}
    seen, paths = set(), []
    for n in nodes:
        for first in nb(n):
            if (n, first) in seen:
                continue
            path, prev, cur = [n], n, first
            seen.add((n, first))
            while True:
                path.append(cur)
                if cur in nodes:
                    seen.add((cur, prev))
                    break
                nxt = [q for q in nb(cur) if q != prev and q not in path[-3:]]
                if not nxt:
                    break
                prev, cur = cur, nxt[0]
            paths.append(path)
    left = on - {q for pth in paths for q in pth}
    while left:
        start = left.pop()
        path, prev, cur = [start], None, start
        while True:
            nxt = [q for q in nb(cur) if q != prev and q in left]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            left.discard(cur)
            path.append(cur)
        if len(path) > 2:
            paths.append(path + [start])
    return paths


def wall_network(outline, holes=None) -> tuple[list[list[list[float]]], float]:
    """Every centreline branch of a wall outline (image px) and the network's length in px (owner 2026-12-01, Michael on
    a clinic plan (A1.0): a connected run of walls, a T or a row of offices, kept ONE skeleton path and dropped every other
    branch: ~280 ft of wall drawn as a 119 ft line, the sheet 706 LF against ~1,190 real). The outline minus its holes
    (a wall ring around a room) is rasterised and thinned; every branch is traced; spurs shorter than about a wall's
    thickness at a free end (thinning's artefacts at corners and jambs) are pruned; each free end is carried on half a
    thickness (a skeleton stops short of a wall's end). -> ([branch polylines], network length px)."""
    import numpy as np
    from PIL import Image, ImageDraw
    if not outline or len(outline) < 3:
        return [], 0.0
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    area = polygon_area(outline) - sum(polygon_area(h) for h in (holes or []) if len(h) >= 3)
    perim = polyline_length(list(outline) + [outline[0]]) + sum(polyline_length(list(h) + [h[0]]) for h in (holes or []) if len(h) >= 3)
    thick = 2 * area / perim if perim and area > 0 else 0
    if thick <= 0:
        line = _centreline(outline)[0]
        return [line], polyline_length(line)
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    cell = max(thick / 6.0, 0.5, math.sqrt(max(w * h, 1) / MAX_SKELETON_CELLS))
    W, H = int(w / cell) + 3, int(h / cell) + 3
    to = lambda ring: [((x - min(xs)) / cell + 1, (y - min(ys)) / cell + 1) for x, y in ring]  # noqa: E731
    img = Image.new("1", (W, H), 0)
    d = ImageDraw.Draw(img)
    d.polygon(to(outline), fill=1)
    for hole in holes or []:
        if len(hole) >= 3:
            d.polygon(to(hole), fill=0)
    paths = _trace_all(_thin(np.array(img, dtype=bool)))

    def junctions(paths_):
        """Each path end -> its junction: ends on touching cells (a junction thinning leaves a few cells wide) are one."""
        cells = {q for pth in paths_ for q in (pth[0], pth[-1])}
        root = {}
        for q in cells:
            if q in root:
                continue
            stack, root[q] = [q], q
            while stack:
                c = stack.pop()
                for a, b in _N8:
                    n = (c[0] + a, c[1] + b)
                    if n in cells and n not in root:
                        root[n] = q
                        stack.append(n)
        return root
    spur = max(2.0, 1.25 * thick / cell)      # a free branch shorter than ~a wall's thickness: a thinning artefact
    for _ in range(3):
        J = junctions(paths)
        # a tiny loop at a junction (both ends on it, a few cells long): thinning's knot at a corner, not a wall
        paths = [pth for pth in paths if not (J[pth[0]] == J[pth[-1]] and len(pth) < spur)]
        J = junctions(paths)
        ends = {}
        for pth in paths:
            for q in (pth[0], pth[-1]):
                ends[J[q]] = ends.get(J[q], 0) + 1
        keep = [pth for pth in paths
                if not ((ends[J[pth[0]]] == 1) != (ends[J[pth[-1]]] == 1) and len(pth) < spur)]
        if len(keep) == len(paths):
            break
        paths = keep
    # a junction left with exactly two branches once its spurs are gone (an L's corner) is no junction: the two are one run
    merged = True
    while merged:
        merged = False
        J = junctions(paths)
        at = {}
        for i, pth in enumerate(paths):
            for q in (pth[0], pth[-1]):
                at.setdefault(J[q], []).append(i)
        for j, idx in at.items():
            if len(idx) == 2 and idx[0] != idx[1]:
                a, b = paths[idx[0]], paths[idx[1]]
                a = a if J[a[-1]] == j else a[::-1]
                b = b if J[b[0]] == j else b[::-1]
                paths = [p_ for k_, p_ in enumerate(paths) if k_ not in idx] + [a + b]
                merged = True
                break
    J = junctions(paths)
    ends = {}
    for pth in paths:
        for q in (pth[0], pth[-1]):
            ends[J[q]] = ends.get(J[q], 0) + 1
    ends = {q: ends[J[q]] for q in J}
    out, total = [], 0.0
    for pth in paths:
        pts = [((c + 0.5 - 1) * cell + min(xs), (r + 0.5 - 1) * cell + min(ys)) for r, c in pth]
        line = [[float(x), float(y)] for x, y in _simplify(pts, max(cell * 1.5, thick * 0.25))]
        if len(line) < 2:
            continue
        for end, nxt in ((0, 1), (len(line) - 1, len(line) - 2)):   # a free end: on half a thickness, to the wall's end
            q = pth[0] if end == 0 else pth[-1]
            if ends.get(q) == 1 and len(paths) >= 1:
                ex, ey = line[end][0] - line[nxt][0], line[end][1] - line[nxt][1]
                seg = math.hypot(ex, ey)
                if seg > 0:
                    k = (thick / 2) / seg
                    line[end] = [line[end][0] + ex * k, line[end][1] + ey * k]
        L = polyline_length(line)
        if L >= max(thick * 0.5, 2 * cell):
            out.append(line)
            total += L
    if not out:
        line = _centreline(outline)[0]
        return [line], polyline_length(line)
    return out, total


def wall_faces(outline, holes=None) -> list[list[list[float]]]:
    """A wall's drawn faces as closed rings: its outline and each inner ring (the room side of a wall loop)."""
    rings = []
    for ring in [outline] + list(holes or []):
        if ring and len(ring) >= 3:
            rings.append([[float(p[0]), float(p[1])] for p in ring] + [[float(ring[0][0]), float(ring[0][1])]])
    return rings


def match_length(points, target, thick) -> tuple[list[list[float]], bool]:
    """The centreline made the model's length: a skeleton stops short of a wall's free ends (by about half its
    thickness each), so both ends are carried on along their own direction until the line is `target` long. Done only
    when the change is small (a thickness or 15 % of the length); otherwise the line stays as drawn and says so."""
    drawn = polyline_length(points)
    if not target or target <= 0 or drawn <= 0:
        return points, False
    diff = target - drawn
    if abs(diff) <= 0.001 * target:
        return points, True
    if abs(diff) > max(2 * thick, 0.15 * target):
        return points, False
    pts = [[float(p[0]), float(p[1])] for p in points]
    for end, nxt in ((0, 1), (len(pts) - 1, len(pts) - 2)):
        ex, ey = pts[end][0] - pts[nxt][0], pts[end][1] - pts[nxt][1]
        seg = math.hypot(ex, ey)
        if seg <= 0 or (diff < 0 and seg <= abs(diff) / 2):
            return points, False
        k = (diff / 2) / seg
        pts[end] = [pts[end][0] + ex * k, pts[end][1] + ey * k]
    return pts, abs(polyline_length(pts) - target) <= MATCH_TOL * target


def read_areas(js) -> list[dict]:
    """[{points: [[x, y], ...], score, label}] in render px from a floors answer; raises ModelError."""
    out = (js.get("outputs") or js) if isinstance(js, dict) else {}
    rows = next((out.get(k) for k in ("floors", "polygons", "rooms") if isinstance(out, dict) and isinstance(out.get(k), list)), None)
    if rows is None:
        raise ModelError(502, "the floor detector returned an invalid answer")
    areas = []
    for g in rows:
        if not isinstance(g, dict):
            raise ModelError(502, "the floor detector returned an invalid answer")
        raw = g.get("points") or g.get("polygon") or g.get("ring") or []
        pts = [[_num(p[0]), _num(p[1])] for p in raw if isinstance(p, (list, tuple)) and len(p) >= 2]
        score = _num(g.get("score", g.get("confidence")))
        if len(pts) < 3 or len(pts) != len(raw) or any(None in p for p in pts) or score is None:
            raise ModelError(502, "the floor detector returned an invalid answer")
        label = g.get("finish", g.get("label", g.get("class", g.get("subtype"))))
        areas.append({"points": pts, "score": max(0.0, min(1.0, score)), "label": str(label) if label not in (None, "") else None})
    return areas


def polygon_area(points) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))) / 2.0


def polyline_length(points) -> float:
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


# ── the call ────────────────────────────────────────────────────────────────────────────────────────────────────────
def page_pdf(source, page: int) -> bytes:
    """One page of a PDF as a PDF of its own (the floors model reads the vector page)."""
    import io
    import pypdf
    reader = pypdf.PdfReader(str(source))
    w = pypdf.PdfWriter()
    w.add_page(reader.pages[page - 1])
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def predict(kind: str, png: bytes, px_per_ft: float, pdf: bytes | None = None) -> dict:
    """POST /api/ka/v1/models/<slug>/predict -> the platform's JSON answer. Raises ModelError (402 when locked)."""
    ka = _ka()
    if ka is None:
        raise ModelError(503, "this build has no Kentucky AI platform client")
    body = {"inputs": {"image_png_b64": base64.b64encode(png).decode(), "px_per_ft": px_per_ft,
                       **({"pdf_page_b64": base64.b64encode(pdf).decode()} if pdf else {})}}
    try:
        r = ka.call("hosted_models", "POST", f"/v1/models/{slug(kind)}/predict", json_body=body, timeout=TIMEOUT_S)
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "PaidFeatureLocked":
            detail = e.detail() if callable(getattr(e, "detail", None)) else None
            raise ModelError(402, str(e), detail) from None
        raise ModelError(502, str(e) or "Kentucky AI could not be reached") from None
    if r.status_code == 404:
        na = _not_added(ka, kind)
        forget_status()
        raise ModelError(409, na["message"], {"status": "not_added", **na})
    if r.status_code >= 400:
        raise ModelError(r.status_code if r.status_code < 500 else 502, f"the {spec(kind)['noun']} answered {r.status_code}")
    try:
        js = r.json()
    except ValueError as e:
        raise ModelError(502, f"the {spec(kind)['noun']} returned an unreadable answer") from e
    if not isinstance(js, dict):
        raise ModelError(502, f"the {spec(kind)['noun']} returned an invalid answer")
    return js


# ── one sheet ───────────────────────────────────────────────────────────────────────────────────────────────────────
_cache_lock = threading.Lock()


def cache_path(project_dir, kind: str) -> Path:
    return Path(project_dir) / "index" / "plan_models" / f"{kind}.json"


def cached(project_dir, kind: str) -> dict:
    """{sheet key: read} of every sheet the model has read for this project; {} before any."""
    try:
        got = json.loads(cache_path(project_dir, kind).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(got, dict) or got.get("version") != cache_version(kind):
        return {}
    return got.get("sheets") if isinstance(got.get("sheets"), dict) else {}


def _store(project_dir, kind: str, sheet_key: str, read: dict | None) -> None:
    from project_record import doors_placed
    with _cache_lock:
        sheets = cached(project_dir, kind)
        if read is None:
            sheets.pop(sheet_key, None)
        else:
            sheets[sheet_key] = read
        doors_placed._atomic_json(cache_path(project_dir, kind), {"version": cache_version(kind), "sheets": sheets})


def run(project_id: str, sheet_key: str, kind: str) -> dict:
    """Run the model on one sheet, keep its read, and answer it. -> {"status": "ok" | "not_added" | "off" | "no_scale", ...}"""
    import door_detect
    import main
    import page_tools
    import pdfdoc
    import store
    m = spec(kind)
    st = status(kind, fresh=True)
    if not st["available"]:
        if st.get("reason") == "locked":
            ka = _ka()
            raise ka.PaidFeatureLocked("hosted_models", st.get("message") or "")
        return {"status": "not_added" if st.get("reason") == "not_added" else "off", **{k: v for k, v in st.items() if k != "available"}}
    file, page = page_tools.parse_key(sheet_key)
    canon = page_tools.sheet_key(file, page)
    project_dir = store.PROJECTS_DIR / project_id
    source = project_dir / "source" / Path(file).name
    if not source.exists():
        raise ModelError(404, f"{sheet_key}: no such sheet")
    upp = door_detect._sheet_upp(main._read_annotations(project_id), sheet_key)
    if not upp:
        return {"status": "no_scale", "message": f"Set this sheet's scale first: the {m['noun']} reads the plan at a known size."}
    fpp = 2.0 * upp                       # feet per PDF point (canvas px = 2 pt)
    pxf = float(m["px_per_ft"])
    z = pxf * fpp                         # render px per point
    with pdfdoc.open_pdf(source) as doc:
        if not 1 <= page <= doc.page_count:
            raise ModelError(404, f"{sheet_key}: the file has {doc.page_count} page(s)")
        W, H = doc[page - 1].rect.width, doc[page - 1].rect.height
    if W * z * H * z > MAX_PIXELS:
        raise ModelError(422, f"This sheet is too large at its scale for the {m['noun']}; check the scale.")
    png = pdfdoc.render_png(source, page, scale=z)
    t0 = time.monotonic()
    js = predict(kind, png, pxf, page_pdf(source, page) if m.get("pdf") else None)
    out = (js.get("outputs") or js) if isinstance(js.get("outputs"), dict) else js
    model = out.get("model") if isinstance(out.get("model"), dict) else {}
    read = {"sheet": canon, "at": time.time(), "model": slug(kind), "model_version": str(model.get("version") or ""),
            "page_pt": [round(W, 3), round(H, 3)], "fpp": fpp,
            **({"charged_credits": js["charged_credits"]} if "charged_credits" in js else {})}
    if m["shape"] == "boxes":
        read["windows"] = [{"box_norm": [round(b[0] / z / W, 6), round(b[1] / z / H, 6), round(b[2] / z / W, 6), round(b[3] / z / H, 6)],
                            "kind": m["classes"][b[5]], "score": round(b[4], 3),
                            "width_ft": round(max(b[2] - b[0], b[3] - b[1]) / pxf, 2)}
                           for b in read_boxes(js, m["classes"])]
        n = len(read["windows"])
    elif m["shape"] == "areas":
        read["floors"] = [{"points_norm": [[round(p[0] / z / W, 6), round(p[1] / z / H, 6)] for p in a["points"]],
                           "kind": a["label"] or "floor", "label": a["label"], "score": round(a["score"], 3),
                           "area_sf": round(polygon_area(a["points"]) / (pxf * pxf), 1)} for a in read_areas(js)]
        read["floors"] = [a for a in read["floors"] if a["area_sf"] > 0]
        n = len(read["floors"])
    else:
        frac = lambda pts_: [[round(q[0] / z / W, 6), round(q[1] / z / H, 6)] for q in pts_]  # noqa: E731
        walls = []
        for w in read_walls(js, m["classes"]):
            # an outlined wall is measured along its whole centreline network; its faces (outline and inner rings) kept for a
            # faces takeoff; a thickness past 4 ft is not a wall's (an envelope's width) and is left out
            model_ft = w.get("length_ft") if w.get("length_ft") and w["length_ft"] > 0 else None
            branches, faces = [w["points"]], []
            if w.get("outline"):
                # every branch of the wall's centreline network (a T, a row of offices), measured whole: the model's own
                # length_ft counts one run and undercounts a connected network (Michael 2026-12-01, a clinic plan (A1.0))
                branches, net_px = wall_network(w["outline"], w.get("holes"))
                faces = wall_faces(w["outline"], w.get("holes"))
                length = net_px / pxf
                w["points"] = max(branches, key=polyline_length)
            else:
                length = model_ft or polyline_length(w["points"]) / pxf
            thick = w.get("thickness_in") if w.get("thickness_in") is not None else (w["thickness_px"] / pxf * 12 if w.get("thickness_px") else None)
            faces_ft = sum(polyline_length(f) for f in faces) / pxf if faces else 0.0
            walls.append({"points_norm": frac(w["points"]), "kind": m["classes"][w["cls"]], "score": round(w["score"], 3),
                          "length_ft": round(length, 2), "length_from": "network" if w.get("outline") else "model",
                          **({"model_length_ft": round(model_ft, 2)} if model_ft else {}),
                          **({"branches_norm": [frac(b) for b in branches]} if len(branches) > 1 or w.get("outline") else {}),
                          **({"faces_norm": [frac(f) for f in faces], "faces_ft": round(faces_ft, 2)} if faces else {}),
                          **({"outline_norm": frac(w["outline"])} if w.get("outline") else {}),
                          **({"thickness_in": round(thick, 1)} if thick and 0 < thick <= 48 else {})})
        read["walls"] = walls
        read["walls"] = [w for w in read["walls"] if w["length_ft"] > 0]
        n = len(read["walls"])
    _store(project_dir, kind, canon, read)
    log.info("%s %s/%s: %d finds in %.1fs", kind, project_id, canon, n, time.monotonic() - t0)
    return {"status": "ok", "sheet_id": canon, "found": n, "model": slug(kind),
            **({"charged_credits": read["charged_credits"]} if "charged_credits" in read else {})}


def clear(project_id: str, sheet_key: str, kind: str) -> None:
    import page_tools
    import store
    spec(kind)
    file, page = page_tools.parse_key(sheet_key)
    _store(store.PROJECTS_DIR / project_id, kind, page_tools.sheet_key(file, page), None)
