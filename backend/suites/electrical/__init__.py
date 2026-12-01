"""The Electrical suite: legend devices, panel schedules, drawn conduit and wire, and tagged light fixtures.

Engines: the symbol sweep (symbol_sweep, propose_symbol_count) seeded on the indexed legend's symbols, as every trade
counts; trade_takeoff for the light fixture schedule (lighting); list_systems / measure_systems for drawn runs; the
indexed panel schedules (query_table). The one-call electrical_takeoff and its own legend reader are gone (2026-10-29).
The suite adds the package, its conditions and the short method below; the tools stay on every project.
"""

CONDITION_DEFAULTS = {"trade": "electrical", "measure_kind": "count", "unit": "ea"}

ELECTRICAL_GUIDANCE = """\
# ELECTRICAL TAKEOFF (Electrical package)

Devices drawn as untagged symbols: symbol_sweep seeded on the symbol in the sheet's legend (the legend is already
indexed: do not re-read it), then propose_symbol_count for the canvas markers. Tagged light fixtures: trade_takeoff
{trade: "lighting"}. Drawn conduit and wire runs: list_systems, then measure_systems. Panels, mains and circuits: the
indexed panel schedules (query_table). None of these costs model tokens; do not recount devices by hand.
Report: device totals per legend symbol, light fixture totals per mark, the withheld near-matches (each has coordinates:
look before counting), and run lengths by system and size. Devices and circuits the drawings leave unclear go to the
person as needs_you, not into the total.

Rollup: electrical_rollup {runs: [{condition, conductors, sets, slack_pct}], devices: [conditions], fixtures: [{condition,
whip_ft}], coupling_every_ft, strap_every_ft} turns measured conduit LF (drops and rises included) into wire LF per run
(conduit x conductors x sets x slack), couplings per stick, straps per support spacing, a box and a plate per device and
fixture whip LF; propose:true puts them on each condition as pending rows. Stick length, support spacing and whip length
come from the spec or the person: not given, ask.
"""


def run_rows(run: dict) -> list[dict]:
    out = [("wire", f"Wire ({run['conductors']} conductors x {run['sets']} set(s))", "material", "lf", run["wire_lf"],
            f"{run['conduit_lf']} LF conduit × {run['conductors']} × {run['sets']} × (1 + {run['slack_pct']}% slack)"),
           ("couplings", "Conduit couplings", "material", "ea", run["couplings"], "one per conduit stick"),
           ("straps", "Conduit straps / supports", "material", "ea", run["straps"], "per support spacing")]
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]


def device_rows(dev: dict) -> list[dict]:
    out = [("boxes", "Device boxes", "material", "ea", dev["boxes"], "one per device"),
           ("plates", "Device plates", "material", "ea", dev["plates"], "one per device")]
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]


def fixture_rows(fix: dict) -> list[dict]:
    out = [("whips", "Fixture whips", "material", "lf", fix["whip_lf"], f"{fix['ea']} × {fix['whip_ft']} ft")]
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]


def guidance(project_id, record):
    """The electrical method whenever the project enables an Electrical package, active or not."""
    import suites
    if suites.is_available("electrical", project_id):      # a General package or a electrical package (FOLDED_INTO_GENERAL)
        return "\n\n" + ELECTRICAL_GUIDANCE
    return ""
