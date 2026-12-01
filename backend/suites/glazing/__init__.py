"""The Glazing & storefront suite: frame SF, lites, daylight-opening size, glass SF, mullion LF and perimeter sealant.

glazing_takeoff (trade_suites_api.py, math in suites/trade_math.py, ported from the open-source app) reads each frame
opening already traced on an elevation (an area shape in feet) with the grid the person or the elevation states (bays
across, rows up). The sightline and the sealant beads are the spec's. (backend/glazing.py is unrelated: it finds glazing
behind a room's edge so base never runs along a storefront.)
"""

CONDITION_DEFAULTS = {"trade": "glazing", "measure_kind": "area", "unit": "sf"}

PRESETS = ({"tag": "GL-<type>", "measure": "area", "what": "frame openings on elevations, one tag per frame type"},)

GUIDANCE = """\
# GLAZING & STOREFRONT (Glazing package)

Trace each frame opening (rough frame outline) on the elevation under its type (GL-SF1, GL-CW1). Read each frame's grid
off the elevation: bays across, rows up. glazing_takeoff {condition, grid: [{shape_id, bays, rows}], sightline_in,
sealant_sides}: per opening the lites, lite DLO, glass SF, vertical and horizontal mullion LF and perimeter sealant, summed
onto the condition as pending rows. Mullions are taken at equal spacing: an unequal grid is the person's to correct.
Sightline and sealant beads come from the spec section; not given, ask.
"""


def rows(totals: dict) -> list[dict]:
    out = [
        ("glass", "Glass (SF, daylight)", "finish", "sf", totals["glass_sf"], f"{totals['lites']} lites"),
        ("lites", "Glass lites", "material", "ea", totals["lites"], "bays × rows per opening"),
        ("mullion", "Mullions (vertical + horizontal)", "material", "lf", totals["mullion_lf"],
         f"vertical {totals['vertical_mullion_lf']} + horizontal {totals['horizontal_mullion_lf']} LF"),
        ("frame_perimeter", "Frame perimeter", "material", "lf", totals["perimeter_lf"], "opening perimeters"),
        ("sealant", "Perimeter sealant", "material", "lf", totals["sealant_lf"], f"perimeter × {totals['sealant_sides']} bead(s)"),
    ]
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]
