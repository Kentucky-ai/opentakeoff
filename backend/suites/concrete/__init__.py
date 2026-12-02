"""The Concrete suite's card (concrete trade check 2026-11-21): a pour's order quantities from what is already taken off.

concrete_card (trade_suites_api.py) reads a concrete condition's shapes: a slab's or a placement's plan area and edge, a
continuous footing's run, a pad count; and the inputs the documents state: thickness or depth, bar size, spacing each
way, lap, a footing's bars. It returns the pour CY with the typed waste, rebar LF (area / spacing each way + one edge bar
per side, + lap; weight from the ASTM A615 nominal lb/ft when a size reads), slab edge forms, vapor retarder and finish SF,
or a footing's / pad's forms SFCA. propose:true writes them as pending build-up rows (Accept lands them in the estimate).
MIRRORS frontend/src/suites/trades/concreteMath.js and tradeSuites.js concreteRows: the canvas card writes the same rows
(suite "concrete", tool "concrete_card", the same row ids), so either one updates what the other wrote.
"""
from __future__ import annotations

import re

from suites.trade_math import ceil, r2, r3

CONDITION_DEFAULTS = {"trade": "concrete", "measure_kind": "volume", "unit": "cy"}
KINDS = ("slab", "placement", "footing", "pad", "wall")
M3_PER_CY = 0.764554857984
KG_PER_LB = 0.45359237
M2_PER_SF = 0.09290304
BAR_STOCK_FT = 20.0
# ASTM A615 nominal weights, lb per foot of bar (#3 to #11): a published standard, not a price
BAR_LB_PER_FT = {3: 0.376, 4: 0.668, 5: 1.043, 6: 1.502, 7: 2.044, 8: 2.67, 9: 3.4, 10: 4.303, 11: 5.313}

GUIDANCE = """\
# CONCRETE CARD (Concrete package)

concrete_card {condition, kind} turns a concrete condition already drawn into its order quantities: kind slab (area x
thickness: CY, edge forms LF, vapor retarder and finish SF), placement (a footing / pad drawn as an area: CY, forms SFCA),
footing (a run: width x depth, forms both sides, `bars` continuous), pad (counted: length x width x depth), wall (a cast
wall, C-WALL: face area x thickness, or a run x height_ft x thickness; forms on both faces SFCA; bars each way on 1 or
2 curtains). A slab also takes welded wire (roll width and side lap) and a base course depth. Thickness or
depth comes from the section or schedule (or the condition's depth); rebar needs bar_size and spacing each way (or a
footing's bars); waste and lap are the person's or the spec's. Nothing is figured from a missing input: it comes back as
needs_you. propose:true writes pending rows on the condition; a row the condition already has (its ready-mix) is held.
"""


def parse_bar_size(text) -> int | None:
    m = re.match(r"^\s*(?:#|no\.?\s*)?\s*(\d{1,2})\s*$", str(text if text is not None else ""), re.I)
    n = int(m.group(1)) if m else None
    return n if n in BAR_LB_PER_FT else None


def mat_rebar_lf(area_sf: float, perimeter_lf: float, spacing_x_in: float, spacing_y_in: float, lap_pct: float = 0) -> dict:
    ax, ay = area_sf / (spacing_x_in / 12), area_sf / (spacing_y_in / 12)
    edge = perimeter_lf / 2
    net = ax + ay + edge
    lap = net * (lap_pct / 100)
    return {"lf": r2(net + lap), "lf_each_way": [r2(ax + edge / 2), r2(ay + edge / 2)], "lap_lf": r2(lap)}


def lap_pct_from_splice(lap_in: float, stock_ft: float) -> float:
    """A splice length on a bar stock length as the lap %: every piece after the first in a run gives up one lap, so the
    LF ordered is net x stock / (stock - lap) (OpenTakeoff #662). 24 in on 20 ft bars -> 11.11%."""
    lap_ft = lap_in / 12
    if not 0 <= lap_ft < stock_ft:
        raise ValueError(f"a {lap_in:g} in lap is not shorter than the {stock_ft:g} ft bar")
    return (stock_ft / (stock_ft - lap_ft) - 1) * 100


def quantities(q: dict) -> dict:
    """concreteMath.js concreteQuantities, the same numbers for the same inputs."""
    waste = float(q.get("waste_pct") or 0)
    kind = q["kind"]
    out = {"kind": kind, "waste_pct": waste, "not_figured": []}
    cf = 0.0
    if kind in ("slab", "placement"):
        cf = q["area_sf"] * (q["thickness_in"] / 12)
        out.update(area_sf=r2(q["area_sf"]), perimeter_lf=r2(q["perimeter_lf"]))
        if kind == "slab":
            out.update(edge_forms_lf=r2(q["perimeter_lf"]), vapor_retarder_sf=r2(q["area_sf"]), finish_sf=r2(q["area_sf"]),
                       forms_rule="one face (the slab edge)")
        else:
            edges = q.get("form_perimeter_lf")
            edges = q["perimeter_lf"] if edges is None else edges
            out.update(forms_sfca=r2(edges * q["thickness_in"] / 12),
                       forms_rule="every edge, outer and inner: both faces of a strip or wall, all four sides of a pad")
    elif kind == "footing":
        cf = q["run_lf"] * (q["width_in"] / 12) * (q["depth_in"] / 12)
        out.update(run_lf=r2(q["run_lf"]), forms_sfca=r2((2 * q["run_lf"] + 2 * (q["width_in"] / 12)) * (q["depth_in"] / 12)),
                   forms_rule="both faces of the run plus the two ends")
    elif kind == "pad":
        cf = q["count"] * q["length_ft"] * q["width_ft"] * q["depth_ft"]
        out.update(count=q["count"], forms_sfca=r2(q["count"] * 2 * (q["length_ft"] + q["width_ft"]) * q["depth_ft"]), forms_rule="all four sides")
    elif kind == "wall":
        # a cast-in-place wall (OpenTakeoff #662 C-WALL): face area x thickness, formed on both faces (SFCA)
        cf = q["area_sf"] * (q["thickness_in"] / 12)
        out.update(area_sf=r2(q["area_sf"]), perimeter_lf=r2(q["perimeter_lf"]), forms_sfca=r2(2 * q["area_sf"]),
                   forms_rule="both faces of the wall (ends, bulkheads at openings and brick ledges not added)")
    out["net_cy"] = r3(cf / 27)
    out["order_cy"] = r2((cf / 27) * (1 + waste / 100))
    raw_size = q.get("bar_size")
    size = parse_bar_size(raw_size) if raw_size not in (None, "") else None
    if raw_size not in (None, "") and size is None:
        out["not_figured"].append(f'Bar size "{raw_size}" is not one this card reads (#3 to #11).')
    lap = float(q.get("lap_pct") or 0)
    if q.get("lap_in") is not None:
        stock = float(q.get("stock_ft") or BAR_STOCK_FT)
        lap = lap_pct_from_splice(float(q["lap_in"]), stock)
        out["lap_splice"] = {"lap_in": q["lap_in"], "stock_ft": stock,
                             "stock_source": "stated" if q.get("stock_ft") else "20 ft bar stock (suite allowance)"}
    rebar = None
    if kind == "footing" and q.get("bars"):
        net = q["run_lf"] * q["bars"]
        rebar = {"lf": r2(net * (1 + lap / 100)), "lap_lf": r2(net * lap / 100), "how": f"{q['bars']:g} continuous bar(s) × {r2(q['run_lf']):g} LF"}
    elif kind != "footing" and q.get("spacing_x_in") and q.get("spacing_y_in"):
        areal = kind in ("slab", "placement", "wall")
        area = q["area_sf"] if areal else q["count"] * q["length_ft"] * q["width_ft"]
        perim = q["rebar_perimeter_lf"] if kind == "wall" else q["perimeter_lf"] if areal else q["count"] * 2 * (q["length_ft"] + q["width_ft"])
        curtains = int(q.get("curtains") or 1) if kind == "wall" else 1
        one = mat_rebar_lf(area, perim, q["spacing_x_in"], q["spacing_y_in"], lap)
        rebar = {"lf": r2(one["lf"] * curtains), "lf_each_way": [r2(x * curtains) for x in one["lf_each_way"]], "lap_lf": r2(one["lap_lf"] * curtains),
                 "how": f'{r2(area):g} SF at {q["spacing_x_in"]:g}" × {q["spacing_y_in"]:g}" each way + edge bars'
                        + (f" × {curtains} curtains" if curtains > 1 else "")}
    if rebar is not None:
        if size is not None:
            rebar.update(bar_size=size, lb=r2(rebar["lf"] * BAR_LB_PER_FT[size]))
        rebar["lap_pct"] = r2(lap)
        if out.get("lap_splice"):
            rebar["pieces"] = ceil(rebar["lf"] / out["lap_splice"]["stock_ft"])
        out["rebar"] = rebar
    if kind == "slab":
        # under and in the slab (OpenTakeoff #662): welded wire by area with its side lap, a base course by depth
        w, ml = q.get("mesh_roll_width_ft"), q.get("mesh_lap_in")
        if w is not None and ml is not None:
            if not (w > 0 and 0 <= ml / 12 < w):
                raise ValueError("welded wire needs a roll width wider than its side lap")
            out.update(mesh_sf=r2(q["area_sf"] * w / (w - ml / 12)), mesh_rule=f"{w:g} ft rolls, {ml:g} in side lap (end laps not added)")
        if q.get("base_depth_in"):
            out["base_cy"] = r2(q["area_sf"] * q["base_depth_in"] / 12 / 27)
            out["base_depth_in"] = q["base_depth_in"]
        out["edge_form_sfca"] = r2(q["perimeter_lf"] * q["thickness_in"] / 12)
    return out


def metric(q: dict) -> dict:
    """The pour in metric for a metric project's reply (m3, kg, m2); the rows stay in the estimate's units."""
    out = {"net_m3": r2(q["net_cy"] * M3_PER_CY), "order_m3": r2(q["order_cy"] * M3_PER_CY)}
    if q.get("forms_sfca"):
        out["forms_m2"] = r2(q["forms_sfca"] * M2_PER_SF)
    if q.get("base_cy"):
        out["base_m3"] = r2(q["base_cy"] * M3_PER_CY)
    if q.get("mesh_sf"):
        out["mesh_m2"] = r2(q["mesh_sf"] * M2_PER_SF)
    if (rb := q.get("rebar")) and rb.get("lb") is not None:
        out["rebar_kg"] = r2(rb["lb"] * KG_PER_LB)
    return out


def rows(q: dict) -> list[dict]:
    """The rows concrete_card proposes (tradeSuites.js concreteRows): the same row ids and items."""
    rb = q.get("rebar")
    out = [("concrete", "Concrete (order CY, waste included)", "finish", "cy", q["order_cy"],
            f"{q['net_cy']:g} CY net × (1 + {q['waste_pct']:g}% waste)")]
    if rb:
        sp = q.get("lap_splice")
        splice = f" ({sp['lap_in']:g} in splices on {sp['stock_ft']:g} ft bars)" if sp else ""
        weight = f" = {rb['lb']:g} lb at {BAR_LB_PER_FT[rb['bar_size']]} lb/ft" if rb.get("lb") is not None else ""
        out.append(("rebar", f"Rebar{' #' + str(rb['bar_size']) if rb.get('bar_size') else ''} (lap included)", "material", "lf",
                    rb["lf"], f"{rb['how']} + {rb['lap_pct']:g}% lap{splice}{weight}"))
    if q["kind"] == "slab":
        out += [("edge_forms", "Slab edge forms", "material", "lf", q["edge_forms_lf"],
                 f"{q.get('forms_rule') or 'one face (the slab edge)'}: the drawn outline's edge (a hole in the outline counts; a deduct shape does not)"),
                ("vapor_retarder", "Vapor retarder", "material", "sf", q["vapor_retarder_sf"], "net slab area"),
                ("finish", "Slab finish", "material", "sf", q["finish_sf"], "net slab area")]
        if q.get("mesh_sf"):
            out.append(("mesh", "Welded wire fabric", "material", "sf", q["mesh_sf"], q["mesh_rule"]))
        if q.get("base_cy"):
            out.append(("base", "Base course (CY)", "material", "cy", q["base_cy"], f"net slab area × {q['base_depth_in']:g} in"))
    elif q.get("forms_sfca"):
        out.append(("forms", "Forms (SFCA, contact area)", "material", "sfca", q["forms_sfca"],
                    f"2 × {q['area_sf']:g} SF face: {q['forms_rule']}" if q["kind"] == "wall" else f"{q.get('forms_rule') or 'the outline'} × depth"))
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]
