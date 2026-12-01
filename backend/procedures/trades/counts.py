"""Generic counts: every legend symbol of the selected plans, counted from its own legend drawing (symbol sweep)."""
from ..spec import TradeSpec

COUNTS = TradeSpec(
    name="counts", label="symbol counts", condition_trade="counts", package_trade="",
    aliases=("count", "symbols", "generic_counts", "symbol_counts"), legend_kinds=("symbol",), disciplines=(),
    title_any=r"\bPLAN\b", title_not=r"DETAIL|SCHEDULE|DIAGRAM|ELEVATION|SECTION", needs_scale=False,
    measure="legend_symbols", measure_kind="count", assign=("symbol", "single_code"), quantity=("per_room",),
    reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (COUNTS,)
