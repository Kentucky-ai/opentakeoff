"""Building envelope: insulation (area), exterior cladding / siding (area, openings deducted), waterproofing and
sealants (linear)."""
from ..spec import TradeSpec

INSULATION = TradeSpec(
    name="insulation", label="insulation", condition_trade="insulation", package_trade="insulation",
    aliases=("batt", "rigid_insulation", "spray_foam"),
    code_words=r"INSUL|\bBATT|RIGID|SPRAY\s+FOAM|\bR-?\d{2}\b|MINERAL\s+WOOL", legend_kinds=("hatch", "walltype"),
    sheet_types=("plans", "sections", "elevations"), title_any=r"\bPLAN\b|SECTION|ELEVATION", title_not=r"REFLECTED|SCHEDULE",
    measure="canvas", measure_kind="area", assign=("hatch", "tool", "single_code"), quantity=("waste",),
    reconcile=("rows_without_quantity", "quantity_without_row"))

CLADDING = TradeSpec(
    name="cladding", label="exterior cladding and siding", condition_trade="cladding", package_trade="cladding",
    aliases=("siding", "metal_panel", "eifs", "stucco", "exterior_finishes"), legend_kinds=("hatch",),
    legend_title=r"MATERIAL|FINISH|EXTERIOR|ELEVATION",
    code_words=r"SIDING|CLADDING|METAL\s+PANEL|\bACM\b|STUCCO|\bEIFS\b|FIBER\s+CEMENT|LAP\s+SIDING|PANEL\s+SYSTEM|\bMP-?\d|\bEF-?\d",
    sheet_types=("elevations",), title_any=r"ELEVATION", title_not=r"INTERIOR|DETAIL|ENLARGED",
    measure="canvas", measure_kind="area", assign=("hatch", "tool", "single_code"), quantity=("openings", "waste"),
    reconcile=("rows_without_quantity", "quantity_without_row"))

WATERPROOFING = TradeSpec(
    name="waterproofing", label="waterproofing and sealants", condition_trade="waterproofing",
    package_trade="waterproofing", aliases=("sealants", "caulking", "joint_sealants", "flashing"),
    code_words=r"WATERPROOF|SEALANT|CAULK|\bJOINT\b|MEMBRANE|FLASHING|DAMPPROOF|AIR\s+BARRIER",
    sheet_types=("plans", "elevations", "sections", "details"), title_any=r"\bPLAN\b|ELEVATION|SECTION|DETAIL",
    title_not=r"REFLECTED|SCHEDULE", measure="canvas", measure_kind="linear", assign=("tool", "single_code"),
    quantity=("waste",), reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (INSULATION, CLADDING, WATERPROOFING)
