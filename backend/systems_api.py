"""Routes for the systems tracer (linear_networks.py): list a sheet's numbered networks, show them numbered on the
sheet, and measure the ones the model names into candidate runs.

Owner 2026-10-21 ("MEP and AEC linear takeoffs"): one tool for pipe, conduit, duct centrelines, site utilities, curb,
fence and rail. The model never places a point on a line: it reads the numbered picture and names networks ("3 and 7
are domestic cold water", "every run in pen 4"), optionally one run of a network between two stops; the server
measures the drawn ink. Runs come back as candidate IDs through the same contract as trace_line, so nothing lands on
the canvas until propose_candidates and the estimator's Accept."""
from __future__ import annotations

import json
import os
import math
import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

import linear_networks as ln
import store

router = APIRouter()
MAX_LISTED = 60
MAX_PICTURED = 40


def _source(project_id: str, sheet_id: str) -> tuple[Path, int, str]:
    from canvas_export import _parse_key
    name, page = _parse_key(sheet_id)
    root = (store.PROJECTS_DIR / project_id / "source").resolve()
    path = (root / Path(name).name).resolve()
    if path.parent != root or not path.exists():
        raise HTTPException(404, f"source sheet missing: {name}")
    return path, page, sheet_id


def _signed_in(request: Request) -> None:
    """an anonymous caller is refused before the query is read (a bad query must not answer 422 first)"""
    import main
    main._require_agent(request)


def _guard(project_id: str, request: Request) -> dict:
    import main
    u = main._require_agent(request)
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    return u


def _sheet_record(project_id: str, sheet_id: str) -> dict:
    import main
    with main._ANN_LOCK:
        ann = main._read_annotations(project_id)
    return next((s for s in ann.get("sheets") or [] if main._same_sheet(s.get("sheet_id", ""), sheet_id)), {}) or {}


def _ft_per_pt(rec: dict) -> float | None:
    """The canvas renders 2 px per PDF point (scale_labels.py): feet per point = 2 x units_per_px."""
    upp = rec.get("units_per_px")
    return 2.0 * float(upp) if upp else None


def _networks_cache() -> Path | None:
    """where read sheets are kept between restarts: beside the reading cache (OTP_READING_CACHE_DIR; "0" turns it
    off), never in the project, whose files count against its storage"""
    from reading.settings import SETTINGS, default_cache_dir
    named = SETTINGS.cache_dir
    return None if named == "0" else Path(named or default_cache_dir(os.environ)) / "linear-networks"


def _load(project_id: str, sheet_id: str):
    path, page_no, key = _source(project_id, sheet_id)
    try:
        got = ln.sheet_networks(path, page_no, cache_dir=_networks_cache())
    except IndexError:
        raise HTTPException(404, f"no page {page_no + 1} in {path.name}")
    return path, page_no, got["page"], got["networks"]


def _in_region(net, page, region):
    if not region:
        return True
    W, H = page["W"], page["H"]
    x0, y0, x1, y1 = net["bbox"]
    return x0 <= region[2] * W and x1 >= region[0] * W and y0 <= region[3] * H and y1 >= region[1] * H


def _drawn_twice(rows: list[dict], page: dict) -> dict:
    """network id -> the other network that is the same line drawn again in another pen (Neptune C-28's north curb in
    two greys a hair apart): counting both doubles the run, and the two are not a band's faces"""
    out = {}
    for i, a in enumerate(rows):
        if a["length_pt"] < 24:
            continue
        for b in rows[i + 1:]:
            if b["pen"] == a["pen"] or abs(a["length_pt"] - b["length_pt"]) > 0.05 * max(a["length_pt"], b["length_pt"]):
                continue
            if any(abs(a["bbox"][k] - b["bbox"][k]) > 3.0 for k in range(4)):
                continue
            # the same line: most of a's ink lies within 1.5 pt of b's
            if _ink_over(a, b, page) >= 0.8:
                out[a["id"]], out[b["id"]] = b["id"], a["id"]
    return out


def _ink_over(a, b, page, near_pt: float = 1.5) -> float:
    segs = page["segs"]
    grid = ln._seg_grid(segs, b["segs"], 16.0)
    total = over = 0.0
    for k in a["segs"][:400]:
        x0, y0, x1, y1 = segs[k][:4]
        L = math.hypot(x1 - x0, y1 - y0)
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        total += L
        if any(ln._dist_point_seg(mx, my, *segs[j][:4])[0] <= near_pt for j in ln._near(grid, 16.0, mx, my, near_pt + 1)):
            over += L
    return over / total if total else 0.0


DOUBLE_MAX_FT = 4.0     # two faces of one run (a duct, a curb, a rail) lie closer than this


def _paired_systems(net) -> list:
    """the supply and return of one service tagged on one network ('6\" HHWS', '6\" HHWR')"""
    got = sorted({lb["system"] for lb in net.get("labels", []) if lb.get("system")})
    for a in got:
        for b in got:
            if a < b and len(a) == len(b) and a[:-1] == b[:-1] and {a[-1], b[-1]} == {"S", "R"}:
                return [a, b]
    return []


def _double_line(net, ftpp) -> dict:
    """a run drawn as both its faces in this one network (a double-line duct or pipe, a curb's two lines, a rail):
    whole-network LF counts each face, so the model is told to measure it as a band"""
    if net.get("_double") is None:
        share, width = ln.face_widths(net)
        net["_double"] = (share, width)
    share, width = net["_double"]
    if width is None or width < (1.2 if share >= 0.8 else 2.0):
        return {}                       # a narrow pipe's two lines 1.5 pt apart pair along nearly all their length
    partly = share < 0.35
    if partly and not (share >= 0.08 and ftpp and share * net["length_pt"] * ftpp >= 15):
        return {}                       # a big network with a few stretches drawn double still needs pair there
    if ftpp and width * ftpp > DOUBLE_MAX_FT:
        return {}                       # stall stripes 9 ft apart, an island's two curbs: parallel runs, not faces
    two = _paired_systems(net)
    if two:
        return {"parallel_systems": {"systems": two, "note": "two parallel lines tagged as different systems (supply "
                                     "and return): each line is its own pipe. Measure each with from/to on its line, "
                                     "never pair."}}
    if partly:
        return {"double_line": {"faces_share": round(share, 2), "partly": True,
                                "width_ft": round(width * ftpp, 2) if ftpp else None,
                                "doubled_ft": round(share * net["length_pt"] * ftpp, 1),
                                "measure_as": f'some stretches MAY be both faces of one run (a duct branch, a '
                                              f'trunk), or just two lines close together (an eave and its gutter): '
                                              f'check the picture; for a two-faced stretch use pair: {net["id"]} '
                                              'with from/to'}}
    return {"double_line": {"faces_share": round(share, 2), "width_ft": round(width * ftpp, 2) if ftpp else None,
                            "doubled_ft": round(share * net["length_pt"] * ftpp, 1) if ftpp else None,
                            "measure_as": f'pair: {net["id"]} (its own id) for the centreline; a whole-network pick '
                                          "counts both faces. Unless the outline itself is the run (curb round an "
                                          "island, a slab or roof edge): then pick it whole"}}


def _gap_pt(net) -> float:
    """the breaks the network bridges (dash, label and crossing gaps): in length_ft, never in sizes_ft"""
    detail = set(net.get("detail_edges", ()))
    return sum(L for k, (_u, _v, L, ref) in enumerate(net["edges"]) if ref[0] == "gap" and k not in detail)


def _summary(net, page, ftpp):
    pen = page["pens"][net["pen"]]
    W, H = page["W"], page["H"]
    lf = (lambda pt: round(pt * ftpp, 1)) if ftpp else (lambda pt: None)
    tags = sorted({lb["word"] for lb in net.get("labels", []) if lb.get("system") or lb.get("size") or lb.get("note")})[:10]
    return {
        "id": net["id"], "pen": net["pen"], "linetype": net["linetype"],
        "pen_style": f'{pen["width_pt"]:g} pt {pen["colour"]}' + (f' dash {pen["dash"]}' if pen["dash"] else "")
                     + (f' layer {pen["layer"]}' if pen["layer"] else ""),
        "length_ft": lf(net["length_pt"]),
        "system_hint": net.get("system"), "system_source": net.get("system_source"), "tags_near": tags,
        **({"not_trade": net["not_trade"]} if net.get("not_trade") else {}),
        "sizes_ft": {k: lf(v) for k, v in sorted(net.get("by_size_pt", {}).items(), key=lambda kv: -kv[1])[:4]},
        **({"sizes_inherited_ft": {k: lf(v) for k, v in net["inherited_size_pt"].items() if v > 0},
            "sizes_inherited_note": "untagged drops/branches carrying the size of the pipe they leave: check them"}
           if net.get("inherited_size_pt") else {}),
        **({"bridged_gaps_ft": lf(gap_pt)} if (gap_pt := _gap_pt(net)) > 0.5 else {}),
        "devices": net.get("devices", 0), "tees": net["fittings"]["tees"], "elbows": net["fittings"]["elbows"],
        "loose_ends": net["loose_count"],
        **_double_line(net, ftpp),
        "bbox_norm": [round(net["bbox"][0] / W, 4), round(net["bbox"][1] / H, 4),
                      round(net["bbox"][2] / W, 4), round(net["bbox"][3] / H, 4)],
    }


PATTERN_LAYER = ("PATT", "HATCH", "HTCH", "FILL")


def _pattern_pens(page: dict, nets: list[dict], ftpp) -> set:
    """pens drawing a pattern here: a PATT/HATCH layer, or 25+ networks whose median is under 15 ft"""
    by_pen: dict = {}
    for n in nets:
        by_pen.setdefault(n["pen"], []).append(n["length_pt"])
    out = set()
    for pen, lens in by_pen.items():
        layer = (page["pens"][pen].get("layer") or "").upper()
        lens.sort()
        if any(w in layer for w in PATTERN_LAYER) or (
                len(lens) >= 25 and ftpp and lens[len(lens) // 2] * ftpp < 15):
            out.add(pen)
    return out


STOP_CLUSTER_FT = 0.35       # one fitting glyph's nodes; a duct's face corner beside a branch box is its own stop


def stops(page: dict, net: dict, ftpp, near=None, radius_ft: float = 30.0, limit: int = 30, nets=None) -> dict:
    """the places a measured end of ``net`` can land (its ends, tees, turns and devices), nearest ``near`` first:
    where to name from/to without reading coordinates off a picture"""
    W, H = page["W"], page["H"]
    kinds = []
    # a device node the run's own ink reaches is where the run meets it (a conduit at its disconnect's face, a pipe at
    # a valve); the box's other corners are only its outline (Lambda E-101: eight "device or fitting" stops per box)
    meets = {v for u, w, _L, r in net["edges"] if r[0] == "seg" for v in (u, w)}
    for group, name in ((net.get("arrow_nodes", ()), "arrow tip"), (net.get("loose_nodes", ()), "end"), (net.get("tee_nodes", ()), "tee"),
                        (net.get("turn_nodes", ()), "turn"), (net.get("stops", ()), "device or fitting")):
        for v in group:
            if name == "device or fitting":
                name_ = "run meets device or fitting" if v in meets else "device outline"
                kinds.append((v, name_))
                continue
            kinds.append((v, name))
    seen, rows = set(), []
    # where another network's end lands on this one (a riser on a main, a drop at a connection circle): a stop the
    # model names as often as a tee, though it is no node of this network
    for pt, oid in (ln.junctions(net, nets, ftpp, page.get("pens")) if nets else []):
        x, y = pt
        d = math.hypot(x - near[0] * W, y - near[1] * H) * ftpp if near is not None and ftpp else None
        if d is None or d <= radius_ft:
            rows.append({"at_norm": [round(x / W, 4), round(y / H, 4)], "on": f"junction: network {oid} lands here",
                         **({"from_point_ft": round(d, 1)} if d is not None else {})})
    # a riser, drop or tee circle drawn on the run: its centre is where the vertical leaves (the branch's centreline),
    # the walk passes straight through it, and its two tees are only the circle's edges (OCHC M1.02's rise/drop)
    centres = [((net["nodes"][u][0] + net["nodes"][v][0]) / 2, (net["nodes"][u][1] + net["nodes"][v][1]) / 2)
               for u, v in net.get("chords", ())] + [(cx, cy) for cx, cy, _r in ln.device_centres(net, page)]
    # ...or drawn in another pen, the run's end at its ring (Jeffcity FP111's take-off circle)
    if nets:
        ends = [net["nodes"][v] for v in set(net.get("loose_nodes", ())) | set(net.get("stops", ()))]
        if near is not None and ftpp:
            ends = [e for e in ends if math.hypot(e[0] - near[0] * W, e[1] - near[1] * H) * ftpp <= radius_ft]
        for e in ends:
            for cx, cy, _r in ln.rings_at(page, [n_ for n_ in nets if n_ is not net], e[0], e[1], 1.5):
                if (cx, cy) not in centres:
                    centres.append((cx, cy))
    for x, y in centres:
        d = math.hypot(x - near[0] * W, y - near[1] * H) * ftpp if near is not None and ftpp else None
        if d is None or d <= radius_ft:
            rows.append({"at_norm": [round(x / W, 4), round(y / H, 4)], "on": "circle centre (riser, drop or tee)",
                         **({"from_point_ft": round(d, 1)} if d is not None else {})})
    for v, name in kinds:
        if v in seen:
            continue
        seen.add(v)
        x, y = net["nodes"][v]
        d = math.hypot(x - near[0] * W, y - near[1] * H) * ftpp if near is not None and ftpp else None
        if d is not None and d > radius_ft:
            continue
        rows.append({"at_norm": [round(x / W, 4), round(y / H, 4)], "on": name,
                     **({"from_point_ft": round(d, 1)} if d is not None else {})})
    # one fitting's glyph is many nodes: stops this close are one, named by the strongest kind
    rank = {"arrow tip": 0, "end": 0, "circle centre (riser, drop or tee)": 0, "tee": 1, "turn": 2, "run meets device or fitting": 2.5, "device outline": 4}
    rows.sort(key=lambda r: rank.get(r["on"], 1.5))           # a junction after this network's own tee
    kept = []
    for r in rows:
        x, y = r["at_norm"]
        if ftpp and any(math.hypot((x - k["at_norm"][0]) * W, (y - k["at_norm"][1]) * H) * ftpp <= STOP_CLUSTER_FT for k in kept):
            continue
        kept.append(r)
    kept.sort(key=lambda r: (r.get("from_point_ft", 0.0), r["at_norm"]))
    return {"network": net["id"], "stops": kept[:limit], "total": len(kept)}


SUPPLY_RETURN = re.compile(r"^([A-Z]{1,4}W?)([SR])$")


def _supply_and_return_beside(a: dict, b: dict, page: dict | None) -> bool:
    """the sheet prints a system's supply AND return codes round two lines (HHWS and HHWR at both legs of NAVFAC
    MP111's pair, its tags read onto one line only): two pipes, not one run's faces"""
    if not page:
        return False
    x0, y0 = min(a["bbox"][0], b["bbox"][0]) - 40, min(a["bbox"][1], b["bbox"][1]) - 40
    x1, y1 = max(a["bbox"][2], b["bbox"][2]) + 40, max(a["bbox"][3], b["bbox"][3]) + 40
    seen: dict = {}
    for w in page.get("words", ()):
        if x0 <= w[0] <= x1 and y0 <= w[1] <= y1:
            m = SUPPLY_RETURN.match(str(w[4]).strip().upper())
            if m and len(m.group(0)) >= 3:
                seen.setdefault(m.group(1), set()).add(m.group(2))
    return any(v == {"S", "R"} for v in seen.values())


def _faces_with(rows: list[dict], ftpp, page: dict | None = None) -> dict:
    """{id: {"id": other, "width_ft", "measure_as"}} for two solid networks that are the two faces of one run (a
    riser's two lines, a duct whose faces were drawn as separate objects; never dashed grid or ceiling lines): each runs beside the other along most of its length at
    a steady width, in one pen. A whole-network pick of both counts the run twice."""
    out: dict = {}
    by_pen: dict = {}
    for n in rows:
        by_pen.setdefault(n["pen"], []).append(n)
    for group in by_pen.values():
        if len(group) > 40:
            continue                              # a pattern pen: hundreds of pieces side by side
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                ax0, ay0, ax1, ay1 = a["bbox"]
                bx0, by0, bx1, by1 = b["bbox"]
                m = ln.BAND_MAX_PT
                if ax1 + m < bx0 or bx1 + m < ax0 or ay1 + m < by0 or by1 + m < ay0:
                    continue
                if max(a["length_pt"], b["length_pt"]) > 1.6 * min(a["length_pt"], b["length_pt"]):
                    continue
                sa = {lb["system"] for lb in a.get("labels", []) if lb.get("system")}
                sb = {lb["system"] for lb in b.get("labels", []) if lb.get("system")}
                if sa and sb and not (sa & sb):
                    continue                      # each line tagged as its own system (2" CWS beside 2" CWR)
                if any(lb.get("size") for lb in a.get("labels", [])) and any(lb.get("size") for lb in b.get("labels", [])):
                    continue                      # each line sized on its own: two pipes
                if _supply_and_return_beside(a, b, page):
                    continue
                share, width = ln.face_widths(a, b, cap=200)
                if share < 0.7 or width is None or width < 1.5 or (ftpp and width * ftpp > DOUBLE_MAX_FT):
                    continue
                w = round(width * ftpp, 2) if ftpp else None
                for x, y in ((a, b), (b, a)):
                    if x["id"] not in out:
                        out[x["id"]] = {"id": y["id"], "width_ft": w,
                                        "measure_as": f'id: {x["id"]}, pair: {y["id"]} for the centreline; both whole '
                                                      "count the run twice"}
    return out


ANNOTATION_LAYER = ("DIM", "NOTE", "ANNO", "TEXT", "LEADER", "SYMB", "TITLE", "TTLB", "BORDER", "GRID", "VPORT")


def _annotation(n, page) -> bool:
    """drawn on a dimension, note, leader, title or grid layer: never a run, however it lies beside one"""
    layer = (page["pens"][n["pen"]].get("layer") or "").upper()
    return any(w in layer for w in ANNOTATION_LAYER)


def _is_pattern(n, pattern_pens, ftpp) -> bool:
    """a short piece of a pattern pen (one tread line, one gravel dash); a long network in that pen (the rail the
    tread lines meet) is a run"""
    return n["pen"] in pattern_pens and (not ftpp or n["length_pt"] * ftpp < 30)


def _centreline_of(rows: list[dict], page: dict) -> dict:
    """{id: band id} for a single line drawn down the middle of another network's two faces (a duct's centreline in a
    lighter pen inside its double-line outline: VA ITD P4's 8\" EA, net 404 inside net 2). Either measures the run;
    both counts it twice, and the centreline's own tees and stops are often the outline's joint lines."""
    segs = page["segs"]
    bands = []
    for b in rows:
        if b.get("_double") is None:
            b["_double"] = ln.face_widths(b)
        share, w = b["_double"]
        if w and share >= 0.35:
            bands.append((b, w))
    out = {}
    for a in rows:
        if a.get("_double") and a["_double"][1] and a["_double"][0] >= 0.35:
            continue                                 # a band itself
        ax0, ay0, ax1, ay1 = a["bbox"]
        for b, w in bands:
            if b is a or b["bbox"][0] > ax1 or b["bbox"][2] < ax0 or b["bbox"][1] > ay1 or b["bbox"][3] < ay0:
                continue
            grid = ln._seg_grid(segs, b["segs"], 16.0)
            tol = max(1.0, 0.25 * w)
            total = mid = 0.0
            for k in sorted(a["segs"], key=lambda k: -math.hypot(segs[k][2] - segs[k][0], segs[k][3] - segs[k][1]))[:80]:
                x0, y0, x1, y1 = segs[k][:4]
                L = math.hypot(x1 - x0, y1 - y0)
                mx, my = (x0 + x1) / 2, (y0 + y1) / 2
                total += L
                ds = sorted(ln._dist_point_seg(mx, my, *segs[j][:4])[0] for j in ln._near(grid, 16.0, mx, my, w))
                if len(ds) >= 2 and abs(ds[0] - w / 2) <= tol and abs(ds[1] - w / 2) <= tol:
                    mid += L
            if total and mid >= 0.7 * total:
                out[a["id"]] = b["id"]
                break
    return out


def _light_pen(page: dict, n: dict) -> bool:
    """a pen drawn nearly white (#d9d9d9 and paler): a fill's edge or a background hatch, rarely a run"""
    c = (page["pens"][n["pen"]].get("colour") or "").lstrip("#")
    if len(c) != 6:
        return False
    try:
        r, g, b = (int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return False
    return 0.2126 * r + 0.7152 * g + 0.0722 * b >= 0.8


def _grey_pen(page: dict, n: dict) -> bool:
    """a grey pen (no colour, mid to light): the background a trade sheet draws its runs over"""
    c = (page["pens"][n["pen"]].get("colour") or "").lstrip("#")
    if len(c) != 6:
        return False
    try:
        r, g, b = (int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return False
    return max(r, g, b) - min(r, g, b) < 0.08 and 0.2126 * r + 0.7152 * g + 0.0722 * b >= 0.45


FILL_LAYER = re.compile(r"HATCH|PATT|REPAIR|SHADE|SHADING|FILL|POCHE|TEXTURE")


def _background(page: dict, n: dict) -> bool:
    """a network spread over much of the sheet (a border, a sheet-wide outline joined in one pen: Neptune C-23's
    24,000 ft network 1) or drawn on a fill layer (Bryan SP25's pavement-repair patch, tagged by the pipe through it):
    never the run the estimator clicked on, however close it passes"""
    x0, y0, x1, y1 = n["bbox"]
    if (x1 - x0) * (y1 - y0) > 0.4 * page["W"] * page["H"]:
        return True
    return bool(FILL_LAYER.search((page["pens"][n["pen"]].get("layer") or "").upper()))


BETWEEN_PAGE = 0.012          # a network passing this close to both points (a share of the page's long side) joins them
BETWEEN_MIN_PT = 18.0         # ...and never less than this many points
BETWEEN_LIMIT = 6
CHAIN_OFF_FT = 1.0          # a single network this far off a click does not stop the pieces near it being chained
AMBIGUOUS_DETOUR = 1.35      # a best walk longer than this times the straight distance may go round something
AMBIGUOUS_RANK = 0.3         # ...or a runner-up this close in fit that measures apart
CHAIN_ONLY_PAST = 1.25
AIR_SYSTEMS = {"SA", "RA", "EA", "OA", "TA", "EX", "SUP", "RET", "EXH"}
BAND_BONUS = 0.2              # ...and its centreline ranks ahead of either face        # chains are offered only when no one network walks the points at most this detour
CHAIN_PENALTY = 0.15          # a chain of pieces ranks behind one network joining the points about as well
BETWEEN_NOTE = ("between: the networks joining your two points, best first (nearest both points, least detour). "
                "Each has walk_ft along its own ink, straight_ft between the points and a ready pick: measure the "
                "first unless its system, size or layer is not the run's; a detour far over 1 walks round "
                "something (an island, a building), so name a via or another network.")


def _band_between(n: dict, page: dict, pa, pb, pvs, ftpp):
    """(walk pt, start, end) along the centreline of a network holding both faces of a run, between the points; else
    None (a single line, an outline that is not a run's two faces)"""
    # a duct: sized as a duct ('24x10', '16"Ø') or named an air system; a pipe's supply beside its return, a stripe's
    # two lines or a curb are not faces of one run here
    sizes = [lb_.get("size") or {} for lb_ in n.get("labels", [])]
    if not (any(isinstance(z, dict) and z.get("kind") in ("rect", "round") for z in sizes)
            or (n.get("system") or "").upper() in AIR_SYSTEMS):
        return None
    m = ln.BAND_MAX_PT
    pts = [pa] + list(pvs or []) + [pb]
    region = (min(q[0] for q in pts) - m, min(q[1] for q in pts) - m, max(q[0] for q in pts) + m, max(q[1] for q in pts) + m)
    try:
        centre = ln.band_centreline(n, n, region, page["words"])
        got = ln.via_path(centre, pts, slack=centre["width"] / 2 + ln.SNAP_SLACK_PT) if centre else None
    except Exception:
        return None
    if not got or got["length_pt"] <= 0:
        return None
    return got["length_pt"], got["steps"][0][1], got["steps"][-1][2]


def _nearest_stop(n: dict, p, reach: float):
    """the network's end, tee, turn or device nearest a rough click, within reach; else None"""
    best = None
    for v in n.get("stops", ()):
        x, y = n["nodes"][v]
        d = math.hypot(x - p[0], y - p[1])
        if d <= reach and (best is None or d < best[0]):
            best = (d, (x, y))
    return best[1] if best else None


def between(page: dict, nets: list[dict], ftpp: float | None, a, b, limit: int = BETWEEN_LIMIT, via=None,
            snapped: bool = False) -> list[dict]:
    """The networks that join two rough points (an estimator's clicks at a run's two ends), best first: each passes
    near BOTH, walked along its own ink between them. A model choosing among a dozen listed networks by eye picks the
    wrong one (a utility line beside the sewer) or walks the long way round (an island's curb); this answers which
    networks join the points and how far each walks, so the choice is the shortest honest walk."""
    W, H = page["W"], page["H"]
    pa, pb = (a[0] * W, a[1] * H), (b[0] * W, b[1] * H)
    # clicks on the run between its ends (one, or several round a long run's corners): candidates pass every one and
    # walks go by them in order, and so does the measure of each pick
    vias = ([] if not via else [via] if isinstance(via[0], (int, float)) else [v for v in via if v])[:8]
    pvs = [(v[0] * W, v[1] * H) for v in vias]
    via_ = {"via": [[round(v[0], 4), round(v[1], 4)] for v in vias]} if vias else {}
    reach = max(BETWEEN_MIN_PT, BETWEEN_PAGE * max(W, H))
    straight = math.dist(pa, pb)
    segs = page["segs"]
    rows = []
    for n in nets:
        x0, y0, x1, y1 = n["bbox"]
        if not all(x0 - reach <= p[0] <= x1 + reach and y0 - reach <= p[1] <= y1 + reach for p in (pa, pb)):
            continue
        da = min((ln._dist_point_seg(pa[0], pa[1], *segs[k][:4])[0] for k in n["segs"]), default=math.inf)
        db = min((ln._dist_point_seg(pb[0], pb[1], *segs[k][:4])[0] for k in n["segs"]), default=math.inf)
        if da > reach or db > reach:
            continue
        if any(min((ln._dist_point_seg(q[0], q[1], *segs[k][:4])[0] for k in n["segs"]), default=math.inf) > reach
               for q in pvs):
            continue
        # a rough click stands for the stop it was aimed at (the manhole, the end, the tee): walked from that stop
        sa, sb = _nearest_stop(n, pa, reach), _nearest_stop(n, pb, reach)
        got = ln.via_path(n, [sa or pa, *pvs, sb or pb]) if pvs else ln.path(n, sa or pa, sb or pb)
        if not got or got["length_pt"] <= 0:
            continue
        # totalled as measure_systems totals it (a device on the way crossed box to box), so the walk listed is the
        # length its pick measures
        walk = sum(r["length_pt"] for r in ln._path_runs(n, got)) or got["length_pt"]
        A, B = got["steps"][0][1], got["steps"][-1][2]
        pen = page["pens"][n["pen"]]
        # a run drawn as both its faces in one network (a double-line duct, a curb's two lines): its centreline,
        # walked between the points, is the run; one face is not (Towson M2.03's 24x10 walked a face, 20% off)
        band = _band_between(n, page, pa, pb, pvs, ftpp)
        if band is not None:
            bwalk, bA, bB = band
            rows.append({"id": n["id"], "pair": n["id"], "system": n.get("system"),
                         "sizes": sorted({str(lb_["size"]) for lb_ in n.get("labels", []) if lb_.get("size")})[:4],
                         "linetype": n.get("linetype"), "pen": n["pen"], "layer": pen.get("layer") or "",
                         "walk_ft": round(bwalk * ftpp, 2) if ftpp else None,
                         "straight_ft": round(straight * ftpp, 2) if ftpp else None,
                         "detour": round(bwalk / straight, 2) if straight else None,
                         "off_points_ft": [round(da * ftpp, 1), round(db * ftpp, 1)] if ftpp else None,
                         # named at the clicks, not where the faces stop pairing: measure carries a band end on
                         # into the fitting's ink up to the named end (Towson M2.02's 24x12: 3.6% short at the band end)
                         "pick": {"id": n["id"], "pair": n["id"], "from": [round(a[0], 4), round(a[1], 4)],
                                  "to": [round(b[0], 4), round(b[1], 4)], **via_},
                         "_rank": (da + db) / reach + max(0.0, bwalk / max(straight, 1.0) - 1.0) - BAND_BONUS})
        rows.append({"id": n["id"], "system": n.get("system"),
                     "sizes": sorted({str(lb_["size"]) for lb_ in n.get("labels", []) if lb_.get("size")})[:4],
                     "linetype": n.get("linetype"), "pen": n["pen"], "layer": pen.get("layer") or "",
                     "walk_ft": round(walk * ftpp, 2) if ftpp else None,
                     "straight_ft": round(straight * ftpp, 2) if ftpp else None,
                     "detour": round(walk / straight, 2) if straight else None,
                     "off_points_ft": [round(da * ftpp, 1), round(db * ftpp, 1)] if ftpp else None,
                     "pick": {"id": n["id"], "from": [round(A[0] / W, 4), round(A[1] / H, 4)],
                              "to": [round(B[0] / W, 4), round(B[1] / H, 4)], "walked": True, **via_},
                     "_rank": (da + db) / reach + max(0.0, walk / max(straight, 1.0) - 1.0)})
    # a run drawn as several networks of one pen (a sewer broken at its cleanouts and labels): the pieces near each
    # point and the pen's pieces between them, chained as measure_systems chains an ids pick
    single = {r["id"] for r in rows}
    near_a, near_b = {}, {}
    for n in nets:
        da = min((ln._dist_point_seg(pa[0], pa[1], *segs[k][:4])[0] for k in n["segs"]), default=math.inf)
        db = min((ln._dist_point_seg(pb[0], pb[1], *segs[k][:4])[0] for k in n["segs"]), default=math.inf)
        if da <= reach:
            near_a[n["id"]] = (da, n)
        if db <= reach:
            near_b[n["id"]] = (db, n)
    box_ = [pa, pb] + pvs                        # pieces are looked for round every click
    bx0, by0 = min(q[0] for q in box_) - reach, min(q[1] for q in box_) - reach
    bx1, by1 = max(q[0] for q in box_) + reach, max(q[1] for q in box_) + reach
    tried = set()
    # only when no one network joins the points about straight (a chain would outrank the run itself)
    # ...one that also passes near both points when the clicks were snapped onto lines: a single network a foot or more
    # off one (Jefferson Barracks C-104's cable fence) leaves the pieces under the clicks to be chained (rough clicks
    # are that far off anyway: 38 -> 36 of 100 when this applied to them)
    if any((r.get("detour") or 9) <= CHAIN_ONLY_PAST and (not snapped or not ftpp or max(r.get("off_points_ft") or [0])
                                                             <= CHAIN_OFF_FT) for r in rows):
        near_a = {}
    for ia, (da, na) in sorted(near_a.items(), key=lambda kv: kv[1][0])[:4]:
        for ib, (db, nb) in sorted(near_b.items(), key=lambda kv: kv[1][0])[:4]:
            if ia == ib or na["pen"] != nb["pen"] or (ia, ib) in tried or ia in single and ib in single and False:
                continue
            tried.add((ia, ib))
            mids = [n for n in nets if n["pen"] == na["pen"] and n["id"] not in (ia, ib)
                    and n["bbox"][0] <= bx1 and n["bbox"][2] >= bx0 and n["bbox"][1] <= by1 and n["bbox"][3] >= by0][:6]
            try:
                chain = ln.chain_networks([na] + mids + [nb], ftpp)
                sa, sb = _nearest_stop(na, pa, reach), _nearest_stop(nb, pb, reach)
                got = ln.via_path(chain, [sa or pa] + pvs + [sb or pb])
            except Exception:
                got = None
            if not got or got["length_pt"] <= 0:
                continue
            walk = got["length_pt"]
            A, B = got["steps"][0][1], got["steps"][-1][2]
            pen = page["pens"][na["pen"]]
            ids = [ia] + [m["id"] for m in mids] + [ib]
            rows.append({"ids": ids, "system": na.get("system") or nb.get("system"),
                         "sizes": sorted({str(lb_["size"]) for n_ in (na, nb) for lb_ in n_.get("labels", [])
                                          if lb_.get("size")})[:4],
                         "linetype": na.get("linetype"), "pen": na["pen"], "layer": pen.get("layer") or "",
                         "walk_ft": round(walk * ftpp, 2) if ftpp else None,
                         "straight_ft": round(straight * ftpp, 2) if ftpp else None,
                         "detour": round(walk / straight, 2) if straight else None,
                         "off_points_ft": [round(da * ftpp, 1), round(db * ftpp, 1)] if ftpp else None,
                         "pick": {"ids": ids, "from": [round(A[0] / W, 4), round(A[1] / H, 4)],
                                  "to": [round(B[0] / W, 4), round(B[1] / H, 4)], **via_},
                         "_rank": (da + db) / reach + max(0.0, walk / max(straight, 1.0) - 1.0) + CHAIN_PENALTY})
    rows.sort(key=lambda r: r["_rank"])
    # ambiguous: the points alone do not say which run (a walk round an island, two lines that fit about as well
    # but measure apart): the assistant asks the estimator for one point on the run (via) instead of guessing
    if rows and not pvs:
        why = None
        if (rows[0].get("detour") or 1) > AMBIGUOUS_DETOUR:
            why = f'the best walk is {rows[0]["detour"]}x the straight distance: it may go round something'
        elif len(rows) > 1 and rows[1]["_rank"] - rows[0]["_rank"] <= AMBIGUOUS_RANK and rows[0].get("walk_ft") and \
                rows[1].get("walk_ft") and abs(rows[1]["walk_ft"] - rows[0]["walk_ft"]) > 0.05 * rows[0]["walk_ft"]:
            why = (f'two runs fit the points about as well ({rows[0]["walk_ft"]} ft and {rows[1]["walk_ft"]} ft)')
        if why:
            rows[0]["ambiguous"] = why + ": ask the estimator for one point on the run and list again with via"
    for r in rows:
        r.pop("_rank")
    return rows[:max(1, min(limit, 20))]


SNAP_MAX = 0.02               # a snap radius past this share of the page is a click on nothing


CENTRE_SHARE = 0.3       # a click this far across a double-line run (from either face) means its centreline


def _band_centre(page: dict, nets: list[dict], q, best):
    """A click between the two faces of a double-line duct (one pen, parallel, at most BAND_MAX_PT apart) and not
    near either face: the point on the centreline beside it, else None. Two lines naming different systems (a CW
    beside its HW) are two runs, never one run's faces."""
    d, n, on = best
    segs = page["segs"]
    px, py = q
    owner, grid = _owner_grid(page, nets)
    # the face's direction: the segment the click is nearest
    face = min((k for k in n["segs"]), key=lambda k: ln._dist_point_seg(px, py, *segs[k][:4])[0])
    x0, y0, x1, y1 = segs[face][:4]
    L = math.hypot(x1 - x0, y1 - y0)
    if L == 0 or d < 0.5:
        return None
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    side = 1 if (on[0] - px) * -uy + (on[1] - py) * ux > 0 else -1
    by_id = {n_["id"]: n_ for n_ in nets}
    other = None
    for sg in ln._near(grid, 16.0, px, py, ln.BAND_MAX_PT):
        if sg not in owner or sg == face:
            continue
        a0, b0, a1, b1 = segs[sg][:4]
        Ls = math.hypot(a1 - a0, b1 - b0)
        if Ls == 0 or abs(ux * (b1 - b0) / Ls - uy * (a1 - a0) / Ls) > ln.BAND_PARALLEL:
            continue
        d2, t = ln._dist_point_seg(px, py, a0, b0, a1, b1)
        if not 0 <= t <= 1 or d2 < 0.5 or d + d2 > ln.BAND_MAX_PT:
            continue
        pt = (a0 + (a1 - a0) * t, b0 + (b1 - b0) * t)
        if (1 if (pt[0] - px) * -uy + (pt[1] - py) * ux > 0 else -1) == side:
            continue                                   # the same side as the face: not the other face
        if other is None or d2 < other[0]:
            other = (d2, by_id[owner[sg]], pt)
    if other is None:
        return None
    d2, m, pt = other
    if min(d, d2) < CENTRE_SHARE * (d + d2) or m["pen"] != n["pen"]:
        return None
    if n.get("system") and m.get("system") and n["system"] != m["system"]:
        return None
    return ((on[0] + pt[0]) / 2, (on[1] + pt[1]) / 2)


def snap(page: dict, nets: list[dict], p, radius: float) -> dict:
    """Where an estimator's click on a run lands: the drawn line nearest the click (within radius, a page fraction
    the canvas sends from its zoom), then that line's end, tee, turn or fitting nearest the click, else the point
    under the click on that line. Two rough clicks miss a run's ends by a tee or a turn (between_top1: 38 of 100
    runs pass from clicks 0.8% of the page off, 66 from clicks 0.1% off), so the canvas shows where each click
    landed and the assistant gets the snapped points."""
    W, H = page["W"], page["H"]
    px, py = p[0] * W, p[1] * H
    r = max(1.0, min(SNAP_MAX, radius) * max(W, H))
    segs = page["segs"]
    best = None                                   # (distance, network, point on its ink)
    for n in nets:
        x0, y0, x1, y1 = n["bbox"]
        if not (x0 - r <= px <= x1 + r and y0 - r <= py <= y1 + r):
            continue
        for k in n["segs"]:
            sx0, sy0, sx1, sy1 = segs[k][:4]
            d, t = ln._dist_point_seg(px, py, sx0, sy0, sx1, sy1)
            if d <= r and (best is None or d < best[0]):
                best = (d, n, (sx0 + (sx1 - sx0) * t, sy0 + (sy1 - sy0) * t))
    if best is None:
        return {"at": [round(p[0], 5), round(p[1], 5)], "snapped": False, "kind": None}
    _d, n, on = best
    centre = _band_centre(page, nets, (px, py), best)
    if centre is not None:
        return {"at": [round(centre[0] / W, 5), round(centre[1] / H, 5)], "snapped": True, "kind": "centre",
                "network": n["id"], "system": n.get("system")}
    stop = _nearest_stop(n, (px, py), r)
    at = stop or on
    return {"at": [round(at[0] / W, 5), round(at[1] / H, 5)], "snapped": True,
            "kind": ln._stop_kind(n, at) if stop else "line", "network": n["id"], "system": n.get("system")}


def listing(sheet: str, page: dict, nets: list[dict], ftpp: float | None, region, min_ft: float = 3.0, system: str = "",
            pen: int | None = None, limit: int = MAX_LISTED, near=None, layer: str = "") -> dict:
    """list_systems' answer for one sheet (also run by the systems eval CLI, kept with the Plan Indexer's evals)."""
    want = system.strip().upper()
    min_pt = (min_ft / ftpp) if ftpp else ln.MIN_NETWORK_PT
    def tagged(n):                      # a short piece carrying a tag (a home run's stub, a flex) is never hidden
        return any(lb.get("system") or lb.get("size") or lb.get("note") for lb in n.get("labels", []))
    lay = layer.strip().upper()
    inside = [n for n in nets if _in_region(n, page, region) and (pen is None or n["pen"] == pen)
              and (not lay or lay in (page["pens"][n["pen"]].get("layer") or "").upper())]
    short = sum(1 for n in inside if n["length_pt"] < min_pt and not tagged(n))
    rows = [n for n in inside if (n["length_pt"] >= min_pt or tagged(n))
            and (not want or (n.get("system") or "").upper() == want
                 or any(want in (lb.get("word") or "").upper() for lb in n.get("labels", [])))]
    limit = max(1, min(int(limit or MAX_LISTED), 200))
    # the runs IN the region first: a network drawn mostly outside it (the sheet border, a grid, a hatch, a
    # background pen joined across the sheet) goes to the end, marked, however long it is
    W, H = page["W"], page["H"]
    rx0, ry0, rx1, ry1 = region[0] * W, region[1] * H, region[2] * W, region[3] * H
    r_area = max((rx1 - rx0) * (ry1 - ry0), 1.0)

    def inside_share(n):
        x0, y0, x1, y1 = n["bbox"]
        ix = max(0.0, min(x1, rx1) - max(x0, rx0))
        iy = max(0.0, min(y1, ry1) - max(y0, ry0))
        area = max((x1 - x0) * (y1 - y0), 1.0)
        return (ix * iy) / area if (x1 - x0) > 1 and (y1 - y0) > 1 else (1.0 if ix or iy else 0.0)

    wide = {n["id"] for n in rows if (n["bbox"][2] - n["bbox"][0]) * (n["bbox"][3] - n["bbox"][1]) > 9 * r_area
            and inside_share(n) < 0.15}
    rows = [n for n in rows if n["id"] not in wide] + [n for n in rows if n["id"] in wide]
    # the grey plan a trade is drawn over, the title block and the tag boxes (linear_networks.not_trade) after every
    # run: on a plumbing plan the plan's walls filled the first 60 places and half the piping was never listed
    rows = [n for n in rows if not n.get("not_trade")] + [n for n in rows if n.get("not_trade")]
    dist_ft = {}
    pattern_pens = _pattern_pens(page, inside, ftpp)
    if near is not None:
        # the networks passing closest to a point the estimator clicked come first, each with its distance
        px, py = near[0] * W, near[1] * H
        segs = page["segs"]
        for n in rows:
            d = min((ln._dist_point_seg(px, py, *segs[k][:4])[0] for k in n["segs"]), default=math.inf)
            dist_ft[n["id"]] = d
        # a hatch or pattern (a gravel fill, masonry coursing: one pen drawn as dozens of short pieces) never
        # crowds the run out of the top of the list, however close its pieces lie
        # a very light pen (a fill edge, a background hatch) after the drawn runs; within a few feet of the point
        # the run drawn here beats a sheet-wide background network passing just as close
        bucket = (3.0 / ftpp) if ftpp else 12.0
        rows.sort(key=lambda n: (_is_pattern(n, pattern_pens, ftpp) or _annotation(n, page),
                                 _light_pen(page, n) or _background(page, n),
                                 int(dist_ft[n["id"]] / bucket),
                                 n["id"] in wide and dist_ft[n["id"]] > bucket / 3, dist_ft[n["id"]]))
    pens: dict = {}
    for n in rows:
        k = (n["pen"], n["linetype"])
        p = pens.setdefault(k, {"pen": n["pen"], "linetype": n["linetype"], "networks": 0, "length_pt": 0.0, "systems": {}})
        p["networks"] += 1
        p["length_pt"] += n["length_pt"]
        if n.get("system"):
            p["systems"][n["system"]] = p["systems"].get(n["system"], 0) + 1
    pen_rows = sorted(pens.values(), key=lambda p: -p["length_pt"])[:20]
    # a hidden piece touching a listed run of its own pen is often the run's missing link (a flex, the arc between
    # two receptacles): name it, so it is never skipped
    pad = (1.0 / ftpp) if ftpp else 6.0
    links = []
    for n in inside:
        if n["length_pt"] >= min_pt or tagged(n):
            continue
        x0, y0, x1, y1 = n["bbox"]
        touch = [m["id"] for m in rows[:limit] if m["pen"] == n["pen"] and m["bbox"][0] - pad <= x1
                 and m["bbox"][2] + pad >= x0 and m["bbox"][1] - pad <= y1 and m["bbox"][3] + pad >= y0]
        if touch:
            links.append(f'{n["id"]} ({round(n["length_pt"] * ftpp, 1) if ftpp else "?"} ft, by {", ".join(map(str, touch[:3]))})')
    twice = _drawn_twice(rows[:limit], page)
    centre_of = _centreline_of(rows[:limit], page)
    faces = _faces_with([n for n in rows[:limit] if n["linetype"] == "solid" and n["pen"] not in pattern_pens
                         and not _light_pen(page, n)], ftpp, page)
    for p in pen_rows:
        p["length_ft"] = round(p.pop("length_pt") * ftpp, 1) if ftpp else None
        st = page["pens"][p["pen"]]
        p["pen_style"] = f'{st["width_pt"]:g} pt {st["colour"]}' + (f' layer {st["layer"]}' if st["layer"] else "")
    return {
        "sheet_id": sheet, "scale_set": bool(ftpp), "region": region,
        "page_size_pt": [round(page["W"], 2), round(page["H"], 2)],     # a point x pt from the left is x / W across
        "networks": [{**_summary(n, page, ftpp), **({"drawn_twice_with": twice[n["id"]]} if n["id"] in twice else {}),
                      **({"from_point_ft": round(dist_ft[n["id"]] * ftpp, 1) if ftpp else None} if n["id"] in dist_ft else {}),
                      **({"pattern": True} if _is_pattern(n, pattern_pens, ftpp) else {}),
                      **({"faces_with": faces[n["id"]]} if n["id"] in faces else {}),
                      **({"centreline_of": {"band": centre_of[n["id"]], "note": (
                          f"drawn down the middle of network {centre_of[n['id']]}'s two faces: measure this line OR "
                          f"pair {centre_of[n['id']]}, never both; its tees may be the outline's joint lines")}}
                         if n["id"] in centre_of else {}),
                      **({"annotation": True} if _annotation(n, page) else {}),
                      **({"mostly_outside_region": True} if n["id"] in wide else {})}
                     for n in rows[:limit]], "listed": min(len(rows), limit), "total": len(rows),
        "pens": pen_rows,
        "notes": ([] if ftpp else ["The sheet has no scale: lengths are omitted. Set the scale before measuring."]) + (
            [("This sheet's linework carries no CAD layer names: the layer filter cannot match; pick by pen instead."
              if not any(st.get("layer") for st in page["pens"]) else
              "No network here is on a layer containing that text. Layers on this sheet include: " + ", ".join(
                  sorted({st["layer"] for st in page["pens"] if st.get("layer")})[:25]))] if lay and not rows else []) + (
            ["More networks than listed: narrow the region or raise min_ft."] if len(rows) > limit else []) + (
            [f"{short} shorter untagged network(s) here are under min_ft (a flex connector, a stub, a gap-split piece): "
             "list with min_ft 0 over a small region to see them."
             + (f" Touching listed runs of their pen: {'; '.join(links[:8])}." if links else "")] if short else []),
        "next": ("Look at get_systems_image (the numbers on the sheet), decide which networks are the run you are "
                 "taking off, then measure_systems with their ids (or a pen + linetype for every run drawn in it). "
                 "system_hint and tags_near are read off the sheet and can be wrong: name the system yourself."),
    }


@router.get("/api/projects/{project_id}/canvas/systems-stops", dependencies=[Depends(_signed_in)])
async def list_system_stops(project_id: str, request: Request, sheet: str = Query(...), id: int = Query(..., ge=1),
                            near_x: float | None = None, near_y: float | None = None,
                            radius_ft: float = Query(30.0, gt=0, le=500)) -> dict:
    """Where a measured end of one network can land (its ends, tees, turns, fittings), nearest a point first."""
    _guard(project_id, request)
    rec = await run_in_threadpool(_sheet_record, project_id, sheet)
    ftpp = _ft_per_pt(rec)
    _path, _pn, page, nets = await run_in_threadpool(_load, project_id, sheet)
    net = next((n for n in nets if n["id"] == id), None)
    if net is None:
        raise HTTPException(404, "no such network on this sheet: list_systems again")
    near = [near_x, near_y] if near_x is not None and near_y is not None else None
    return stops(page, net, ftpp, near, radius_ft, nets=nets)


RISER_NOTE = ("Risers and drops a riser diagram draws: each a vertical pipe crossing a floor line, in storeys between "
              "the diagram's level lines (it is schematic), turned into feet by the set's level elevations, else by the "
              "diagram's stated scale (an assumption: say so), else not at all. Systems come from the set's legend "
              "linetypes ('water? (...)' when the legend does not name the line); sizes from the tag whose leader ends "
              "on the riser. A drop below the first floor and a vent through the roof are not counted.")


@router.get("/api/projects/{project_id}/canvas/riser-diagram", dependencies=[Depends(_signed_in)])
async def read_riser_diagram(project_id: str, request: Request, sheet: str = Query(...)) -> dict:
    """The risers and drops on a riser diagram sheet, by system and size."""
    import riser_diagrams as rd
    _guard(project_id, request)
    path, page_no, _key = _source(project_id, sheet)

    def run():
        page = ln.read_page(path, page_no)
        heights = rd.floor_heights(ln.set_levels(path))
        diagrams = rd.read(page, heights, rd.set_linetypes(path), rd.page_ticks(path, page_no))
        return diagrams, heights
    try:
        diagrams, heights = await run_in_threadpool(run)
    except IndexError:
        raise HTTPException(404, f"no page {page_no + 1} in {path.name}")
    if not diagrams:
        return {"sheet_id": sheet, "diagrams": [], "status": "no_riser_diagram",
                "message": "No riser diagram read on this sheet (level lines named FIRST FLOOR / 2ND FL / ROOF with a "
                           "'... RISER DIAGRAM' title below them)."}
    for d in diagrams:
        for r in d["risers"]:
            r.pop("y_top", None), r.pop("y_bottom", None)
    return {"sheet_id": sheet, "diagrams": diagrams, "totals": rd.summary(diagrams), "storey_heights_ft": heights,
            "note": RISER_NOTE}


@router.get("/api/projects/{project_id}/canvas/systems", dependencies=[Depends(_signed_in)])
async def list_systems(project_id: str, request: Request, sheet: str = Query(...), x0: float = 0, y0: float = 0,
                       x1: float = 1, y1: float = 1, min_ft: float = 3.0, system: str = "", pen: int | None = None,
                       limit: int = MAX_LISTED, near_x: float | None = None, near_y: float | None = None,
                       layer: str = "", from_x: float | None = None, from_y: float | None = None,
                       to_x: float | None = None, to_y: float | None = None, via_x: float | None = None,
                       via_y: float | None = None) -> dict:
    """Every network on the sheet (or in the region), longest first, with its pen, linetype, length, the tags beside
    it, sizes, devices, fittings and loose ends; and the pens summed, so "every run in this pen" is one name."""
    _guard(project_id, request)
    region = [max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1)]
    if region[0] >= region[2] or region[1] >= region[3]:
        raise HTTPException(422, "region needs x0 < x1 and y0 < y1 (page fractions)")
    rec = await run_in_threadpool(_sheet_record, project_id, sheet)
    ftpp = _ft_per_pt(rec)
    _path, _pn, page, nets = await run_in_threadpool(_load, project_id, sheet)
    if not page["segs"]:
        return {"sheet_id": sheet, "networks": [], "status": "no_vectors",
                "message": "This sheet has no vector linework (a scan): the systems tracer cannot read it. Measure by hand."}
    near = [near_x, near_y] if near_x is not None and near_y is not None else None
    out = listing(sheet, page, nets, ftpp, region, min_ft, system, pen, limit, near, layer)
    refs_ok = await run_in_threadpool(ln.enlarged_sheets, sorted(_path.parent.glob("*.pdf")))
    areas = ln.enlarged_areas(page, refs_ok=refs_ok) if refs_ok else []
    if areas:
        W, H = page["W"], page["H"]
        out["enlarged_areas"] = [{"ref": a["ref"], "bbox_norm": [round(a["bbox"][0] / W, 4), round(a["bbox"][1] / H, 4),
                                                                round(a["bbox"][2] / W, 4), round(a["bbox"][3] / H, 4)]}
                                 for a in areas]
        out.setdefault("notes", []).append(
            "Enlarged-plan area(s) on this sheet (" + ", ".join(a["ref"] for a in areas) + "): pipe inside is taken off on "
            "the enlarged plan; measure_systems leaves it out here unless include_enlarged_areas is true. The boundary "
            "box itself is not a run.")
    if None not in (from_x, from_y, to_x, to_y):
        via = [via_x, via_y] if via_x is not None and via_y is not None else None
        out["between"] = await run_in_threadpool(between, page, nets, ftpp, [from_x, from_y], [to_x, to_y],
                                                 BETWEEN_LIMIT, via)
        out["between_note"] = BETWEEN_NOTE
    return out


def _signed_in_person(request: Request) -> None:
    """the canvas's own call (Point at a run), a signed-in person's, not the agent's: the project access middleware
    has already checked the project is theirs"""
    from deps import require_auth
    require_auth(request)


@router.get("/api/projects/{project_id}/canvas/systems-snap", dependencies=[Depends(_signed_in_person)])
async def snap_point(project_id: str, sheet: str = Query(...), x: float = Query(..., ge=0, le=1),
                     y: float = Query(..., ge=0, le=1), r: float = Query(0.004, gt=0, le=1)) -> dict:
    """An estimator's click on a run, snapped to the run's end, tee or turn under it (Point at a run)."""
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    _path, _pn, page, nets = await run_in_threadpool(_load, project_id, sheet)
    _has_lines(page)
    return await run_in_threadpool(snap, page, nets, [x, y], r)


OFF_INK_PT = 1.0         # clicks this far off every line (the median) run between lines: a band's centreline


def _off_ink(page: dict, nets: list[dict], pts) -> bool:
    W, H = page["W"], page["H"]
    segs = page["segs"]
    owner, grid = _owner_grid(page, nets)
    ds = []
    for x, y in pts:
        px, py = x * W, y * H
        near = [ln._dist_point_seg(px, py, *segs[k][:4])[0] for k in ln._near(grid, 16.0, px, py, 4.0) if k in owner]
        ds.append(min(near) if near else 99.0)
    return sorted(ds)[len(ds) // 2] >= OFF_INK_PT


def pointed_run(page: dict, nets: list[dict], ftpp: float, a, b, via=None, choice: int = 0) -> dict:
    """The run between an estimator's two snapped clicks, measured: between's best walk, measured as it was walked
    (its pick is walked), as runs the canvas draws and commits, with the other walks that join the points. No model
    in the loop: from clicks this precise between's first answer passes 62 of 100 held-out keyed runs within 2% and
    80 within 5%, where a model choosing among them passed 17-18 of 30 and moved the person's ends."""
    # clicks down the middle of a double-line duct touch neither face: measured on its centreline
    pts = [a, *(via if via and isinstance(via[0], (list, tuple)) else [via] if via else []), b]
    if _off_ink(page, nets, pts):
        got = band_run(page, nets, ftpp, pts)
        if got:
            return {"status": "ok", "total_lf": got["total_lf"], "lf_by_size": got["lf_by_size"],
                    "fittings": got["fittings"], "band": True,
                    "runs": [{"points_norm": r["points_norm"], "length_ft": r["length_ft"], "size": r.get("size"),
                              "system": r.get("system")} for r in got["runs"]],
                    "system": next((r.get("system") for r in got["runs"] if r.get("system")), None),
                    "pick": None, "choice": 0, "choices": 1, "others": []}
    rows = between(page, nets, ftpp, a, b, BETWEEN_LIMIT, via, snapped=True)
    if not rows:
        return {"status": "none", "message": "No drawn line joins those two points. Click on the run's own ink, or "
                "draw it with Linear."}
    # the estimator steps through the walks that join the points (Tab on the canvas): choice picks one, best first
    k = choice % len(rows)
    top = rows[k]
    got = ln.measure(page, nets, [top["pick"]], ftpp)
    if not got.get("runs"):
        return {"status": "none", "message": "That walk could not be measured. Draw it with Linear.",
                "refused": got.get("refused")}
    return {"status": "ok", "total_lf": got["total_lf"], "lf_by_size": got["lf_by_size"], "fittings": got["fittings"],
            "runs": [{"points_norm": r["points_norm"], "length_ft": r["length_ft"], "size": r.get("size"),
                      "system": r.get("system") or top.get("system")} for r in got["runs"]],
            "system": top.get("system"), "detour": top.get("detour"), "ambiguous": top.get("ambiguous"),
            "pick": top["pick"], "choice": k, "choices": len(rows),
            "others": [{"walk_ft": r.get("walk_ft"), "system": r.get("system"), "detour": r.get("detour")}
                       for i_, r in enumerate(rows[:4]) if i_ != k]}


BAND_STEP_PT = 2.0       # a clicked band run is sampled this often...
BAND_SECTION_MIN = 8     # ...a stretch of one pair of faces shorter than this many samples is a fitting, not a section
BAND_COVER_MIN = 0.5     # the faces must straddle this share of the clicks' line for it to be a band
BAND_REFUSED_MAX = 0.2   # a band measurement refused along more than this share of it is no answer
BAND_LENGTH_OK = (0.9, 1.08)   # a band's centreline against the clicked line's length
TAG_BOX_PT = 40.0        # a network no bigger than this across is a tag's box or a symbol, never a duct's face


def _owner_grid(page: dict, nets: list[dict]):
    """segment -> network, and a grid of every network's segments, kept on the page (read once per sheet)"""
    got = page.get("_owner_grid")
    if got is None or got[0] is not nets:
        owner = {s: n_["id"] for n_ in nets for s in n_["segs"]}
        got = (nets, owner, ln._seg_grid(page["segs"], list(owner), 16.0))
        page["_owner_grid"] = got
    return got[1], got[2]


def _band_faces(samples, page, nets):
    """The face pairs a line clicked down the middle of a double-line run (a duct, a trench) runs between: at each
    step the nearest parallel line either side at equal distances; one (face, other, first, last sample) per
    section, end to end, or None when the clicks do not run between two faces (as the benchmark finds a keyed band)"""
    segs = page["segs"]
    owner, grid = _owner_grid(page, nets)
    small = {n_["id"] for n_ in nets if max(n_["bbox"][2] - n_["bbox"][0], n_["bbox"][3] - n_["bbox"][1]) <= TAG_BOX_PT}
    STEP = 3
    seq = []
    for k in range(0, len(samples) - 1, STEP):
        (x, y), (x2, y2) = samples[k], samples[min(k + STEP, len(samples) - 1)]
        L = math.hypot(x2 - x, y2 - y)
        if L == 0:
            continue
        ux, uy = (x2 - x) / L, (y2 - y) / L
        side = {}
        for sg in ln._near(grid, 16.0, x, y, ln.BAND_MAX_PT / 2 + 1):
            x0, y0, x1, y1 = segs[sg][:4]
            Ls = math.hypot(x1 - x0, y1 - y0)
            if Ls == 0 or abs(ux * (y1 - y0) / Ls - uy * (x1 - x0) / Ls) > ln.BAND_PARALLEL:
                continue
            d, t = ln._dist_point_seg(x, y, x0, y0, x1, y1)
            if not 0 <= t <= 1 or d < 0.5 or sg not in owner:
                continue
            sgn = 1 if (x0 - x) * -uy + (y0 - y) * ux > 0 else -1
            rank = (owner[sg] in small, d)
            if sgn not in side or rank < side[sgn][2]:
                side[sgn] = (d, owner[sg], rank)
        if len(side) == 2 and abs(side[1][0] - side[-1][0]) <= max(2.0, 0.2 * (side[1][0] + side[-1][0])):
            seq.append((k, tuple(sorted((side[1][1], side[-1][1])))))
    blocks = []
    for k, pair in seq:
        if blocks and blocks[-1][0] == pair and k - blocks[-1][2] <= 4 * STEP:
            blocks[-1][2] = k
        else:
            blocks.append([pair, k, k])
    blocks = [b for b in blocks if b[2] - b[1] >= BAND_SECTION_MIN * STEP]
    merged = []
    for b in blocks:
        if merged and merged[-1][0] == b[0]:
            merged[-1][2] = b[2]
        else:
            merged.append(list(b))
    if sum(b[2] - b[1] + STEP for b in merged) < BAND_COVER_MIN * len(samples):
        return None
    out = []
    for i, (pair, k0, k1) in enumerate(merged):
        start = 0 if i == 0 else out[-1][3]
        end = len(samples) - 1 if i == len(merged) - 1 else (k1 + merged[i + 1][1]) // 2
        out.append((pair[0], pair[1], start, end))
    return out


def band_run(page: dict, nets: list[dict], ftpp: float, pts) -> dict | None:
    """Point at a run on a double-line duct (or a band): clicks down the middle (its ends, and its corners as the
    clicks between) touch neither face, so the run is measured on the centreline of the faces they run between,
    section by section, with the size tagged inside it; None when the clicks do not run between faces."""
    W, H = page["W"], page["H"]
    P = [(x * W, y * H) for x, y in pts]
    samples, at = [], {}
    for i, ((ax, ay), (bx, by)) in enumerate(zip(P, P[1:])):
        L = math.hypot(bx - ax, by - ay)
        n = max(1, int(L // BAND_STEP_PT))
        for j in range(n):
            samples.append((ax + (bx - ax) * j / n, ay + (by - ay) * j / n))
        at[i + 1] = len(samples)                      # the sample index of click i + 1
    samples.append(P[-1])
    if len(samples) < 3 * BAND_SECTION_MIN:
        return None
    bands = _band_faces(samples, page, nets)
    if not bands:
        return None
    corners = {at[i]: P[i] for i in range(1, len(P) - 1)}
    picks = []
    for face, other, k0, k1 in bands:
        a, b = samples[k0], samples[k1]
        pick = {"id": face, "pair": other, "from": [a[0] / W, a[1] / H], "to": [b[0] / W, b[1] / H]}
        via = [corners[k] for k in sorted(corners) if k0 < k < k1]
        if via:
            pick["via"] = [[x / W, y / H] for x, y in via[:3]]
        picks.append(pick)
    got = ln.measure(page, nets, picks, ftpp)
    if any("via" in p_ for p_ in picks):
        plain = [{k: v for k, v in p_.items() if k != "via"} for p_ in picks]
        bare = ln.measure(page, nets, plain, ftpp)
        if len(bare["refused"]) < len(got["refused"]):
            got = bare
    refused = [r_["pick"] for r_ in got["refused"]]
    share = sum(k1 - k0 for (f, o, k0, k1), p_ in zip(bands, picks) if p_ in refused or
                {k: v for k, v in p_.items() if k != "via"} in refused) / max(len(samples) - 1, 1)
    if not got.get("runs") or share > BAND_REFUSED_MAX:
        return None
    # the clicks trace the run (its ends and corners): a centreline far longer took a detour round a transition or a
    # fitting (Rockford M8's 12x10 to 18x10 SA: 41.7 ft for 36.8), far shorter lost a stretch
    clicked = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(P, P[1:])) * ftpp
    if clicked and not BAND_LENGTH_OK[0] * clicked <= got["total_lf"] <= BAND_LENGTH_OK[1] * clicked:
        return None
    return got


LIKE_MAX = 150                # All like this: at most this many runs come back, longest first
LIKE_MIN_FT = 2.0             # ...and never a fragment shorter than this


def _runs_out(page: dict, nets: list[dict], ftpp: float, chosen: list[dict]) -> list[dict]:
    """whole networks measured once each, as the canvas draws and commits them: runs, LF, LF by size, system"""
    got = ln.measure(page, nets, [{"id": n["id"]} for n in chosen], ftpp)
    per_net = {r_["network"]: r_ for r_ in got.get("networks") or []}
    by_pick: dict[int, list] = {}
    for r in got.get("runs") or []:
        by_pick.setdefault(r.get("pick"), []).append(r)
    out = []
    for i, n in enumerate(chosen):
        rs = by_pick.get(i) or []
        if not rs:
            continue
        sizes: dict[str, float] = {}
        for r in rs:
            sizes[r.get("size") or "unsized"] = round(sizes.get(r.get("size") or "unsized", 0.0) + r["length_ft"], 2)
        pen = page["pens"][n["pen"]]
        out.append({"id": n["id"], "pen": n["pen"], "layer": pen.get("layer") or "", "system": n.get("system"),
                    "system_source": n.get("system_source"),
                    "linetype": n.get("linetype"), "total_lf": round(sum(r["length_ft"] for r in rs), 2),
                    "lf_by_size": sizes,
                    # what an estimator prices beside the LF: the run's tees and elbows, and the ends left open
                    "fittings": {"tees": per_net.get(n["id"], {}).get("tees", 0), "elbows": per_net.get(n["id"], {}).get("elbows", 0)},
                    "open_ends": per_net.get(n["id"], {}).get("open_ends", 0),
                    "runs": [{"points_norm": r["points_norm"], "length_ft": r["length_ft"], "size": r.get("size"),
                              "system": r.get("system") or n.get("system")} for r in rs]})
    return out


def network_at(page: dict, nets: list[dict], ftpp: float, p, radius: float, nth: int = 0) -> dict:
    """Pick a run: the drawn run under the cursor (the line nearest it within radius, never a dimension, note or
    pattern line), measured whole, for the canvas to highlight and take with one click. ``nth``: the next run under
    the cursor instead (Tab: a hot water line drawn beside the cold), cycling; ``under`` says how many there are."""
    W, H = page["W"], page["H"]
    px, py = p[0] * W, p[1] * H
    r = max(1.0, min(SNAP_MAX, radius) * max(W, H))
    pats = _pattern_pens(page, nets, ftpp)
    cands = []
    segs = page["segs"]
    for n in nets:
        x0, y0, x1, y1 = n["bbox"]
        if not (x0 - r <= px <= x1 + r and y0 - r <= py <= y1 + r) or _annotation(n, page) or _is_pattern(n, pats, ftpp):
            continue
        d = min(ln._dist_point_seg(px, py, *segs[k][:4])[0] for k in n["segs"])
        if d > r:
            continue
        # a run beside the background: an MEP sheet draws the architecture in grey under its pipe (Berkeley P1.01's
        # I-WALL #999999 a hair nearer the cursor than the sanitary): the grey line yields unless it is alone there
        score = d + (0.8 * r if _grey_pen(page, n) else 0.0) - (0.3 * r if n.get("system") or any(
            lb_.get("size") for lb_ in n.get("labels", [])) else 0.0)
        cands.append((score, n["id"], n))
    if not cands:
        return {"status": "none"}
    cands.sort(key=lambda c: c[:2])
    pick = cands[nth % len(cands)][2]
    got = _runs_out(page, nets, ftpp, [pick])
    return {"status": "ok", **got[0], "under": len(cands), "nth": nth % len(cands)} if got else {"status": "none"}


def networks_like(page: dict, nets: list[dict], ftpp: float, net_id: int) -> dict:
    """All like this: every run on the sheet drawn in the picked run's pen (its width, colour, dash and layer: one
    pen in the tracer), measured whole, longest first, with LF by size over all of them; the estimator unticks
    the ones that are not the run's kind and commits the rest."""
    by_id = {n["id"]: n for n in nets}
    seed = by_id.get(net_id)
    if seed is None:
        return {"status": "none", "runs": []}
    min_pt = LIKE_MIN_FT / ftpp
    pats = _pattern_pens(page, nets, ftpp)
    same = sorted((n for n in nets if n["pen"] == seed["pen"] and n["length_pt"] >= min_pt and not _annotation(n, page)
                   and not _is_pattern(n, pats, ftpp)), key=lambda n: -n["length_pt"])
    same = [seed] + [n for n in same if n is not seed][:LIKE_MAX - 1]
    rows = _runs_out(page, nets, ftpp, same)
    totals: dict[str, float] = {}
    for row in rows:
        for k, v in row["lf_by_size"].items():
            totals[k] = round(totals.get(k, 0.0) + v, 2)
    pen = page["pens"][seed["pen"]]
    return {"status": "ok", "pen_style": f'{pen["width_pt"]:g} pt {pen["colour"]}' + (f' dash {pen["dash"]}' if pen["dash"] else "")
            + (f' layer {pen["layer"]}' if pen.get("layer") else ""), "networks": rows,
            "total_lf": round(sum(r_["total_lf"] for r_ in rows), 2), "lf_by_size": dict(sorted(totals.items())),
            "more": max(0, sum(1 for n in nets if n["pen"] == seed["pen"] and n["length_pt"] >= min_pt) - len(same))}


ALONG_TOL_PT = 3.0       # a hand-drawn line follows a drawn run when it stays this close to it...
ALONG_COS = 0.85         # ...running the same way (not crossing it)
ALONG_SHARE = 0.6        # and over this share of its length: the run's system and size are the line's


def drawn_along(page: dict, nets: list[dict], ftpp: float, pts) -> dict:
    """What a line drawn by hand (the Linear tool) was drawn along: walked every 2 pt, each step matched to the
    nearest drawn run piece within ALONG_TOL_PT running the same way (dimension, note and pattern lines aside); the
    LF it follows by system and size, and the system and size it follows over ALONG_SHARE of its length, if any."""
    W, H = page["W"], page["H"]
    P = [(x * W, y * H) for x, y in pts]
    if len(P) < 2:
        return {"status": "none"}
    xs, ys = [q[0] for q in P], [q[1] for q in P]
    t = ALONG_TOL_PT
    pats = _pattern_pens(page, nets, ftpp)
    near = []
    for n in nets:
        x0, y0, x1, y1 = n["bbox"]
        if x1 < min(xs) - t or x0 > max(xs) + t or y1 < min(ys) - t or y0 > max(ys) + t:
            continue
        if _annotation(n, page) or _is_pattern(n, pats, ftpp):
            continue
        nodes, sizes = n["nodes"], n.get("edge_size") or ["unsized"] * len(n["edges"])
        for k, (u, v, _L, _ref) in enumerate(n["edges"]):
            a, b = nodes[u], nodes[v]
            near.append((a, b, n, sizes[k] if k < len(sizes) else "unsized"))
    total = 0.0
    by: dict[tuple, float] = {}
    for (ax, ay), (bx, by_) in zip(P, P[1:]):
        L = math.hypot(bx - ax, by_ - ay)
        if L <= 0:
            continue
        ux, uy = (bx - ax) / L, (by_ - ay) / L
        steps = max(1, int(L / 2.0))
        for i in range(steps):
            f = (i + 0.5) / steps
            px, py = ax + (bx - ax) * f, ay + (by_ - ay) * f
            step = L / steps
            total += step
            best = None
            for a, b, n, size in near:
                ex, ey = b[0] - a[0], b[1] - a[1]
                el = math.hypot(ex, ey)
                if el <= 0 or abs((ex * ux + ey * uy) / el) < ALONG_COS:
                    continue
                d, _t = ln._dist_point_seg(px, py, a[0], a[1], b[0], b[1])
                if d <= t and (best is None or d < best[0]):
                    best = (d, n, size)
            if best:
                key = (best[1].get("system") or "", best[2] or "unsized")
                by[key] = by.get(key, 0.0) + step
    if not total or not by:
        return {"status": "none", "covered": 0.0}
    covered = sum(by.values()) / total
    sys_lf: dict[str, float] = {}
    size_lf: dict[str, float] = {}
    for (sy, sz), v in by.items():
        sys_lf[sy] = sys_lf.get(sy, 0.0) + v
        size_lf[sz] = size_lf.get(sz, 0.0) + v
    top_sys = max(sys_lf, key=sys_lf.get)
    sized = {k: v for k, v in size_lf.items() if k != "unsized"}
    top_size = max(sized, key=sized.get) if sized else None
    return {"status": "ok", "covered": round(covered, 3),
            "system": top_sys if top_sys and sys_lf[top_sys] >= ALONG_SHARE * total else None,
            "size": top_size if top_size and sized[top_size] >= ALONG_SHARE * total else None,
            "lf_by_size": {k: round(v * ftpp, 2) for k, v in sorted(size_lf.items())}}


BOX_INSIDE = 0.6       # a run is in a box when this much of its length lies inside it


def networks_in_box(page: dict, nets: list[dict], ftpp: float, box, pen: int | None = None) -> dict:
    """Pick a run, by box: every run drawn mostly inside the box (page fractions), measured whole, longest first,
    with LF by size - in one pen when ``pen`` is given (the run hovered when the box was drawn). Text, hatching
    and the sheet's background are left out, as All like this leaves them."""
    W, H = page["W"], page["H"]
    x0, y0, x1, y1 = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    min_pt = LIKE_MIN_FT / ftpp
    pats = _pattern_pens(page, nets, ftpp)
    segs = page["segs"]

    def inside_share(n) -> float:
        tot = got = 0.0
        for k in n["segs"]:
            a, b, c, d = segs[k][:4]
            L = math.hypot(c - a, d - b)
            tot += L
            for t in (0.1, 0.3, 0.5, 0.7, 0.9):
                px, py = a + (c - a) * t, b + (d - b) * t
                if x0 <= px <= x1 and y0 <= py <= y1:
                    got += L / 5
        return got / tot if tot else 0.0
    chosen = []
    for n in nets:
        bx0, by0, bx1, by1 = n["bbox"]
        if bx1 < x0 or bx0 > x1 or by1 < y0 or by0 > y1 or n["length_pt"] < min_pt:
            continue
        if (pen is not None and n["pen"] != pen) or _annotation(n, page) or _is_pattern(n, pats, ftpp) or _background(page, n):
            continue
        if inside_share(n) >= BOX_INSIDE:
            chosen.append(n)
    chosen.sort(key=lambda n: -n["length_pt"])
    rows = _runs_out(page, nets, ftpp, chosen[:LIKE_MAX])
    totals: dict[str, float] = {}
    for row in rows:
        for k, v in row["lf_by_size"].items():
            totals[k] = round(totals.get(k, 0.0) + v, 2)
    return {"status": "ok" if rows else "none", "networks": rows, "total_lf": round(sum(r_["total_lf"] for r_ in rows), 2),
            "lf_by_size": dict(sorted(totals.items())), "more": max(0, len(chosen) - LIKE_MAX)}


async def _sheet_for_person(project_id: str, sheet: str):
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    rec = await run_in_threadpool(_sheet_record, project_id, sheet)
    ftpp = _ft_per_pt(rec)
    if not ftpp:
        raise HTTPException(422, "Set this sheet's scale first: runs are measured in feet.")
    _path, _pn, page, nets = await run_in_threadpool(_load, project_id, sheet)
    _has_lines(page)
    return page, nets, ftpp


SCAN_MSG = "This sheet has no vector linework (a scan): its runs can't be traced. Measure them with Linear."


def _has_lines(page: dict) -> None:
    if not page["segs"]:
        raise HTTPException(422, SCAN_MSG)


@router.get("/api/projects/{project_id}/canvas/systems-box", dependencies=[Depends(_signed_in_person)])
async def systems_box(project_id: str, sheet: str = Query(...), x0: float = Query(..., ge=0, le=1), y0: float = Query(..., ge=0, le=1),
                      x1: float = Query(..., ge=0, le=1), y1: float = Query(..., ge=0, le=1), pen: int | None = None) -> dict:
    """Pick a run, by box: the runs drawn inside a box, measured whole (nothing is written)."""
    if x1 <= x0 or y1 <= y0:
        raise HTTPException(422, "box needs x0 < x1 and y0 < y1 (page fractions)")
    page, nets, ftpp = await _sheet_for_person(project_id, sheet)
    return await run_in_threadpool(networks_in_box, page, nets, ftpp, (x0, y0, x1, y1), pen)


@router.get("/api/projects/{project_id}/canvas/systems-network", dependencies=[Depends(_signed_in_person)])
async def systems_network(project_id: str, sheet: str = Query(...), x: float = Query(..., ge=0, le=1),
                          y: float = Query(..., ge=0, le=1), r: float = Query(0.004, gt=0, le=1),
                          nth: int = Query(0, ge=0, le=50)) -> dict:
    """Pick a run: the drawn run under the cursor, measured whole (nothing is written)."""
    page, nets, ftpp = await _sheet_for_person(project_id, sheet)
    return await run_in_threadpool(network_at, page, nets, ftpp, [x, y], r, nth)


@router.get("/api/projects/{project_id}/canvas/systems-along", dependencies=[Depends(_signed_in_person)])
async def systems_along(project_id: str, sheet: str = Query(...), pts: str = Query(..., max_length=8000)) -> dict:
    """A hand-drawn line: the drawn run it follows, by system and size (nothing is written)."""
    try:
        q = [[float(c) for c in p_.split(",")[:2]] for p_ in pts.split(";") if p_.strip()][:400]
    except ValueError:
        raise HTTPException(422, "pts is x,y;x,y in page fractions")
    if len(q) < 2 or any(len(p_) != 2 or not all(-0.05 <= c <= 1.05 for c in p_) for p_ in q):
        raise HTTPException(422, "pts is two or more x,y in page fractions")
    page, nets, ftpp = await _sheet_for_person(project_id, sheet)
    return await run_in_threadpool(drawn_along, page, nets, ftpp, q)


@router.get("/api/projects/{project_id}/canvas/systems-like", dependencies=[Depends(_signed_in_person)])
async def systems_like(project_id: str, sheet: str = Query(...), id: int = Query(..., ge=1)) -> dict:
    """All like this: every run on the sheet in the picked run's pen, measured (nothing is written)."""
    page, nets, ftpp = await _sheet_for_person(project_id, sheet)
    return await run_in_threadpool(networks_like, page, nets, ftpp, id)


@router.get("/api/projects/{project_id}/canvas/systems-run", dependencies=[Depends(_signed_in_person)])
async def systems_run(project_id: str, sheet: str = Query(...), ax: float = Query(..., ge=0, le=1),
                      ay: float = Query(..., ge=0, le=1), bx: float = Query(..., ge=0, le=1),
                      by: float = Query(..., ge=0, le=1), vx: float | None = Query(None, ge=0, le=1),
                      vy: float | None = Query(None, ge=0, le=1), choice: int = Query(0, ge=0, le=20),
                      vias: str = Query("", max_length=400)) -> dict:
    """Point at a run: the drawn run between two clicked ends, measured, for the canvas to draw and the estimator to
    accept (nothing is written)."""
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    rec = await run_in_threadpool(_sheet_record, project_id, sheet)
    ftpp = _ft_per_pt(rec)
    if not ftpp:
        raise HTTPException(422, "Set this sheet's scale first: the run is measured in feet.")
    _path, _pn, page, nets = await run_in_threadpool(_load, project_id, sheet)
    via = [vx, vy] if vx is not None and vy is not None else None
    if vias:                                      # "x,y;x,y": the clicks along a long run, in order
        try:
            via = [[float(c) for c in q.split(",")[:2]] for q in vias.split(";") if q.strip()][:8]
        except ValueError:
            raise HTTPException(422, "vias is x,y;x,y in page fractions")
        if any(len(q) != 2 or not all(0 <= c <= 1 for c in q) for q in via):
            raise HTTPException(422, "vias is x,y;x,y in page fractions")
    return await run_in_threadpool(pointed_run, page, nets, ftpp, [ax, ay], [bx, by], via, choice)


@router.get("/api/projects/{project_id}/canvas/systems-image", dependencies=[Depends(_signed_in)])
async def systems_image(project_id: str, request: Request, sheet: str = Query(...), ids: list[int] = Query(default=[]),
                        x0: float | None = None, y0: float | None = None, x1: float | None = None,
                        y1: float | None = None, px: int = 1600) -> Response:
    """The sheet with each listed network burnt on in its own colour and its NUMBER on it."""
    _guard(project_id, request)
    path, page_no, page, nets = await run_in_threadpool(_load, project_id, sheet)
    by_id = {n["id"]: n for n in nets}
    wanted = [by_id[i] for i in dict.fromkeys(ids) if i in by_id][:MAX_PICTURED]
    if not wanted:
        raise HTTPException(422, f"pass 1 to {MAX_PICTURED} network ids from list_systems")
    W, H = page["W"], page["H"]
    if None in (x0, y0, x1, y1):
        bx0 = min(n["bbox"][0] for n in wanted) / W
        by0 = min(n["bbox"][1] for n in wanted) / H
        bx1 = max(n["bbox"][2] for n in wanted) / W
        by1 = max(n["bbox"][3] for n in wanted) / H
        crop = [max(0.0, bx0 - .02), max(0.0, by0 - .02), min(1.0, bx1 + .02), min(1.0, by1 + .02)]
    else:
        crop = [max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1)]
    png = await run_in_threadpool(ln.render, path, page_no, page, wanted, crop=crop, px=max(600, min(2000, int(px))))
    labels = {str(n["id"]): (n.get("system") or "") for n in wanted}
    return Response(png, media_type="image/png", headers={
        "X-Sheet-ID": sheet, "X-Sheet-Crop": ",".join(f"{v:.4f}" for v in crop),
        "X-Sheet-Labels": json.dumps(labels), "Cache-Control": "no-store"})


class Pick(BaseModel):
    id: int | None = Field(None, ge=1)
    ids: list[int] | None = Field(None, min_length=2, max_length=12)   # one run drawn as several networks
    pen: int | None = Field(None, ge=0)
    linetype: str | None = Field(None, max_length=40)
    from_: list[float] | None = Field(None, alias="from", min_length=2, max_length=2)
    to: list[float] | None = Field(None, min_length=2, max_length=2)
    system: str | None = Field(None, max_length=24)
    size: str | None = Field(None, max_length=24)
    pair: int | None = Field(None, ge=1)            # the band's other face: measured on the centreline between them
    via: list[list[float]] | None = Field(None, max_length=8)   # points the run passes between from and to
    ring: list[float] | None = Field(None, min_length=2, max_length=2)   # a closed loop through this point
    exact: bool | Literal["from", "to"] = False     # from/to (or just that end) on the nearest ink, never snapped
    through_fitting: bool = False                    # carry the ends on to from/to through a fitting drawn apart

    model_config = {"populate_by_name": True}


class VerticalHeight(BaseModel):
    system: str = Field("*", max_length=24)        # "*" = every system
    feet: float = Field(..., gt=0, le=200)


class MeasureBody(BaseModel):
    sheet_id: str = Field(..., max_length=300)
    include_enlarged_areas: bool = False   # count pipe inside an enlarged-plan boundary on this sheet too
    picks: list[Pick] = Field(..., min_length=1, max_length=60)
    label: str = Field("", max_length=120)
    vertical_heights: list[VerticalHeight] = Field(default_factory=list, max_length=20)
    fixture_drop_heights: list[VerticalHeight] = Field(default_factory=list, max_length=20)
    ceiling_ft: float | None = Field(None, gt=0, le=60)   # the ceiling the water lines run at, for fixture drops
    to_structure_centres: bool = False
    bridge_gaps: bool = True


def measure_notes(got: dict) -> dict:
    """measure_systems' guidance on what the measured runs leave open (shared with the agent eval's CLI)."""
    out: dict = {}
    if got.get("refused") and got.get("runs"):
        out["refused_note"] = (f'total_lf leaves out {len(got["refused"])} refused pick(s): it is only the picks that '
                               "measured. Fix each refused pick (its reason says how) and measure all of them again.")
    if got["open_end_count"]:
        out["open_end_note"] = (f'{got["open_end_count"]} end(s) stop in empty space: nothing is drawn there and no UP/DN '
                                "tag explains them. A pipe, duct or conduit that should reach a main, fixture, equipment "
                                "or panel and ends open is missing a piece: look at each (loose_ends kind 'open') before "
                                "proposing. A stripe, curb, fence or a run cut at the sheet's edge ends open as drawn.")
    if got["verticals_without_height"]:
        out["vertical_note"] = (f'{got["verticals_without_height"]} vertical(s) (UP/DN/riser tags) have no height: read it '
                                "from the riser diagram, sections or fixture mounting heights and measure again with "
                                "vertical_heights; until then the verticals are counted, not measured.")
    undropped = {k: n for k, n in (got.get("fixture_ends_by_system") or {}).items()
                 if k not in (got.get("fixture_drop_lf_by_system") or {})}
    if got.get("fixture_drop_allowances"):
        out["fixture_allowance_note"] = (f'{len(got["fixture_drop_allowances"])} drop(s) to tagged fixtures are '
                                         "ALLOWANCES (the ceiling less each fixture type's typical rough-in): see "
                                         "fixture_drop_allowances, and say so; a riser diagram or a section that "
                                         "draws them wins (give fixture_drop_heights).")
    if undropped:
        out["fixture_drop_note"] = (f'{sum(undropped.values())} run end(s) stop on a fixture or equipment '
                                    f'({", ".join(f"{k}: {n}" for k, n in undropped.items())}): pipe or duct that '
                                    "reaches each by a drop or a stub-up the plan does not draw is not in total_lf. "
                                    "If the work includes it, measure again with fixture_drop_heights per system (the "
                                    "run's height less the connection's: the ceiling or a section, the fixture "
                                    "schedule's mounting heights); each end then adds that drop.")
    back = [d for d in got.get("detours", []) if d.get("retraced_ft")]
    if back:
        out["retrace_note"] = (f'pick {back[0]["pick"]} walked {back[0]["retraced_ft"]} ft of the same line twice (out '
                               "and back): its total counts that stretch twice. Check points_norm; steer the walk with "
                               "via points on the run, or measure it in pieces.")
    if [d for d in got.get("detours", []) if not d.get("retraced_ft")]:
        d = [d for d in got["detours"] if not d.get("retraced_ft")][0]
        out["detour_note"] = (f'pick {d["pick"]} walked {d["walked_ft"]} ft between ends {d["straight_ft"]} ft apart: the '
                              "network may break between them (a monument, a symbol), so the walk went the long way "
                              "round. Check points_norm; measure the pieces either side of the break instead.")
    doubled = [n["network"] for n in got["networks"] if n.get("double_line")]
    if doubled:
        out["double_line_note"] = (f"network(s) {', '.join(map(str, doubled))} measured whole are drawn as both faces of "
                                   "a run (a double-line duct or pipe, a curb's two lines, a rail): their LF counts "
                                   "each face. Measure each with pair = its own id (from/to for the stretch) for the "
                                   "centreline.")
    near = [(sn["pick"], side, sn[side]["stop_near"]) for sn in got.get("snapped", []) for side in ("from", "to")
            if isinstance(sn.get(side), dict) and sn[side].get("stop_near")]
    if near:
        pk, side, st = near[0]
        out["near_stop_note"] = (f'pick {pk}\'s {side} landed on bare ink {st["ft"]} ft from the network\'s {st["on"]} at '
                                 f'{st["at_norm"]}: if the run reaches that {st["on"]}, measure again with that point '
                                 "(snapped lists every such end).")
    off = [(sn["pick"], side, sn[side]["off_named_ft"], sn[side].get("on")) for sn in got.get("snapped", [])
           for side in ("from", "to") if isinstance(sn.get(side), dict) and sn[side].get("off_named_ft")]
    if off:
        pk, side, ft, on = max(off, key=lambda o: o[2])
        if on == "end" and all(o[3] == "end" for o in off):
            # a rough click short of the line's own end: the snap is usually right, say so plainly
            out["off_named_note"] = (f"pick {pk}'s {side} snapped to the network's own end, {ft} ft from the point you "
                                     "named: right if the run stops where the line does; if it stops short of that "
                                     "end, measure again with exact for that end; if it goes on through a fitting "
                                     "drawn apart (a connection, a cleanout) to the point you named, with "
                                     "through_fitting true.")
        else:
            out["off_named_note"] = (f"pick {pk}'s {side} landed {ft} ft from the point you named (a band that stops at "
                                     "a branch, a snap onto another stop, a fitting drawn apart from the run): check "
                                     "that end in snapped before you answer. If the run goes on through a fitting to "
                                     "the point you named, measure again with through_fitting true.")
    if got["bridges"]:
        out["bridge_note"] = (f'{len(got["bridges"])} gap(s) between the picked networks were measured across as straight '
                              "chords (a box, manhole or device the run passes through, drawn in another pen): see "
                              "bridges, and check each joins the ends the run really connects. Where the gap is no run (a curb stopped "
                              "for a crosswalk or a flush ramp), measure again with bridge_gaps false.")
    open_structures = [b for b in got["structure_ends"] if not b["counted"]]
    if open_structures:
        out["structure_note"] = (f'{len(open_structures)} run end(s) stop on a structure (manhole, inlet, box, a device outline), '
                                 f'{round(sum(b["length_ft"] for b in open_structures), 1)} LF short of their centres. '
                                 "Leave them unless the request or a pipe schedule says the reaches run centre to "
                                 "centre (manhole to manhole): only then measure again with to_structure_centres "
                                 "true. A run ending at an inlet's rim or at equipment (a disconnect, panel, unit "
                                 "or fixture) ends there.")
    if got["vertical_lf_by_system"]:
        out["vertical_note_lf"] = ("Vertical LF is separate from the horizontal runs (vertical_lf_by_system): add it to "
                                   "the system's quantity; the runs on the plan do not include it.")
    return out


@router.post("/api/projects/{project_id}/canvas/systems-measure", dependencies=[Depends(_signed_in)])
async def measure_systems(project_id: str, body: MeasureBody, request: Request) -> dict:
    """Measure the named networks into candidate runs (one per straight-through run, one size each)."""
    import main
    from agent_runtime import candidates, receipts
    from project_lock import project_write_lock
    u = _guard(project_id, request)
    for p in body.picks:
        if sum(x is not None for x in (p.id, p.pen, p.ids)) != 1:
            raise HTTPException(422, "each pick names one of: a network id, ids (one run through several networks), or a pen")
        if p.ring is not None and (p.id is None or p.from_ is not None or p.to is not None):
            raise HTTPException(422, "a ring pick names one network id and a point on the loop (no from/to)")
        for pt in (p.from_, p.to, p.ring):
            if pt is not None and not all(0.0 <= c <= 1.0 for c in pt):
                raise HTTPException(422, "from/to are [x, y] page fractions (0..1)")
    await run_in_threadpool(main._register_source_sheets, project_id, [body.sheet_id])

    def capture():
        with project_write_lock(project_id), main._ANN_LOCK:
            return candidates.capture(project_id, main._read_annotations(project_id), [body.sheet_id], limit=1)
    before = await run_in_threadpool(capture)
    if not before:
        raise HTTPException(422, "open this source sheet on the canvas first")
    dep = next(iter(before.values()))
    if not dep.get("upp"):
        raise HTTPException(422, "set the sheet scale first (set_scale): runs are measured in feet")
    ftpp = 2.0 * float(dep["upp"])
    _path, _pn, page, nets = await run_in_threadpool(_load, project_id, body.sheet_id)
    picks = []
    for p in body.picks:
        d = ({"ids": p.ids} if p.ids else {"id": p.id} if p.id is not None else {"pen": p.pen, "linetype": p.linetype})
        if p.from_ is not None:
            d["from"] = p.from_
        if p.to is not None:
            d["to"] = p.to
        if p.pair is not None:
            d["pair"] = p.pair
        if p.ring is not None:
            d["ring"] = p.ring
        if p.exact:
            d["exact"] = p.exact
        if p.through_fitting:
            d["through_fitting"] = True
        if p.via:
            d["via"] = [v[:2] for v in p.via if len(v) >= 2]
        picks.append(d)
    named_sys = {p.id: {"system": p.system.upper()} for p in body.picks if p.id is not None and p.system}
    heights = {vh.system.upper(): vh.feet for vh in body.vertical_heights}
    drops = {vh.system.upper(): vh.feet for vh in body.fixture_drop_heights}
    reaches = await run_in_threadpool(ln.set_reaches_now, _path)
    levels = await run_in_threadpool(ln.set_levels, _path)
    ceiling = body.ceiling_ft or await run_in_threadpool(ln.set_ceiling, _path)
    got = await run_in_threadpool(ln.measure, page, nets, picks, ftpp, heights, named_sys, body.to_structure_centres,
                                   body.bridge_gaps, reaches, levels, drops, ceiling)
    # pipe inside an enlarged-plan boundary is taken off on the enlarged sheet, not here as well (field test 2026-12-04)
    left_to_enlarged = []
    if not body.include_enlarged_areas:
        own = _path.parent
        refs_ok = await run_in_threadpool(ln.enlarged_sheets, sorted(own.glob("*.pdf")))
        areas = ln.enlarged_areas(page, refs_ok=refs_ok) if refs_ok else []
        left_to_enlarged = ln.leave_enlarged(got["runs"], areas, page["W"], page["H"], ftpp)
        if left_to_enlarged:
            by = {}
            for r in got["runs"]:
                by[r["size"]] = round(by.get(r["size"], 0.0) + r["length_ft"], 2)
            got["lf_by_size"] = dict(sorted(by.items()))
            got["total_lf"] = round(sum(by.values()), 2)
    named, by_pick = {}, {}
    for i, p in enumerate(body.picks):
        if p.system or p.size:
            by_pick[i] = (p.system, p.size)
            if p.id is not None:
                named.setdefault(p.id, (p.system, p.size))
    for r in got["runs"]:
        system, size = by_pick.get(r.get("pick"), named.get(r["network"], (None, None)))
        if system:
            r["system"] = system.upper()
        if size:
            r["size"] = size
        r["label"] = " ".join(x for x in (body.label, r.get("system") or "", "" if r["size"] == "unsized" else r["size"]) if x)[:120]
    if by_pick:                                 # a size the model named counts under that size in the totals too
        by = {}
        for r in got["runs"]:
            by[r["size"]] = round(by.get(r["size"], 0.0) + r["length_ft"], 2)
        got["lf_by_size"] = dict(sorted(by.items()))
    output = {"sheet": dep["sheet_id"], "runs": got["runs"], "networks": got["networks"], "refused": got["refused"],
              "total_lf": got["total_lf"], "lf_by_size": got["lf_by_size"], "fittings": got["fittings"],
              "devices": got["devices"], "loose_ends": got["loose_ends"], "loose_end_count": got["loose_end_count"],
              "open_end_count": got["open_end_count"], "verticals": got["verticals"],
              "vertical_lf_by_system": got["vertical_lf_by_system"],
              "verticals_without_height": got["verticals_without_height"], "bridges": got["bridges"],
              "structure_ends": got["structure_ends"], "snapped": got["snapped"],
              "detours": got.get("detours", []), "levels": levels,
              "fixture_ends_by_system": got["fixture_ends_by_system"],
              "fixture_drop_lf_by_system": got["fixture_drop_lf_by_system"],
              "fixture_drop_allowances": got["fixture_drop_allowances"], "ceiling_ft": ceiling}
    isos = await run_in_threadpool(ln.isometric_sheets, sorted(_path.parent.glob("*.pdf")))
    if isos:
        output["isometrics_not_read"] = {
            "sheets": [i["sheet"] or f'{i["file"]} p.{i["page"]}' for i in isos],
            "note": "This set has piping isometric(s) on the sheet(s) named. They were NOT read: the isometric's pipe "
                    "(risers, stacks, vertical runs and any run drawn only there) is not in these totals."}
    if left_to_enlarged:
        by_ref = {}
        for x in left_to_enlarged:
            by_ref[x["ref"]] = round(by_ref.get(x["ref"], 0.0) + x["length_ft"], 2)
        output["left_to_enlarged_plans"] = {"lf_by_sheet": by_ref, "runs": left_to_enlarged,
                                            "note": "Pipe inside an enlarged-plan boundary on this sheet is not counted "
                                                    "here: take it off on the enlarged plan named (pass "
                                                    "include_enlarged_areas: true to count it here instead)."}

    def publish():
        with project_write_lock(project_id), main._ANN_LOCK:
            ann = main._read_annotations(project_id)
            compact = candidates.register(project_id, ann, output, "measure_systems", receipts.owner(request, u), before,
                                          main._candidate_metrics)
            main._write_annotations(project_id, ann, server_state=True)
        return compact
    out = await run_in_threadpool(publish)
    out.update(measure_notes(got))
    if output.get("isometrics_not_read"):
        out["isometrics_not_read"] = output["isometrics_not_read"]
    if output.get("left_to_enlarged_plans"):
        out["left_to_enlarged_plans"] = output["left_to_enlarged_plans"]
    if out.get("vertical_note") and levels.get("levels"):
        named_levels = ", ".join(f'{lv["level"]} {lv["elevation_ft"]} ft' for lv in levels["levels"])
        out["vertical_note"] += (f" The set's sections head its levels at {named_levels} (a storey "
                                 f'{levels["floor_to_floor_ft"]} ft): a riser between floors spans that, a drop to a '
                                 "fixture or a device only its mounting height.")
    return out
