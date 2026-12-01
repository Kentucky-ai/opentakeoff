"""The Siding suite: net wall area and squares from the elevations, opening trim, starter, corners and lap pieces.

siding_takeoff (trade_suites_api.py, math in suites/trade_math.py, ported from the open-source app) reads the wall faces
and openings already traced on the elevations (area shapes in feet on each sheet's scale), so a door cuts the starter
only on its own sheet. Quantities are proposed as pending build-up rows on the wall condition.
"""

CONDITION_DEFAULTS = {"trade": "siding", "measure_kind": "area", "unit": "sf"}

PRESETS = (
    {"tag": "SD-WALL", "measure": "area", "what": "sided wall faces on elevations (gable ends included)"},
    {"tag": "SD-OPEN", "measure": "area", "what": "windows and doors in those faces"},
    {"tag": "SD-OSC", "measure": "linear", "what": "outside corners, full height"},
    {"tag": "SD-ISC", "measure": "linear", "what": "inside corners, full height"},
)

# The conditions that only FEED the siding card: the openings cut out of the wall faces and the corner runs. The card turns
# them into the starter, trim and corner rows on the wall condition; as bid lines of their own they would price the corners
# twice and leave an unpriced "SD-OPEN" line holding the bid (Pass 2 siding check). Priced on purpose (a row with a price on
# the condition) they are a bid line like any other.
FEEDER_TAGS = frozenset(p["tag"] for p in PRESETS if p["tag"] != "SD-WALL")


def is_feeder(cond: dict) -> bool:
    tag = " ".join(str(cond.get("finish_tag") or "").upper().split())
    return tag in FEEDER_TAGS and str(cond.get("trade") or "").lower() == "siding"


def priced_row(row: dict) -> bool:
    return bool(row.get("cost_item_ref") or row.get("productivity_ref") or row.get("unit_cost") not in (None, ""))


GUIDANCE = """\
# SIDING (Siding package)

Elevations, scale set on each. Trace each sided wall face once under SD-WALL (a face that shows on two elevations is
taken on one; a gable may be its own shape or part of the wall: same numbers), each window and door under SD-OPEN, and
outside / inside corners full height under SD-OSC / SD-ISC. Then siding_takeoff {condition: SD-WALL, door_openings: [the
SD-OPEN shape ids that are doors], exposure_in, piece_length_ft}: net SF and squares, order SF with the waste allowance,
J / trim around openings (doors three sides), starter along wall bottoms (not across doors, not on a wall that sits on
another), corner LF and lap pieces. Exposure and piece length come from the spec or product; not given, no pieces.
"""


def pieces_note(q: dict) -> str:
    """Lap pieces are the SAME siding counted in pieces: shown on the siding line, never a second priced row (Pass 2
    coordinator decision: pricing SF and pieces would put one material in the bid twice)."""
    return (f"; = {q['pieces']} lap pieces ({q['piece']}) — a count of this same siding, not a second line to price"
            if q.get("pieces") else "")


def rows(q: dict) -> list[dict]:
    out = [
        ("siding", "Siding (order SF, waste included)", "finish", "sf", q["order_sf"],
         f"net {q['net_sf']} SF (gross {q['gross_sf']} − openings {q['openings_sf']}) × (1 + {q['waste_pct']}% {q['waste_source']})"
         + pieces_note(q)),
        ("starter", "Siding starter strip", "material", "lf", q["starter_lf"], "wall bottoms, doors cut out"),
        ("opening_trim", "J-channel / opening trim", "material", "lf", q["opening_trim_lf"], "window 4 sides, door 3 sides"),
        ("outside_corner", "Outside corner trim", "material", "lf", q["outside_corner_lf"], "SD-OSC, full height"),
        ("inside_corner", "Inside corner trim", "material", "lf", q["inside_corner_lf"], "SD-ISC, full height"),
    ]
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]
