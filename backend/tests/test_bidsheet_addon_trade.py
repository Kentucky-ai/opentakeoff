"""The bid sheet files an add-on line under its own trade, as the Estimate CSV's Trade column does.

Coordinator's live check (2026-12-16): add-on lines filed under Flooring ("Base", "Hardware set") printed in the bid
sheet's "General conditions" section while the CSV said Flooring. Only the project's own costs (no work package, or the
General one) are general conditions."""
import openpyxl
import pytest

import bidsheet_export
import settings
import store
import takeoff_export
from modules.estimator_guide.model import EstimateAddon, EstimateLine, WorksheetModel

FEED = {"source": "fictional hand prices", "stub": False, "currency": "USD", "items": {"lvt plank": 2.0}}
RECORD = {"id": "fictional-addon-trade", "name": "Fictional addon trade",
          "work_packages": [{"id": "general", "label": "General", "trade": "general"},
                            {"id": "flooring", "label": "Flooring", "trade": "flooring", "suite_id": "flooring"},
                            {"id": "paint", "label": "Paint", "trade": "paint"}]}


@pytest.fixture(autouse=True)
def _project(monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: {"mileage_rate": 1.25})
    monkeypatch.setattr(store, "get_project", lambda pid: RECORD if pid == RECORD["id"] else None)


def _model():
    return WorksheetModel(
        project_id=RECORD["id"], scope_items=[{"id": "sLVT-1", "finish_tag": "LVT-1"}],
        estimate_lines=[EstimateLine(id="a", scope_item_ref="sLVT-1", finish_tag="LVT-1", item="LVT plank", role="finish", unit="sf", qty=100)],
        addons=[EstimateAddon(id="b", name="Fictional base", qty=40, unit="lf", unit_cost=1.5, section="material", work_package_id="flooring"),
                EstimateAddon(id="h", name="Fictional hardware set", qty=2, unit="ea", unit_cost=30, section="material", work_package_id="flooring"),
                EstimateAddon(id="m", name="Fictional mobilization", qty=1, unit="ls", unit_cost=200, section="other")])


def _sections(path):
    """{line description: the section header above it} from the built-in sheet's line table."""
    ws = openpyxl.load_workbook(path)[bidsheet_export.SHEET]
    out, section = {}, None
    for r in range(bidsheet_export._B_START, ws.max_row + 1):
        a = ws.cell(r, 1).value
        if not isinstance(a, str) or not a.strip():
            continue
        if ws.cell(r, 3).value is None and ws.cell(r, 9).value is None:   # a section header: no quantity, no kind
            section = a.strip()
        else:
            out[a.strip()] = section
    return out


def test_an_addon_filed_under_a_trade_prints_under_that_trade_as_the_csv_says(tmp_path):
    out = tmp_path / "bid.xlsx"
    bidsheet_export.export(_model(), str(out), pricing=FEED)
    where = _sections(out)
    assert where["Fictional base"] == "Flooring", where
    assert where["Fictional hardware set"] == "Flooring", where
    assert where["Fictional mobilization"] == "General conditions", "the project's own costs stay general conditions"
    # the CSV's Trade column for the same lines
    trade = takeoff_export._package_trade(RECORD, "flooring")
    assert trade == "flooring"
    rows = bidsheet_export.build_rows(_model(), {"lines": [
        {"id": "ADD-b", "item": "Fictional base", "role": "sundry", "addon": True, "work_package_id": "flooring", "qty": 40, "unit_price": 1.5, "extended": 60}]},
        None, packages=RECORD["work_packages"])
    assert rows[0] == {"section_header": True, "description": "Flooring", "section": "Flooring"}
    assert rows[1]["trade"] == "flooring", "the row carries the trade the CSV prints"
