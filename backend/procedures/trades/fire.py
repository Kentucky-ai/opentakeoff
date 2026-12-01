"""Fire alarm devices, and fire sprinkler (heads + pipe), kept apart."""
from ..spec import TradeSpec

FIRE_ALARM = TradeSpec(
    name="fire_alarm", label="fire alarm devices", condition_trade="fire_alarm", package_trade="fire_alarm",
    aliases=("fa", "alarm", "fire_alarm_devices"), legend_kinds=("symbol",), legend_title=r"FIRE\s*ALARM|\bFA\b|SYMBOL",
    code_words=r"FIRE\s*ALARM|\bSMOKE\b|\bHEAT\b\s+DET|\bHORN\b|STROBE|PULL\s+STATION|\bFACP\b|\bNAC\b|DUCT\s+DET|\bFA\b",
    code_not=r"SPRINKLER|\bHEAD\b", disciplines=("fire_protection", "electrical"), title_any=r"\bPLAN\b",
    title_not=r"\bSITE\b|RISER|DETAIL|SCHEDULE", needs_scale=False, measure="legend_symbols", measure_kind="count",
    assign=("symbol", "single_code"), quantity=("per_room",),
    reconcile=("rows_without_quantity", "quantity_without_row"))

FIRE_SPRINKLER = TradeSpec(
    name="fire_sprinkler", label="fire sprinkler heads and pipe", condition_trade="fire_sprinkler",
    package_trade="fire_sprinkler", aliases=("sprinkler", "sprinklers", "fire_protection", "fire"),
    families=("fire",), schedule_kinds=("fire",), legend_kinds=("symbol", "linetype"),
    legend_title=r"SPRINKLER|FIRE\s+PROTECTION|SYMBOL|LINE\s*TYPE", code_words=r"SPRINKLER|\bHEAD\b|PENDENT|UPRIGHT|SIDEWALL|\bFP\b|\bFS\b",
    code_not=r"FIRE\s*ALARM|\bSMOKE\b|\bHORN\b|STROBE", disciplines=("fire_protection",), title_any=r"\bPLAN\b",
    title_not=r"\bSITE\b|RISER|DETAIL|SCHEDULE",
    measure="composite", measure_args={"parts": [["legend_symbols", {}], ["systems", {}]]}, measure_kind="count",
    assign=("symbol", "mark", "linetype", "single_code"), quantity=("per_room", "waste"),
    reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (FIRE_ALARM, FIRE_SPRINKLER)
