"""The Acoustical ceilings suite: lay-in tiles, main runners, cross tees, hanger wires and wall angle.

ceiling_takeoff (main.py, ceilings.py) finds each room's ceiling type and area from the floor plan's rooms, the room
finish schedule and the RCP. ceiling_grid (trade_suites_api.py, math in suites/trade_math.py, the open-source app's
ceilingQuantities) turns an ACT condition's measured area and perimeter into the grid from the module the RCP legend
prints, with its unit (2x2, 2x4, 600x600mm), and the spec's hanger spacing. Average-density counts: a laid-out grid adds border cuts,
perimeter hangers and seismic bracing, which are named, never silently included.
"""

CONDITION_DEFAULTS = {"trade": "ceiling", "measure_kind": "area", "unit": "sf"}

PRESETS = ({"tag": "ACT-<type>", "measure": "area", "what": "lay-in ceiling areas, one tag per ceiling type"},)

GUIDANCE = """\
# ACOUSTICAL CEILING GRID (Acoustical ceiling package)

ceiling_takeoff first (ceiling areas per type). Then ceiling_grid {condition: ACT-<type>, module: "2x2" | "2x4" |
"600x600mm", hanger_spacing_ft} once per ACT type: tiles (and tiles to order with the waste allowance), main runners and
their LF, long and short cross tees, hanger wires and wall angle LF (the areas' perimeters), as pending rows on the
condition. The module comes from the RCP legend or finish schedule WITH its unit (a bare 24x48 or 600x600 is not read:
status needs_module), the hanger spacing from the suspension section: not
given, raise an RFI, never guess. Gypsum soffits, bulkheads and open-to-structure areas are not ACT. Wall angle follows
every traced edge: an edge that meets another ceiling, not a wall, is not wall angle; say so in the report.
"""


def rows(q: dict) -> list[dict]:
    out = [
        ("tiles", "Lay-in ceiling tiles (order, waste included)", "finish", "ea", q["tiles_order"],
         f"{q['tiles']} tiles at {q['tile_sf']} SF × (1 + {q['waste_pct']}% {q['waste_source']})"),
        ("main_runners", f"Main runners ({q['main_piece_ft']} ft)", "material", "ea", q["main_runners"],
         f"{q['main_runner_lf']} LF at {q['main_spacing_ft']} ft spacing ({q['main_piece_source']})"),
        ("cross_tees_long", f"Cross tees {q['cross_tee_long_ft']} ft", "material", "ea", q["cross_tees_long"], "average density"),
        ("cross_tees_short", f"Cross tees {q['cross_tee_short_ft']} ft", "material", "ea", q["cross_tees_short"], "square module mid-bay tees"),
        ("wall_angle", "Wall angle / wall molding", "material", "lf", q["wall_angle_lf"], "ceiling area perimeters"),
    ]
    if q.get("hangers"):
        out.append(("hangers", "Hanger wires", "material", "ea", q["hangers"], f"every {q['hanger_spacing_ft']} ft along the mains"))
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]
