"""A condition measured with no build-up reads as one row on the Condition Report's By floor tab.

Live check 2026-12: G-1 (General, an area traced on the canvas, no build-up) read on By floor as its measured line
("G-1", sf, Job 400.12) with blank floor cells, and a second row with a blank unit and Floors ∑ 0. The per-floor re-run
gave each floor its own area and perimeter but kept the whole job's outline, so the perimeter no longer matched the
outline, the condition read as measured two ways, and each floor emitted the "needs takeoff" line instead of the
measured one. Fictional project and numbers."""
import openpyxl
import pytest

import condition_report as cr
import settings
from modules.estimator_guide.model import Measure, MeasureBucket, ScopeItem, WorksheetModel


@pytest.fixture(autouse=True)
def _plain_company(monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: {})


def _model(buckets):
    area = sum(b["area_sf"] for b in buckets)
    perimeter = sum(b["perimeter_lf"] for b in buckets)
    return WorksheetModel(project_id="fictional-by-floor", scope_items=[ScopeItem(
        id="g", trade="general", work_package_id="general", finish_tag="G-1",
        measure=Measure(area_sf=area, perimeter_lf=perimeter, outline_lf=perimeter, source="canvas"),
        measure_by=[MeasureBucket(**b) for b in buckets])])


@pytest.mark.parametrize("buckets", [
    [{"floor": "Unassigned", "area_sf": 400.123457, "perimeter_lf": 80.123457}],
    [{"floor": "Level 1", "area_sf": 250.0, "perimeter_lf": 64.0}, {"floor": "Level 2", "area_sf": 150.5, "perimeter_lf": 50.25}],
])
def test_a_measured_condition_with_no_buildup_is_one_row_per_floor(buckets, tmp_path):
    m = _model(buckets)
    rows = cr._by_floor(m, cr._floors(m))
    assert len(rows) == 1, rows
    row = rows[0]
    assert (row["condition"], row["unit"]) == ("G-1", "sf")
    assert row["qty"] == {b["floor"]: round(b["area_sf"], 2) for b in buckets}
    assert row["job"] == round(sum(b["area_sf"] for b in buckets), 2)
    assert row["floors_sum"] == row["job"]

    out = tmp_path / "report.xlsx"
    cr.export(m, str(out))
    data = [r for r in openpyxl.load_workbook(out)["By floor"].iter_rows(min_row=3, values_only=True)]
    assert len(data) == 1 and data[0][3] == "sf", data


def test_a_volume_is_split_by_floor_too():
    m = WorksheetModel(project_id="fictional-by-floor", scope_items=[ScopeItem(
        id="s", trade="concrete", finish_tag="SL-1", measure=Measure(area_sf=300, volume_cy=6.0, source="canvas"),
        measure_by=[MeasureBucket(floor="Level 1", area_sf=200, volume_cy=4.0),
                    MeasureBucket(floor="Level 2", area_sf=100, volume_cy=2.0)])])
    rows = cr._by_floor(m, cr._floors(m))
    assert len(rows) == 1 and rows[0]["unit"] == "cy", rows
    assert rows[0]["qty"] == {"Level 1": 4.0, "Level 2": 2.0} and rows[0]["job"] == 6.0


def test_the_bid_sheet_by_floor_tab_carries_the_measured_line_on_each_floor():
    import bidsheet_export
    m = _model([{"floor": "Level 1", "area_sf": 250.0, "perimeter_lf": 64.0}, {"floor": "Level 2", "area_sf": 150.5, "perimeter_lf": 50.25}])
    floors, rows = bidsheet_export.by_floor_rows(m)
    assert floors == ["Level 1", "Level 2"]
    assert rows == [["G-1", "sf", 250.0, 150.5, 400.5, 400.5]]


def test_a_typed_line_reads_the_same_on_both_by_floor_tabs():
    """Live check on 87dbe7050: P-1's line typed as 164.04 read Job 164.04 with blank floors on the Condition Report's By
    floor (b4950f57e) but 148.17, the measured figure, on the bid sheet's By Floor. A typed quantity is the whole job's:
    both tabs leave its floor cells blank and carry it as the Job."""
    import bidsheet_export
    import pricing
    from modules.estimator_guide.engines.takeoff import run_takeoff
    from modules.estimator_guide.model import BuildupComponent
    m = WorksheetModel(project_id="fictional-by-floor", scope_items=[ScopeItem(
        id="p", trade="paint", finish_tag="P-1", measure=Measure(perimeter_lf=148.17, source="canvas"),
        measure_by=[MeasureBucket(floor="Level 1", perimeter_lf=100.0), MeasureBucket(floor="Level 2", perimeter_lf=48.17)],
        buildup=[BuildupComponent(item="Fictional paint", role="finish", unit="lf", basis="perimeter_lf"),
                 BuildupComponent(item="Fictional primer", role="sundry", unit="lf", basis="perimeter_lf")])])
    run_takeoff(m)
    paint = next(line for line in m.estimate_lines if line.item == "Fictional paint")
    m.line_overrides[pricing.line_key(paint)] = {"qty": 164.04}
    report = {r["item"]: r for r in cr._by_floor(m, cr._floors(m))}
    assert report["Fictional paint"]["job"] == 164.04 and not report["Fictional paint"]["qty"]
    floors, rows = bidsheet_export.by_floor_rows(m)
    assert floors == ["Level 1", "Level 2"]
    by_item = {r[0]: r for r in rows}
    assert by_item["Fictional paint"] == ["Fictional paint", "lf", None, None, None, 164.04]
    assert by_item["Fictional primer"] == ["Fictional primer", "lf", 100.0, 48.17, 148.17, 148.17], "an untyped line keeps its floors"
