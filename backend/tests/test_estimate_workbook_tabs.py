"""The Estimate workbook export_estimate writes (Michael 2026-12-03, bug 3): an Estimate tab, a Materials tab (supply
lines, labor left out, an unentered price an empty cell) and, while any line has no price, an Unpriced tab."""
import io

from openpyxl import load_workbook

import takeoff_export


def _data(price=None):
    return {"prices": "bid", "currency": "USD", "totals": {}, "lines": [
        {"finish_tag": "LVT-1", "item": "Fictional plank", "role": "material", "qty": 110.0, "unit": "SF", "waste_pct": .1,
         "unit_price": price, "extended": None if price is None else round(110 * price, 2)},
        {"finish_tag": "LVT-1", "item": "Install", "role": "labor", "qty": 100.0, "unit": "SF",
         "unit_price": 1.5, "extended": 150.0}]}


def test_estimate_materials_and_unpriced_tabs():
    book = load_workbook(io.BytesIO(takeoff_export.estimate_xlsx(_data())))
    assert book.sheetnames[:3] == ["Estimate", "Materials", "Unpriced"] and "About" in book.sheetnames
    materials = list(book["Materials"].iter_rows(values_only=True))
    assert [r[0] for r in materials[1:]] == ["Fictional plank"] and materials[1][4] is None
    unpriced = list(book["Unpriced"].iter_rows(values_only=True))
    assert unpriced[1][1] == "Fictional plank" and unpriced[1][5] == "Needs a price"


def test_a_fully_priced_estimate_has_no_unpriced_tab():
    book = load_workbook(io.BytesIO(takeoff_export.estimate_xlsx(_data(2.0))))
    assert "Unpriced" not in book.sheetnames and "Materials" in book.sheetnames
