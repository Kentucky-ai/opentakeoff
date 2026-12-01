"""Demolition: demo plans only; areas by the demo legend's hatch and the plan's scope keys."""
from ..spec import TradeSpec

DEMOLITION = TradeSpec(
    name="demolition", label="demolition", condition_trade="demolition", package_trade="demolition",
    aliases=("demo", "removals", "selective_demolition"), legend_kinds=("hatch", "scope"),
    legend_title=r"DEMO|REMOV", code_words=r"\bDEMO|REMOVE|REMOVAL|\bD-?\d+\b", disciplines=(),
    title_any=r"\bDEMO\w*", title_not=r"DETAIL", measure="canvas", measure_kind="area",
    assign=("scope_key", "hatch", "tool", "single_code"), quantity=(),
    reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (DEMOLITION,)
