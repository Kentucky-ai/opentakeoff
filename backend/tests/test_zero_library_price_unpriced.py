"""A Library price of $0 is no price until someone said it is free (coordinator check of e2c471656: a $0 Library item
read "Priced" on the bid sheet and the estimate CSV). It prices a line as a blank price does: the line needs a price on
the bid sheet, the CSV / XLSX status, the proposal and the app alike. An item marked "price confirmed" (an import's
explicit 0, or the Library's "It really is free") stays a real $0.00."""
import bidsheet_export
import costbook
import costbook_review
import pricing
import takeoff_export
from modules.estimator_guide.model import EstimateLine, WorksheetModel

FEED = {"source": "fictional", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {}, "note": ""}


def _price():
    costbook.put("items", "frb0", {"name": "Fictional FRB", "code": "FRB-0", "unit": "sf", "unit_cost": 0, "category": "material"})
    costbook.put("items", "tile", {"name": "Fictional tile", "unit": "sf", "unit_cost": 4.5, "category": "material"})
    m = WorksheetModel(project_id="p", estimate_lines=[
        EstimateLine(id="a", item="Fictional FRB", role="sundry", unit="sf", qty=800, base_qty=800, cost_item_ref="frb0"),
        EstimateLine(id="b", item="Fictional tile", role="finish", unit="sf", qty=1000, base_qty=1000, cost_item_ref="tile")])
    out = pricing.price_model(m, FEED)
    return m, out, next(l for l in out["lines"] if l["id"] == "a")


def test_an_unconfirmed_zero_library_price_is_unpriced_everywhere():
    m, out, line = _price()
    assert line["unit_price"] is None and line["extended"] is None
    assert takeoff_export.line_status(line) == "Needs a price"
    row = next(r for r in bidsheet_export.build_rows(m, out, None) if r.get("description", "").startswith("Fictional FRB"))
    assert row["unit_price"] is None and "[set price]" in row["description"]


def test_a_confirmed_free_item_stays_a_real_zero():
    costbook.put("items", "frb0", {"name": "Fictional FRB", "code": "FRB-0", "unit": "sf", "unit_cost": 0, "category": "material"})
    costbook_review.set_tags(["frb0"], add=[costbook_review.CONFIRMED_TAG])
    _, _, line = _price()
    assert line["unit_price"] == 0 and line["extended"] == 0
    assert takeoff_export.line_status(line) == "Priced"
