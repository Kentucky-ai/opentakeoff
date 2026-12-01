"""The Insulation suite: wall batts, roof/deck board and spray foam from conditions already measured.

Three conditions (suites/trade_math.insulation_quantities does the arithmetic):
  INS-BATT   linear, LF x a wall height (typed, or the wall type's): stud-bay batts.
  INS-BOARD  area, the plan area with the roof's pitch: rigid board over the deck.
  INS-SPRAY  area x thickness: closed- or open-cell foam, SF and board feet.
R-value and thickness are the documents' (a wall type, a roof assembly, a spec note). They ride on every row's item text, so they
print on the line and in every export. No height, pitch or thickness is ever assumed: a missing one is named and nothing is figured.
"""

CONDITION_DEFAULTS = {"trade": "insulation", "measure_kind": "area", "unit": "sf"}

PRESETS = (
    {"tag": "INS-BATT", "measure": "linear", "what": "wall batts, LF x height"},
    {"tag": "INS-BOARD", "measure": "area", "what": "roof / deck board, plan area with pitch"},
    {"tag": "INS-SPRAY", "measure": "area", "what": "spray foam, area x thickness"},
)

GUIDANCE = """\
# INSULATION (Insulation package)

Conditions INS-BATT (LF), INS-BOARD (plan SF, pitch), INS-SPRAY (SF, thickness). Heights, pitch, thickness and R-value come from
the wall type, the roof assembly or the spec; not given, raise an RFI. Quantities carry waste; R-value and thickness print on the line.
"""

_LABEL = {"wall_batt": "Batt insulation", "roof_board": "Rigid roof insulation board", "spray_foam": "Spray foam insulation"}


def spec_text(q: dict) -> str:
    bits = []
    if q.get("thickness_in") is not None:
        t = q["thickness_in"]
        bits.append(f"{t:g} in")
    if q.get("r_value") is not None:
        bits.append(f"R-{q['r_value']:g}")
    return ", ".join(bits)


def rows(q: dict) -> list[dict]:
    """Pending build-up rows: material at the order SF (waste in), the installed SF as labor basis."""
    if q.get("needs") or not q.get("net_sf"):
        return []
    label = _LABEL[q["kind"]]
    spec = spec_text(q)
    item = f"{label}" + (f" ({spec})" if spec else "")
    how = f"{q['net_sf']} SF net x (1 + {q['waste_pct']}%)"
    out = [("material", item, "finish", "sf", q["order_sf"], how),
           ("install", f"Install {label.lower()}" + (f" ({spec})" if spec else ""), "labor", "sf", q["net_sf"], f"{q['net_sf']} SF installed")]
    # board feet stay a figure in the quantities (q['board_feet']), not a row: an unpriced row blocks the bid total
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out]
