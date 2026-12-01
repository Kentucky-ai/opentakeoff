"""The estimate export's Trade column and the condition report print words, not ids (doors trade check 2026-11-21: the
estimate XLSX/CSV read "doors_windows", and the condition report's Type read "unknown" on every door and glass row)."""
import condition_report
import takeoff_export
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel


def test_estimate_export_prints_the_trade_label():
    data = {"prices": "none", "lines": [{"finish_tag": "HM-FR-1", "trade": "doors_windows", "item": "Fictional frame", "qty": 4, "unit": "ea"},
                                         {"finish_tag": "X-1", "trade": "", "item": "Fictional item", "qty": 1, "unit": "ea"}]}
    rows = takeoff_export.estimate_rows(data)
    assert rows[1][1] == "Doors & windows" and rows[2][1] == ""


def test_condition_report_type_is_blank_for_a_trade_condition():
    m = WorksheetModel(project_id="p", project_name="Fictional")
    m.scope_items = [ScopeItem(id="SI-1", finish_tag="HM-FR-1", trade="doors_windows", work_package_id="doors_windows",
                               measure=Measure(count=4, source="canvas"),
                               buildup=[BuildupComponent(item="Fictional frame", role="finish", unit="ea", basis="count")])]
    takeoff_engine.run_takeoff(m)
    rows = condition_report.rows(m)
    assert rows and all(r["flooring_type"] == "" for r in rows)


def test_estimate_export_unit_price_has_no_float_noise():
    """A sell unit price is cost over a margin: 214 / (1 - 1/11) printed "235.39999999999998" in the estimate CSV."""
    data = {"prices": "bid", "currency": "USD", "lines": [{"finish_tag": "F2", "trade": "doors_windows", "item": "Fictional frame",
                                                           "qty": 9, "unit": "ea", "unit_price": 235.39999999999998, "extended": 2118.6}]}
    row = takeoff_export.estimate_rows(data)[1]
    assert row[7] == 235.4 and "235.39999" not in takeoff_export.estimate_csv(data)
