"""Additional company trades opt in without changing the flooring parser ladder."""
import settings
from modules.estimator_guide import pipeline, trade
from modules.estimator_guide.engines import crossref, takeoff
from modules.estimator_guide.model import FinishScheduleRow, FlooringType, WorksheetModel


def test_paint_in_scope_follows_company_settings():
    row = FinishScheduleRow(id="p", tag="P-1", type="paint", description="Fictional latex paint")
    assert trade.is_excluded("P-1")
    settings.update_settings(trades_in_scope=["Flooring", " PAINT ", "paint"])
    assert settings.get_settings()["trades_in_scope"] == ["flooring", "paint"]
    assert not trade.is_excluded("P-1") and trade.is_excluded("ACT-1")
    assert trade.row_scope(row) == trade.SCOPE_FLOORING and trade.row_trade(row) == "paint"
    model = WorksheetModel(project_id="p1", finish_schedule=[row])
    report = crossref.build_cross_reference(model)
    assert report["counts"]["other_trade"] == 0
    assert report["tags"][0]["status"] == "scheduled_not_scoped"
    assert pipeline._trade_flooring_type("P-1", "paint", "Latex paint") is None


def test_configure_override_and_reset():
    try:
        trade.configure(["paint"])
        assert not trade.is_excluded("P-1")
        assert trade.is_excluded("ACT-1")
    finally:
        trade.configure(None)
    assert trade.is_excluded("P-1")


def test_opted_in_extracted_paint_has_no_flooring_recipe():
    settings.update_settings(trades_in_scope=["flooring", "paint"])
    raw = {"finish_schedule": [{"tag": "P-1", "type": "paint", "description": "Latex paint"}],
           "scope_items": [{"finish_tag": "P-1", "flooring_type": "tile", "area_sf": 100}]}
    model = pipeline.assemble(raw, "p1", "Fictional project", [])
    assert model.scope_items[0].trade == "paint" and model.scope_items[0].flooring_type == FlooringType.unknown
    takeoff.run_takeoff(model)
    assert len(model.estimate_lines) == 1
    assert model.estimate_lines[0].recipe == "_needs_takeoff"
    assert model.estimate_lines[0].needs_qty and model.estimate_lines[0].qty is None


def test_trade_setting_rejects_invalid_lists():
    settings.update_settings(trades_in_scope=["flooring", "paint"])
    for bad in ("paint", [3], ["x" * 81], ["paint"] * 65):
        assert settings.update_settings(trades_in_scope=bad)["trades_in_scope"] == ["flooring", "paint"]
