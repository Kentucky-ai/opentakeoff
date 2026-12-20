"""The takeoff room by room, and every project download opening as the file its name says (fictional fixtures).

owner 2026-10-20: "make sure people can download thier estimates and proposals and takeoffs into pdf, csv whatever
format they would use"."""
import csv
import io
import json
import zipfile
from pathlib import Path

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

import main
import pdfdoc
import room_export
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel

SHEET = "plan.pdf#1"
SQUARE = [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2]]     # 2 ft x 3 ft on a 200 x 300 pt page at 0.05 ft/px


def _ann():
    return {
        "sheets": [{"sheet_id": SHEET, "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": "LVT-1", "name": "Fictional plank"},
                       {"id": "c2", "finish_tag": "B-1", "multiplier": 2},
                       {"id": "c3", "finish_tag": "WB-1"}],
        "shapes": [
            {"id": "s1", "sheet_id": SHEET, "condition_id": "c1", "label": "LOBBY — LVT-1", "measure_role": "floor_area",
             "verts_norm": SQUARE, "computed": {"area_sf": 100.0, "perimeter_lf": 40.0}, "origin": {"reviewed": True}},
            {"id": "s2", "sheet_id": SHEET, "condition_id": "c1", "label": "OFFICE 101", "measure_role": "floor_area",
             "verts_norm": SQUARE, "origin": {"reviewed": True}},                                    # revised: no computed
            {"id": "s3", "sheet_id": SHEET, "condition_id": "c1", "label": "PENDING", "measure_role": "floor_area",
             "verts_norm": SQUARE, "computed": {"area_sf": 50.0}, "origin": {"reviewed": False}},
            {"id": "s4", "sheet_id": SHEET, "condition_id": "c2", "measure_role": "linear",
             "verts_norm": [[0.1, 0.1], [0.2, 0.1]], "origin": {"reviewed": True, "derived": {"openings_lf": 0.5}}},
            {"id": "s5", "sheet_id": SHEET, "condition_id": "c3", "measure_role": "count", "verts_norm": [[0.5, 0.5]],
             "origin": {"reviewed": True}},
            {"id": "s6", "sheet_id": SHEET, "condition_id": "c1", "measure_role": "floor_area", "verts_norm": SQUARE,
             "computed": {"area_sf": 999.0}, "origin": {"reviewed": True, "rejected": True}},
        ]}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1" / "source").mkdir(parents=True)
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional rooms project", "status": "in_review"}))
    doc = fitz.open()
    doc.new_page(width=200, height=300).draw_rect(fitz.Rect(20, 30, 80, 90))
    doc.save(tmp_path / "p1" / "source" / "plan.pdf")
    doc.close()
    main._write_annotations("p1", _ann())
    pipeline.save_model("p1", WorksheetModel(
        project_id="p1", project_name="Fictional rooms project",
        scope_items=[ScopeItem(id="s", finish_tag="LVT-1", measure=Measure(area_sf=106))],
        estimate_lines=[EstimateLine(id="m", item="LVT-1", role="finish", scope_item_ref="s", finish_tag="LVT-1",
                                     unit="sf", qty=106)]))
    return TestClient(main.app)


def test_rooms_measure_from_the_canvas_or_the_vertices_and_leave_pencil_and_rejected_out(client):
    data = room_export.build(main._read_annotations("p1"), store.PROJECTS_DIR / "p1" / "source", {SHEET: "A1.0 FLOOR PLAN"})
    by_id = {r["shape_id"]: r for r in data["rows"]}
    assert set(by_id) == {"s1", "s2", "s4", "s5"}                     # no pencil, no rejected
    assert by_id["s1"]["area_sf"] == 100.0 and by_id["s1"]["room"] == "LOBBY" and by_id["s1"]["sheet"] == "A1.0 FLOOR PLAN"
    assert by_id["s2"]["area_sf"] == pytest.approx(6.0) and by_id["s2"]["perimeter_lf"] == pytest.approx(10.0)
    assert by_id["s4"]["length_lf"] == pytest.approx(1.5) and by_id["s4"]["total"] == pytest.approx(3.0)   # x2 multiplier
    assert by_id["s5"]["count"] == 1 and by_id["s5"]["unit"] == "EA"
    totals = {(r["condition"], r["unit"]): r["total"] for r in data["by_condition"]}
    assert totals[("LVT-1", "SF")] == pytest.approx(106.0)
    every = room_export.build(main._read_annotations("p1"), store.PROJECTS_DIR / "p1" / "source", include="all")
    assert {r["shape_id"]: r["status"] for r in every["rows"]}["s3"] == "pending"


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_the_rooms_download_opens(client, fmt):
    r = client.get(f"/api/projects/p1/exports/rooms.{fmt}")
    assert r.status_code == 200, r.text
    assert "Takeoff by room" in r.headers["content-disposition"]
    if fmt == "csv":
        rows = list(csv.DictReader(io.StringIO(r.text)))
        assert {row["shape_id"] for row in rows} == {"s1", "s2", "s4", "s5"} and rows[0]["condition"]
    else:
        wb = load_workbook(io.BytesIO(r.content))
        assert wb.sheetnames == ["Rooms", "By condition", "By sheet"] and wb["Rooms"].max_row == 5


def test_every_project_download_opens_as_its_format(client):
    """The Download panel's files, each opened as what it claims to be."""
    for fmt in ("csv", "xlsx", "json"):
        for prices in ("none", "bid"):
            r = client.get(f"/api/projects/p1/exports/takeoff.{fmt}?prices={prices}")
            assert r.status_code == 200, (fmt, prices, r.text)
            if fmt == "csv":
                assert list(csv.reader(io.StringIO(r.text)))[0]
            elif fmt == "xlsx":
                load_workbook(io.BytesIO(r.content))
            else:
                assert r.json()["lines"]
    assert "<html" in client.get("/api/projects/p1/exports/bid-summary?format=html").text.lower()
    assert "<html" in client.get("/api/projects/p1/proposal?format=html").text.lower()
    docx = client.get("/api/projects/p1/proposal?format=docx")
    assert docx.status_code == 200 and zipfile.is_zipfile(io.BytesIO(docx.content))
    load_workbook(io.BytesIO(client.get("/api/projects/p1/bidsheet").content))
    load_workbook(io.BytesIO(client.get("/api/projects/p1/condition-report").content))
    marked = client.get("/api/projects/p1/canvas/export")
    assert marked.status_code == 200, marked.text
    assert pdfdoc.open_pdf(marked.content).page_count >= 2       # legend page + the marked sheet
    for path in ("/api/projects/p1/proposal?format=pdf", "/api/projects/p1/exports/bid-summary?format=pdf"):
        r = client.get(path)
        if r.status_code == 503:          # no PDF renderer on this host: the route says so and offers HTML
            continue
        assert r.status_code == 200 and pdfdoc.open_pdf(r.content).page_count >= 1


def test_a_metric_project_exports_its_rooms_in_square_metres_and_metres(client):
    """OpenTakeoff #515: the per-shape export follows the project's units."""
    ann = main._read_annotations("p1")
    imperial = room_export.build(ann, store.PROJECTS_DIR / "p1" / "source")
    metric = room_export.build({**ann, "units": "metric"}, store.PROJECTS_DIR / "p1" / "source")
    assert imperial["units"] == "imperial" and metric["units"] == "metric"
    imp = {r["shape_id"]: r for r in imperial["rows"]}
    met = {r["shape_id"]: r for r in metric["rows"]}
    assert met["s1"]["area_m2"] == pytest.approx(round(100.0 * 0.09290304, 2)) and "area_sf" not in met["s1"]
    assert met["s1"]["unit"] == "m²" and met["s4"]["unit"] == "m" and met["s5"]["unit"] == "EA"
    assert met["s4"]["total"] == pytest.approx(round(imp["s4"]["total"] * 0.3048, 2)) and met["s5"]["count"] == 1
    totals = {(r["condition"], r["unit"]): r["total"] for r in metric["by_condition"]}
    assert totals[("LVT-1", "m²")] == pytest.approx(round(106.0 * 0.09290304, 2))
    head = next(csv.reader(io.StringIO(room_export.csv(metric))))
    assert "area_m2" in head and "length_m" in head and "area_sf" not in head
    assert next(csv.reader(io.StringIO(room_export.csv(imperial)))) == list(room_export.FIELDS)   # imperial unchanged
    wb = load_workbook(io.BytesIO(room_export.xlsx(metric)))
    assert [c.value for c in wb["Rooms"][1]] == head


def test_a_measured_runs_openings_come_off_once():
    """A run the canvas measured carries its net length in computed.perimeter_lf: the canvas already took its openings off
    (shapeMetrics: LF = trace - openings). The export took them off again, so a 20 LF run with 3 LF of openings exported
    14 LF instead of 17. A run with no computed (measured here from its vertices) still has them taken off once."""
    ann = {"sheets": [{"sheet_id": SHEET, "units_per_px": 0.05}],
           "conditions": [{"id": "c2", "finish_tag": "B-1"}],
           "shapes": [
               {"id": "r1", "sheet_id": SHEET, "condition_id": "c2", "measure_role": "linear",
                "verts_norm": [[0.1, 0.1], [0.2, 0.1]], "computed": {"perimeter_lf": 17.0},
                "origin": {"reviewed": True, "openings": {"lf": 3, "text": "3", "by": "hand"}}},
               {"id": "r2", "sheet_id": SHEET, "condition_id": "c2", "measure_role": "linear",
                "verts_norm": [[0.1, 0.1], [0.2, 0.1]], "computed": {"perimeter_lf": 9.5},
                "origin": {"reviewed": True, "derived": {"openings_lf": 0.5}}}]}
    rows = {r["shape_id"]: r for r in room_export.build(ann, Path("/nonexistent"))["rows"]}
    assert rows["r1"]["length_lf"] == 17.0 and rows["r1"]["total"] == 17.0
    assert rows["r2"]["length_lf"] == 9.5
