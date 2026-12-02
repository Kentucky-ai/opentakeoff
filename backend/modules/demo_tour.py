"""The sample project (Setup › First bid › "Open the sample project", the guided tour, the dashboard's sample row).

The tour walks a first-run user through the real bid flow — measuring on the canvas, conditions, the scope, pricing
and the proposal. Those steps need a project with a plan and a takeoff to spotlight; a brand-new user has none, so
`build_demo()` builds a fixed `demo-tour` project from code each time, fresh, and anything poked is wiped next time.

The sample is the COMPANY'S OWN (e2e round 2, P0-1: a roofing + electrical company opened a flooring job — carpet, LVT
and sheet vinyl — unpriced, with six canvas changes not in the estimate). It is built from the conditions in the
company's library for the trades it picked (Library › Conditions: tag, measure and what it is priced with), up to three
per trade, each drawn on its trade's own sheet (a roof plan for roofing, a power plan for electrical, a building outline
for any other trade) in its own place, so every condition has its own geometry and quantity. Only conditions whose cost
items all carry a real price are used (never a placeholder or a "needs a price" item — another condition of the trade
takes its place, or the trade is left out and the first-bid sheet names it: `sample_plan()["unpriced"]`). The takeoff is
committed to the estimate, stamped as sent and its lines marked reviewed by the sample's fictional estimator, so it
opens finished: priced, reviewed, the proposal header filled. A picked trade with no condition in the library has no
faithful sample: it is left out and named (`sample_plan()["missing"]`). With nothing to build from, no sample is offered (and an old one is removed), and the
first-bid sheet says why. A flooring company with no flooring conditions keeps the built-in flooring sample
(unpriced, generic descriptors), which no other trade ever sees.

Coordinates trick: a takeoff shape stores `verts_norm` normalised (0..1) to the rendered sheet image. pdf.js renders
the page such that normalised image coords equal normalised PDF-point coords, so a shape drawn at PDF points with the
SAME normalised verts overlays the drawn plan exactly.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from typing import Any

import store

DEMO_ID = "demo-tour"
_PLAN_FILE = "A2.01-FINISH-PLAN.pdf"     # the built-in flooring sample's sheet
PAGE_W, PAGE_H = 1224.0, 792.0        # 17" x 11" landscape @ 72pt/in
_PT_PER_FT = 20.0                     # 20pt = 1'-0"  → the plan's working scale
_UPP = 1.0 / _PT_PER_FT               # feet per PDF POINT — the fixture's own quantity math
# The canvas stores sheet scales as feet per BASELINE-RENDERED px, and the
# baseline render (frontend lib/sheets RENDER_SCALE) rasters 2.0 px per PDF
# point — so the STORED scale is _UPP / 2. Storing _UPP un-divided made every
# FRESH measure on the demo read 2× linear / 4× area (the pre-drawn shapes
# carry fixture-computed quantities, which masked it). The fixture's own
# _build_shapes math stays in points × _UPP and is unaffected.
_RENDER_SCALE = 2.0
_UPP_STORED = _UPP / _RENDER_SCALE


def _uid(prefix: str, n: int) -> str:
    """Deterministic id — a fresh demo rebuild must produce stable ids so a
    re-entered tour doesn't accumulate orphaned pins/labels."""
    return f"{prefix}-{n:06d}"


# ── the sample bid: a small dental clinic fit-out ────────────────────────────
# Each room: label, number, rect in PDF points (x0,y0,x1,y1 — fitz top-left
# origin), and the condition finish_tag it belongs to.
_ROOMS = [
    ("WAITING",       "101", (60,  92, 360, 384), "CPT-1"),
    ("RECEPTION",     "102", (360, 92, 560, 240), "LVT-1"),
    ("OPERATORY 1",   "104", (560, 92, 760, 240), "SV-1"),
    ("OPERATORY 2",   "105", (760, 92, 960, 240), "SV-1"),
    ("CORRIDOR",      "103", (360, 240, 960, 336), "LVT-1"),
    ("RESTROOM",      "106", (360, 336, 560, 520), "CT-1"),
    ("STERILIZATION", "107", (560, 336, 760, 520), "CT-1"),
    ("FILE / ADMIN",  "108", (760, 336, 960, 520), "CPT-1"),
    ("BREAK ROOM",    "109", (60,  384, 360, 700), "LVT-1"),
    ("LAB",           "110", (360, 520, 620, 700), "SV-1"),
]

# finish_tag → (flooring_type, outline hex, fill hex, hatch)
# CPT-1/LVT-1/SV-1/CT-1 are area (SF) finishes drawn as rooms; RB-1 is a linear
# (LF) base run; TR-1 is a count (EA) of transition strips — so the tour's
# Area / Linear / Count step has a real example of each on the plan.
_COND_STYLE = {
    "CPT-1": ("carpet_tile", "#3f5c7a", "#3f5c7a", "grid"),
    "LVT-1": ("lvt",         "#c96442", "#c96442", "plank"),
    "SV-1":  ("sheet_vinyl", "#5f8f6a", "#5f8f6a", "solid"),
    "CT-1":  ("ceramic",     "#b08d57", "#b08d57", "hexagon"),
    "RB-1":  ("base",        "#5b4636", "#5b4636", "solid"),
    "TR-1":  ("transition",  "#7a3ea3", "#7a3ea3", "solid"),
}


def _hexf(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


# ── supporting-materials build-ups (dollar-free; generic descriptors, no
# supplier/competitor names per the shipped-terminology rule) ────────────────
# rows: (item, role, unit, basis, spec)
_BUILDUPS: dict[str, list[tuple[str, str, str, str, str]]] = {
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


def _norm_rect(x0: float, y0: float, x1: float, y1: float) -> list[list[float]]:
    """A room rectangle → closed polygon in verts_norm (page-normalised)."""
    return [[x0 / PAGE_W, y0 / PAGE_H], [x1 / PAGE_W, y0 / PAGE_H],
            [x1 / PAGE_W, y1 / PAGE_H], [x0 / PAGE_W, y1 / PAGE_H]]


# RB-1 base runs (LF) — polylines in PDF points traced along room walls.
_BASE_RUNS = [
    [(66, 380), (66, 98), (354, 98)],                 # waiting: two walls
    [(366, 332), (954, 332)],                          # corridor back wall
    [(66, 384), (354, 384), (354, 694), (66, 694)],    # break room
]
# TR-1 transition strips (EA) — points at doorway thresholds, in PDF points.
_COUNT_PTS = [(360, 166), (560, 166), (760, 166), (460, 336), (660, 336)]


def _norm_path(pts: list[tuple[float, float]]) -> list[list[float]]:
    return [[x / PAGE_W, y / PAGE_H] for (x, y) in pts]


def _path_len_ft(pts: list[tuple[float, float]]) -> float:
    total = 0.0
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        total += ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
    return total * _UPP


def _build_shapes(conditions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cond_by_tag = {c["finish_tag"]: c for c in conditions}
    shapes: list[dict[str, Any]] = []
    n = 0
    # one floor_area (SF) per room
    for (_name, _num, (x0, y0, x1, y1), tag) in _ROOMS:
        w_ft = (x1 - x0) * _UPP
        h_ft = (y1 - y0) * _UPP
        perim_ft = 2 * (w_ft + h_ft)
        shapes.append({
            "id": _uid("shp", n), "sheet_id": _PLAN_FILE, "condition_id": cond_by_tag[tag]["id"],
            "measure_role": "floor_area", "verts_norm": _norm_rect(x0, y0, x1, y1),
            "computed": {"area_sf": round(w_ft * h_ft, 2), "perimeter_lf": round(perim_ft, 2)},
        })
        n += 1
    # RB-1 linear (LF) base runs
    for pts in _BASE_RUNS:
        shapes.append({
            "id": _uid("shp", n), "sheet_id": _PLAN_FILE, "condition_id": cond_by_tag["RB-1"]["id"],
            "measure_role": "linear", "verts_norm": _norm_path(pts),
            "computed": {"perimeter_lf": round(_path_len_ft(pts), 2), "area_sf": 0},
        })
        n += 1
    # TR-1 count (EA) transition strips
    for (px, py) in _COUNT_PTS:
        shapes.append({
            "id": _uid("shp", n), "sheet_id": _PLAN_FILE, "condition_id": cond_by_tag["TR-1"]["id"],
            "measure_role": "count", "verts_norm": [[px / PAGE_W, py / PAGE_H]],
            "computed": {"count": 1},
        })
        n += 1
    return shapes


def _draw_plan_pdf(path) -> bytes:
    """The built-in flooring sample's finish plan as a single-page PDF (PyMuPDF): the clinic's rooms and their finish
    tags. (A company's own sample draws one sheet per trade instead, _draw_trade_sheet.)"""
    import pdfdoc as fitz

    doc = fitz.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    ink = _hexf("#1f2937")
    page.draw_rect(fitz.Rect(28, 28, PAGE_W - 28, PAGE_H - 28), color=ink, width=1.4)
    for (name, num, (x0, y0, x1, y1), tag) in _ROOMS:
        r = fitz.Rect(x0, y0, x1, y1)
        _ftype, outline, _fill, _hatch = _COND_STYLE[tag]
        page.draw_rect(r, color=_hexf(outline), fill=_hexf(outline), fill_opacity=0.10, width=1.1)
        page.insert_text((x0 + 6, y1 - 8), tag, fontsize=8, color=_hexf(outline))
        page.insert_textbox(fitz.Rect(x0, (y0 + y1) / 2 - 20, x1, (y0 + y1) / 2 + 20),
                            f"{name}\n{num}", fontsize=11, align=1, color=ink)
    page.draw_rect(fitz.Rect(28, PAGE_H - 92, PAGE_W - 28, PAGE_H - 28), color=ink, width=1)
    page.insert_text((40, PAGE_H - 66), "RIVERSIDE DENTAL CLINIC — TENANT FIT-OUT", fontsize=13, color=ink)
    page.insert_text((40, PAGE_H - 46), "A2.01  FINISH PLAN   ·   SCALE: 3/16\" = 1'-0\"   ·   DEMO / SAMPLE",
                     fontsize=9, color=_hexf("#6b7280"))
    data = doc.tobytes()
    doc.close()
    path.write_bytes(data)
    return data


# ── the sample from the company's own conditions ────────────────────────────────────────────────────────────────────
# e2e round 3 (P0-2): the company's sample was drawn over the flooring sample's clinic rooms (a TPO roof hatched over the
# waiting room and the operatories, drains inside rooms, the EMT conduit re-using the coping's 150.8 LF). Each trade now
# gets its own sheet whose drawing suits it: a roof plan for roofing (the roof outline, drains in the roof field,
# scuppers and edge runs on the perimeter), an electrical plan for electrical (devices on the walls, conduit runs between
# them), a plain building outline for any other trade. Every condition is drawn in its own place on its trade's sheet,
# so each carries its own geometry and quantity.
_PER_TRADE = 3                                        # conditions per trade on the sample
# the trade sheets' scale: 1/8" = 1'-0" (9 pt to the foot), printed on each sheet under its view title so the plan index
# reads it and the canvas's scale agrees with the drawing (e2e round 4: "No scale printed", Scale custom)
_SAMPLE_PT_PER_FT = 9.0
_SAMPLE_SCALE_LABEL = '1/8" = 1\'-0"'
_SAMPLE_UPP = 1.0 / _SAMPLE_PT_PER_FT
_SAMPLE_UPP_STORED = _SAMPLE_UPP / _RENDER_SCALE
# A closed area is stored with the canvas's plan-area role: the canvas's Area tool mints `floor_area` for every trade
# (lib/measurePolicy.js TOOL_ROLE), it is the platform's one closed-area role, a roof's as a floor's — a sample stored
# under any other name would be a shape no hand-drawn takeoff has. Runs and counts carry their own roles.
_ROLE = {"area": "floor_area", "volume": "floor_area", "linear": "linear", "count": "count"}
_BASIS = {"area": "area_sf", "volume": "volume_cy", "linear": "perimeter_lf", "count": "count"}

# Each trade sheet: its number and title, the drawing, and where a trade's 1st / 2nd / 3rd condition of a measure kind
# is drawn (PDF points, fitz top-left origin). Areas are closed polygons, runs polylines, counts points.
_ROOF_OUTLINE = [(110, 110), (820, 110), (820, 250), (1080, 250), (1080, 600), (110, 600), (110, 110)]
_ROOF = {
    "number": "R1.01", "title": "ROOF PLAN", "kind": "roof",
    "areas": [
        [(110, 110), (820, 110), (820, 600), (110, 600)],          # A: the main roof field
        [(820, 250), (1080, 250), (1080, 600), (820, 600)],        # B: the low roof
        [(300, 250), (460, 250), (460, 370), (300, 370)],          # C: the mechanical well
    ],
    "runs": [
        _ROOF_OUTLINE,                                              # the roof edge, all the way round
        [(820, 250), (820, 600)],                                   # the step between the main and the low roof
        [(110, 430), (300, 430), (300, 250)],                       # a curb run in the field
    ],
    "counts": [
        [(220, 520), (640, 520), (640, 190), (960, 520)],           # roof drains, in the roof field
        [(110, 330), (1080, 430), (500, 600), (950, 600)],          # overflow scuppers, on the edge
        [(580, 200), (700, 450), (1000, 330)],                      # curbs / penetrations
    ],
}
_WALLS = [((420, 110), (420, 600)), ((760, 110), (760, 600)), ((760, 360), (1080, 360))]
_ROOMS_PLAIN = [("101", (110, 110, 420, 600)), ("102", (420, 110, 760, 600)), ("103", (760, 110, 1080, 360)),
                ("104", (760, 360, 1080, 600))]
_ELEC = {
    "number": "E1.01", "title": "POWER PLAN", "kind": "electrical",
    "areas": [
        [(110, 110), (1080, 110), (1080, 600), (110, 600)],         # the whole floor
        [(760, 110), (1080, 110), (1080, 600), (760, 600)],         # rooms 103 and 104
        [(110, 110), (420, 110), (420, 600), (110, 600)],           # room 101
    ],
    "runs": [
        [(150, 580), (124, 580), (124, 124), (1066, 124), (1066, 586), (434, 586)],   # a branch circuit along the walls
        [(150, 566), (440, 566), (440, 330), (746, 330), (746, 200)],                 # a circuit to the partition wall
        [(265, 355), (590, 355), (920, 355), (920, 235)],                             # the ceiling devices' run
    ],
    "counts": [
        [(116, 220), (116, 420), (260, 116), (560, 116), (900, 116), (1074, 480), (900, 594), (560, 594)],  # on the walls
        [(754, 200), (754, 480), (766, 250), (766, 500), (426, 250), (426, 480)],                           # on partitions
        [(265, 355), (590, 355), (920, 235), (920, 480)],                                                   # ceiling
    ],
}
_PLAIN = {
    "number": "A1.01", "title": "SAMPLE PLAN", "kind": "plain",
    "areas": _ELEC["areas"],
    "runs": [
        [(110, 110), (1080, 110), (1080, 600), (110, 600), (110, 110)],   # the outside walls
        [(420, 110), (420, 600)],                                         # a partition
        [(760, 110), (760, 600), (760, 360), (1080, 360)],                # the east partitions
    ],
    "counts": [
        [(420, 300), (760, 250), (760, 480), (265, 600), (590, 600)],     # doors, on the walls
        [(265, 355), (590, 355), (920, 235), (920, 480)],                 # one in each room
        [(130, 130), (1060, 130), (1060, 580), (130, 580), (400, 130), (780, 580)],  # in the corners
    ],
}
_LAYOUT = {"roofing": _ROOF, "electrical": _ELEC}


def _sheet_for(trade: str, n_plain: int) -> dict:
    """The sheet a trade's conditions are drawn on: {file, number, title, kind, areas, runs, counts}."""
    import trade_catalog
    base = _LAYOUT.get(trade)
    if base is not None:
        return {**base, "file": f"{base['number']}-{base['title'].replace(' ', '-')}.pdf"}
    label = (trade_catalog.label_for(trade) or "Sample").upper()
    number = f"A1.{n_plain + 1:02d}"
    return {**_PLAIN, "number": number, "title": f"{label} PLAN",
            "file": f"{number}-{''.join(ch if ch.isalnum() else '-' for ch in label)}-PLAN.pdf"}


def _draw_trade_sheet(path, sheet: dict) -> bytes:
    """One trade's sample sheet as a single-page PDF (PyMuPDF): the drawing that suits the trade, its view title with the
    printed scale (the scale the sample's sheet is set to), and a title block with the sheet's number and title. Only the
    items the sample counts are drawn as count symbols (`counts_used`, slots in order): e2e round 4 — four roof drains
    were drawn on the roof plan but no condition counted them."""
    import pdfdoc as fitz

    doc = fitz.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    ink, grey, wall = _hexf("#1f2937"), _hexf("#6b7280"), _hexf("#475569")
    page.draw_rect(fitz.Rect(28, 28, PAGE_W - 28, PAGE_H - 28), color=ink, width=1.4)

    def text(x, y, words, size=9, color=ink):
        page.insert_text((x, y), words, fontsize=size, color=color)

    def line(a, b, color=ink, width=1.0):
        page.draw_line(fitz.Point(*a), fitz.Point(*b), color=color, width=width)

    def path_(pts, color=ink, width=1.0):
        for a, b in zip(pts, pts[1:]):
            line(a, b, color, width)

    kind = sheet["kind"]
    used = int(sheet.get("counts_used", len(sheet.get("counts") or [])))
    counted = lambda slot: sheet["counts"][slot] if slot < used else []   # the n-th count condition takes slot n
    if kind == "roof":
        path_(_ROOF_OUTLINE, ink, 2.4)
        line((820, 250), (820, 600), ink, 1.6)                                   # the step to the low roof
        page.draw_rect(fitz.Rect(300, 250, 460, 370), color=wall, width=1.0)     # the mechanical well
        path_([(110, 430), (300, 430), (300, 250)], grey, 0.8)                    # the curb run
        text(330, 320, "MECH. WELL C", 8)
        text(150, 150, "ROOF AREA A", 11)
        text(860, 290, "LOW ROOF B", 11)
        text(400, 100, "ROOF EDGE / COPING (TYP.)", 8, grey)
        for (x, y) in counted(0):                                                # roof drains: a circle and a cross
            page.draw_circle(fitz.Point(x, y), 7, color=ink, width=1.0)
            line((x - 5, y), (x + 5, y), ink, 0.6)
            line((x, y - 5), (x, y + 5), ink, 0.6)
            text(x + 9, y - 6, "RD", 7)
            for (dx, dy) in ((-60, -40), (60, -40)):                             # the slope toward it
                line((x + dx, y + dy), (x + dx * 0.35, y + dy * 0.35), grey, 0.6)
        for (x, y) in counted(1):                                                # scuppers, on the edge
            page.draw_rect(fitz.Rect(x - 5, y - 5, x + 5, y + 5), color=ink, width=1.0)
            text(x + 7, y - 7, "OS", 7)
        for (x, y) in counted(2):                                                # curbs
            page.draw_rect(fitz.Rect(x - 12, y - 9, x + 12, y + 9), color=wall, width=0.9)
            text(x - 9, y + 3, "CURB", 6)
    else:
        page.draw_rect(fitz.Rect(110, 110, 1080, 600), color=ink, width=2.4)
        for a, b in _WALLS:
            line(a, b, wall, 1.4)
        for num, (x0, y0, x1, y1) in _ROOMS_PLAIN:
            text((x0 + x1) / 2 - 26, (y0 + y1) / 2 + 30, f"ROOM {num}", 10, grey)
        if kind == "electrical":
            page.draw_rect(fitz.Rect(126, 572, 160, 590), color=ink, fill=ink, width=0.8)   # the panel
            text(166, 586, "PANEL LP-1", 8)
            for (x, y) in counted(0) + counted(1):                                          # receptacles, on the walls
                page.draw_circle(fitz.Point(x, y), 5, color=ink, width=0.9)
                line((x - 3, y - 2), (x + 3, y - 2), ink, 0.6)
                line((x - 3, y + 2), (x + 3, y + 2), ink, 0.6)
            for (x, y) in counted(2):                                                       # ceiling boxes
                page.draw_rect(fitz.Rect(x - 6, y - 6, x + 6, y + 6), color=ink, width=0.9)
                line((x - 6, y - 6), (x + 6, y + 6), ink, 0.6)
            for run in _ELEC["runs"]:                                                       # conduit
                path_(run, grey, 0.7)
        else:
            for (x, y) in counted(0):                                                       # door openings
                page.draw_circle(fitz.Point(x, y), 4, color=wall, width=0.8)
    # the view title and its printed scale, under the drawing (plan_scale reads the note)
    text(110, 636, sheet["title"], 12)
    line((110, 641), (300, 641), ink, 0.8)
    text(110, 656, f"SCALE: {_SAMPLE_SCALE_LABEL}", 9)
    page.draw_rect(fitz.Rect(28, PAGE_H - 92, PAGE_W - 28, PAGE_H - 28), color=ink, width=1)
    text(40, PAGE_H - 66, "RIVERSIDE CLINIC — SAMPLE PROJECT", 13)
    text(40, PAGE_H - 46, "DEMO / SAMPLE   ·   FICTIONAL PLAN FOR THE SAMPLE PROJECT", 9, grey)
    line((PAGE_W - 260, PAGE_H - 92), (PAGE_W - 260, PAGE_H - 28), ink, 1)
    text(PAGE_W - 248, PAGE_H - 70, sheet["title"], 11)
    text(PAGE_W - 248, PAGE_H - 40, sheet["number"], 20)
    data = doc.tobytes()
    doc.close()
    path.write_bytes(data)
    return data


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


def _poly_area_perim(pts: list[tuple[float, float]]) -> tuple[float, float]:
    """(area SF, perimeter LF) of a closed polygon in PDF points at the trade sheets' scale."""
    ring = list(pts) + [pts[0]]
    twice = sum(ax * by - bx * ay for (ax, ay), (bx, by) in zip(ring, ring[1:]))
    perim = sum(((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5 for (ax, ay), (bx, by) in zip(ring, ring[1:]))
    return abs(twice) / 2 * _SAMPLE_UPP ** 2, perim * _SAMPLE_UPP


def _library_shapes(cond: dict, sheet: dict, slot: int, n0: int) -> list[dict]:
    """The sample's drawing of one condition: its measure kind's `slot`-th place on its trade's sheet — its own
    geometry, so every condition carries its own quantity."""
    kind = cond.get("measure_kind") or "area"
    role = _ROLE.get(kind, "floor_area")
    shapes = []
    if role == "floor_area":
        # a roof's membrane, its insulation, its cover board all cover the whole roof — the main roof and the low roof
        # (e2e round 4: TPO was hatched on Roof Area A only and the polyiso on Low Roof B only)
        places = sheet["areas"][:2] if sheet.get("kind") == "roof" else [sheet["areas"][slot % len(sheet["areas"])]]
        for pts in places:
            area, perim = _poly_area_perim(pts)
            shapes.append({"measure_role": role, "verts_norm": _norm_path(pts),
                           "computed": {"area_sf": round(area, 2), "perimeter_lf": round(perim, 2)}})
    elif role == "linear":
        pts = sheet["runs"][slot % len(sheet["runs"])]
        shapes.append({"measure_role": role, "verts_norm": _norm_path(pts),
                       "computed": {"perimeter_lf": round(_path_len_ft(pts) * _SAMPLE_UPP / _UPP, 2), "area_sf": 0}})
    else:
        for (px, py) in sheet["counts"][slot % len(sheet["counts"])]:
            shapes.append({"measure_role": role, "verts_norm": [[px / PAGE_W, py / PAGE_H]], "computed": {"count": 1}})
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
        sheets = [{"file": _PLAN_FILE}]
    else:
        sheets, by_trade, n_plain = [], {}, 0
        for entry in plan["entries"]:
            trade = _trade_id(entry.get("trade"))
            if trade not in by_trade:
                by_trade[trade] = {**_sheet_for(trade, n_plain), "counts_used": 0}
                n_plain += trade not in _LAYOUT
                sheets.append(by_trade[trade])
            if (entry.get("measure_kind") or "area") == "count":
                by_trade[trade]["counts_used"] += 1
    source_files = []
    for sheet in sheets:
        data = (_draw_plan_pdf(source_dir / sheet["file"]) if flooring
                else _draw_trade_sheet(source_dir / sheet["file"], sheet))
        source_files.append({"name": sheet["file"], "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                             "kind": "plan", "pages": 1})
    from datetime import date, timedelta
    import main
    record = {
        "id": DEMO_ID,
        "name": "SAMPLE — Riverside Dental Clinic" if flooring else "SAMPLE — Riverside Clinic",
        "gc": "Northgate Builders (sample)",
        "gc_attn": "Jordan Sample (fictional)",
        "gc_email": "estimating@northgate.example.invalid",
        "address": "100 River Road, Anytown",
        "market": "Anytown, KY",
        # the proposal header prints in full (a finished job): who designed it, who owns it, the plans' date
        **({} if flooring else {"architect": "Harbor Design Studio (fictional)",
                                "building_owner": "Riverside Clinic Group (fictional)",
                                "plan_date": (date.today() - timedelta(days=21)).isoformat()}),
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
        conditions = [_build_condition(i, tag) for i, tag in enumerate(_COND_STYLE.keys())]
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
    upp = _UPP_STORED if flooring else _SAMPLE_UPP_STORED
    annotations = {
        "units": "imperial",
        "sheets": [{"sheet_id": s["file"], "units_per_px": upp} for s in sheets],
        "conditions": conditions,
        "shapes": shapes,
        "markups": [],
        "palette": [c["id"] for c in conditions],
        "sheet_group": [],
        "last_group": [],
        "sheet_tabs": [s["file"] for s in sheets],
        "sheet_levels": {},
        "schema": "spline.takeoff_canvas.v1",
        "project_id": DEMO_ID,
    }
    if enabled():
        main._write_annotations(DEMO_ID, annotations)
    else:
        (canvas_dir / "annotations.json").write_text(json.dumps(annotations))
    return DEMO_ID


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
# on a short conversation RECORDED from the sample's own sheets and takeoff (nothing is asked of a model, nothing is
# charged): every answer names a sheet or a quantity and links to its exact place on the drawing, and the last answer
# says how to get the same on your own plans. It is rebuilt with the sample, for the person who opened it.
SAMPLE_CHAT_TITLE = "Sample: what the Assistant answers from your plans"
_UNIT = {"floor_area": ("area_sf", "SF"), "linear": ("perimeter_lf", "LF"), "count": ("count", "EA")}


def _text_box(x: float, y: float, words: str, size: float) -> list[float]:
    """The normalised box of a line drawn by insert_text at baseline (x, y): what a citation highlights."""
    w = len(words) * size * 0.56
    pad = 3.0
    return [round(max(0.0, (x - pad) / PAGE_W), 4), round(max(0.0, (y - size - pad) / PAGE_H), 4),
            round(min(1.0, (x + w + pad) / PAGE_W), 4), round(min(1.0, (y + pad + 2) / PAGE_H), 4)]


def _shape_box(verts: list) -> list[float] | None:
    pts = [p for p in verts or [] if isinstance(p, (list, tuple)) and len(p) == 2]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    pad = 0.012
    return [round(max(0.0, min(xs) - pad), 4), round(max(0.0, min(ys) - pad), 4),
            round(min(1.0, max(xs) + pad), 4), round(min(1.0, max(ys) + pad), 4)]


def _cite(sheet_id: str, box: list[float], row_key: str, column: str, text: str, title: str) -> dict:
    return {"project_id": DEMO_ID, "sheet_id": sheet_id, "bbox_norm": box, "row_key": row_key, "column": column,
            "text": text, "ref": " · ".join(filter(None, [row_key, column, text])), "table_title": title, "section": ""}


def _fmt(q: float, unit: str) -> str:
    return f"{int(round(q)):,} {unit}" if unit == "EA" or q >= 100 else f"{q:,.1f} {unit}"


def sample_chat_turns(annotations: dict, first_set_usd: str = "") -> list[dict]:
    """The recorded turns, from the sample as it was built: its sheets (number, title, printed scale) and its takeoff
    (each condition's quantity, summed from its own shapes)."""
    sheets = [s.get("sheet_id") for s in annotations.get("sheets") or [] if s.get("sheet_id")]
    flooring = sheets == [_PLAN_FILE]
    sheet_cites, lines = [], []
    for sid in sheets:
        if flooring:
            number, title, scale = "A2.01", "FINISH PLAN", '3/16" = 1\'-0"'
            words = "A2.01  FINISH PLAN   ·   SCALE: 3/16\" = 1'-0\"   ·   DEMO / SAMPLE"
            box = _text_box(40, PAGE_H - 46, words, 9)
            sheet_cites.append(_cite(sid, box, number, "Sheet", f"{number} {title}, scale {scale}", "Title block"))
        else:
            number = sid.split("-", 1)[0]
            title = sid[len(number) + 1:-4].replace("-", " ")
            scale = _SAMPLE_SCALE_LABEL
            sheet_cites.append(_cite(sid, _text_box(PAGE_W - 248, PAGE_H - 40, number, 20), number, "Sheet", f"{number} {title}", "Title block"))
            sheet_cites.append(_cite(sid, _text_box(110, 656, f"SCALE: {scale}", 9), number, "Scale", f"SCALE: {scale}", "View title"))
        lines.append(f"- **{number}**: {title.title()}, printed scale {scale}")
    reply1 = ("*Recorded sample answer, from this sample's sheets. Click a sheet number to see where it was read.*\n\n"
              f"This set has {len(sheets)} sheet{'s' if len(sheets) != 1 else ''}:\n\n" + "\n".join(lines) +
              "\n\nOn your own plans the Plan Indexer reads every sheet's number, title and printed scale the same way, "
              "plus schedules, legends, room names, drawn tags and spec sections.")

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
        qty_cites.append(_cite(got["first"]["sheet_id"], box, name, "Quantity", amount, "Takeoff"))
        qty_lines.append(f"- **{name}**: {amount}")
    reply2 = ("*Recorded sample answer, from this sample's takeoff. Click a name to see it on the plan.*\n\n"
              + "\n".join(qty_lines[:9]) +
              "\n\nEvery number links to the shapes it came from, so you can check it before it goes in a bid.\n\n"
              "**Try it on your own plans:** upload a plan set, and once the Plan Indexer has read it, ask the Assistant anything "
              "about the job, like door hardware, finish schedules, spec sections or quantities, with the sheet it came from.")
    if first_set_usd:
        reply2 += f" Your first plan set is on us, up to {first_set_usd}, once a card is on file."
    now = __import__("time").time()

    def turn(n, ask, reply, tool, label, cites):
        return {"id": f"sample-{n}", "at": now + n, "ask": ask, "reply": reply,
                "steps": [{"tool": tool, "label": label, "state": "ok", "summary": f"{len(cites)} places on the plans",
                           "link": {"kind": "citations", "project_id": DEMO_ID, "citations": cites, "partial": False}}]}

    out = [turn(1, "What sheets are in this set, and at what scale?", reply1, "sheet_facts", "Read the sheet titles and scales", sheet_cites)]
    if qty_lines:
        out.append(turn(2, "What's on the takeoff, and how much of each?", reply2, "count_facts", "Summed the takeoff by condition", qty_cites))
    return out


def seed_sample_chat(user_key: str, annotations: dict, first_set_usd: str = "") -> str | None:
    """Store the recorded conversation in the sample project for ``user_key`` (the Assistant panel opens the newest
    conversation of a project, so the sample opens on it). Returns its id; None when there is nothing to show."""
    import assistant_history as ah
    turns = sample_chat_turns(annotations, first_set_usd)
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
