"""The built-in bid sheet's BID TOTAL is the proposal's, to the cent.

The sheet is live formulas; the engine rounds each figure to the cent (per_line). Unrounded formulas put a 100.5 sf x
$3.15 labor line at $316.575 and the sheet's total 2 cents off the proposal's $587.23 (sweep-10)."""
import shutil
import subprocess

import openpyxl
import pytest

import bidsheet_export as bs

RATES = {"labor_margin_pct": 30.0, "material_margin_pct": 30.0, "tax_rate_pct": 6.0, "freight_rate_pct": 2.0,
         "overhead_pct": 0.0, "contingency_pct": 0.0, "bond_pct": 0.0, "round_to": 0.0, "travel_cost": 0.0}
LINES = [("Tile install labor", 100.5, "sf", 3.15, "Labor"), ("Grout mix", 7, "ea", 12.34, "Material"),
         ("Thinset", 3, "bag", 0.333, "Material")]


def _book(rounding):
    wb = bs.builtin_workbook(len(LINES), {**RATES, "rounding": rounding})
    ws = wb[bs.SHEET]
    for i, (name, qty, unit, price, kind) in enumerate(LINES):
        r = bs._B_START + i
        ws.cell(r, 1, name); ws.cell(r, 3, qty); ws.cell(r, 4, unit); ws.cell(r, 7, price); ws.cell(r, 9, kind)
    return wb, ws


def _formulas(ws):
    return " ".join(str(c.value) for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("="))


def test_per_line_sheet_rounds_each_figure_to_the_cent():
    _, ws = _book("per_line")
    assert "ROUND(ROUND(C14,2)*G14,2)" in _formulas(ws)   # markup.line_amount: printed qty x price, rounded once
    assert _formulas(ws).count("ROUND(") >= 6


def test_unrounded_sheet_method_keeps_full_precision():
    _, ws = _book("sheet")
    assert "ROUND(" not in _formulas(ws)


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice not installed")
def test_recalculated_total_matches_the_proposal(tmp_path):
    wb, _ = _book("per_line")
    src = tmp_path / "sheet.xlsx"
    wb.save(src)
    subprocess.run(["soffice", "--headless", "--convert-to", "csv", "--outdir", str(tmp_path), str(src)],
                   check=True, capture_output=True, timeout=120)
    text = (tmp_path / "sheet.csv").read_text()
    assert [l for l in text.splitlines() if "BID TOTAL" in l][0].split(",")[7] == "587.23"
