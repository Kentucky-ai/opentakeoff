"""The sample project (Setup › First bid › "Open the sample project", the guided tour, the dashboard's sample row).

The tour walks a first-run user through the real bid flow — measuring on the canvas, conditions, the scope, pricing
and the proposal. Those steps need a project with a plan and a takeoff to spotlight; a brand-new user has none, so
`build_demo()` builds a fixed `demo-tour` project each time, fresh, and anything poked is wiped next time.

The drawings are a REAL plan set (owner 2026-12-02: "rebuild it with a real public domain plan set"): the City of
Porterville's pre-approved ADU Plan 3 (two bedrooms, 806 SF), public set of 02/09/24, 40 sheets, drawn by RRM Design
Group for the city's program, whose every sheet says the plans "ARE PUBLIC DOMAIN" (data/sample_project/SOURCE.md). The
file ships byte for byte (the sheets say "no alterations"), with the Plan Indexer's own result for it, read once by the
Plan Indexer (data/sample_project/README.md): the sample opens indexed (sheets, scales, schedules, rooms, tags, search),
offline, with nothing sent and nothing billed (``plan_indexer_client`` never sends the sample anywhere).

The takeoff is the COMPANY'S OWN (e2e round 2, P0-1: a roofing + electrical company opened a flooring job). It is built
from the conditions in the company's library for the trades it picked (Library › Conditions: tag, measure and what it is
priced with), up to three per trade, each drawn on the real sheet that suits its trade (the roof plan A3-121 for
roofing, the electrical plan A3-111 for electrical, the floor plan A3-101 for any other trade) along the drawing's own
rooms, walls, devices and vents, at the sheets' printed 1/4" = 1'-0", so every quantity is the drawing's. Only
conditions whose cost items all carry a real price are used (never a placeholder or a "needs a price" item — another
condition of the trade takes its place, or the trade is left out and the first-bid sheet names it:
`sample_plan()["unpriced"]`). The takeoff is committed to the estimate, stamped as sent and its lines marked reviewed by
the sample's fictional estimator, so it opens finished. A picked trade with no condition in the library has no faithful
sample: it is left out and named (`sample_plan()["missing"]`). With nothing to build from, no sample is offered (and an
old one is removed), and the first-bid sheet says why. A flooring company with no flooring conditions gets the built-in
flooring takeoff of the finish plan (LVT, carpet and tile as its finish schedule says; unpriced, generic descriptors),
which no other trade ever sees.

Coordinates trick: a takeoff shape stores `verts_norm` normalised (0..1) to the rendered sheet image. pdf.js renders
the page such that normalised image coords equal normalised PDF-point coords, so a shape drawn at PDF points with the
SAME normalised verts overlays the drawn plan exactly.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import store

DEMO_ID = "demo-tour"

# ── the plan set ────────────────────────────────────────────────────────────────────────────────────────────────────────
SAMPLE_DIR = Path(__file__).resolve().parents[1] / "data" / "sample_project"
SAMPLE_PDF = "Porterville ADU Plan 3 - Public Set.pdf"   # the name the Plan Indexer read it under: its sheet keys use it
SAMPLE_RESULT = "index-result.json.gz"                   # the Plan Indexer's kentucky.indexer.result.v1 for SAMPLE_PDF
SAMPLE_UID = "sample"                                    # the ledger's job id for it: no job on any service has it
PAGE_W, PAGE_H = 2592.0, 1728.0                          # every sheet of the set: 36" x 24" landscape @ 72pt/in
_PT_PER_FT = 18.0                                        # 1/4" = 1'-0", printed under every plan the sample draws on
_UPP = 1.0 / _PT_PER_FT                                  # feet per PDF POINT — the sample's own quantity math
# The canvas stores sheet scales as feet per BASELINE-RENDERED px, and the baseline render (frontend lib/sheets
# RENDER_SCALE) rasters 2.0 px per PDF point — so the STORED scale is _UPP / 2 (stored un-divided, every fresh measure on
# the sample read 2× linear / 4× area).
_RENDER_SCALE = 2.0
_UPP_STORED = _UPP / _RENDER_SCALE
FLOOR_PAGE, ELEC_PAGE, ROOF_PAGE = 11, 12, 13            # A3-101 floor & finish plans, A3-111 MEP plans, A3-121 roof plans

# Sheets whose number the Plan Indexer did not read (it reads A-101 and AS-103, not A3-101 or T24-301): named by hand
# from their title blocks, as a person does with Rename (sheet_names.py), so the sample's sheet list is the set's own.
SHEET_NAMES = {
    6: "T24-301 Energy Compliance - Plan 3", 7: "T24-302 Energy Compliance - Plan 3", 8: "T24-303 Energy Compliance - Plan 3",
    10: "A3-100 Perspectives", 11: "A3-101 Floor Plans & Finish Plans", 12: "A3-111 Mechanical, Plumbing & Electrical Plans",
    13: "A3-121 Roof Plans & Reflected Ceiling Plans - California Ranch",
    14: "A3-122 Roof Plans & Reflected Ceiling Plans - Agrarian",
    15: "A3-123 Roof Plans & Reflected Ceiling Plans - Craftsman",
    16: "A3-124 Roof Plans & Reflected Ceiling Plans - Spanish Colonial",
    17: "A3-201 Exterior Elevations & Building Sections - California Ranch",
    18: "A3-202 Exterior Elevations & Building Sections - Agrarian",
    19: "A3-203 Exterior Elevations & Building Sections - Craftsman",
    20: "A3-204 Exterior Elevations & Building Sections - Spanish Colonial",
    28: "S3-201 Foundation & Framing Plan - California Ranch", 29: "S3-202 Foundation & Framing Plan - Agrarian",
    30: "S3-203 Foundation & Framing Plan - Craftsman", 31: "S3-204 Foundation & Framing Plan - Spanish Colonial",
}


def sheet_key(page: int) -> str:
    """The canvas / plan index key of a page of the set (plan_index.sheet_key)."""
    return SAMPLE_PDF if page == 1 else f"{SAMPLE_PDF}#{page}"


def _uid(prefix: str, n: int) -> str:
    """Deterministic id — a fresh demo rebuild must produce stable ids so a
    re-entered tour doesn't accumulate orphaned pins/labels."""
    return f"{prefix}-{n:06d}"


# ── the built-in flooring takeoff: the finish plan (A3-101, view 1 "GROUND FLOOR FINISH PLAN") ──────────────────────────
# Each room: its name on the plan, its floor inside the walls' faces in PDF points (top-left origin, read off the drawn
# walls), and its finish as the FINISH SCHEDULE on the same sheet says: LIVING (the open kitchen, living and hall) and the
# two closets LVT, the bath CT, both bedrooms and their walk-in closets CPT. The utility room has no finish scheduled.
_ROOMS = [
    ("KITCHEN / LIVING",   (357, 125, 591, 574), "LVT-1"),
    ("HALL",               (591, 328, 773, 390), "LVT-1"),
    ("CL (laundry)",       (599, 279, 701, 323), "LVT-1"),
    ("CL",                 (597, 395, 693, 435), "LVT-1"),
    ("BATH",               (599, 125, 701, 274), "CT-1"),
    ("BEDROOM 2",          (707, 125, 896, 323), "CPT-1"),
    ("W.I.C. (bedroom 2)", (778, 328, 896, 390), "CPT-1"),
    ("BEDROOM 1",          (699, 395, 896, 574), "CPT-1"),
    ("W.I.C. (bedroom 1)", (597, 440, 693, 525), "CPT-1"),
]

# finish_tag → (flooring_type, outline hex, fill hex, hatch)
# CPT-1/LVT-1/SV-1/CT-1 are area (SF) finishes drawn as rooms; RB-1 is a linear
# (LF) base run; TR-1 is a count (EA) of transition strips — so the tour's
# Area / Linear / Count step has a real example of each on the plan.
_COND_STYLE = {
    "CPT-1": ("carpet",      "#3f5c7a", "#3f5c7a", "grid"),
    "LVT-1": ("lvt",         "#c96442", "#c96442", "plank"),
    "SV-1":  ("sheet_vinyl", "#5f8f6a", "#5f8f6a", "solid"),
    "CT-1":  ("ceramic",     "#b08d57", "#b08d57", "hexagon"),
    "RB-1":  ("base",        "#5b4636", "#5b4636", "solid"),
    "TR-1":  ("transition",  "#7a3ea3", "#7a3ea3", "solid"),
}


# ── supporting-materials build-ups (dollar-free; generic descriptors, no
# supplier/competitor names per the shipped-terminology rule) ────────────────
# rows: (item, role, unit, basis, spec)
_BUILDUPS: dict[str, list[tuple[str, str, str, str, str]]] = {
    "carpet": [
        ("Carpet — install labor",       "labor",   "sf",  "area_sf",      "stretch-in"),
        ("Broadloom Carpet — field",     "finish",  "sf",  "area_sf",      "12ft roll · residential"),
        ("Carpet Cushion",               "prep",    "sf",  "area_sf",      "7/16in · 8lb"),
        ("Tack Strip",                   "sundry",  "lf",  "perimeter_lf", ""),
    ],
    "carpet_tile": [
        ("Carpet Tile — install labor", "labor",   "sf",  "area_sf",      ""),
        ("Modular Carpet Tile — field", "finish",  "sf",  "area_sf",      "24x24 · loop · quarter-turn"),
        ("Releasable Pressure Adhesive", "adhesive","gal", "area_sf",      ""),
        ("Substrate prep / skim",        "prep",    "sf",  "area_sf",      ""),
        ("Vinyl Cove Base 4in",          "base",    "lf",  "perimeter_lf", "coved · 4in"),
        ("Base adhesive",                "sundry",  "tube","perimeter_lf", ""),
    ],
    "lvt": [
        ("LVT — install labor",          "labor",   "sf",  "area_sf",      ""),
        ("Luxury Vinyl Plank — field",   "finish",  "sf",  "area_sf",      "7x48 · plank · dryback"),
        ("Pressure-Sensitive Adhesive",  "adhesive","gal", "area_sf",      ""),
        ("Acoustic Underlayment",        "prep",    "sf",  "area_sf",      ""),
        ("Substrate prep / skim",        "prep",    "sf",  "area_sf",      ""),
        ("Vinyl Cove Base 4in",          "base",    "lf",  "perimeter_lf", "straight · 4in"),
        ("Base adhesive",                "sundry",  "tube","perimeter_lf", ""),
    ],
    "sheet_vinyl": [
        ("Sheet Vinyl — install labor",  "labor",   "sf",  "area_sf",      "heat-weld seams"),
        ("Sheet Vinyl — field",          "finish",  "sf",  "area_sf",      "6ft roll · homogeneous"),
        ("Epoxy Adhesive",               "adhesive","gal", "area_sf",      ""),
        ("Weld Rod",                     "sundry",  "lf",  "area_sf",      "color-match"),
        ("Flash-cove former + cap",      "base",    "lf",  "perimeter_lf", "integral flash cove · 6in"),
        ("Substrate prep / skim",        "prep",    "sf",  "area_sf",      ""),
    ],
    "ceramic": [
        ("Ceramic Tile — install labor", "labor",   "sf",  "area_sf",      "thin-set · floor"),
        ("Porcelain Floor Tile — field", "finish",  "sf",  "area_sf",      "12x24 · matte · rectified"),
        ("Modified Thin-Set Mortar",     "mortar",  "bag", "area_sf",      ""),
        ("Sanded Grout",                 "grout",   "bag", "area_sf",      "charcoal · 3/16in joint"),
        ("Crack-Isolation Membrane",     "prep",    "sf",  "area_sf",      ""),
        ("Tile Cove Base 6in",           "base",    "lf",  "perimeter_lf", "bullnose · 6in"),
    ],
    "base": [
        ("Resilient Base — install labor", "labor",   "lf",   "perimeter_lf", ""),
        ("Rubber Cove Base 4in",           "finish",  "lf",   "perimeter_lf", "coved · 4in · charcoal"),
        ("Base adhesive",                  "adhesive","tube", "perimeter_lf", ""),
    ],
    "transition": [
        ("Transition Strip — install labor", "labor",  "ea", "count", ""),
        ("Aluminum Transition Strip",        "finish", "ea", "count", "carpet-to-tile · satin"),
    ],
}

# role → (group name, select mode). Order defines the panel's category order.
_GROUP_OF = {
    "labor":    ("Labor",           "all"),
    "finish":   ("Floor Covering",  "all"),
    "adhesive": ("Adhesive",        "one"),
    "mortar":   ("Setting Bed",     "one"),
    "grout":    ("Grout",           "one"),
    "prep":     ("Prep",            "all"),
    "base":     ("Base",            "one"),
    "sundry":   ("Sundries",        "all"),
}
_GROUP_ORDER = ["Labor", "Floor Covering", "Adhesive", "Setting Bed", "Grout", "Prep", "Base", "Sundries"]


def _build_condition(idx: int, tag: str) -> dict[str, Any]:
    ftype, outline, fill, hatch = _COND_STYLE[tag]
    rows = _BUILDUPS[ftype]
    buildup: list[dict[str, Any]] = []
    for j, (item, role, unit, basis, spec) in enumerate(rows):
        buildup.append({
            "key": _uid(f"bld{idx}", j), "item": item, "role": role, "unit": unit,
            "basis": basis, "coverage": None, "seam_factor": None, "surface_labor": "",
            "sundry": role == "sundry", "waste_pct": 0.0, "src": "recipe", "spec": spec,
        })
    # group the rows into named supporting-materials categories
    groups: dict[str, dict[str, Any]] = {}
    for row, comp in zip(rows, buildup):
        gname, mode = _GROUP_OF[row[1]]
        g = groups.setdefault(gname, {"id": None, "name": gname, "select": mode,
                                      "item_ids": [], "selected": None, "spec_kind": None})
        g["item_ids"].append(comp["key"])
        if g["selected"] is None:
            g["selected"] = comp["key"]
    material_groups = []
    for gi, gname in enumerate(g for g in _GROUP_ORDER if g in groups):
        g = groups[gname]
        g["id"] = _uid(f"smg{idx}", gi)
        material_groups.append(g)
    return {
        "id": _uid("cnd", idx), "finish_tag": tag, "flooring_type": ftype,
        "color": outline, "fill": fill, "hatch": hatch, "multiplier": 1, "substrate": "",
        "buildup": buildup, "material_groups": material_groups,
    }


def _norm_path(pts) -> list[list[float]]:
    """PDF points → verts_norm (page-normalised)."""
    return [[round(x / PAGE_W, 6), round(y / PAGE_H, 6)] for (x, y) in pts]


def _rect_pts(r) -> list[tuple[float, float]]:
    x0, y0, x1, y1 = r
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _path_len_ft(pts) -> float:
    return sum(((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5 for (ax, ay), (bx, by) in zip(pts, pts[1:])) * _UPP


# The built-in takeoff's base (RB-1, LF) along the LVT rooms' walls, and its transitions (TR-1, EA) at the three doors
# where the finish changes: the bath (LVT to CT) and the two bedrooms (LVT to CPT). PDF points on A3-101.
_BASE_RUNS = [
    [(357, 125), (357, 574), (591, 574)],        # living: the west and south walls
    [(599, 390), (773, 390)],                    # the hall's south wall
]
_COUNT_PTS = [(675, 276), (737, 325), (730, 392)]


def _build_shapes(conditions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cond_by_tag = {c["finish_tag"]: c for c in conditions}
    sid = sheet_key(FLOOR_PAGE)
    shapes: list[dict[str, Any]] = []

    def add(tag, role, pts, computed):
        shapes.append({"id": _uid("shp", len(shapes)), "sheet_id": sid, "condition_id": cond_by_tag[tag]["id"],
                       "measure_role": role, "verts_norm": _norm_path(pts), "computed": computed})
    for (_name, (x0, y0, x1, y1), tag) in _ROOMS:          # one floor_area (SF) per room
        w, h = (x1 - x0) * _UPP, (y1 - y0) * _UPP
        add(tag, "floor_area", _rect_pts((x0, y0, x1, y1)), {"area_sf": round(w * h, 2), "perimeter_lf": round(2 * (w + h), 2)})
    for pts in _BASE_RUNS:
        add("RB-1", "linear", pts, {"perimeter_lf": round(_path_len_ft(pts), 2), "area_sf": 0})
    for pt in _COUNT_PTS:
        add("TR-1", "count", [pt], {"count": 1})
    return shapes


# ── the sample from the company's own conditions ────────────────────────────────────────────────────────────────────
# e2e round 3 (P0-2): each trade gets the sheet whose drawing suits it, and every condition is drawn in its own place on
# it, so each carries its own geometry and quantity. On the real set: roofing on the roof plan (A3-121, view 4: the roof
# outline, its eaves, the four attic vents), electrical on the electrical plan (A3-111, view 1: the floor, the walls, the
# receptacles at their drawn labels), any other trade on the floor plan (A3-101, view 1: the rooms, the walls, the doors).
_PER_TRADE = 3                                        # conditions per trade on the sample
# A closed area is stored with the canvas's plan-area role: the canvas's Area tool mints `floor_area` for every trade
# (lib/measurePolicy.js TOOL_ROLE), the platform's one closed-area role, a roof's as a floor's. Runs and counts carry
# their own roles.
_ROLE = {"area": "floor_area", "volume": "floor_area", "linear": "linear", "count": "count"}
_BASIS = {"area": "area_sf", "volume": "volume_cy", "linear": "perimeter_lf", "count": "count"}

_FLOOR_INSIDE = (357, 125, 896, 574)                 # the exterior walls' inside faces, A3-101 view 1
_FLOOR = {
    "page": FLOOR_PAGE, "kind": "plain",
    "areas": [_rect_pts(_FLOOR_INSIDE), _rect_pts(_ROOMS[0][1]), _rect_pts(_ROOMS[7][1])],   # the floor, living, bedroom 1
    "runs": [
        _rect_pts(_FLOOR_INSIDE) + [(357, 125)],                         # the exterior walls, all the way round
        [(595, 125), (595, 326), (704, 326), (704, 125)],                # the bath and laundry walls
        [(595, 574), (595, 392), (896, 392)],                            # the bedroom wing's walls
    ],
    "counts": [
        [(351, 336), (675, 276), (737, 325), (837, 390), (730, 392), (615, 393), (696, 482), (645, 580)],   # the 8 doors
        [((x0 + x1) / 2, (y0 + y1) / 2) for (_n, (x0, y0, x1, y1), _t) in _ROOMS],                         # one per room
        [(363, 131), (890, 131), (890, 568), (363, 568), (585, 131), (585, 568)],                           # in corners
    ],
}
# A3-111 view 1 is the same floor plan drawn 844.9 pt right and 70.1 pt down (the outside walls' outer edge: 345.1, 113.3
# on A3-101, 1190.0, 183.4 on A3-111); its receptacles are counted at their drawn labels.
_DX, _DY = 844.9, 70.1


def _shift(pts):
    return [(round(x + _DX, 1), round(y + _DY, 1)) for (x, y) in pts]


_ELEC = {
    "page": ELEC_PAGE, "kind": "electrical",
    "areas": [_shift(a) for a in _FLOOR["areas"]],
    "runs": [_shift(r) for r in _FLOOR["runs"]],
    "counts": [
        [(1417, 359), (1643, 426), (1483, 530), (1221, 308), (1599, 429), (1459, 418), (1417, 552), (1318, 626),
         (1221, 552), (1634, 485), (1723, 557), (1564, 577), (1648, 626), (1571, 295), (1654, 214), (1723, 294)],  # AFI
        [(1460, 334), (1224, 214), (1278, 214), (1405, 214), (1417, 245), (1417, 321)],                          # GFI
        [(1463, 372), (1417, 268), (1417, 294)],                                                                 # 240V, MW
    ],
}
# A3-121 view 4 "ROOF PLAN - CALIFORNIA RANCH": the roof's outer edge (the main roof and the porch roof), read off its
# drawn roof panels, and the four O'Hagin attic vents its venting table counts (2 lower, 2 upper).
_ROOF_OUTLINE = [(659, 151), (1348, 151), (1348, 653), (756, 653), (756, 501), (659, 501)]
_ROOF = {
    "page": ROOF_PAGE, "kind": "roof",
    "areas": [_ROOF_OUTLINE, _rect_pts((756, 151, 1348, 653)), _rect_pts((659, 151, 773, 501))],
    "runs": [
        _ROOF_OUTLINE + [(659, 151)],                                    # the roof edge, all the way round
        [(756, 653), (1348, 653)],                                       # the south eave
        [(659, 501), (756, 501), (756, 653)],                            # the porch roof's edge
    ],
    "counts": [
        [(808, 616), (1011, 194), (1108, 598), (1295, 194)],             # the attic vents
        [(659, 151), (1348, 151), (1348, 653), (756, 653)],              # downspouts, at the corners
        [(1011, 402), (1196, 402)],                                      # in the two solar-ready zones
    ],
}
_LAYOUT = {"roofing": _ROOF, "electrical": _ELEC}


def _sheet_for(trade: str) -> dict:
    """The sheet a trade's conditions are drawn on: {page, file, kind, areas, runs, counts}."""
    base = _LAYOUT.get(trade, _FLOOR)
    return {**base, "file": sheet_key(base["page"])}


def _trade_id(name) -> str:
    import trade_catalog
    known = trade_catalog.find(name)
    return known.id if known is not None else str(name or "").strip().lower()


def _pick(entries: list[dict]) -> list[dict]:
    """Up to _PER_TRADE of a trade's conditions, one of each measure kind first (an area, a run, a count), in the
    library's order; then the rest."""
    first, rest, seen = [], [], set()
    for entry in entries:
        kind = entry.get("measure_kind") or "area"
        (rest if kind in seen else first).append(entry)
        seen.add(kind)
    return (first + rest)[:_PER_TRADE]


def _real_price(item: dict | None) -> bool:
    """A cost item with a price the sample may show: a number above zero that is not a placeholder ($1, $999 … — the
    numbers an import flags as placeholders, costbook_review.PLACEHOLDER_NUMBERS) and not marked as needing a price."""
    from costbook_review import PLACEHOLDER_NUMBERS
    if not item or item.get("needs_price"):
        return False
    try:
        cost = float(item.get("unit_cost"))
    except (TypeError, ValueError):
        return False
    return cost > 0 and round(cost, 6) not in PLACEHOLDER_NUMBERS


def _priced(entry: dict, items: dict, assemblies: dict) -> bool:
    """Does this library condition price with real prices only — every build-up row it brings (its item and that item's
    labor twin, its assembly's components, its saved rows) names a cost item with a real price? e2e round 3 (P0-2): the
    sample priced a roof drain at the company's $1 placeholder and opened "Not priced"."""
    import condition_library
    if condition_library.price_status(entry, items, assemblies) not in ("priced", "sample"):
        return False
    rows, _aid, _name = _rows_for(entry, entry.get("measure_kind") or "area", items, assemblies, 0)
    return bool(rows) and all(_real_price(items.get(r.get("cost_item_ref") or "")) for r in rows)


def _named(entry: dict) -> str:
    """"R-130 Fictional roof drain assembly": the tag, then the name (a name that already starts with its tag once)."""
    tag, name = str(entry.get("tag") or "").strip(), str(entry.get("name") or "").strip()
    return name if tag and name.lower().startswith(tag.lower()) else " ".join(x for x in (tag, name) if x)


def sample_plan() -> dict:
    """What the sample is built from, for the company's trades: {available, trades, missing, unpriced, entries,
    flooring_builtin, message}. `missing` names the picked trades with no condition in the library (no faithful sample for
    them); `unpriced` the conditions left out because their cost items have no real price (a sample never shows a
    placeholder or a "needs a price" line — another condition of the trade takes its place, or the trade is left out)."""
    import condition_library
    import costbook
    import company_library
    import trade_catalog
    trades = costbook.company_trade_ids()
    try:
        items = costbook.load_for_pricing().get("items") or {}
    except Exception:  # noqa: BLE001 - an unreadable cost library prices nothing
        items = {}
    try:
        assemblies = {t["id"]: t for t in company_library.list_templates("assembly") if t.get("id")}
    except Exception:  # noqa: BLE001
        assemblies = {}
    by_trade: dict[str, list[dict]] = {}
    priced: dict[str, list[dict]] = {}
    unpriced: list[dict] = []
    for entry in condition_library.list_entries():
        trade = _trade_id(entry.get("trade"))
        if trade not in trades:
            continue
        by_trade.setdefault(trade, []).append(entry)
        if _priced(entry, items, assemblies):
            priced.setdefault(trade, []).append(entry)
        else:
            unpriced.append(entry)
    entries = [e for t in trades for e in _pick(priced.get(t, []))]
    flooring_builtin = "flooring" in trades and not by_trade.get("flooring")
    missing = [t for t in trades if not by_trade.get(t) and not (t == "flooring" and flooring_builtin)]
    no_price = [t for t in trades if by_trade.get(t) and not priced.get(t)]
    label = trade_catalog.label_for
    available = bool(entries) or flooring_builtin
    left_out = [_named(e) for e in unpriced]
    shown = ", ".join(left_out[:4]) + (f" and {len(left_out) - 4} more" if len(left_out) > 4 else "")
    if not trades:
        message = "Pick the trades you bid first: the sample project is built from your own trades and conditions."
    elif not available:
        message = (f"No sample yet for {_words([label(t) for t in trades])}: the sample is built from your own conditions "
                   "(Library › Conditions), priced from your cost library, and "
                   + (f"none of yours has a real price yet ({shown}). Price their items in Library › Cost items" if left_out
                      else "there are none for your trades yet. Upload plans for a real bid, or add conditions")
                   + " and open the sample again.")
    else:
        built = [t for t in trades if priced.get(t)]
        parts = [f"Built from your {_words([label(t) for t in built])} conditions and priced from your cost library."
                 if built else "The built-in flooring sample (unpriced)."]
        if missing:
            parts.append(f"{_words([label(t) for t in missing])} {'has' if len(missing) == 1 else 'have'} no conditions "
                         "in your library yet, so it is not in the sample.")
        if no_price:
            parts.append(f"{_words([label(t) for t in no_price])} {'has' if len(no_price) == 1 else 'have'} no condition "
                         "with a real price yet, so it is not in the sample.")
        if left_out:
            parts.append(f"Left out until their items have a real price: {shown}.")
        message = " ".join(parts)
    return {"available": available, "trades": [label(t) for t in trades], "missing": [label(t) for t in missing],
            "unpriced": left_out, "entries": entries, "flooring_builtin": flooring_builtin, "message": message}


def _words(names: list[str]) -> str:
    names = [n for n in names if n]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""


def _rows_for(entry: dict, kind: str, items: dict, assemblies: dict, idx: int) -> tuple[list[dict], str, str]:
    """A library condition's build-up rows, priced as the canvas's "add from my conditions" prices them
    (frontend lib/conditionLibrary.js libraryAddition): its saved rows, its assembly's, or its price-list item at one
    unit per measured unit (with the item's waste) plus that item's labor twin. Returns (rows, assembly_id, name)."""
    import condition_library
    pricing = entry.get("pricing") or {}
    p_kind = pricing.get("kind") or "none"
    basis = _BASIS.get(kind, "area_sf")
    rows, assembly_id, assembly_name = [], "", ""
    if pricing.get("rows"):
        rows = [dict(r) for r in pricing["rows"]]
        assembly_id = (f"list:{pricing['item_id']}" if p_kind == "list" else pricing.get("assembly_id") or f"library:{entry['id']}")
        assembly_name = pricing.get("assembly_name") or entry.get("name") or entry.get("tag")
    elif p_kind == "list" and pricing.get("item_id") in items:
        item = items[pricing["item_id"]]
        labor = items.get(pricing.get("labor_item_id") or "") or condition_library.labor_twin(item, list(items.values()))
        waste = pricing.get("waste_pct")
        waste = float(waste) if waste is not None else (float(item.get("suggested_waste") or 0) / 100)

        def row(x, role):
            return {"item": x.get("name"), "role": role, "unit": x.get("unit") or "ea", "basis": basis,
                    "cost_item_ref": x["id"], "cost_category": x.get("category") or ("labor" if role == "labor" else "material"),
                    "waste_pct": 0 if role == "labor" else waste}
        rows = [row(item, "labor")] if item.get("category") == "labor" else [row(item, "finish")] + ([row(labor, "labor")] if labor else [])
        assembly_id = f"list:{item['id']}"
        assembly_name = f"{item.get('code')} {item.get('name')}" if item.get("code") else item.get("name")
    elif p_kind == "assembly" and pricing.get("assembly_id") in assemblies:
        template = assemblies[pricing["assembly_id"]]
        rows = [dict(c) for c in template.get("components") or []]
        assembly_id, assembly_name = template["id"], template.get("name") or ""
    out = []
    for j, r in enumerate(rows):
        for name in ("basis_qty", "basis_from", "formula_inputs"):
            r.pop(name, None)
        out.append({**r, "key": _uid(f"bld{idx}", j),
                    "origin": {"method": "company_assembly_v1", "assembly_id": assembly_id, "reviewed": True}})
    return out, assembly_id, assembly_name


def _library_condition(entry: dict, idx: int, items: dict, assemblies: dict) -> dict:
    kind = entry.get("measure_kind") or "area"
    flooring = _trade_id(entry.get("trade")) == "flooring"
    look = entry.get("look") or {}
    import condition_library
    base_look = condition_library.default_look(idx, "linear" if kind == "linear" else "count" if kind == "count" else "area")
    rows, assembly_id, assembly_name = _rows_for(entry, kind, items, assemblies, idx)
    params = {k: float(v) for k, v in (entry.get("params") or {}).items() if isinstance(v, (int, float)) and v >= 0}
    cond = {
        "id": _uid("cnd", idx), "finish_tag": entry.get("tag") or f"S-{idx + 1}", "label": entry.get("name") or "",
        "trade": "" if flooring else entry.get("trade"), "measure_kind": kind,
        "color": look.get("color") or base_look["color"], "fill": look.get("fill") or base_look["fill"],
        "hatch": look.get("hatch") or base_look["hatch"], "multiplier": 1, "params": params,
        "buildup": rows, "library_id": entry.get("id"), "created_via": "library",
    }
    if assembly_id:
        cond.update(assembly_id=assembly_id, assembly_name=assembly_name)
    if flooring:
        cond["flooring_type"] = entry.get("flooring_type") or "other"
    else:
        cond.update(flooring_type="unknown", labor_class="", roll_setup=None, tile_setup=None)
    if float(entry.get("pitch_rise") or 0) > 0:
        cond["pitch_rise"] = float(entry["pitch_rise"])
    return cond


def _poly_area_perim(pts) -> tuple[float, float]:
    """(area SF, perimeter LF) of a closed polygon in PDF points at the sheets' 1/4" = 1'-0"."""
    ring = list(pts) + [pts[0]]
    twice = sum(ax * by - bx * ay for (ax, ay), (bx, by) in zip(ring, ring[1:]))
    return abs(twice) / 2 * _UPP ** 2, _path_len_ft(ring)


def _library_shapes(cond: dict, sheet: dict, slot: int, n0: int) -> list[dict]:
    """The sample's drawing of one condition: its measure kind's `slot`-th place on its trade's sheet — its own
    geometry, so every condition carries its own quantity."""
    kind = cond.get("measure_kind") or "area"
    role = _ROLE.get(kind, "floor_area")
    shapes = []
    if role == "floor_area":
        # a roof's covering, its underlayment, its insulation all cover the whole roof (e2e round 4)
        places = sheet["areas"][:1] if sheet.get("kind") == "roof" else [sheet["areas"][slot % len(sheet["areas"])]]
        for pts in places:
            area, perim = _poly_area_perim(pts)
            shapes.append({"measure_role": role, "verts_norm": _norm_path(pts),
                           "computed": {"area_sf": round(area, 2), "perimeter_lf": round(perim, 2)}})
    elif role == "linear":
        pts = sheet["runs"][slot % len(sheet["runs"])]
        shapes.append({"measure_role": role, "verts_norm": _norm_path(pts),
                       "computed": {"perimeter_lf": round(_path_len_ft(pts), 2), "area_sf": 0}})
    else:
        for pt in sheet["counts"][slot % len(sheet["counts"])]:
            shapes.append({"measure_role": role, "verts_norm": _norm_path([pt]), "computed": {"count": 1}})
    return [{"id": _uid("shp", n0 + i), "sheet_id": sheet["file"], "condition_id": cond["id"], **s}
            for i, s in enumerate(shapes)]


def _remove_demo() -> None:
    proj_dir = store.PROJECTS_DIR / DEMO_ID
    from collab.config import enabled

    if enabled():
        from collab.projection import project_record
        from collab.team_gate import team
        purge_project = team("store").purge_project

        previous = project_record(DEMO_ID)
        if previous:
            if not previous.get("is_demo"):
                raise RuntimeError("the demo project id belongs to a real project")
            purge_project(DEMO_ID)
    elif proj_dir.exists():
        previous = store.get_project(DEMO_ID) or {}
        if previous and not previous.get("is_demo"):
            raise RuntimeError("the demo project id belongs to a real project")
    if proj_dir.exists():
        shutil.rmtree(proj_dir)


def sample_matches_company(record: dict | None) -> bool:
    """Is this sample project one of the company's current trades'? A sample built before the company changed its trades
    (or the old flooring-only sample) is not shown to a company that does not bid them."""
    import costbook
    trades = set(costbook.company_trade_ids())
    built = (record or {}).get("sample_trades")
    if built is None:   # the built-in flooring sample, from before samples followed the company's trades
        built = ["flooring"]
    return bool(set(built) & trades)


def build_demo(plan: dict | None = None) -> str | None:
    """(Re)build the sample project from scratch for the company's trades. Returns the project id, or None when there is
    nothing to build it from (sample_plan()["message"] says why); any older sample is removed either way."""
    plan = plan or sample_plan()
    _remove_demo()
    if not plan["available"]:
        return None
    import costbook
    import company_library
    flooring = plan["flooring_builtin"] and not plan["entries"]
    proj_dir = store.PROJECTS_DIR / DEMO_ID
    source_dir = proj_dir / "source"
    canvas_dir = proj_dir / "takeoff_canvas"
    source_dir.mkdir(parents=True, exist_ok=True)
    (proj_dir / "versions").mkdir(parents=True, exist_ok=True)
    canvas_dir.mkdir(parents=True, exist_ok=True)

    # one sheet per trade, in the order of the company's trades (the lead trade's sheet first)
    if flooring:
        sheets = [{"file": sheet_key(FLOOR_PAGE)}]
    else:
        sheets, by_trade = [], {}
        for entry in plan["entries"]:
            trade = _trade_id(entry.get("trade"))
            if trade not in by_trade:
                by_trade[trade] = _sheet_for(trade)
                if by_trade[trade]["file"] not in [s["file"] for s in sheets]:
                    sheets.append(by_trade[trade])
    pdf = SAMPLE_DIR / SAMPLE_PDF
    shutil.copyfile(pdf, source_dir / SAMPLE_PDF)
    data = pdf.read_bytes()
    source_files = [{"name": SAMPLE_PDF, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "kind": "plan",
                     "pages": 40}]
    from datetime import date, timedelta
    import main
    record = {
        "id": DEMO_ID,
        "name": "SAMPLE — Porterville ADU Plan 3",
        "gc": "Northgate Builders (sample)",
        "gc_attn": "Jordan Sample (fictional)",
        "gc_email": "estimating@northgate.example.invalid",
        "address": "Porterville, CA (a pre-approved plan, no site)",
        "market": "Porterville, CA",
        # the proposal header prints in full (a finished job): who designed it, the plans' date (the set's own)
        "architect": "RRM Design Group (for the City of Porterville)",
        "building_owner": "Sample owner (fictional)",
        "plan_date": "2024-02-09",
        "bid_due_date": (date.today() + timedelta(days=14)).isoformat(),
        "status": "in_review",
        "created_at": store._now(),
        "updated_at": store._now(),
        "source_files": source_files,
        "takeoff_files": [],
        "latest_version": None,
        "modules": {"estimator_guide": {"state": "empty"}},
        "ai_settings": {"parser": False, "rfi": True, "risk": True},
        "is_demo": True,
        "sample_source": {"title": "Porterville ADU Prototypes, Plan 3 (2 bedroom, 806 SF), public set 02/09/24",
                          "by": "City of Porterville (pre-approved ADU program); drawn by RRM Design Group",
                          "license": "Public domain, as every sheet says",
                          "url": SOURCE_URL},
        "sample_trades": ["flooring"] if flooring else sorted({_trade_id(e.get("trade")) for e in plan["entries"]}),
        **({} if flooring else main._company_packages()),
    }
    # the canvas opens on the first trade's work package (General has none of the sample's conditions)
    import trade_catalog
    lead = trade_catalog.find(plan["entries"][0].get("trade")) if plan["entries"] else None
    names = {lead.id, lead.trade, lead.package} if lead else set()
    first = next((p["id"] for p in record.get("work_packages") or [] if names & {p.get("trade"), p.get("id")}), None)
    if first:
        record["active_work_package_id"] = first
    from collab.config import enabled
    if enabled():
        from collab.team_gate import team
        write_project = team("store").write_project

        write_project(DEMO_ID, record, new=True)
    else:
        store._write(DEMO_ID, record)

    if flooring:
        # only what this house's finish plan uses: no sheet vinyl is scheduled on A3-101
        used = {t for (_n, _r, t) in _ROOMS} | {"RB-1", "TR-1"}
        conditions = [_build_condition(i, tag) for i, tag in enumerate(t for t in _COND_STYLE if t in used)]
        shapes = _build_shapes(conditions)
    else:
        book = costbook.load_for_pricing()
        items = book.get("items") or {}
        assemblies = {t["id"]: t for t in company_library.list_templates("assembly") if t.get("id")}
        conditions, shapes, slots = [], [], {}
        for i, entry in enumerate(plan["entries"]):
            cond = _library_condition(entry, i, items, assemblies)
            key = (_trade_id(entry.get("trade")), cond["measure_kind"] if cond["measure_kind"] != "volume" else "area")
            slot = slots.get(key, 0)
            slots[key] = slot + 1
            conditions.append(cond)
            shapes += _library_shapes(cond, by_trade[key[0]], slot, len(shapes))
        from project_scope import assign_condition_packages
        assign_condition_packages(record, conditions)
    annotations = {
        "units": "imperial",
        "sheets": [{"sheet_id": s["file"], "units_per_px": _UPP_STORED} for s in sheets],
        "conditions": conditions,
        "shapes": shapes,
        "markups": [],
        "palette": [c["id"] for c in conditions],
        "sheet_group": [],
        "last_group": [],
        "sheet_tabs": [s["file"] for s in sheets],
        "sheet_names": {sheet_key(page): name for page, name in SHEET_NAMES.items()},
        "sheet_levels": {},
        "schema": "spline.takeoff_canvas.v1",
        "project_id": DEMO_ID,
    }
    if enabled():
        main._write_annotations(DEMO_ID, annotations)
    else:
        (canvas_dir / "annotations.json").write_text(json.dumps(annotations))
    # the set opens indexed: the Plan Indexer's result it ships with, stored where the app's readers look
    # (plan_indexer_client._sample_job; nothing is sent, nothing is billed)
    import plan_index
    import plan_reading
    with plan_reading.sample_project():
        plan_index.build(DEMO_ID)
    return DEMO_ID


SOURCE_URL = ("https://www.ci.porterville.ca.us/departments/community_development/Accessory_Dwelling.php")


def index_result() -> dict | None:
    """The Plan Indexer's result for the sample's plan set (kentucky.indexer.result.v1), as shipped."""
    import gzip
    try:
        return json.loads(gzip.decompress((SAMPLE_DIR / SAMPLE_RESULT).read_bytes()))
    except (OSError, ValueError, EOFError):
        return None


def stamp_sent() -> int:
    """After the sample's takeoff is committed: stamp each condition as sent to the estimate (the fingerprint the canvas
    stamps after a Send, canvas_fingerprint.py), so the sample opens with nothing "changed on the canvas"."""
    import main
    from canvas_fingerprint import condition_fingerprint
    from datetime import datetime, timezone
    from project_lock import project_write_lock
    with project_write_lock(DEMO_ID), main._ANN_LOCK:
        doc = main._read_annotations(DEMO_ID)
        shapes = doc.get("shapes") or []
        now = datetime.now(timezone.utc).isoformat()
        n = 0
        for c in doc.get("conditions") or []:
            if any(s.get("condition_id") == c.get("id") for s in shapes):
                c["committed_fp"] = condition_fingerprint(c, shapes)
                c["committed_at"] = now
                n += 1
        main._write_annotations(DEMO_ID, doc)
    return n


SAMPLE_REVIEWER = "Sample project (fictional estimator)"


def mark_reviewed(actor: dict) -> int:
    """After the sample's takeoff is committed: mark every priced line reviewed by the sample's fictional estimator, with
    the signature a reviewed click records (pricing.review_signature), so the sample opens as a finished job with nothing
    left to review (e2e round 3, P0-2: it opened with 12 of 12 lines unreviewed). A line without a price is never marked.
    The decision is recorded like any other (pipeline.record_and_project), so a later change reopens the line."""
    from datetime import datetime, timezone

    from bid_freeze import priced_for
    from modules.estimator_guide import pipeline
    priced = priced_for(DEMO_ID, live=True)
    keys = {l["line_key"]: l["review_sig"] for l in priced.get("lines") or []
            if l.get("line_key") and l.get("review_sig") and isinstance(l.get("extended"), (int, float))}
    if not keys:
        return 0
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    pipeline.record_and_project(DEMO_ID, {"target": "line_review", "id": "sample",
                                          "fields": {"keys": keys, "reviewed": True, "by": SAMPLE_REVIEWER, "at": at}},
                                actor=actor)
    return len(keys)


# ── the sample's recorded Assistant conversation ───────────────────────────────────────────────────────────────────────
# Onboarding research (2026-12-02): estimators judge AI on drawings they can check, a citation earns trust only when it
# lands on what it claims, and a sample must say plainly that it is one. So the sample project opens its Assistant panel
# on a short conversation RECORDED from the sample's own index and takeoff (nothing is asked of a model, nothing is
# charged): the schedules as the Plan Indexer read them on A3-101 (each answer checked against the printed sheet, tests/
# test_sample_project.py), each fact linked to its cell on the drawing, the takeoff's quantities linked to their shapes,
# and the last answer says how to get the same on your own plans. It is rebuilt with the sample, for the person who opened it.
SAMPLE_CHAT_TITLE = "Sample: what the Assistant answers from your plans"
_UNIT = {"floor_area": ("area_sf", "SF"), "linear": ("perimeter_lf", "LF"), "count": ("count", "EA")}
_FLOORING = {"LVT": "luxury vinyl tile", "CPT": "carpet", "CT": "ceramic tile"}


def _shape_box(verts: list) -> list[float] | None:
    pts = [p for p in verts or [] if isinstance(p, (list, tuple)) and len(p) == 2]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    pad = 0.006
    return [round(max(0.0, min(xs) - pad), 4), round(max(0.0, min(ys) - pad), 4),
            round(min(1.0, max(xs) + pad), 4), round(min(1.0, max(ys) + pad), 4)]


def _cite(sheet_id: str, box: list[float], row_key: str, column: str, text: str, title: str) -> dict:
    return {"project_id": DEMO_ID, "sheet_id": sheet_id, "bbox_norm": [round(float(v), 4) for v in box], "row_key": row_key,
            "column": column, "text": text, "ref": " · ".join(filter(None, [row_key, column, text])), "table_title": title,
            "section": ""}


def _row_box(row: dict) -> list[float]:
    boxes = [c["bbox"] for c in (row.get("cells") or {}).values() if isinstance(c, dict) and len(c.get("bbox") or []) == 4]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _fmt(q: float, unit: str) -> str:
    return f"{int(round(q)):,} {unit}" if unit == "EA" or q >= 100 else f"{q:,.1f} {unit}"


def _schedules(graph: dict | None) -> dict:
    """{"room-finish" | "door" | "window": table} of A3-101, as the Plan Indexer read them."""
    out = {}
    for t in (graph or {}).get("tables") or []:
        if t.get("sheet") == sheet_key(FLOOR_PAGE) and t.get("schedule_type") in ("room-finish", "door", "window"):
            out.setdefault(t["schedule_type"], t)
    return out


def _cell(row: dict, *cols: str) -> str:
    for c in cols:
        got = ((row.get("cells") or {}).get(c) or {}).get("text")
        if got:
            return str(got).strip()
    return ""


def _finish_turn(t: dict) -> tuple[str, list[dict]] | None:
    sid, title = t["sheet"], (t.get("title") or {}).get("text") or "FINISH SCHEDULE"
    by_floor: dict[str, list[str]] = {}
    cites = []
    for row in t.get("rows") or []:
        name, floor = _cell(row, "NAME"), _cell(row, "FLOOR")
        if not name or not floor:
            continue
        if name not in by_floor.setdefault(floor, []):
            by_floor[floor].append(name)
        cites.append(_cite(sid, _row_box(row), name, "FLOOR", floor, title))
    if not by_floor:
        return None
    ceilings = {_cell(r, "CEILING") for r in t.get("rows") or []} - {""}
    bases = {_cell(r, "BASE") for r in t.get("rows") or []} - {""}
    lines = [f"- **{f}** ({_FLOORING.get(f, f)}): {', '.join(rooms)}" for f, rooms in by_floor.items()]
    reply = ("*Recorded sample answer, from the Plan Indexer's read of this set. Click a room to see its row on the sheet.*"
             f"\n\nThe {title} on **A3-101** calls for:\n\n" + "\n".join(lines) +
             (f"\n\nEvery ceiling is {ceilings.pop()}." if len(ceilings) == 1 else "") +
             ("" if bases else " The BASE column is blank for every room, so no base is scheduled: ask before you carry one."))
    return reply, cites


def _openings_turn(doors: dict | None, windows: dict | None) -> tuple[str, list[dict]] | None:
    parts, cites = [], []
    for t, noun, w, h, rise in ((doors, "Door", "DOOR WIDTH", "", "DOOR HEIGHT"),
                                (windows, "Window", "SIZE WIDTH", "SIZE HEIGHT", "HEAD HEIGHT")):
        rows = [r for r in (t or {}).get("rows") or [] if _cell(r, w) and _cell(r, "NO.")]
        if not rows:
            continue
        title = (t.get("title") or {}).get("text") or f"{noun.upper()} SCHEDULE"
        tall = {_cell(r, rise) for r in rows} - {""}
        same = (f", all {tall.pop()} {'to the head' if noun == 'Window' else 'high'}" if len(tall) == 1 else "")
        groups: dict[str, list[str]] = {}
        for r in rows:
            size = _cell(r, w) + (f" × {_cell(r, h)}" if h and _cell(r, h) else "")
            groups.setdefault(size, []).append(f"{noun} {_cell(r, 'NO.')}")
            cites.append(_cite(t["sheet"], _row_box(r), f"{noun} {_cell(r, 'NO.')}", w, size, title))
        lines = [f"- {size}{' wide' if noun == 'Door' else ''}: {', '.join(names)}"
                 for size, names in sorted(groups.items(), key=lambda kv: -len(kv[1]))]
        parts.append(f"The {title} on **A3-101** lists **{len(rows)} {noun.lower()}s**{same}:\n\n" + "\n".join(lines))
    if not parts:
        return None
    return ("*Recorded sample answer, from the Plan Indexer's read of this set. Click a door or window to see its row.*\n\n"
            + "\n\n".join(parts)), cites


def sample_chat_turns(annotations: dict, first_set_usd: str = "", shas: dict | None = None,
                      graph: dict | None = None) -> list[dict]:
    """The recorded turns, from the sample as it was built: the schedules of A3-101 as its index holds them (``graph``,
    the Plan Indexer's sheet graph) and the takeoff (each condition's quantity, summed from its own shapes). ``shas``: each
    source file's sha256, so opening a citation checks it against the drawing it was read from."""
    tables = _schedules(graph)
    finish = _finish_turn(tables["room-finish"]) if "room-finish" in tables else None
    openings = _openings_turn(tables.get("door"), tables.get("window"))

    by_cond: dict[str, dict] = {}
    for sh in annotations.get("shapes") or []:
        role = sh.get("measure_role")
        if role not in _UNIT or not sh.get("condition_id"):
            continue
        key, unit = _UNIT[role]
        got = by_cond.setdefault(sh["condition_id"], {"q": 0.0, "unit": unit, "first": sh})
        got["q"] += float((sh.get("computed") or {}).get(key) or 0)
    qty_cites, qty_lines = [], []
    for cond in annotations.get("conditions") or []:
        got = by_cond.get(cond.get("id"))
        box = _shape_box((got or {}).get("first", {}).get("verts_norm"))
        if not got or not box or got["q"] <= 0:
            continue
        name = cond.get("label") or cond.get("finish_tag") or "Condition"
        amount = _fmt(got["q"], got["unit"])
        if len(qty_lines) < 9:
            qty_cites.append(_cite(got["first"]["sheet_id"], box, name, "Quantity", amount, "Takeoff"))
            qty_lines.append(f"- **{name}**: {amount}")
    reply3 = ("*Recorded sample answer, from this sample's takeoff, measured on the sheets at their printed 1/4\" = 1'-0\". "
              "Click a name to see it on the plan.*\n\n" + "\n".join(qty_lines) +
              "\n\nEvery number links to the shapes it came from, so you can check it before it goes in a bid.\n\n"
              "**Try it on your own plans:** upload a plan set, and once the Plan Indexer has read it, ask the Assistant anything "
              "about the job, like door hardware, finish schedules, spec sections or quantities, with the sheet it came from.")
    if str(first_set_usd).endswith(" pages"):
        reply3 += f" Your first {first_set_usd} are free once a card is on file."
    elif first_set_usd:
        reply3 += f" Your first plan set is on us, up to {first_set_usd}, once a card is on file."
    now = __import__("time").time()

    def turn(n, ask, reply, tool, label, cites):
        for c in cites:
            src = c["sheet_id"].split("#", 1)[0]
            if (shas or {}).get(src):
                c["source_sha256"] = shas[src]
        return {"id": f"sample-{n}", "at": now + n, "ask": ask, "reply": reply,
                "steps": [{"tool": tool, "label": label, "state": "ok", "summary": f"{len(cites)} places on the plans",
                           "link": {"kind": "citations", "project_id": DEMO_ID, "citations": cites, "partial": False}}]}

    out = []
    if finish:
        out.append(turn(len(out) + 1, "What floor finishes does the finish schedule call for?", finish[0], "find_schedule",
                        "Read the finish schedule on A3-101", finish[1]))
    if openings:
        out.append(turn(len(out) + 1, "How many doors and windows are there, and what sizes?", openings[0], "find_schedule",
                        "Read the door and window schedules on A3-101", openings[1]))
    if qty_lines:
        out.append(turn(len(out) + 1, "What's on the takeoff, and how much of each?", reply3, "count_facts",
                        "Summed the takeoff by condition", qty_cites))
    return out


def seed_sample_chat(user_key: str, annotations: dict, first_set_usd: str = "") -> str | None:
    """Store the recorded conversation in the sample project for ``user_key`` (the Assistant panel opens the newest
    conversation of a project, so the sample opens on it). Returns its id; None when there is nothing to show."""
    import assistant_history as ah
    import plan_index
    import plan_indexer_client
    record = store.get_project(DEMO_ID) or {}
    shas = {f.get("name"): f.get("sha256") for f in record.get("source_files") or [] if f.get("name") and f.get("sha256")}
    graph = plan_indexer_client._read_graph(plan_index._graph_path(store.PROJECTS_DIR / DEMO_ID))
    turns = sample_chat_turns(annotations, first_set_usd, shas, graph)
    if not user_key or not turns:
        return None
    conv = ah.create(DEMO_ID, user_key)
    for t in turns:
        ah.append_turn(DEMO_ID, user_key, conv["id"], t)
    p = ah._path(DEMO_ID, conv["id"])
    data = ah._read(p) or {}
    if data:
        data["title"] = SAMPLE_CHAT_TITLE
        data["sample"] = True
        ah._write(p, data)
    return conv["id"]
