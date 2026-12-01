"""Site / civil (paving area, curb linear, striping, utilities linear) and landscaping (areas and plant counts)."""
from ..spec import TradeSpec

SITE = TradeSpec(
    name="site", label="site and civil", condition_trade="site", package_trade="site",
    aliases=("civil", "paving", "curb", "striping", "site_utilities", "sitework"), families=("site",),
    legend_kinds=("hatch", "linetype"), legend_title=r"PAVING|HARDSCAPE|SITE|CIVIL|UTILIT|LINE\s*TYPE",
    code_words=r"PAVING|ASPHALT|PAVEMENT|SIDEWALK|CONCRETE\s+WALK|\bCURB|GUTTER|STRIP|\bSTORM\b|SANITARY|WATER\s+MAIN|"
               r"\bSD\b|\bSS\b|\bW\b|FIRE\s+LINE",
    disciplines=("civil",), title_any=r"\bSITE\b|PAVING|GRADING|UTILIT|\bPLAN\b", title_not=r"DETAIL|PROFILE|SECTION",
    measure="composite", measure_args={"parts": [["canvas", {}], ["systems", {}]]}, measure_kind="area",
    assign=("scope_key", "hatch", "linetype", "tool", "single_code"), quantity=("waste",),
    reconcile=("rows_without_quantity", "quantity_without_row"))

LANDSCAPING = TradeSpec(
    name="landscaping", label="landscaping", condition_trade="landscaping", package_trade="landscaping",
    aliases=("landscape", "planting", "sod", "irrigation"), legend_kinds=("symbol", "hatch"),
    legend_title=r"PLANT|LANDSCAPE|SOD|MULCH",
    code_words=r"\bTREE|SHRUB|\bSOD\b|MULCH|PLANT|GRASS|GROUNDCOVER|PERENNIAL|IRRIGAT",
    disciplines=("landscape",), title_any=r"LANDSCAPE|PLANTING|\bPLAN\b", title_not=r"DETAIL",
    measure="composite", measure_args={"parts": [["legend_symbols", {}], ["canvas", {}]]}, measure_kind="count",
    assign=("symbol", "hatch", "tool", "single_code"), quantity=("waste",),
    reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (SITE, LANDSCAPING)
