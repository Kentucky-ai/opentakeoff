"""Every export follows the project's units: the same fictional estimate exported imperial and metric carries the same
dollars, and every quantity converted (1 SF = 0.09290304 m², 1 SY = 0.83612736 m², 1 LF = 0.3048 m).

QA found the metric project's proposal printing "71.36 sy", and the takeoff data, Condition Report and bid sheet in
SF / LF; only the canvas export (canvas_export) was metric-aware. All names, rates and quantities are fictional.
"""
import io
import math

import openpyxl
import pytest

import pricing
import settings
from modules.estimator_guide.model import EstimateLine, WorksheetModel

M2, M2SY, M = 0.09290304, 0.83612736, 0.3048
FEED = {"source": "fictional feed", "stub": False, "currency": "USD",
        "items": {"plank": 3.5, "broadloom": 21.0, "edge trim": 1.85, "plank labor": 1.1, "adhesive": 22.4}}


@pytest.fixture(autouse=True)
def _plain_company(monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: {})


def _model(units):
    def line(i, item, role, unit, qty, **kw):
        return EstimateLine(id=i, scope_item_ref="s", finish_tag="LVT-9", item=item, role=role, unit=unit, qty=qty, **kw)
    return WorksheetModel(
        project_id=f"metric-{units}", units_system=units,
        scope_items=[{"id": "s", "finish_tag": "LVT-9", "measure": {"area_sf": 1000.37, "perimeter_lf": 120.0}}],
        estimate_lines=[line("P", "Plank", "finish", "sf", 1000.37, base_qty=909.43, waste_pct=0.1, basis="area_sf"),
                        line("B", "Broadloom", "finish", "sy", 71.36),
                        line("T", "Edge trim", "base", "lf", 120.0, basis="perimeter_lf"),
                        line("A", "Adhesive", "adhesive", "gal", 5.0, basis="area_sf", coverage=200.0, base_qty=1000.0),
                        line("L", "Plank labor", "labor", "sf", 1000.37)])


def _both():
    return {u: (_model(u), pricing.price_model(_model(u), FEED)) for u in ("imperial", "metric")}


def test_takeoff_and_estimate_data_convert_quantities_and_keep_dollars():
    import takeoff_export
    out = {u: takeoff_export.build(m, p, prices="cost") for u, (m, p) in _both().items()}
    imp = {x["id"]: x for x in out["imperial"]["lines"]}
    met = {x["id"]: x for x in out["metric"]["lines"]}
    assert out["metric"]["units"] == "metric" and out["imperial"]["units"] == "imperial"
    for lid, f, unit in (("P", M2, "m²"), ("B", M2SY, "m²"), ("T", M, "m"), ("L", M2, "m²")):
        assert met[lid]["unit"] == unit
        assert met[lid]["qty"] == pytest.approx(imp[lid]["qty"] * f, abs=1e-4)
        # the unit price converts the other way: the extension is the same dollars
        assert met[lid]["unit_price"] == pytest.approx(imp[lid]["unit_price"] / f, rel=1e-4)
        assert met[lid]["extended"] == imp[lid]["extended"]
    assert met["A"]["unit"] == "gal" and met["A"]["qty"] == imp["A"]["qty"]
    assert met["A"]["coverage"] == pytest.approx(200.0 * M2, abs=1e-4)      # m² per gallon
    assert met["P"]["area_m2"] == pytest.approx(1000.37 * M2, abs=0.01) and "area_sf" not in met["P"]
    # the CSV / XLSX columns and every unit cell
    header = takeoff_export.rows(out["metric"])[0]
    assert "area_m2" in header and "perimeter_m" in header and "area_sf" not in header
    units = {r[5] for r in takeoff_export.estimate_rows(out["metric"])[1:] if len(r) > 5 and r[5]}
    assert units <= {"m²", "m", "gal"}, units
    est_i = takeoff_export.estimate_rows(out["imperial"])
    est_m = takeoff_export.estimate_rows(out["metric"])
    total = lambda rows: [r for r in rows if r and r[0] == "Direct cost total"][0][-3]
    assert total(est_i) == total(est_m)
    book = openpyxl.load_workbook(io.BytesIO(takeoff_export.estimate_xlsx(out["metric"])))
    about = {r[0]: r[1] for r in book["About"].iter_rows(values_only=True)}
    assert about["Units"].startswith("Metric")


def _report_model(units):
    from modules.estimator_guide.model import BuildupComponent, Measure, MeasureBucket, ScopeItem

    def bu(item, role, unit, basis="area_sf", waste=0.0, coverage=None):
        return BuildupComponent(key=f"b-{item[:6]}", item=item, role=role, unit=unit, basis=basis, waste_pct=waste, coverage=coverage)
    return WorksheetModel(project_id=f"report-{units}", units_system=units, scope_items=[
        ScopeItem(id="SI-a", finish_tag="LVT-9", measure=Measure(area_sf=1000.37, perimeter_lf=120.0),
                  measure_by=[MeasureBucket(floor="1st Floor", room="101 Lobby", area_sf=1000.37, perimeter_lf=120.0)],
                  buildup=[bu("Plank", "finish", "sf", waste=0.1), bu("Broadloom", "finish", "sy"),
                           bu("Edge trim", "base", "lf", basis="perimeter_lf"), bu("Adhesive", "adhesive", "gal", coverage=200),
                           bu("Plank labor", "labor", "sf")])])


def test_condition_report_is_metric_on_every_tab(tmp_path):
    import condition_report
    books = {}
    for u in ("imperial", "metric"):
        path = tmp_path / f"{u}.xlsx"
        condition_report.export(_report_model(u), str(path), units=u)
        books[u] = openpyxl.load_workbook(path)

    def table(book, name):
        rows = [r for r in book[name].iter_rows(values_only=True)]
        head_at = next(i for i, r in enumerate(rows) if r[0] in ("Condition", "Item"))
        head = rows[head_at]
        return head, [dict(zip(head, r)) for r in rows[head_at + 1:]]
    hi, ci = table(books["imperial"], "Conditions")
    hm, cm = table(books["metric"], "Conditions")
    assert "Area SF" in hi and "Area m²" in hm and "Perimeter m" in hm and "Area SF" not in hm
    assert cm[0]["Area m²"] == pytest.approx(ci[0]["Area SF"] * M2, abs=0.01)
    assert cm[0]["Perimeter m"] == pytest.approx(ci[0]["Perimeter LF"] * M, abs=0.01)
    _, li = table(books["imperial"], "Lines")
    _, lm = table(books["metric"], "Lines")
    item = lambda rows, name: next(r for r in rows if r["Item"] == name)
    assert item(li, "Plank")["Unit"] == "sf" and item(lm, "Plank")["Unit"] == "m²"
    assert item(lm, "Plank")["Order qty"] == pytest.approx(item(li, "Plank")["Order qty"] * M2, abs=0.01)
    assert item(lm, "Plank")["Base qty"] == pytest.approx(item(li, "Plank")["Base qty"] * M2, abs=0.01)
    assert item(lm, "Plank")["Waste qty"] == pytest.approx(item(li, "Plank")["Waste qty"] * M2, abs=0.01)
    assert item(lm, "Plank")["Basis"] == "area_m2"
    assert item(lm, "Adhesive")["Unit"] == "gal" and item(lm, "Adhesive")["Order qty"] == item(li, "Adhesive")["Order qty"]
    assert item(lm, "Adhesive")["Coverage"] == pytest.approx(200 * M2, abs=0.01)
    assert item(lm, "Broadloom")["Unit"] == "m²"
    assert item(lm, "Broadloom")["Order qty"] == pytest.approx(item(li, "Broadloom")["Order qty"] * M2SY, abs=0.01)
    assert item(lm, "Edge trim")["Unit"] == "m"
    assert item(lm, "Edge trim")["Order qty"] == pytest.approx(item(li, "Edge trim")["Order qty"] * M, abs=0.01)
    for ws in books["metric"].worksheets:
        for row in ws.iter_rows(values_only=True):
            for v in row:
                assert v not in ("sf", "sy", "lf", "SF", "LF", "SY"), (ws.title, row)


def test_bid_sheet_metric_converts_quantities_and_prices_to_the_same_total(tmp_path):
    import bidsheet_export
    sheets = {}
    for u, (m, _) in _both().items():
        path = tmp_path / f"{u}.xlsx"
        summary = bidsheet_export.export(m, str(path), pricing=FEED, units=u)
        sheets[u] = (summary, openpyxl.load_workbook(path, data_only=True)["Bid Sheet"])
    (si, wi), (sm, wm) = sheets["imperial"], sheets["metric"]
    assert si["bid_total"] == sm["bid_total"]
    rows = lambda ws: {ws[f"A{r}"].value: [ws.cell(r, c).value for c in range(1, 9)] for r in range(14, ws.max_row + 1) if ws[f"D{r}"].value}
    ri, rm = rows(wi), rows(wm)
    assert ri["Plank"][3] == "sf" and rm["Plank"][3] == "m²" and rm["Broadloom"][3] == "m²" and rm["Edge trim"][3] == "m"
    assert rm["Plank"][2] == pytest.approx(ri["Plank"][2] * M2, abs=1e-3)
    assert rm["Broadloom"][2] == pytest.approx(ri["Broadloom"][2] * M2SY, abs=1e-3)
    # the cached extension (what the formula computes) is the same cents in both systems
    for item in ("Plank", "Broadloom", "Edge trim", "Plank labor"):
        assert rm[item][7] == ri[item][7], item
    assert wi["H6"].value == wm["H6"].value


def test_proposal_itemizes_metric_lines():
    import proposal_export
    ctx = {u: proposal_export.build_context(m, {}, {}, p) for u, (m, p) in _both().items()}
    mats = {u: {l["id"]: l for l in c["material_lines"]} for u, c in ctx.items()}
    assert mats["imperial"]["B"]["unit"] == "sy" and mats["metric"]["B"]["unit"] == "m²"
    assert mats["metric"]["B"]["qty"] == pytest.approx(71.36 * M2SY, abs=1e-6)
    assert mats["metric"]["B"]["extended"] == mats["imperial"]["B"]["extended"]
    html_m = "".join(s for s in [proposal_export.render_html(ctx["metric"])] if isinstance(s, str))
    assert " sy<" not in html_m and ">sy<" not in html_m and ">sf<" not in html_m
    assert ctx["metric"]["totals"]["bid_total"] == ctx["imperial"]["totals"]["bid_total"]


def test_canvas_wall_chip_is_one_unit_system():
    import canvas_export
    shape = {"measure_role": "surface_area", "height_ft": 4, "computed": {"area_sf": 93.6, "perimeter_lf": 23.6}}
    cond = {"finish_tag": "WT-1"}
    assert canvas_export._describe(shape, cond, "imperial").endswith("(23.6 LF × 4')")
    metric = canvas_export._describe(shape, cond, "metric")
    assert metric.endswith("(7.2 m × 1.22 m)") and "'" not in metric


def test_unit_system_follows_project_then_canvas_then_company():
    import export_units
    m = WorksheetModel(project_id="u", units_system="metric")
    assert export_units.system(m, {}, {}) == "metric"
    imp = WorksheetModel(project_id="u")
    assert export_units.system(imp, {"units": "metric"}, {}) == "metric"
    assert export_units.system(imp, {}, {"units_system": "metric"}) == "metric"
    assert export_units.system(imp, {"units": "imperial"}, {"units_system": "metric"}) == "imperial"
    assert export_units.system(imp, {}, {}) == "imperial"
    assert math.isclose(export_units.price(3.5, "sf", "metric") * export_units.qty(100, "sf", "metric")[0], 350)


# ── the bid sheet as a file people open and print (QA: a blank total in previews, 7 A4 pages, Area counting walls) ──
def test_bid_sheet_formulas_carry_cached_values_and_print_one_page_wide(tmp_path):
    import bidsheet_export
    m, _ = _both()["imperial"]
    path = tmp_path / "bid.xlsx"
    summary = bidsheet_export.export(m, str(path), pricing=FEED)
    shown = openpyxl.load_workbook(path, data_only=True)["Bid Sheet"]     # what a non-calculating preview shows
    live = openpyxl.load_workbook(path)["Bid Sheet"]
    assert isinstance(live["H6"].value, str) and live["H6"].value.startswith("=")   # still a formula
    assert shown["H6"].value == pytest.approx(summary["bid_total"], abs=0.05)
    blanks = [c.coordinate for row in live.iter_rows() for c in row
              if isinstance(c.value, str) and c.value.startswith("=") and shown[c.coordinate].value is None
              and not (c.column in (8, 11) and shown.cell(c.row, 3).value is None)]   # Extended, Line bid
    assert not blanks, blanks
    assert live.page_setup.orientation == "landscape"
    assert live.page_setup.fitToWidth == 1 and live.page_setup.fitToHeight == 0
    assert live.sheet_properties.pageSetUpPr.fitToPage
    assert live.print_title_rows == "$13:$13"
    assert openpyxl.load_workbook(path).calculation.fullCalcOnLoad


def test_bid_sheet_evaluator_matches_excel_arithmetic():
    import bidsheet_export
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["A2"], ws["B1"], ws["B2"] = 100.5, 3.15, "Labor", "Material"
    ws["C1"], ws["C2"] = '=IF(AND(ISNUMBER(A1),ISNUMBER(A2)),ROUND(ROUND(A1,2)*A2,2),"")', '=IF(ISNUMBER(A9),A9*2,"")'
    ws["D1"] = '=SUMIF(B1:B2,"Labor",C1:C2)+CEILING(1.01,0.5)'
    ws["D2"] = "=IF(A2<1,A1/(1-A2),0)"           # the false branch is never evaluated (no division by zero)
    ws["D3"] = "=OTHER(A1)"                        # unknown: no cached value rather than a wrong one
    v = bidsheet_export.formula_values(ws)
    assert v["C1"] == 316.58 and v["C2"] == "" and v["D1"] == 318.08 and v["D2"] == 0 and "D3" not in v


def test_by_room_area_is_floor_area_not_wall():
    import bidsheet_export
    from modules.estimator_guide.model import Measure, MeasureBucket, ScopeItem
    m = WorksheetModel(project_id="rooms", scope_items=[
        ScopeItem(id="f", finish_tag="CPT-1", measure=Measure(area_sf=400),
                  measure_by=[MeasureBucket(floor="1", room="101", area_sf=400)]),
        # a wall-tile run: the commit books its surface into area_sf AND wall_sf (main's surface_area role)
        ScopeItem(id="w", finish_tag="WT-1", measure=Measure(area_sf=96, wall_sf=96),
                  measure_by=[MeasureBucket(floor="1", room="101", area_sf=96, wall_sf=96, perimeter_lf=24)])])
    rows = {r[2]: r for r in bidsheet_export.by_room_rows(m)}
    assert rows["CPT-1"][3] == 400 and rows["WT-1"][3] == 0 and rows["WT-1"][6] == 96
    metric = {r[2]: r for r in bidsheet_export.by_room_rows(m, "metric")}
    assert metric["CPT-1"][3] == pytest.approx(400 * M2, abs=0.01) and metric["CPT-1"][4] == "m²"
    assert metric["WT-1"][5] == pytest.approx(24 * M, abs=0.01)
