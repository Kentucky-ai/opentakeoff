"""The Roofing suite: roof accessories from the roof planes and typed edges already taken off.

roof_takeoff (roof_takeoff.py) reads a roof plan's own linework: the field, parapet, panel roofs and the typed edges
(ridge / hip / valley / rake / eave LF). It figures none of the accessories a roofer buys, so this suite adds
roof_accessories (trade_suites_api.py, math in suites/trade_math.py, ported from the open-source app): sloped SF and
squares with the waste allowance, true rake / hip / valley LF, drip edge, starter, ridge cap, underlayment and ice &
water bands, proposed as pending build-up rows on the roof field condition so they land in the estimate after Accept.
The pitch is the documents' (a slope callout, the person's word); nothing is figured from a guessed pitch.
"""

CONDITION_DEFAULTS = {"trade": "roofing", "measure_kind": "area", "unit": "sf"}

# The finish tags the suite's tools read by default (each overridable per call); plan-view lengths and areas.
PRESETS = (
    {"tag": "RF-FIELD", "measure": "area", "what": "roof planes, plan view"},
    {"tag": "RF-EAVE", "measure": "linear", "what": "eaves"},
    {"tag": "RF-RAKE", "measure": "linear", "what": "rakes / gable edges"},
    {"tag": "RF-RIDGE", "measure": "linear", "what": "ridges"},
    {"tag": "RF-HIP", "measure": "linear", "what": "hips"},
    {"tag": "RF-VALLEY", "measure": "linear", "what": "valleys"},
    {"tag": "RF-PEN-<type>", "measure": "count", "what": "drains, vents, curbs, penetrations"},
)
EDGE_TAGS = {"eave": "RF-EAVE", "rake": "RF-RAKE", "ridge": "RF-RIDGE", "hip": "RF-HIP", "valley": "RF-VALLEY"}

GUIDANCE = """\
# ROOFING ACCESSORIES (Roofing package)

roof_takeoff first (the field and the edge LF by type). Then roof_accessories {condition: the roof field, pitch} ONCE per
pitch: sloped SF, squares with the waste allowance, true rake / hip / valley LF, drip edge (eaves + true rakes), starter
(eaves), ridge cap (ridges + true hips), underlayment and, with ice_water {eave_ft, valley_ft} from the spec or code, the
ice & water SF. Edge LF come from RF-EAVE / RF-RAKE / RF-RIDGE / RF-HIP / RF-VALLEY linear conditions, or pass the plan
LF roof_takeoff reported in `edges`. The pitch is the documents' slope callout or the person's word: none stated, raise
an RFI, never guess one. propose:true puts the quantities on the field condition as pending rows (Accept lands them in
the estimate); a re-run updates its own rows. Report waste_source and every not_figured item.
"""


def rows(q: dict) -> list[dict]:
    """The estimate rows roof_accessories proposes: (row id, item, role, unit, qty, how)."""
    t = q["edges_true_lf"]
    out = [
        ("covering", "Roof covering (squares, waste included)", "finish", "sq", q["squares_with_waste"],
         f"{q['sloped_sf']} SF sloped at {q['pitch']} ÷ 100 × (1 + {q['waste_pct']}% {q['waste_source']})"),
        ("underlayment", "Underlayment", "material", "sf", q["underlayment_sf"], f"sloped roof area at {q['pitch']}"),
        ("drip_edge", "Drip edge", "material", "lf", q["drip_edge_lf"], f"eaves {t['eave']} + true rakes {t['rake']} LF"),
        ("starter", "Starter strip", "material", "lf", q["starter_lf"], f"eaves {t['eave']} LF"),
        ("ridge_cap", "Ridge / hip cap", "material", "lf", q["ridge_cap_lf"], f"ridges {t['ridge']} + true hips {t['hip']} LF"),
    ]
    if t["valley"] > 0:
        out.append(("valley", "Valley flashing / lining", "material", "lf", t["valley"], f"true valleys at {q['pitch']}"))
    if q.get("ice_water_sf"):
        out.append(("ice_water", "Ice & water shield", "material", "sf", q["ice_water_sf"], "eave and valley bands as stated"))
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]
