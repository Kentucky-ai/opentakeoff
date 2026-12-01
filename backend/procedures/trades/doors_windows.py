"""Doors, windows and hardware; glazing (storefront / curtain wall) by schedule counts plus area."""
from ..spec import TradeSpec

DOORS_WINDOWS = TradeSpec(
    name="doors_windows", label="doors, windows and hardware", condition_trade="doors_windows", package_trade="doors",
    aliases=("doors", "windows", "door_hardware", "hardware", "frames"),
    families=("door_hw",), schedule_kinds=("door", "window", "hardware"),
    title_any=r"\bFLOOR\b.*\bPLAN|\bDOOR", title_not=r"REFLECTED|\bRCP\b|\bROOF\b|ELECTRICAL|PLUMBING|MECHANICAL",
    job_wide=True, needs_scale=False, measure="tool_job", measure_args={"tool": "doors_windows_takeoff"},
    measure_kind="count", assign=("mark", "tool"), quantity=("per_room",),
    reconcile=("rows_without_quantity", "quantity_without_row", "schedule_qty"))

GLAZING = TradeSpec(
    name="glazing", label="glazing, storefront and curtain wall", condition_trade="glazing", package_trade="glazing",
    aliases=("storefront", "curtain_wall", "glass"), schedule_kinds=("window",),
    code_words=r"STOREFRONT|CURTAIN\s*WALL|GLAZ|GLASS|\bSF-?\d|\bCW-?\d|WINDOW",
    sheet_types=("plans", "elevations"), title_any=r"\bPLAN\b|ELEVATION", title_not=r"REFLECTED|\bRCP\b|ELECTRICAL|PLUMBING",
    needs_scale=False, measure="count_marks", measure_kind="count", assign=("mark", "tool"),
    quantity=("schedule_area",), reconcile=("rows_without_quantity", "quantity_without_row", "schedule_qty"))

SPECS = (DOORS_WINDOWS, GLAZING)
