"""Plumbing fixtures (schedule marks) and plumbing piping (drawn networks by legend linetype), kept apart."""
from ..spec import TradeSpec

PLUMBING_FIXTURES = TradeSpec(
    name="plumbing_fixtures", label="plumbing fixtures", condition_trade="plumbing", package_trade="plumbing",
    aliases=("plumbing", "fixtures", "plumbing_fixture"), families=("plumbing",), schedule_kinds=("plumbing_fixture",),
    disciplines=("plumbing",), title_any=r"\bPLAN\b", title_not=r"\bSITE\b|RISER|ISOMETRIC|DETAIL|SCHEDULE|\bROOF\b",
    job_wide=True, needs_scale=False, measure="trade_takeoff", measure_args={"trade": "plumbing"},
    measure_kind="count", assign=("mark", "tool"), quantity=("per_room",),
    reconcile=("rows_without_quantity", "quantity_without_row", "schedule_qty"))

PLUMBING_PIPING = TradeSpec(
    name="plumbing_piping", label="plumbing piping", condition_trade="plumbing_piping", package_trade="plumbing",
    aliases=("piping", "domestic_water", "sanitary", "waste_and_vent", "gas_piping"),
    legend_kinds=("linetype",), legend_title=r"PLUMBING|PIPING|LINE\s*TYPE",
    code_words=r"\bCW\b|\bHW\b|\bHWR\b|\bSAN\b|\bSS\b|\bVENT\b|\bV\b|\bGAS\b|\bG\b|STORM|WASTE|DOMESTIC|WATER",
    disciplines=("plumbing",), title_any=r"\bPLAN\b", title_not=r"\bSITE\b|DETAIL|SCHEDULE",
    measure="systems", measure_kind="linear", params={"pipe_systems": True, "min_unknown_ft": 1e9},
    assign=("linetype", "single_code"), quantity=("waste",),
    reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (PLUMBING_FIXTURES, PLUMBING_PIPING)
