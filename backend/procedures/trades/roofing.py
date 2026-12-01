"""Roofing: facet areas from the roof plan (drawn on the canvas), slope factor, hips / valleys / rakes true length,
laps and squares in code (procedures.quantities)."""
from ..spec import TradeSpec

ROOFING = TradeSpec(
    name="roofing", label="roofing", condition_trade="roofing", package_trade="roofing",
    aliases=("roof", "roofs", "shingles", "membrane_roofing"), families=("roof",),
    code_words=r"\bROOF|SHINGLE|MEMBRANE|\bTPO\b|\bEPDM\b|\bPVC\b|STANDING\s+SEAM|UNDERLAYMENT|\bRF-?\d",
    disciplines=("architectural",), sheet_types=("plans",), title_any=r"\bROOF\b.*\bPLAN|\bROOF\s+PLAN",
    title_not=r"FRAMING|DETAIL|STRUCTURAL", measure="canvas", measure_kind="area",
    assign=("tool", "single_code"), quantity=("slope", "hip_valley", "laps", "waste", "squares"),
    params={"lap_in": 0.0, "roll_width_in": 0.0}, reconcile=("rows_without_quantity", "quantity_without_row"))

SPECS = (ROOFING,)
