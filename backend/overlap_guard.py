"""Double-count guard: two measurements of the same work on the same sheet (or on a repeat of that sheet).

The split-bid error nobody else catches: Dana traces CPT-1 across the open office on A-201, Priya picks up the
east half an hour later, and the bid carries those 312 SF twice. This module finds every such pair from the canvas
annotations alone — pure, deterministic, no I/O — so the canvas can warn at the moment of drawing, the project can
list what is still open, and readiness can hold the bid until each pair is trimmed or marked intentional.

What counts as "the same work" (``family_reason``):

* the same condition, always — any trade, any measure (two counts of E-100 at one spot, a TPO field traced twice,
  a conduit run traced twice);
* two conditions for one item — the same assembly, or the same tag typed twice;
* two AREA takeoffs of one trade (the trade catalog's trade, so "roof", "roofing" and a roofing package are one)
  covering the same ground: a surface carries one finish of its trade — two roof membranes, two floor finishes,
  two ceiling systems, two paving sections. A layer under the finish (insulation, underlayment, cover board, vapor
  barrier, base course …, named by the condition's type, tag or assembly) is not a second finish and is left alone;
* two runs of one trade and the same declared type (flooring base over base).

Everything else — a floor finish over a slab (two trades), a membrane over insulation (a layer), a receptacle beside
a switch (two items), two conduits along one route (two items) — is a legitimate overlap and is never reported.

How it is measured. Coordinates are page fractions (``verts_norm``), anisotropic on a non-square page, so every
shape is first put in square page units (x times the page's width/height). A shape's own recorded quantity then
gives its feet per unit — the calibration it was measured with, regional and per-sheet scales included — so an
overlap is reported in each shape's own measure and two sheets calibrated differently are flagged, not averaged.

* areas: polygon intersection (holes and the condition's free deducts honoured); a thin strip along a shared wall
  line (mean width under ``MIN_AREA_WIDTH_FT``) is a tracing seam, not a double count;
* runs (linear and wall-surface runs): the length of one run inside a ``RUN_TOLERANCE_FT`` band around the other,
  the smaller of the two directions — a crossing is a point, never a coincidence;
* counts: marks within ``COUNT_TOLERANCE_FT`` of each other.

Repeated sheets: shapes on two sheets with the same printed number (a revision, or a page bound into the set twice)
are compared in the shared page frame when the pages have the same proportions.

A spatial index (STRtree) per sheet group and family keeps a project of thousands of shapes well under a second.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Iterable

from shapely import make_valid
from shapely.geometry import GeometryCollection, LineString, MultiLineString, MultiPoint, MultiPolygon, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

AREA_ROLES = {"floor_area": "area"}
RUN_ROLES = {"linear": "linear", "surface_area": "wall"}
COUNT_ROLES = {"count": "count"}
DEDUCT_ROLES = {"deduct", "surface_deduct"}
UNITS = {"area": "SF", "linear": "LF", "wall": "SF", "count": "EA"}
METRIC_UNITS = {"area": "m²", "linear": "m", "wall": "m²", "count": "EA"}

MIN_AREA_SF = 2.0            # smaller than a floor tile: noise
MIN_AREA_WIDTH_FT = 0.75     # mean width of the overlap: a strip along a shared wall line is a tracing seam
RUN_TOLERANCE_FT = 0.5       # two runs within 6" of each other along their length are the same run
WALL_FACE_FT = 0.3           # ...unless two flooring runs (base) keep 3.6"+ apart all along: a partition's two faces
MIN_RUN_LF = 2.0
COUNT_TOLERANCE_FT = 1.0     # two marks within a foot are the same device
# Two marks of ONE condition within a tag's radius on the page (a door tag is ~1/4"-3/8" across; page heights, so it
# holds at any scale) are a possible double count, a warning: they may be a pair's two leaves. Two marks of one condition
# at the same schedule tag (the label a tag-placed mark carries) are flagged at any distance. Coordinator decision
# 2026-11-21, doors trade check: the Assistant's door 102 mark sat 2.5 ft from the estimator's own and was not flagged.
TAG_RADIUS_PAGE = 0.012
# ...and on a sheet whose page size is known, "within a tag's radius" is the marker's own symbol, on paper: the
# condition's count ring (count_diameter_pt, the printed size of the symbol it counts) or a door tag's width. Two marks
# farther apart than one symbol sit on two symbols — two openings, not one counted twice. A fixed page fraction grew
# with the sheet (31 pt on a 36x48) and flagged neighbouring openings (live test 59, 2026-12-14).
TAG_SYMBOL_PT = 18.0          # a door tag is ~1/4" across on the print
FALLBACK_TOLERANCE = 0.003   # page heights, for a sheet with no scale and a shape with no quantity
ASPECT_MATCH = 0.015         # repeated sheets are compared only when their pages have the same proportions
SCALE_MISMATCH = 0.05        # the two shapes measure the same overlap more than 5% apart: calibrations differ
REOPEN_GROWTH = 0.10         # an "intentional" mark covers the overlap as it was; one that grows reopens it
# Words that make a condition a LAYER under its trade's finish, in any trade: a roof's insulation and cover board, a
# floor's underlayment, a slab's base course. A layer never double-counts the finish above it.
LAYER_WORDS = ("underlayment", "underlay", "insulation", "cover board", "coverboard", "recovery board", "vapor",
               "barrier", "retarder", "primer", "sealer", "substrate", "leveling", "levelling", "self leveling", "crack isolation",
               "uncoupling", "sound mat", "acoustic mat", "cushion", "pad", "sheathing", "base course", "subbase",
               "sub base", "aggregate base", "gravel", "rebar", "wire mesh", "mesh", "fabric", "slip sheet", "tapered",
               "moisture", "waterproofing", "prep",
               # a concrete slab's treatments, the same slab (concrete trade check 2026-11-21): trowel / broom finish,
               # curing compound, hardener, densifier
               "trowel", "steel trowel", "broom", "curing", "cure", "hardener", "densifier")


# ── who is "the same work" ───────────────────────────────────────────────────────────────────────────────────────
def _norm(text) -> str:
    return " ".join(str(text or "").upper().split())


def trade_of(cond: dict) -> str:
    """The condition's trade in the catalog's vocabulary ("roof" / "Roofing" / the roofing package are all
    "roofing"); a typed trade outside the catalog stays itself. A legacy condition with no trade and no package
    is a flooring condition (the only trade conditions had before trades)."""
    import trade_catalog
    for raw in (cond.get("trade"), cond.get("work_package_id")):
        name = str(raw or "").strip().lower()
        if not name or name.startswith("pkg-"):
            continue
        known = trade_catalog.find(name)
        return known.id if known is not None else name
    package = str(cond.get("work_package_id") or "")
    return f"custom:{package}" if package else "flooring"


def trade_label(cond: dict) -> str:
    import trade_catalog
    tid = trade_of(cond)
    return trade_catalog.label_for(tid) if not tid.startswith("custom:") else ""


def _words(text) -> str:
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split()) + " "


# Build-up roles that are preparation under a finish (decision c, flooring trade check 2026-11-21)
PREP_ROLES = {"self leveler", "leveler", "underlayment", "primer", "adhesive", "sealer", "patch", "prep", "moisture",
              "moisture mitigation", "crack isolation", "cushion", "pad", "membrane"}
PREP_WORDS = LAYER_WORDS + ("adhesive", "leveler", "patch", "skim coat", "floor patch")
_NOT_MATERIAL = {"labor", "sundry", "subcontract"}


def _prep_row(row: dict) -> bool:
    role = _words(row.get("role")).strip()
    item = _words(row.get("item"))
    return role in PREP_ROLES or any(f" {w} " in item for w in PREP_WORDS)


def _builds_only_prep(cond: dict) -> bool:
    """A condition whose build-up is preparation only: at least one prep row (self-leveler, primer, underlayment,
    adhesive), and every other row labor, a sundry or a placeholder finish line (its own tag, no product). The sample
    run's FP-1 floor prep, one self-leveler row under a tile, was flagged as a double count of the tile."""
    rows = [r for r in (cond.get("buildup") or []) if isinstance(r, dict)]
    tag = _norm(cond.get("finish_tag"))
    prep = other = 0
    for r in rows:
        if _words(r.get("role")).strip() in _NOT_MATERIAL or r.get("sundry"):
            continue
        if _prep_row(r):
            prep += 1
        elif r.get("role") == "finish" and _norm(r.get("item")) in ("", tag) and not r.get("product_key"):
            continue        # the placeholder finish line a condition is minted with
        else:
            other += 1
    return prep > 0 and other == 0


def is_layer(cond: dict) -> bool:
    words = _words(" ".join(str(cond.get(k) or "") for k in ("flooring_type", "finish_tag", "name", "assembly_name", "layer")))
    return bool(cond.get("layer")) or any(f" {w} " in words for w in LAYER_WORDS) or _builds_only_prep(cond)


# Words that make a condition the REMOVAL of existing work: taking out an old ceiling, floor or roof is not a second finish
# over the new one (drywall trade check 2026-11-21: every demo-ceiling room was flagged against its new ceiling).
# The old roof coming off is the same: roofing trade check 2026-11-21, a reroof's tear-off and disposal were held as
# double counts of the new panels (one rule with drywall's).
REMOVAL_WORDS = ("demo", "demolition", "remove", "removal", "tear out", "tearout", "strip", "abatement", "tear off",
                 "tearoff", "disposal")


def is_removal(cond: dict) -> bool:
    words = " ".join(str(cond.get(k) or "") for k in ("finish_tag", "name", "assembly_name"))
    words = " " + " ".join(words.lower().replace("_", " ").replace("-", " ").split()) + " "
    return any(f" {w} " in words for w in REMOVAL_WORDS)


# The parts of one opening's assembly an estimator measures as separate areas over the same ground (doors trade check
# 2026-11-21: storefront framing SF and its glass SF were held as a double count). Like a LAYER, a part of the assembly is
# not a second finish; two areas of the SAME part (two glass conditions over one frame) still are.
ASSEMBLY_ROLES = (("glass", ("glass", "glazing", "igu", "insulated glass", "lite", "lites", "vision", "laminated", "tempered")),
                  ("framing", ("framing", "frame", "frames", "storefront framing", "curtain wall", "mullion", "mullions", "extrusion")),
                  ("panel", ("spandrel", "panel", "infill", "louver")),
                  ("sealant", ("sealant", "caulk", "caulking", "perimeter seal")),
                  ("film", ("film", "tint", "frit")))


def assembly_role(cond: dict) -> str:
    """The part of an assembly a condition measures, from its tag, name, item or layer words ("" when none says)."""
    words = " ".join(str(cond.get(k) or "") for k in ("finish_tag", "name", "assembly_name", "layer"))
    words = " " + " ".join(words.lower().replace("_", " ").replace("-", " ").replace("·", " ").split()) + " "
    for role, names in ASSEMBLY_ROLES:
        if any(f" {w} " in words for w in names):
            return role
    return ""


# An OPENINGS condition (SD-OPEN: the windows and doors cut out of a wall face) measured over the face it cuts is the hole in
# that face, not a second finish over it (siding trade check, Pass 2: the suite's own workflow, SD-OPEN shapes inside SD-WALL,
# read as five "sure" double counts on a one-elevation job). Two openings conditions over one ground are still a pair.
OPENING_WORDS = ("open", "opening", "openings", "cutout", "cutouts")


def is_opening(cond: dict) -> bool:
    words = " ".join(str(cond.get(k) or "") for k in ("finish_tag", "name", "assembly_name"))
    words = " " + " ".join(words.lower().replace("_", " ").replace("-", " ").split()) + " "
    return any(f" {w} " in words for w in OPENING_WORDS)


def family_reason(a: dict, b: dict, kind: str) -> str | None:
    """Why two conditions measure the same work for a ``kind`` (area/linear/wall/count), or None. Trade-neutral:
    the same rules for roofing, electrical, mechanical, plumbing, flooring and every other catalog trade."""
    if not a or not b:
        return None
    if a.get("id") and a.get("id") == b.get("id"):
        return "same_condition"
    # A volume condition is a placement at its own depth (a slab, the footing under its edge, a pad under it, all one
    # ready-mix item), not a surface finish: another condition over or under it in plan is other work (concrete trade
    # check 2026-11-21: a slab over its footings read as 11 double counts and held the client copy).
    if kind == "area" and "volume" in (a.get("measure_kind"), b.get("measure_kind")):
        return None
    if kind == "wall":
        # two wall-finish conditions on one wall line are its two faces (a painter paints both sides of a partition;
        # trade check 2026-11-21): only the same condition traced twice is the same work
        return None
    if a.get("assembly_id") and a.get("assembly_id") == b.get("assembly_id"):
        return "same_item"
    tag = _norm(a.get("finish_tag"))
    if tag and tag == _norm(b.get("finish_tag")):
        return "same_item"
    trade = trade_of(a)
    if trade != trade_of(b) or trade == "general":
        return None
    if kind == "area":
        if is_layer(a) or is_layer(b) or is_removal(a) != is_removal(b) or is_opening(a) != is_opening(b):
            return None
        ra, rb = assembly_role(a), assembly_role(b)
        return None if ra and rb and ra != rb else "same_trade"
    if kind == "linear":
        ta, tb = str(a.get("flooring_type") or a.get("run_type") or "").lower(), str(b.get("flooring_type") or b.get("run_type") or "").lower()
        if ta == tb and ta not in ("", "unknown"):
            return "same_trade"
    return None


# ── geometry ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _points(raw) -> list[tuple[float, float]]:
    out = []
    for p in raw or []:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            return []
        try:
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError):
            return []
        if not (math.isfinite(x) and math.isfinite(y)):
            return []
        out.append((x, y))
    return out


def _polygonal(geom):
    if geom is None or geom.is_empty:
        return Polygon()
    if isinstance(geom, (Polygon, MultiPolygon)):
        return geom
    if isinstance(geom, GeometryCollection):
        parts = [g for g in geom.geoms if isinstance(g, (Polygon, MultiPolygon)) and not g.is_empty]
        return unary_union(parts) if parts else Polygon()
    return Polygon()


def _lineal(geom) -> list[list[tuple[float, float]]]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [list(geom.coords)]
    if isinstance(geom, MultiLineString):
        return [list(g.coords) for g in geom.geoms]
    if isinstance(geom, GeometryCollection):
        return [line for g in geom.geoms for line in _lineal(g)]
    return []


def _area_geom(shape: dict, aspect: float):
    shell = [(x * aspect, y) for x, y in _points(shape.get("verts_norm"))]
    if len(shell) < 3:
        return None
    holes = [[(x * aspect, y) for x, y in _points(h)] for h in shape.get("verts_norm_holes") or []]
    geom = Polygon(shell, [h for h in holes if len(h) >= 3])
    if not geom.is_valid:
        geom = _polygonal(make_valid(geom))
    return None if geom.is_empty or geom.area <= 0 else geom


def _run_geom(shape: dict, aspect: float):
    pts = [(x * aspect, y) for x, y in _points(shape.get("verts_norm"))]
    if len(pts) < 2:
        return None
    geom = LineString(pts)
    return None if geom.length <= 0 else geom


def _count_geom(shape: dict, aspect: float):
    pts = [(x * aspect, y) for x, y in _points(shape.get("verts_norm"))]
    return MultiPoint(pts) if pts else None


def _f(value) -> float:
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) and v > 0 else 0.0


class _Item:
    __slots__ = ("shape", "cond", "kind", "geom", "fpu", "sheet", "group", "aspect", "order", "measure", "index", "k")

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


def _item(shape: dict, cond: dict, info: dict, order: int, deducts, k: float = 1.0) -> _Item | None:
    role = shape.get("measure_role")
    kind = AREA_ROLES.get(role) or RUN_ROLES.get(role) or COUNT_ROLES.get(role)
    if not kind:
        return None
    aspect = _f(info.get("aspect")) or 1.0
    computed = shape.get("computed") if isinstance(shape.get("computed"), dict) else {}
    sheet_fpu = _f(info.get("ft_per_unit"))
    if kind == "area":
        geom = _area_geom(shape, aspect)
        if geom is None:
            return None
        sf = _f(computed.get("area_sf"))
        fpu = math.sqrt(sf / geom.area) if sf else sheet_fpu
        measure = sf or (geom.area * fpu * fpu if fpu else 0.0)
        cuts = [d for d in deducts if d.intersects(geom)]
        if cuts:
            cut = geom.difference(unary_union(cuts))
            geom = _polygonal(cut)
            if geom.is_empty:
                return None
    elif kind in ("linear", "wall"):
        geom = _run_geom(shape, aspect)
        if geom is None:
            return None
        lf = _f(computed.get("perimeter_lf"))
        fpu = lf / geom.length if lf else sheet_fpu
        measure = _f(computed.get("area_sf")) if kind == "wall" else (lf or geom.length * fpu)
    else:
        geom = _count_geom(shape, aspect)
        if geom is None:
            return None
        fpu = sheet_fpu
        measure = float(len(geom.geoms))
    return _Item(shape=shape, cond=cond, kind=kind, geom=geom, fpu=fpu or 0.0, sheet=shape.get("sheet_id"),
                 group=info.get("group") or shape.get("sheet_id"), aspect=aspect, order=order, measure=measure, index=None, k=k)


def _tolerance(item: _Item, feet: float) -> float:
    """A distance in the drawing's length unit (``k`` converts the feet constants for a metric project)."""
    return feet * item.k / item.fpu if item.fpu else FALLBACK_TOLERANCE


def _round_ring(coords, aspect: float) -> list[list[float]]:
    return [[round(x / aspect, 6), round(y, 6)] for x, y in coords]


def _rings(geom, aspect: float) -> list[list[list[float]]]:
    polys = [geom] if isinstance(geom, Polygon) else list(getattr(geom, "geoms", []))
    out = []
    for p in polys:
        if isinstance(p, Polygon) and not p.is_empty:
            ring = list(p.exterior.coords)[:-1]
            if len(ring) >= 3:
                out.append(_round_ring(ring, aspect))
    return out


def pair_key(a_id: str, b_id: str) -> str:
    lo, hi = sorted((str(a_id), str(b_id)))
    return "ovl-" + hashlib.sha256(f"{lo}|{hi}".encode()).hexdigest()[:24]


def _carried_key(a: dict, b: dict) -> dict:
    """The key the pair had on the sheet its takeoffs were carried from (a revision's slip-sheet gives a takeoff that
    crossed changed linework a new id): an "intentional" mark follows the takeoff onto the re-issued sheet."""
    fa = ((a.get("origin") or {}).get("carried") or {}).get("from_shape") or a.get("id")
    fb = ((b.get("origin") or {}).get("carried") or {}).get("from_shape") or b.get("id")
    return {"carried_key": pair_key(fa, fb)} if (fa, fb) != (a.get("id"), b.get("id")) else {}


def _where(a: _Item, b: _Item, sheets: dict) -> str:
    if a.sheet == b.sheet:
        return "same_sheet"
    ia, ib = sheets.get(a.sheet) or {}, sheets.get(b.sheet) or {}
    return "superseded_revision" if ia.get("superseded") or ib.get("superseded") else "repeated_sheet"


PARALLEL_DEG = 10.0


def _parallel_length(piece, other) -> float:
    """The length of ``piece`` (a run clipped to the other run's band) whose segments run within PARALLEL_DEG of the
    nearest segment of ``other``."""
    segs = [(p[i], p[i + 1]) for p in _lineal(piece) for i in range(len(p) - 1)]
    others = [(p[i], p[i + 1]) for p in _lineal(other) for i in range(len(p) - 1)]
    if not others:
        return 0.0
    total = 0.0
    for (x1, y1), (x2, y2) in segs:
        length = math.hypot(x2 - x1, y2 - y1)
        if length <= 0:
            continue
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2

        def along(seg):   # the piece lies beside this segment: its middle projects inside it, and the two run parallel
            (ox1, oy1), (ox2, oy2) = seg
            dx, dy = ox2 - ox1, oy2 - oy1
            n = dx * dx + dy * dy
            if n <= 0:
                return False
            t = ((mx - ox1) * dx + (my - oy1) * dy) / n
            d = abs(math.degrees(math.atan2(y2 - y1, x2 - x1) - math.atan2(dy, dx))) % 180
            return 0.0 <= t <= 1.0 and min(d, 180 - d) <= PARALLEL_DEG
        near = sorted(others, key=lambda seg: LineString(seg).distance(Point(mx, my)))[:4]
        if any(along(seg) for seg in near):
            total += length
    return total


def _label(item: _Item) -> str:
    return " ".join(str(item.shape.get("label") or "").split()).upper()


_TAG = re.compile(r"^[A-Z]{0,4}[-.]?\d{1,4}(?:\.\d{1,2})?[A-Z]{0,2}$")


def _is_tag(label: str) -> bool:
    """A label that is a schedule mark (101, 106A, D-3, W1), not a word or a model's note ("CHECK", "SINGLE SWING · 97%")."""
    return bool(label) and bool(_TAG.match(label))


def _is_type_mark(label: str, cond: dict) -> bool:
    """The label names the condition's own TYPE, which every mark of it repeats: window type W1 on each of the three W1
    windows under WN-W1, a fixture type on each fixture. Only a mark that names one opening (door 102) is unique, so only
    that one is a double count at any distance (triage 2026-12-02, an EOC plan A101: the three W1 windows the doors &
    windows takeoff placed 12 ft apart came back as two possible double counts)."""
    tag = str((cond or {}).get("finish_tag") or (cond or {}).get("name") or "").upper()
    tokens = set(re.findall(r"[A-Z0-9][A-Z0-9.\-]*", tag)) | set(re.findall(r"[A-Z0-9][A-Z0-9.]*", tag.replace("-", " ")))
    return bool(label) and label in tokens


def _symbol_reach(a: "_Item", b: "_Item", sheets: dict | None) -> float:
    """How close two marks of one condition must sit to be maybe the same symbol, in page heights: the larger of their
    symbols (the count ring's printed diameter, else a tag's width) over the page height in points; the old page fraction
    when the page size is unknown."""
    height = _f(((sheets or {}).get(b.sheet) or {}).get("height_pt")) or _f(((sheets or {}).get(a.sheet) or {}).get("height_pt"))
    if not height:
        return TAG_RADIUS_PAGE
    size = max(_f((a.cond or {}).get("count_diameter_pt")), _f((b.cond or {}).get("count_diameter_pt"))) or TAG_SYMBOL_PT
    return size / height


def _compare(a: _Item, b: _Item, same_tag: bool = False, sheets: dict | None = None) -> dict | None:
    """The overlap of two same-family items, measured in each one's own calibration; None below the noise floor."""
    if a.kind == "area":
        inter = _polygonal(a.geom.intersection(b.geom))
        if inter.is_empty or inter.area <= 0:
            return None
        qa = inter.area * a.fpu * a.fpu if a.fpu else 0.0
        qb = inter.area * b.fpu * b.fpu if b.fpu else 0.0
        fpu = b.fpu or a.fpu
        width = 2 * inter.area / inter.length if inter.length else 0.0
        if fpu:
            if (qb or qa) < MIN_AREA_SF * a.k * a.k or width * fpu < MIN_AREA_WIDTH_FT * a.k:
                return None
        elif inter.area < 0.02 * min(a.geom.area, b.geom.area) or width < FALLBACK_TOLERANCE:
            return None
        return {"qa": qa, "qb": qb, "polygons": inter, "lines": [], "points": [],
                "trim": {a.shape["id"]: inter, b.shape["id"]: inter}}
    if a.kind in ("linear", "wall"):
        ta, tb = _tolerance(a, RUN_TOLERANCE_FT), _tolerance(b, RUN_TOLERANCE_FT)
        band_a, band_b = a.geom.buffer(ta, cap_style="flat"), b.geom.buffer(tb, cap_style="flat")
        in_b, in_a = a.geom.intersection(band_b), b.geom.intersection(band_a)
        # only the parts running ALONG the other run: a perpendicular wall meeting it at a corner pokes one tolerance
        # into its band and was counted (122.67 SF of shared wall reported as 132 SF, trade check 2026-11-21)
        la, lb = _parallel_length(in_b, b.geom), _parallel_length(in_a, a.geom)
        if la <= 0 or lb <= 0:
            return None
        # Base on both faces of a partition (flooring trade check 2026-11-21: a 4 7/8" wall's two faces were 0.47 ft
        # apart, so every room traced with its own base run was "a double count" and the client copy was blocked):
        # flooring runs (base, edges) follow wall faces: two that never come closer than a wall's thickness are two
        # faces, not one run traced twice. Ducts, pipes and conduits keep the 6" rule.
        # The same holds for base whatever trade it was booked to: a base condition, or runs derive_base drew from two
        # different rooms (demo 2026-11-21: WB-1 derived along shared edges flagged 7 "possible double counts").
        if a.kind == "linear" and a.fpu and b.fpu and (trade_of(a.cond) == trade_of(b.cond) == "flooring"
                                                       or (_base_like(a) and _base_like(b))) \
                and min(in_a.distance(a.geom) * a.fpu, in_b.distance(b.geom) * b.fpu) >= WALL_FACE_FT * a.k:
            return None
        lf_a, lf_b = la * a.fpu, lb * b.fpu
        fpu = b.fpu or a.fpu
        if fpu:
            if min(lf_a or lf_b, lf_b or lf_a) < MIN_RUN_LF * a.k:
                return None
        elif min(la, lb) < 0.02 * min(a.geom.length, b.geom.length) or min(la, lb) < 4 * FALLBACK_TOLERANCE:
            return None
        if a.kind == "wall":
            qa = a.measure * (la / a.geom.length) if a.geom.length else 0.0
            qb = b.measure * (lb / b.geom.length) if b.geom.length else 0.0
        else:
            qa, qb = lf_a, lf_b
        return {"qa": qa, "qb": qb, "polygons": Polygon(), "lines": _lineal(in_a) or _lineal(in_b), "points": [],
                "trim": {a.shape["id"]: _polygonal(band_b.intersection(a.geom.buffer(ta * 2))),
                         b.shape["id"]: _polygonal(band_a.intersection(b.geom.buffer(tb * 2)))}}
    tol = max(_tolerance(a, COUNT_TOLERANCE_FT), _tolerance(b, COUNT_TOLERANCE_FT)) if (a.fpu or b.fpu) else FALLBACK_TOLERANCE
    same_cond = a.cond.get("id") is not None and a.cond.get("id") == b.cond.get("id")
    reach = max(tol, _symbol_reach(a, b, sheets)) if same_cond else tol
    pa, pb = list(a.geom.geoms), list(b.geom.geoms)
    hits = [(p, min(pb, key=p.distance)) for p in pa]
    hits = [(p, q) for p, q in hits if same_tag or p.distance(q) <= reach]
    if not hits:
        return None
    # beyond a device's foot, within a tag's radius or at the same tag: maybe the same door, maybe a pair's two leaves
    possible = "same_tag" if same_tag and all(p.distance(q) > tol for p, q in hits) else (
        "tag_radius" if all(p.distance(q) > tol for p, q in hits) else "")
    matched_b = {(q.x, q.y) for _, q in hits}
    n = min(len(hits), len(matched_b))
    return {"qa": float(n), "qb": float(n), "polygons": Polygon(), "lines": [],
            "points": [((p.x + q.x) / 2, (p.y + q.y) / 2) for p, q in hits[:n]],
            "trim": {a.shape["id"]: None, b.shape["id"]: None}, "possible": possible}


def _base_like(item: "_Item") -> bool:
    """A run of base: a base condition (its flooring type, run type or tag) or a run derive_base drew from a room."""
    c = item.cond or {}
    kind = f"{c.get('flooring_type') or ''} {c.get('run_type') or ''}".lower()
    tag = str(c.get("finish_tag") or "").upper()
    derived = ((item.shape.get("origin") or {}).get("derived") or {}).get("from_shape_id")
    return "base" in kind or bool(re.match(r"^(RB|WB|B|BASE|CB|TB)[-\s]?\d", tag)) or bool(derived)


def _ref(item: _Item, sheets: dict, authors: dict) -> dict:
    s, c, info = item.shape, item.cond, sheets.get(item.sheet) or {}
    who = authors.get(s.get("id")) or {}
    origin = s.get("origin") if isinstance(s.get("origin"), dict) else {}
    return {"shape_id": s.get("id"), "sheet_id": item.sheet, "sheet_label": info.get("label") or "",
            "condition_id": c.get("id"), "tag": c.get("finish_tag") or c.get("name") or "", "trade": trade_label(c),
            "color": c.get("color") or c.get("fill") or "", "measure": round(item.measure, 2),
            "author_id": who.get("user_id") or "", "author_name": who.get("name") or "",
            # "AI" is who drew it, never its review state: a carried suggestion is the estimator's own takeoff (B20)
            "ai": str(origin.get("actor") or "").startswith("agent:"),
            **({"pending": True} if origin.get("reviewed") is False else {}),
            **({"carried_from": _carried_from(origin, sheets), "revision_check": True}
               if origin.get("proposal_id") == "revision-check" else {})}


def _carried_from(origin: dict, sheets: dict) -> str | None:
    """The sheet a carried takeoff came from, by its number when the sheet info has one ("A2.1"), else its page key."""
    c = origin.get("carried") if isinstance(origin.get("carried"), dict) else {}
    key = c.get("from_sheet")
    return ((sheets.get(key) or {}).get("label") or key) if key else None


def _carry_related(a: dict, b: dict) -> bool:
    """One is the other carried across a revision (a slip-sheet suggestion and the original it would replace, or two
    pieces of one carried room): the same takeoff, never a double count (B20)."""
    def src(s):
        o = s.get("origin") if isinstance(s.get("origin"), dict) else {}
        c = o.get("carried") if isinstance(o.get("carried"), dict) else {}
        return {x for x in (o.get("replaces_shape_id"), c.get("from_shape"), (o.get("refit") or {}).get("split_from")
                            if isinstance(o.get("refit"), dict) else None) if x}
    sa, sb = src(a), src(b)
    return a.get("id") in sb or b.get("id") in sa or bool(sa & sb)


def _pending(s: dict) -> bool:
    o = s.get("origin") if isinstance(s.get("origin"), dict) else {}
    return o.get("reviewed") is False


def _pair(a: _Item, b: _Item, reason: str, sheets: dict, authors: dict, same_tag: bool = False) -> dict | None:
    """``b`` is the newer (or the one just drawn)."""
    if _carry_related(a.shape, b.shape):
        return None
    if a.sheet != b.sheet and abs(a.aspect - b.aspect) > ASPECT_MATCH * max(a.aspect, b.aspect):
        return None
    hit = _compare(a, b, same_tag, sheets)
    if hit is None:
        return None
    qa, qb = hit["qa"], hit["qb"]
    quantity = qb or qa
    mismatch = bool(qa and qb and abs(qa - qb) > SCALE_MISMATCH * max(qa, qb))
    # region in the newer shape's page frame (a repeated sheet shares the frame)
    aspect = b.aspect
    bounds = hit["polygons"].bounds if not hit["polygons"].is_empty else None
    lines = [[[round(x / aspect, 6), round(y, 6)] for x, y in line] for line in hit["lines"]]
    points = [[round(x / aspect, 6), round(y, 6)] for x, y in hit["points"]]
    xs = [p[0] for line in lines for p in line] + [p[0] for p in points]
    ys = [p[1] for line in lines for p in line] + [p[1] for p in points]
    if bounds:
        xs += [bounds[0] / aspect, bounds[2] / aspect]
        ys += [bounds[1], bounds[3]]
    pad = 0.004
    box = [round(max(0.0, min(xs) - pad), 6), round(max(0.0, min(ys) - pad), 6),
           round(min(1.0, max(xs) + pad), 6), round(min(1.0, max(ys) + pad), 6)]
    trim = {}
    for item in (a, b):
        g = hit["trim"].get(item.shape["id"])
        trim[item.shape["id"]] = _rings(g, item.aspect) if g is not None and not g.is_empty else []
    return {
        "key": pair_key(a.shape["id"], b.shape["id"]), **_carried_key(a.shape, b.shape), "kind": a.kind, "unit": (UNITS if a.k == 1.0 else METRIC_UNITS)[a.kind], "reason": reason,
        "where": _where(a, b, sheets), "older": _ref(a, sheets, authors), "newer": _ref(b, sheets, authors),
        "quantity": round(quantity, 2), "quantities": {a.shape["id"]: round(qa, 2), b.shape["id"]: round(qb, 2)},
        "scale_mismatch": mismatch,
        # a warning, not a sure double count: two marks of one condition a tag's width apart, or at one schedule tag
        **({"possible": hit["possible"], **({"tag": _label(b)} if hit["possible"] == "same_tag" else {})} if hit.get("possible") else {}),
        "region": {"sheet_id": b.sheet, "box": box, "polygons": _rings(hit["polygons"], aspect) if bounds else [],
                   "lines": lines, "points": points},
        "trim": trim,
    }


def _deducts(shapes: Iterable[dict], sheets: dict) -> dict:
    """Free deducts (no cuts_shape_id: a reconciled one is already a hole in its parent) by (sheet, condition)."""
    out: dict = {}
    for s in shapes:
        if s.get("measure_role") in DEDUCT_ROLES and not s.get("cuts_shape_id"):
            aspect = _f((sheets.get(s.get("sheet_id")) or {}).get("aspect")) or 1.0
            g = _area_geom(s, aspect)
            if g is not None:
                out.setdefault((s.get("sheet_id"), s.get("condition_id")), []).append(g)
    return out


def find_overlaps(shapes: list[dict], conditions: list[dict], sheets: dict | None = None, *,
                  authors: dict | None = None, only: Iterable[str] | None = None, metric: bool = False) -> list[dict]:
    """Every same-work pair. ``shapes`` in creation order (the later is the "newer" of a pair). ``sheets``:
    {sheet_id: {group, label, aspect (page w/h), ft_per_unit, superseded}}; ``authors``: {shape_id: {user_id, name}}.
    ``only``: just the pairs that involve these shape ids, each of them as the newer (a shape just drawn).
    ``metric``: quantities are m2 / m, and the tolerances are converted from feet."""
    k = 0.3048 if metric else 1.0
    sheets = sheets or {}
    authors = authors or {}
    conds = {c.get("id"): c for c in conditions or [] if isinstance(c, dict) and c.get("id")}
    shapes = [s for s in shapes or [] if isinstance(s, dict) and s.get("id") and s.get("sheet_id")]
    deducts = _deducts(shapes, sheets)
    wanted = set(only) if only is not None else None
    groups: dict = {}
    for order, s in enumerate(shapes):
        cond = conds.get(s.get("condition_id"))
        if cond is None:
            continue
        item = _item(s, cond, sheets.get(s.get("sheet_id")) or {}, order,
                     deducts.get((s.get("sheet_id"), s.get("condition_id")), []), k)
        if item is not None:
            if wanted is not None and s["id"] in wanted:
                item.order = len(shapes) + order   # what was just drawn is the newer of every pair it makes
            groups.setdefault((item.group, item.kind), []).append(item)
    pairs = []
    seen = set()
    for (_, kind), items in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        if len(items) < 2:
            continue
        if kind in ("linear", "wall", "count"):
            # counts reach their symbol's width (_compare keeps a foot between different conditions)
            envelopes = [it.geom.buffer(max(_tolerance(it, RUN_TOLERANCE_FT if kind != "count" else COUNT_TOLERANCE_FT),
                                            _symbol_reach(it, it, sheets) if kind == "count" else 0.0, 1e-9))
                         for it in items]
        else:
            envelopes = [it.geom for it in items]
        tree = STRtree(envelopes)
        probes = range(len(items)) if wanted is None else [i for i, it in enumerate(items) if it.shape["id"] in wanted]
        for i in probes:
            for j in sorted(int(k) for k in tree.query(envelopes[i])):
                if i == j:
                    continue
                a, b = items[i], items[j]
                if a.shape["id"] == b.shape["id"] or (wanted is None and j < i):
                    continue   # the whole-project sweep meets every pair from both ends: take it once
                reason = family_reason(a.cond, b.cond, kind)
                if reason is None:
                    continue
                key = pair_key(a.shape["id"], b.shape["id"])
                if key in seen:
                    continue
                seen.add(key)
                older, newer = (a, b) if (a.order, str(a.shape["id"])) < (b.order, str(b.shape["id"])) else (b, a)
                pair = _pair(older, newer, reason, sheets, authors)
                if pair is not None:
                    pairs.append(pair)
        if kind == "count":
            # two marks of one condition at the same schedule tag on one sheet, however far apart they were placed
            by_tag: dict = {}
            for i, it in enumerate(items):
                # a schedule tag (101, 106A, D-3), not a word every mark of a model carries: the door detector labels
                # each of its marks "check", and every pair of them came back a possible double count (Michael
                # 2026-12-01: "1,033 possible double counts" after accepting 46 doors)
                if _is_tag(_label(it)) and not _is_type_mark(_label(it), it.cond) and it.cond.get("id") is not None:
                    by_tag.setdefault((it.cond.get("id"), _label(it)), []).append(i)
            for idx in by_tag.values():
                for x in range(len(idx)):
                    for y in range(x + 1, len(idx)):
                        a, b = items[idx[x]], items[idx[y]]
                        if wanted is not None and a.shape["id"] not in wanted and b.shape["id"] not in wanted:
                            continue
                        key = pair_key(a.shape["id"], b.shape["id"])
                        if key in seen or a.shape["id"] == b.shape["id"]:
                            continue
                        seen.add(key)
                        older, newer = (a, b) if (a.order, str(a.shape["id"])) < (b.order, str(b.shape["id"])) else (b, a)
                        pair = _pair(older, newer, "same_condition", sheets, authors, same_tag=True)
                        if pair is not None:
                            pairs.append(pair)
    pairs.sort(key=lambda p: (-p["quantity"] if p["unit"] != "EA" else -p["quantity"] * 10, p["key"]))
    return pairs


# ── reviews and the bill ─────────────────────────────────────────────────────────────────────────────────────────
def apply_reviews(pairs: list[dict], reviews: dict) -> list[dict]:
    """Each pair's status: ``intentional`` while a review marks it so and the overlap has not grown past what was
    marked; otherwise ``open`` (``reopened`` when an intentional mark no longer covers it)."""
    out = []
    for p in pairs:
        r = (reviews or {}).get(p["key"]) or ((reviews or {}).get(p["carried_key"]) if p.get("carried_key") else None) or {}
        status, reopened = "open", False
        if (p.get("older") or {}).get("pending") or (p.get("newer") or {}).get("pending"):
            # a suggestion waiting for review counts nothing yet: not a double count until it is kept (B20)
            out.append({**p, "status": "pending"})
            continue
        if r.get("status") == "intentional":
            covered = _f(r.get("quantity")) * (1 + REOPEN_GROWTH) + 0.5
            if p["quantity"] <= covered:
                status = "intentional"
            else:
                reopened = True
        out.append({**p, "status": status, **({"reopened": True} if reopened else {}),
                    **({"review": {k: r.get(k) for k in ("status", "note", "by_name", "at", "quantity")}} if r else {})})
    return out


# A line's unit as a multiple of the measure it is priced from: a square yard of carpet labour is 9 SF.
_PER_BASE = {"sf": ("area", 1.0), "sqft": ("area", 1.0), "sy": ("area", 1 / 9), "sqyd": ("area", 1 / 9), "m2": ("area", 1.0),
             "lf": ("linear", 1.0), "ft": ("linear", 1.0), "m": ("linear", 1.0), "ea": ("count", 1.0), "each": ("count", 1.0)}


def _kind_of(cond: dict, shapes: list[dict]) -> str:
    roles = {s.get("measure_role") for s in shapes if s.get("condition_id") == cond.get("id")}
    return "count" if "count" in roles else "linear" if "linear" in roles and not roles & {"floor_area", "surface_area"} else "area"


def condition_rates(lines: list[dict], shapes: list[dict], conditions: list[dict]) -> dict:
    """{condition_id: cost per measured unit}. Each priced estimate line of the condition's tag (placeholder,
    unpriced, owner- and others-supplied lines left out) adds its unit price in the condition's own measure (a $6.50
    SY labour line is $0.72 a SF). A line in some other unit (a gallon of adhesive) adds its extended cost spread over
    what the condition's shapes measure. A condition with no real price has no rate — the money is never guessed."""
    shapes = [s for s in shapes or [] if isinstance(s, dict)]
    per_unit: dict = {}
    lump: dict = {}
    for line in lines or []:
        ext = line.get("extended")
        if ext is None or line.get("matched_by") == "stub" or line.get("by_owner") or line.get("by_others"):
            continue
        tag = _norm(line.get("finish_tag"))
        if not tag:
            continue
        unit = str(line.get("unit") or "").strip().lower().replace(".", "").replace(" ", "")
        price = line.get("unit_price")
        if unit in _PER_BASE and isinstance(price, (int, float)) and math.isfinite(price):
            kind, factor = _PER_BASE[unit]
            per_unit.setdefault(tag, []).append((kind, float(price) * factor))
        else:
            lump[tag] = lump.get(tag, 0.0) + float(ext)
    measures: dict = {}
    tags = {c.get("id"): _norm(c.get("finish_tag")) for c in conditions or [] if isinstance(c, dict)}
    # the estimate's lines carry the condition's ×N (identical units), so a lump line is spread over the measure ×N
    # (flooring trade check 2026-11-21: a ×2 underlayment's bags were spread over one unit's area, the cost at risk 2×)
    mult = {c.get("id"): (_f(c.get("multiplier")) or 1.0) for c in conditions or [] if isinstance(c, dict)}
    for s in shapes:
        role = s.get("measure_role")
        c = s.get("computed") if isinstance(s.get("computed"), dict) else {}
        q = _f(c.get("area_sf")) if role in ("floor_area", "surface_area") else _f(c.get("perimeter_lf")) if role == "linear" \
            else (_f(c.get("count")) or 1.0) if role == "count" else 0.0
        tag = tags.get(s.get("condition_id"))
        if tag and q:
            measures[tag] = measures.get(tag, 0.0) + q * mult.get(s.get("condition_id"), 1.0)
    out = {}
    for cond in conditions or []:
        if not isinstance(cond, dict) or not cond.get("id"):
            continue
        tag = tags.get(cond["id"])
        kind = _kind_of(cond, shapes)
        rate = sum(p for k, p in per_unit.get(tag, []) if k == kind)
        if lump.get(tag) and measures.get(tag):
            rate += lump[tag] / measures[tag]
        if rate > 0:
            out[cond["id"]] = rate
    return out


def summarize(pairs: list[dict], rates: dict | None = None) -> dict:
    """Open pairs, their quantity by unit and the cost at risk (the newer shape's condition rate x the overlap)."""
    rates = rates or {}
    open_pairs = [p for p in pairs if p.get("status", "open") == "open"]
    by_unit: dict = {}
    usd, priced = 0.0, 0
    for p in open_pairs:
        by_unit[p["unit"]] = round(by_unit.get(p["unit"], 0.0) + p["quantity"], 2)
        rate = rates.get(p["newer"]["condition_id"])
        if rate:
            p["usd"] = round(p["quantity"] * rate, 2)
            usd += p["usd"]
            priced += 1
    # `sure`: the open pairs that are not merely possible (TAG_RADIUS_PAGE / a shared schedule tag): only these hold the bid
    return {"open": len(open_pairs), "sure": sum(1 for p in open_pairs if not p.get("possible")),
            "intentional": sum(1 for p in pairs if p.get("status") == "intentional"),
            "pending": sum(1 for p in pairs if p.get("status") == "pending"),
            "by_unit": by_unit, "usd_at_risk": round(usd, 2), "priced": priced}
