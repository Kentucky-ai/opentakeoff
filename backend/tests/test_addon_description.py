"""An add-on line's "Description on the proposal" (tester report W5 on 90d2dcfa9): the Estimate inspector saves it as
the line's override under its line key (ADD-<id>), as it does for a takeoff line, but pricing only read overrides for
takeoff lines, so the add-on came back without it and the field read empty again."""
import pricing
from estimating_edits import apply, validate
from modules.estimator_guide.model import EstimateAddon, WorksheetModel

FLAT = {"source": "fictional", "items": {}}


def _lines(m):
    return {ln["id"]: ln for ln in pricing.price_model(m, FLAT)["lines"]}


def test_an_add_on_keeps_its_description_and_its_labor_line_its_own():
    m = WorksheetModel(project_id="p")
    m.addons = [EstimateAddon(id="a1", name="Fictional trim", qty=4, unit="ea", unit_cost=10, section="material",
                              with_labor=True, labor_unit_cost=5)]
    key = _lines(m)["ADD-a1"]["line_key"]
    assert key == "ADD-a1"
    validate("line_override", key, {"description": "Trim at the lobby"}, m)
    apply(m, "line_override", key, {"description": "Trim at the lobby"})
    lines = _lines(m)
    assert lines["ADD-a1"]["description"] == "Trim at the lobby"
    assert "description" not in lines["ADD-a1-labor"]
    assert lines["ADD-a1"]["extended"] == 40.0          # a description never changes a price
    apply(m, "line_override", key, {"description": ""})  # cleared: the line reads its item again
    assert "description" not in _lines(m)["ADD-a1"]
