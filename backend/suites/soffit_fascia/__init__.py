"""The Soffit & fascia suite: soffit SF from eave / rake LF x depth, fascia LF, wall receiver and attic intake vent area.

soffit_fascia_takeoff (trade_suites_api.py, math in suites/trade_math.py, ported from the open-source app) reuses the
roofing edges (RF-EAVE, RF-RAKE linear conditions) or stated plan LF. The overhang depth is the wall section's or eave
detail's: never assumed. Offered on Roofing and Siding projects (a soffit is bid by either trade).
"""

CONDITION_DEFAULTS = {"trade": "siding", "measure_kind": "area", "unit": "sf"}

PRESETS = (
    {"tag": "RF-EAVE", "measure": "linear", "what": "eaves (shared with roofing)"},
    {"tag": "RF-RAKE", "measure": "linear", "what": "rakes (shared with roofing)"},
    {"tag": "SF-SOFFIT", "measure": "area", "what": "the soffit condition the quantities land on"},
)

GUIDANCE = """\
# SOFFIT & FASCIA (Roofing / Siding package)

soffit_fascia_takeoff {condition: SF-SOFFIT (add_condition first), overhang_in, rake_overhang_in, pitch}: soffit SF (eaves x
depth, rakes x their depth, a depth square per outside corner), order SF with the waste allowance, fascia LF (eaves + true
rakes), wall receiver LF and, with vent {attic_sf, ratio: 150 or 300, nfa_in2_per_lf}, the required intake net free area
and vented soffit LF. Eave and rake LF come from RF-EAVE / RF-RAKE or the stated plan LF. The depth comes from the wall
section or eave detail (horizontal, wall face to fascia): not dimensioned, raise an RFI.
"""


def rows(q: dict) -> list[dict]:
    out = [
        ("soffit", "Soffit (order SF, waste included)", "finish", "sf", q["soffit_order_sf"],
         f"eaves {q['eave_soffit_sf']} + rakes {q['rake_soffit_sf']} + corners {q['corner_sf']} SF × (1 + {q['waste_pct']}%)"),
        ("fascia", "Fascia", "material", "lf", q["fascia_lf"], "eaves + true rakes"),
        ("wall_receiver", "Soffit wall receiver / J", "material", "lf", q["wall_receiver_lf"], "along the wall line"),
    ]
    vent = q.get("vent") or {}
    if vent.get("vented_soffit_lf"):
        out.append(("vented_soffit", "Vented soffit (intake)", "material", "lf", vent["vented_soffit_lf"],
                    f"{vent['intake_nfa_in2']} in² intake NFA at {vent['ratio']}"))
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]
