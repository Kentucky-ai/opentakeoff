"""The Condition Report — every condition's finish, supporting materials and labor, in Excel.

Conditions and their materials are only useful together if they report together in Excel.
The canvas workbook is quantities-only (labor is an estimate line,
not a build-up row) and the bid sheet books onto the template's fixed catalog rows, so neither one answered
"what does each condition need, line by line, and what do I order."

What has to hold:
  · every condition's lines appear, labor included, tied to the condition by name;
  · the buy list aggregates from BASE quantities and divides by coverage ONCE — summing each
    condition's rounded-up containers would invent containers nobody needs, and the error grows
    with every twin;
  · no dollars, ever;
  · the flat sheet is genuinely flat (one row per line) so it pivots in Excel without cleanup.
"""
import openpyxl
import pytest

import condition_report as cr
from modules.estimator_guide.model import (
    BuildupComponent, FlooringType, Measure, MeasureBucket, ScopeItem, ScopeStatus, WorksheetModel,
)


def _bu(item, role, unit="gal", basis="area_sf", waste=0.0, coverage=None):
    return BuildupComponent(key=f"b-{item[:6]}", item=item, role=role, unit=unit, basis=basis,
                            waste_pct=waste, coverage=coverage)


@pytest.fixture
def model():
    """A family (sheet vinyl on two decks, sharing an adhesive) plus a carpet-tile condition —
    the shape that makes the buy-list rounding rule matter."""
    m = WorksheetModel(project_id="p1", project_name="Sample Office Building")
    m.scope_items = [
        ScopeItem(id="SI-a", finish_tag="SV-1 — 1st Floor", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=4120, perimeter_lf=420, substrate="concrete"),
                  measure_by=[MeasureBucket(floor="1st Floor", room="101 Lobby", area_sf=420),
                              MeasureBucket(floor="1st Floor", room="103 Corridor", area_sf=3700)],
                  buildup=[_bu("sheet vinyl", "finish", unit="sf", waste=0.08),
                           _bu("epoxy MVB", "moisture_barrier", coverage=200),
                           _bu("Adhesive - ECO 373", "adhesive", coverage=185),
                           _bu("Sheet vinyl labor", "labor", unit="sf", basis="area_sf")]),
        ScopeItem(id="SI-b", finish_tag="SV-1 — 2nd Floor", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=3880, perimeter_lf=390, substrate="gypcrete"),
                  measure_by=[MeasureBucket(floor="2nd Floor", room="202 Corridor", area_sf=3880)],
                  buildup=[_bu("sheet vinyl", "finish", unit="sf", waste=0.08),
                           _bu("Mapei Primer L", "primer", coverage=600),
                           _bu("Adhesive - ECO 373", "adhesive", coverage=185),
                           _bu("Sheet vinyl labor", "labor", unit="sf", basis="area_sf")]),
        ScopeItem(id="SI-c", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile,
                  status=ScopeStatus.present, measure=Measure(area_sf=900),
                  measure_by=[MeasureBucket(floor="1st Floor", room="105 Office", area_sf=900)],
                  buildup=[_bu("carpet tile", "finish", unit="sf", waste=0.05),
                           _bu("Adhesive - ECO 373", "adhesive", coverage=250),
                           _bu("Carpet tile labor", "labor", unit="sy", basis="area_sf")]),
    ]
    return m


def test_every_condition_reports_its_lines_including_labor(model):
    rows = cr.rows(model)
    assert rows, "the report has lines"
    by_cond = {}
    for r in rows:
        by_cond.setdefault(r["condition"], []).append(r)
    assert set(by_cond) == {"SV-1 — 1st Floor", "SV-1 — 2nd Floor", "CPT-1"}
    for tag, rs in by_cond.items():
        kinds = {r["kind"] for r in rs}
        assert "Material" in kinds, f"{tag}: no materials"
        assert "Labor" in kinds, f"{tag}: no labor line — the whole point of the report"
    # the finish reads first within a condition, then what goes under it, then labor
    first = by_cond["SV-1 — 1st Floor"][0]
    assert first["role"] == "finish"
    assert by_cond["SV-1 — 1st Floor"][-1]["kind"] == "Labor"
    # each variant carries only ITS differing material
    first_items = {r["item"] for r in by_cond["SV-1 — 1st Floor"]}
    second_items = {r["item"] for r in by_cond["SV-1 — 2nd Floor"]}
    assert "epoxy MVB" in first_items and "epoxy MVB" not in second_items
    assert "Mapei Primer L" in second_items and "Mapei Primer L" not in first_items


def test_a_twins_variant_label_is_reported_as_its_own_column(model):
    rows = cr.rows(model)
    got = {(r["condition"], r["variant"]) for r in rows}
    assert ("SV-1 — 2nd Floor", "2nd Floor") in got
    assert ("CPT-1", "") in got, "a condition with no variant reports a blank, not a guess"


def test_order_quantity_carries_waste_and_coverage(model):
    rows = cr.rows(model)
    finish = next(r for r in rows if r["condition"] == "SV-1 — 1st Floor" and r["role"] == "finish")
    assert finish["base_qty"] == pytest.approx(4120, abs=1)
    assert finish["waste_pct"] == pytest.approx(8, abs=0.01)
    assert finish["order_qty"] == pytest.approx(4120 * 1.08, abs=1)
    adh = next(r for r in rows if r["condition"] == "SV-1 — 1st Floor" and r["role"] == "adhesive")
    assert adh["coverage"] == 185
    assert adh["order_qty"] == pytest.approx(4120 / 185, abs=1), "gallons, not square feet"


def test_the_buy_list_divides_by_coverage_once_across_conditions(model):
    """The rule that matters. Three conditions share one adhesive; per-condition each rounds up a
    partial container, and summing those invents containers. The buy list must aggregate the
    waste-adjusted BASE and divide once."""
    import math
    rows = cr.rows(model)
    per_cond = [r["order_qty"] for r in rows if r["item"] == "Adhesive - ECO 373"]
    assert len(per_cond) == 3
    buys = {b["item"]: b for b in cr.buy_list(model)}
    adh = buys["Adhesive - ECO 373"]
    honest = math.ceil(4120 / 185 + 3880 / 185 + 900 / 250)
    assert adh["order_qty"] == pytest.approx(honest, abs=1)
    assert adh["order_qty"] <= sum(per_cond) + 0.01, "never MORE than the per-condition sum"
    assert "SV-1 — 1st Floor" in adh["conditions"] and "CPT-1" in adh["conditions"]
    # labor never reaches the buy list
    assert not any("labor" in b["item"].lower() for b in cr.buy_list(model))


def test_condition_rows_carry_the_measured_side(model):
    rows = {r["condition"]: r for r in cr.condition_rows(model)}
    a = rows["SV-1 — 1st Floor"]
    assert a["area_sf"] == 4120 and a["perimeter_lf"] == 420
    assert a["substrate"] == "concrete"
    assert a["variant"] == "1st Floor"
    assert a["floors"] == "1st Floor"
    assert a["rooms"] == 2
    assert a["material_lines"] >= 3 and a["labor_lines"] >= 1


def test_workbook_has_the_five_tabs_and_a_flat_filterable_lines_sheet(model, tmp_path):
    out = str(tmp_path / "cr.xlsx")
    summary = cr.export(model, out, record={"project_name": "Sample Office Building"})
    assert summary["lines"] == len(cr.rows(model))
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["Lines", "Conditions", "Buy list", "Labor", "By floor"]
    ws = wb["Lines"]
    # row 1 is the note, row 2 the header, and the header is filtered + frozen so it is usable
    assert "Sample Office Building" in str(ws["A1"].value)
    hdr = [c.value for c in ws[2]]
    assert hdr[:6] == ["Condition", "Variant", "Type", "Kind", "Role", "Item"]
    assert ws.auto_filter.ref and ws.freeze_panes == "A3"
    # flat: every data row carries its condition, so a pivot needs no cleanup
    data = [[c.value for c in r] for r in ws.iter_rows(min_row=3)]
    assert data and all(r[0] for r in data), "no blank condition cells to fill down"
    assert len(data) == summary["lines"]
    # and the By floor tab reconciles the way the bid sheet's does
    f = wb["By floor"]
    fh = [c.value for c in f[2]]
    assert fh[:4] == ["Condition", "Item", "Kind", "Unit"]
    assert fh[-2:] == ["Floors ∑", "Job"]
    for r in f.iter_rows(min_row=3, values_only=True):
        floors_sum, job = r[-2], r[-1]
        if job is not None and floors_sum is not None:
            assert floors_sum >= job - 0.01, f"{r[1]}: floors {floors_sum} < job {job}"


def test_the_report_is_dollar_free(model, tmp_path):
    """Everything upstream of the bid sheet is quantities-only. A price leaking into a report
    that gets emailed is the failure mode this pins."""
    out = str(tmp_path / "cr.xlsx")
    cr.export(model, out)
    wb = openpyxl.load_workbook(out)
    banned = ("$", "price", "cost", "margin", "markup", "unit cost", "extended")
    for name in wb.sheetnames:
        ws = wb[name]
        for row in ws.iter_rows(values_only=True):
            for v in row:
                if isinstance(v, str):
                    low = v.lower()
                    for b in banned:
                        assert b not in low, f"{name}: {v!r} carries {b!r}"


def test_a_model_with_no_buckets_still_reports(model, tmp_path):
    """A parsed or hand-typed project never went through the canvas, so it has no floor data —
    the report must still produce its four core tabs."""
    for si in model.scope_items:
        si.measure_by = []
    out = str(tmp_path / "cr.xlsx")
    summary = cr.export(model, out)
    assert summary["floors"] == []
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["Lines", "Conditions", "Buy list", "Labor"]


def test_pack_size_parses_only_a_matching_unit_count():
    assert cr._pack_size("4 gal pail") == 4
    assert cr._pack_size("1 gal jug") == 1
    assert cr._pack_size("5 gal pail") == 5
    # a product that lists both sizes buys the LARGEST: 25 gal is 7 pails, not 25 jugs
    assert cr._pack_size("1 gal / 4 gal pail") == 4
    assert cr._pack_size("Ultrabond ECO 399 (1 gal / 4 gal pail)") == 4
    assert cr._pack_size("Ultrabond ECO 399 (4-gal pail)") == 4      # pail-native hyphenated label
    assert cr._pack_size("Primer L (5-gal pail)") == 5
    assert cr._pack_size("25 lb bag") is None, "a weight is a different dimension"
    assert cr._pack_size("30 SqY roll") is None
    assert cr._pack_size("") is None


def test_labor_always_carries_a_number(model):
    """Labor must ALWAYS carry a number. An allowance/manual labor line
    with no entered quantity derives one from the condition's measure (sf = area, sy = area/9,
    lf = perimeter, ls = 1), marked assumed — never a blank that slips through to the bid."""
    si = model.scope_items[-1]   # CPT-1, area 900
    si.buildup.append(_bu("Floor prep labor", "labor", unit="sf", basis="manual"))
    si.buildup.append(_bu("Trench leveling labor", "labor", unit="ls", basis="manual"))
    rows = [r for r in cr.rows(model) if r["kind"] == "Labor"]
    assert rows and all(r["order_qty"] is not None for r in rows), "no labor row is ever blank"
    prep = next(r for r in rows if r["item"] == "Floor prep labor")
    assert prep["order_qty"] == pytest.approx(900) and prep["assumed"] is True
    assert prep["base_qty"] == pytest.approx(900), "base fills too — no blank fields"
    lump = next(r for r in rows if r["item"] == "Trench leveling labor")
    assert lump["order_qty"] == 1.0 and lump["assumed"] is True
    # a labor line the engine COULD quantify is untouched — real numbers are never overwritten
    real = next(r for r in rows if r["condition"] == "SV-1 — 1st Floor")
    assert real["assumed"] is False and real["order_qty"] == pytest.approx(4120, abs=1)
    # and the By floor Job column carries the assumed number as well
    floors = cr._floors(model)
    job = {(r["condition"], r["item"]): r["job"] for r in cr._by_floor(model, floors)}
    assert job[("CPT-1", "Floor prep labor")] == pytest.approx(900)
    assert job[("CPT-1", "Trench leveling labor")] == 1.0


def test_lines_break_out_actual_vs_waste(model):
    """Every line shows the full breakdown: base (actual) → waste % → waste qty → order."""
    rows = cr.rows(model)
    finish = next(r for r in rows if r["condition"] == "SV-1 — 1st Floor" and r["role"] == "finish")
    assert finish["waste_qty"] == pytest.approx(4120 * 0.08, abs=0.5)
    adh = next(r for r in rows if r["condition"] == "SV-1 — 1st Floor" and r["role"] == "adhesive")
    assert adh["waste_qty"] == 0.0, "a no-waste line reports 0, not blank"


def test_buy_list_shows_actual_vs_order_vs_waste(model):
    buys = {b["item"]: b for b in cr.buy_list(model)}
    sv = buys["sheet vinyl"]
    assert sv["actual_qty"] == pytest.approx(8000, abs=1)
    assert sv["order_qty"] == pytest.approx(8000 * 1.08, abs=1)
    assert sv["waste_qty"] == pytest.approx(8000 * 0.08, abs=1)
    adh = buys["Adhesive - ECO 373"]
    actual = 4120 / 185 + 3880 / 185 + 900 / 250
    assert adh["actual_qty"] == pytest.approx(actual, abs=0.1)
    # order − actual = waste share plus the single container round-up, and never negative
    assert adh["waste_qty"] == pytest.approx(adh["order_qty"] - adh["actual_qty"], abs=0.01)
    assert adh["waste_qty"] >= 0


def test_workbook_labor_sheet_never_has_a_blank_qty(model, tmp_path):
    si = model.scope_items[-1]
    si.buildup.append(_bu("Floor prep labor", "labor", unit="sf", basis="manual"))
    out = str(tmp_path / "cr.xlsx")
    cr.export(model, out)
    wb = openpyxl.load_workbook(out)
    ws = wb["Labor"]
    hdr = [c.value for c in ws[2]]
    assert "Waste qty" in hdr and "Assumed" in hdr
    qty_col, assumed_col = hdr.index("Qty"), hdr.index("Assumed")
    seen_assumed = False
    for r in ws.iter_rows(min_row=3, values_only=True):
        assert r[qty_col] is not None, f"{r[3]}: blank labor qty"
        seen_assumed = seen_assumed or r[assumed_col] == "yes"
    assert seen_assumed, "the defaulted line is marked, not silently authoritative"
    lines_hdr = [c.value for c in wb["Lines"][2]]
    assert "Waste qty" in lines_hdr
    buy_hdr = [c.value for c in wb["Buy list"][2]]
    assert "Actual qty" in buy_hdr and "Waste qty" in buy_hdr


def test_a_condition_whose_buildup_has_no_labor_row_reports_zero_labor(model):
    """A build-up REPLACES the recipe in run_takeoff, labor included — so a condition the
    estimator hand-built without a labor line explodes with no labor at all. That is a bid error
    waiting to happen, and the Conditions tab is where it becomes visible: labor_lines = 0."""
    si = model.scope_items[-1]
    si.buildup = [b for b in (si.buildup or []) if b.role != "labor"]
    rows = {r["condition"]: r for r in cr.condition_rows(model)}
    assert rows["CPT-1"]["labor_lines"] == 0
    assert rows["SV-1 — 1st Floor"]["labor_lines"] >= 1
