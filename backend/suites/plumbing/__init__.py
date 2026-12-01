"""The Plumbing suite: fixture counts from the plumbing fixture schedule.

The engine is trade_takeoff (main.py, trade_count.py): schedule marks from the plan index, every plan sheet that tags them,
the totals checked against the schedule's QTY (no count markers of its own: canvas counts come from the symbol sweep). The suite adds the package, its conditions and the short method below; the tool itself stays on every project.
Availability is ``suites.is_available("plumbing", project_id)``.
"""

# A condition the suite's tool mints: counted EA, born with the schedule row's description (main.py _count_takeoff_sheet).
CONDITION_DEFAULTS = {"trade": "plumbing", "measure_kind": "count", "unit": "ea"}

PLUMBING_GUIDANCE = """\
# PLUMBING TAKEOFF (Plumbing package)

Call trade_takeoff {trade: "plumbing"} ONCE. It reads the plumbing fixture schedule, counts every tag of its marks on the
plumbing plan sheets, makes one condition per mark (each citing its schedule row) and checks the totals against the
schedule QTY. It places no count markers: to put the fixtures on the canvas, box one of each and run propose_symbol_count
(the symbol sweep) under that mark's condition. It costs no model tokens: do not re-read the schedule or recount the plans by hand.
Report: the count per mark with the schedule's description, every needs_you row, and which number is carried when the plan
count and the schedule QTY differ (the plan count when tags exist; the schedule QTY when the plans never tag the mark).
- status no_schedule: find the schedule (find_schedule / query_table), then count_takeoff once per plumbing plan sheet.
- marks_not_tagged: say so; symbol_sweep only when the fixture is drawn without a tag. Existing-to-remain, owner-furnished
  and by-others fixtures: report them.
- Fixtures are counted EA. Rough-in, piping and fixture pricing are not part of this tool: do not invent them.

Pipe: plumbing_rollup {pipes: [{condition, hanger_every_ft, fittings_per_100_lf, insulate}], fixtures: [{condition,
schedule_qty}]} figures hangers, a fittings allowance and insulation from each run's measured LF and checks fixture counts
against the schedule QTY (every difference named); propose:true adds them as pending rows. Spacing and allowances are the
spec's: not given, not figured.
"""


def rows(pipe: dict) -> list[dict]:
    """The estimate rows plumbing_rollup proposes on one pipe condition."""
    out = []
    if pipe.get("hangers"):
        out.append(("hangers", "Pipe hangers", "material", "ea", pipe["hangers"], f"{pipe['lf']} LF ÷ {pipe['hanger_every_ft']} ft"))
    if pipe.get("fittings_allowance"):
        out.append(("fittings", "Fittings allowance", "material", "ea", pipe["fittings_allowance"],
                    f"{pipe['fittings_per_100_lf']} per 100 LF (an allowance)"))
    if pipe.get("insulation_lf"):
        out.append(("insulation", "Pipe insulation", "material", "lf", pipe["insulation_lf"], "the run's measured LF"))
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out]


def guidance(project_id, record):
    """The plumbing method whenever the project enables a Plumbing package, active or not (the tool follows the enabled
    packages, so the method that uses it rides along; a project with no Plumbing package never sees it)."""
    import suites
    if suites.is_available("plumbing", project_id):      # a General package or a plumbing package (FOLDED_INTO_GENERAL)
        return "\n\n" + PLUMBING_GUIDANCE
    return ""
