"""Electrical devices, fixtures and panels; low voltage (data, security, AV) devices and cable runs."""
from ..spec import TradeSpec

_E_PLANS = r"\bPLAN\b"
_E_NOT = r"\bSITE\b|ONE[- ]LINE|RISER|DETAIL|SCHEDULE|DIAGRAM|\bROOF\b"

ELECTRICAL = TradeSpec(
    name="electrical", label="electrical devices, fixtures and panels", condition_trade="electrical",
    package_trade="electrical", also_trades=("lighting",),
    aliases=("power", "devices", "receptacles", "lighting", "light_fixtures", "panels"),
    families=("electrical",), schedule_kinds=("lighting_fixture", "electrical_equipment", "panel"),
    legend_kinds=("symbol",), legend_title=r"ELECTRICAL|POWER|LIGHTING|DEVICE|SYMBOL",
    code_not=r"FIRE\s+ALARM|\bSMOKE\b|\bHORN\b|STROBE|\bDATA\b|\bVOICE\b|CAMERA|CARD\s+READER",
    disciplines=("electrical",), title_any=_E_PLANS, title_not=_E_NOT, job_wide=True, needs_scale=False,
    measure="composite", measure_args={"parts": [["legend_symbols", {}], ["systems", {}]]}, measure_kind="count",
    params={"circuits": True},     # branch wiring read by circuit tag (procedures.circuits), never by system
    assign=("symbol", "linetype", "mark"), quantity=("per_room",),
    reconcile=("rows_without_quantity", "quantity_without_row", "schedule_qty"))

LOW_VOLTAGE = TradeSpec(
    name="low_voltage", label="low voltage, data and security", condition_trade="low_voltage",
    package_trade="low_voltage", aliases=("data", "telecom", "security", "access_control", "av", "technology"),
    legend_kinds=("symbol", "linetype"), legend_title=r"TECHNOLOGY|DATA|TELECOM|SECURITY|COMMUNICATION|LOW\s+VOLTAGE|AUDIO|VIDEO",
    code_words=r"\bDATA\b|\bVOICE\b|TELE|CAMERA|CARD\s+READER|SECURITY|ACCESS|\bWAP\b|WIRELESS|\bAV\b|SPEAKER|CATV|CAT\s*6",
    disciplines=("telecommunications", "electrical"), title_any=_E_PLANS, title_not=_E_NOT, needs_scale=True,
    measure="composite", measure_args={"parts": [["legend_symbols", {}], ["systems", {}]]}, measure_kind="count",
    assign=("symbol", "linetype", "single_code"), quantity=("per_room", "waste"),
    reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (ELECTRICAL, LOW_VOLTAGE)
