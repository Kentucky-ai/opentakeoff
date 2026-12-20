"""An add-on has one name in every client section and every export (coordinator's live check of c95e4050c): its
"Description on the proposal" ("Roll-off dumpster, 2 hauls"), the name the app's estimate shows (EstimateWorkbench
lineName), named the amounts table, while Materials & Quantities, the bid sheet and the CSV/XLSX printed its Library
name ("Dumpster rental for demo"). Fictional data."""
import bidsheet_export
import pricing
import proposal_export as px
import takeoff_export
from estimating_edits import apply
from modules.estimator_guide.model import EstimateAddon, WorksheetModel

FLAT = {"source": "fictional", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {}, "note": ""}
NAME, OWN = "Dumpster rental for demo", "Roll-off dumpster, 2 hauls"


def _model():
    m = WorksheetModel(project_id="addon-name", labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0)
    m.addons = [EstimateAddon(id="a1", name=NAME, qty=2, unit="ea", unit_cost=450, section="material")]
    apply(m, "line_override", "ADD-a1", {"description": OWN})
    return m


def test_an_add_on_reads_its_description_in_every_proposal_section():
    m = _model()
    ctx = px.build_context(m, {"name": "Fictional job"}, {}, pricing.price_model(m, FLAT))
    assert [a["item"] for a in ctx["added_items"]] == [OWN]
    assert OWN in [ln["item"] for ln in ctx["material_lines"]]
    html = px.render_html({**ctx, "mode": "client"})
    assert OWN in html and NAME not in html


def test_an_add_on_reads_its_description_in_the_bid_sheet_and_the_csv():
    m = _model()
    priced = pricing.price_model(m, FLAT)
    rows = [r for r in bidsheet_export.build_rows(m, priced, None) if not r.get("section_header")]
    assert [r["description"] for r in rows] == [OWN], rows
    data = takeoff_export.build(m, priced, {}, {}, prices="bid")
    for table in (takeoff_export.estimate_rows(data), takeoff_export.materials_rows(data)):
        flat = [str(c) for row in table for c in row]
        assert OWN in flat and NAME not in flat, table
    assert OWN in takeoff_export.estimate_csv(data) and NAME not in takeoff_export.estimate_csv(data)
