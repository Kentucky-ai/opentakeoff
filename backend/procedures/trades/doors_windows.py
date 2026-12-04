"""Doors, windows and hardware; glazing (storefront / curtain wall) by schedule counts plus area."""
from ..spec import TradeSpec

DOORS_WINDOWS = TradeSpec(
    name="doors_windows", label="doors, windows and hardware", condition_trade="doors_windows", package_trade="doors",
    aliases=("doors", "windows", "door", "window", "door_hardware", "hardware", "frames", "doors_and_windows"),
    also_trades=("doors", "windows"), families=("door_hw",), schedule_kinds=("door", "window", "hardware"),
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


# The Doors and Windows trades (trade_catalog, review 2026-12-03): one procedure, held to one object. "doors" runs the door
# schedule, tags, swings and door model and books Doors conditions; "windows" the window schedule and tags, booked to
# Windows. The legacy "doors_windows" (and "doors and windows") keeps reading both.
DOOR_WORDS = frozenset({"doors", "door", "door_hardware", "hardware", "frames", "doors_frames_hardware",
                        "doors_frames_and_hardware", "hollow_metal", "wood_doors"})
WINDOW_WORDS = frozenset({"windows", "window"})


def object_of(trade_key: str) -> str:
    """"doors" / "windows" for a trade name that means one of them, else "" (both, or not this trade)."""
    return "doors" if trade_key in DOOR_WORDS else "windows" if trade_key in WINDOW_WORDS else ""


def narrowed(spec: TradeSpec, obj: str) -> TradeSpec:
    """The doors-and-windows procedure held to doors or windows: its conditions and package are that trade's, and a
    condition saved under the combined trade still counts as its own."""
    import dataclasses
    if obj == "doors":
        return dataclasses.replace(spec, label="doors and hardware", condition_trade="doors", package_trade="doors",
                                   also_trades=("doors_windows",), schedule_kinds=("door", "hardware"))
    if obj == "windows":
        return dataclasses.replace(spec, label="windows", condition_trade="windows", package_trade="windows",
                                   also_trades=("doors_windows",), schedule_kinds=("window",), families=())
    return spec
