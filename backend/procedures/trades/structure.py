"""Concrete (slabs, footings, walls by area and volume; rebar unresolved unless scheduled), masonry (wall area by
type, openings deducted), structural / miscellaneous steel (counts and lengths from schedules)."""
from ..spec import TradeSpec

CONCRETE = TradeSpec(
    name="concrete", label="concrete", condition_trade="concrete", package_trade="concrete",
    aliases=("structural", "slabs", "footings", "foundations", "cast_in_place"),
    code_words=r"\bSLAB|\bSOG\b|FOOTING|\bFTG|\bF-?\d+\b|PIER|GRADE\s+BEAM|\bGB-?\d|CONC|PILE\s+CAP|STEM\s+WALL",
    code_not=r"\bREBAR|REINF", disciplines=("structural",), title_any=r"FOUNDATION|SLAB|\bPLAN\b",
    title_not=r"ROOF\s+FRAMING|DETAIL|SCHEDULE|SECTION", measure="pours", measure_kind="volume",
    assign=("mark", "tool", "single_code"), quantity=("volume", "waste"),
    params={"rebar": "unresolved unless a rebar schedule gives it"},
    reconcile=("rows_without_quantity", "quantity_without_row"))

MASONRY = TradeSpec(
    name="masonry", label="masonry", condition_trade="masonry", package_trade="masonry",
    aliases=("cmu", "brick", "block"), legend_kinds=("walltype", "hatch"),
    code_words=r"\bCMU\b|MASONRY|\bBRICK|CONCRETE\s+BLOCK|STONE\s+VENEER|\bMU-?\d",
    sheet_types=("plans", "elevations"), title_any=r"\bPLAN\b|ELEVATION", title_not=r"DETAIL|SCHEDULE|REFLECTED",
    measure="canvas", measure_kind="area", assign=("hatch", "tool", "single_code"), quantity=("openings", "waste"),
    reconcile=("rows_without_quantity", "quantity_without_row"))

STEEL = TradeSpec(
    name="steel", label="structural and miscellaneous steel", condition_trade="steel", package_trade="steel",
    aliases=("structural_steel", "misc_steel", "joists", "lintels"),
    code_words=r"\bCOLUMN|\bBEAM\b|JOIST|LINTEL|\bW\d+X\d+|\bHSS|\bANGLE|\bL\d|BRACE|EMBED|\bC-?\d+\b|\bB-?\d+\b|\bJ-?\d+\b",
    disciplines=("structural",), title_any=r"FRAMING|\bPLAN\b", title_not=r"DETAIL|SECTION", needs_scale=False,
    measure="count_marks", measure_kind="count", assign=("mark", "tool", "single_code"), quantity=(),
    reconcile=("rows_without_quantity", "quantity_without_row", "schedule_qty"))

SPECS = (CONCRETE, MASONRY, STEEL)
