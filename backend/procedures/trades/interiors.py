"""Casework / millwork / countertops (counts and linear), toilet partitions and accessories / specialties (counts
from schedules and legends), signage (counts)."""
from ..spec import TradeSpec

CASEWORK = TradeSpec(
    name="casework", label="casework, millwork and countertops", condition_trade="casework", package_trade="casework",
    aliases=("millwork", "cabinets", "countertops", "counters"),
    code_words=r"CASEWORK|CABINET|MILLWORK|COUNTER|VANITY|\bSS-?\d|\bQTZ|SOLID\s+SURFACE|\bPL-?\d|SHELV",
    sheet_types=("plans", "elevations", "large_scale_views"),
    title_any=r"\bPLAN\b|ELEVATION|CASEWORK|MILLWORK", title_not=r"REFLECTED|\bROOF\b|ELECTRICAL|PLUMBING|MECHANICAL",
    measure="composite", measure_args={"parts": [["count_marks", {}], ["canvas", {}]]}, measure_kind="count",
    assign=("mark", "tool", "single_code"), quantity=("waste",),
    reconcile=("rows_without_quantity", "quantity_without_row"))

SPECIALTIES = TradeSpec(
    name="specialties", label="toilet partitions and accessories", condition_trade="specialties",
    package_trade="specialties", aliases=("toilet_accessories", "toilet_partitions", "accessories", "division_10"),
    schedule_kinds=("toilet_accessory",),
    code_words=r"PARTITION|GRAB\s+BAR|DISPENSER|MIRROR|TOILET|URINAL\s+SCREEN|HAND\s+DRYER|SOAP|NAPKIN|\bTA-?\d|\bTP-?\d",
    code_not=r"WALL\s+TYPE|STUD", sheet_types=("plans", "large_scale_views", "elevations"),
    title_any=r"\bPLAN\b|ENLARGED|TOILET|RESTROOM", title_not=r"REFLECTED|\bROOF\b|ELECTRICAL|MECHANICAL",
    needs_scale=False, measure="count_marks", measure_kind="count", assign=("mark", "symbol", "tool"),
    quantity=("per_room",), reconcile=("rows_without_quantity", "quantity_without_row", "schedule_qty"))

SIGNAGE = TradeSpec(
    name="signage", label="signage", condition_trade="signage", package_trade="signage",
    aliases=("signs", "room_signs", "wayfinding"), code_words=r"\bSIGN|SIGNAGE|WAYFINDING|\bS-?\d+\b",
    legend_kinds=("symbol",), legend_title=r"SIGN", title_any=r"\bPLAN\b|SIGNAGE",
    title_not=r"REFLECTED|\bROOF\b|ELECTRICAL|MECHANICAL|PLUMBING", needs_scale=False,
    measure="composite", measure_args={"parts": [["count_marks", {}], ["legend_symbols", {}]]}, measure_kind="count",
    assign=("mark", "symbol", "single_code"), quantity=("per_room",),
    reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (CASEWORK, SPECIALTIES, SIGNAGE)
