"""Linear runs of any drawn system (pipe, conduit, duct, site utilities): list_systems / measure_systems networks
mapped to the legend's linetypes in code."""
from ..spec import TradeSpec

LINEAR_RUNS = TradeSpec(
    name="linear_runs", label="linear runs (pipe, conduit, duct)", condition_trade="linear", package_trade="",
    aliases=("linear", "runs", "conduit", "systems", "pipe"), legend_kinds=("linetype",),
    disciplines=("plumbing", "mechanical", "electrical", "fire_protection", "civil"), title_any=r"\bPLAN\b",
    title_not=r"DETAIL|SCHEDULE|DIAGRAM", measure="systems", measure_kind="linear",
    assign=("linetype", "single_code"), quantity=("waste",), reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (LINEAR_RUNS,)
