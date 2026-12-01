"""Mechanical equipment and air devices (schedule marks), and HVAC ductwork / piping (drawn networks), kept apart."""
from ..spec import TradeSpec

MECHANICAL = TradeSpec(
    name="mechanical", label="mechanical equipment and air devices", condition_trade="mechanical",
    package_trade="mechanical", aliases=("hvac_equipment", "diffusers", "air_devices", "grilles", "equipment"),
    families=("mechanical",), schedule_kinds=("mechanical_equipment", "air_distribution"),
    disciplines=("mechanical",), title_any=r"\bPLAN\b", title_not=r"\bSITE\b|DETAIL|SCHEDULE|DIAGRAM|PIPING",
    job_wide=True, needs_scale=False, measure="trade_takeoff", measure_args={"trade": "mechanical"},
    measure_kind="count", assign=("mark", "tool"), quantity=("per_room",),
    reconcile=("rows_without_quantity", "quantity_without_row", "schedule_qty"))

HVAC_DUCT_PIPE = TradeSpec(
    name="hvac_ductwork", label="HVAC ductwork and piping", condition_trade="hvac_ductwork", package_trade="mechanical",
    aliases=("ductwork", "duct", "hvac_piping", "hydronic"),
    legend_kinds=("linetype",), legend_title=r"MECHANICAL|HVAC|DUCT|PIPING|LINE\s*TYPE",
    code_words=r"\bSA\b|\bRA\b|\bEA\b|\bOA\b|SUPPLY|RETURN|EXHAUST|DUCT|\bCHW\b|\bHHW\b|\bCD\b|CONDENSATE|REFRIG",
    disciplines=("mechanical",), title_any=r"\bPLAN\b", title_not=r"\bSITE\b|DETAIL|SCHEDULE",
    measure="systems", measure_kind="linear", assign=("linetype", "single_code"), quantity=("waste",),
    reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (MECHANICAL, HVAC_DUCT_PIPE)
