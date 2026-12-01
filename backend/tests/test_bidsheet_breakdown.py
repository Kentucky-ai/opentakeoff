"""Bid-sheet breakdown by floor and room (2026-08-03).

The bid stays on `O.G. Bid Sheet` — a fixed catalog of named rows with the company's rates and
Ext formulas, so two floors of one finish necessarily book onto the SAME row. The split lives on two
appended tabs instead, and they carry RAW QUANTITIES ONLY: container rounding (4-gal pails,
25-lb bags) does not sum per floor, so it stays on the priced sheet where there is one answer.

What has to hold:
  · the commit records WHERE each quantity was traced (floor = a twin's variant_label else the
    sheet's level; room = the shape's label) and the buckets sum back to the measure;
  · the tabs never touch the priced sheet — no rates copied, no spares consumed;
  · a model with no buckets (parsed or typed, never traced) exports exactly as it did before.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Sample Office Building"}))
    return TestClient(main.app), tmp_path


def _shape(sid, cond, sheet, sf, label=None, role="floor_area", lf=0.0):
    s = {"id": sid, "condition_id": cond, "sheet_id": sheet, "measure_role": role,
         "computed": {"area_sf": sf, "perimeter_lf": lf}}
    if label:
        s["label"] = label
    return s


# Two floors of sheet vinyl (a family) plus a VCT that lives only on L1. Rooms come off the
# shape labels; the L2 sheet is filed under a level, and the twin also carries a variant label.
DOC = {
    "sheet_levels": {"A.pdf#1": "Level 1", "A.pdf#2": "Level 2"},
    "shape_labels": ["101 Lobby", "103 Corridor", "202 Corridor", "204 Break"],
    "conditions": [
        {"id": "c1", "finish_tag": "SV-1 — 1st Floor", "flooring_type": "sheet_vinyl",
         "family_id": "fam-1", "variant_label": "1st Floor",
         "buildup": [{"key": "b1", "item": "sheet vinyl", "role": "finish", "unit": "sf",
                      "basis": "area_sf", "waste_pct": 0.08}]},
        {"id": "c2", "finish_tag": "SV-1 — 2nd Floor", "flooring_type": "sheet_vinyl",
         "family_id": "fam-1", "variant_of": "c1", "variant_label": "2nd Floor",
         "buildup": [{"key": "b2", "item": "sheet vinyl", "role": "finish", "unit": "sf",
                      "basis": "area_sf", "waste_pct": 0.08, "origin_key": "b1", "inherited": True}]},
        {"id": "c3", "finish_tag": "VCT-1", "flooring_type": "vct", "buildup": []},
    ],
    "shapes": [
        _shape("s1", "c1", "A.pdf#1", 420, "101 Lobby"),
        _shape("s2", "c1", "A.pdf#1", 1180, "103 Corridor"),
        _shape("s3", "c1", "A.pdf#1", 2520),                      # unlabeled → Unassigned room
        _shape("s4", "c2", "A.pdf#2", 880, "202 Corridor"),
        _shape("s5", "c2", "A.pdf#2", 3000, "204 Break"),
        _shape("s6", "c3", "A.pdf#1", 500, "101 Lobby"),
    ],
}


def _model(c):
    return c.get("/api/projects/p1/model").json()


def test_commit_records_where_each_quantity_was_traced(client):
    c, _ = client
    put_ann(c, DOC)
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    items = {si["finish_tag"]: si for si in _model(c)["scope_items"]}

    first = items["SV-1 — 1st Floor"]
    # floor comes from the condition's variant label; rooms from the shape labels
    got = {(b["floor"], b["room"]): b["area_sf"] for b in first["measure_by"]}
    assert got == {("1st Floor", "101 Lobby"): 420.0,
                   ("1st Floor", "103 Corridor"): 1180.0,
                   ("1st Floor", "Unassigned"): 2520.0}
    # and the buckets sum back to the measure — one scope, one number
    assert round(sum(got.values()), 2) == first["measure"]["area_sf"] == 4120.0

    second = items["SV-1 — 2nd Floor"]
    assert {(b["floor"], b["room"]): b["area_sf"] for b in second["measure_by"]} == {
        ("2nd Floor", "202 Corridor"): 880.0, ("2nd Floor", "204 Break"): 3000.0}
    assert second["measure"]["area_sf"] == 3880.0


def test_floor_falls_back_to_the_sheet_level_then_unassigned(client):
    """A condition with no variant label is filed under the level its regions sit on; a sheet
    with no level at all buckets to Unassigned rather than inventing one."""
    c, _ = client
    doc = json.loads(json.dumps(DOC))
    doc["shapes"].append(_shape("s7", "c3", "A.pdf#9", 90, "Mech"))   # sheet has no level
    put_ann(c, doc)
    c.post("/api/projects/p1/canvas/commit")
    vct = next(si for si in _model(c)["scope_items"] if si["finish_tag"] == "VCT-1")
    got = {(b["floor"], b["room"]): b["area_sf"] for b in vct["measure_by"]}
    assert got == {("Level 1", "101 Lobby"): 500.0, ("Unassigned", "Mech"): 90.0}


def test_a_deduct_subtracts_from_its_own_bucket(client):
    c, _ = client
    doc = json.loads(json.dumps(DOC))
    doc["shapes"].append(_shape("s8", "c1", "A.pdf#1", 120, "101 Lobby", role="deduct"))
    put_ann(c, doc)
    c.post("/api/projects/p1/canvas/commit")
    first = next(si for si in _model(c)["scope_items"] if si["finish_tag"] == "SV-1 — 1st Floor")
    got = {(b["floor"], b["room"]): b["area_sf"] for b in first["measure_by"]}
    assert got[("1st Floor", "101 Lobby")] == 300.0        # 420 − 120, in the room it was cut from
    assert round(sum(got.values()), 2) == first["measure"]["area_sf"] == 4000.0


def test_re_sending_replaces_the_slices_rather_than_adding_to_them(client):
    """measure_by is an assignment like every other measure write — a moved or deleted region
    must not leave a phantom floor behind."""
    c, _ = client
    put_ann(c, DOC)
    c.post("/api/projects/p1/canvas/commit")
    doc = json.loads(json.dumps(DOC))
    doc["shapes"] = [s for s in doc["shapes"] if s["id"] != "s5"]      # 204 Break deleted
    put_ann(c, doc)
    c.post("/api/projects/p1/canvas/commit")
    second = next(si for si in _model(c)["scope_items"] if si["finish_tag"] == "SV-1 — 2nd Floor")
    rooms = {b["room"] for b in second["measure_by"]}
    assert rooms == {"202 Corridor"}
    assert second["measure"]["area_sf"] == 880.0


def test_a_variant_spanning_two_levels_is_reported_not_guessed(client):
    c, _ = client
    doc = json.loads(json.dumps(DOC))
    doc["shapes"].append(_shape("s9", "c2", "A.pdf#1", 200, "115 Stair"))   # L2 twin, traced on L1
    put_ann(c, doc)
    r = c.post("/api/projects/p1/canvas/commit").json()
    notes = r.get("bucket_notes") or []
    assert len(notes) == 1, notes
    n = notes[0]
    assert n["condition_id"] == "c2" and n["variant_label"] == "2nd Floor"
    assert n["sheet_levels"] == ["Level 1", "Level 2"]
    assert "2nd Floor" in n["note"]
    # the estimator's label still wins — everything is filed under it
    second = next(si for si in _model(c)["scope_items"] if si["finish_tag"] == "SV-1 — 2nd Floor")
    assert {b["floor"] for b in second["measure_by"]} == {"2nd Floor"}


def test_a_clean_commit_reports_no_notes(client):
    c, _ = client
    put_ann(c, DOC)
    assert "bucket_notes" not in c.post("/api/projects/p1/canvas/commit").json()


# ── the workbook ─────────────────────────────────────────────────────────────


def _export(c, tmp_path, name="bid.xlsx"):
    import bidsheet_export as bx
    from modules.estimator_guide.model import WorksheetModel
    model = WorksheetModel.model_validate(_model(c))
    out = str(tmp_path / name)
    return bx.export(model, out), out, bx


def test_by_floor_tab_columns_are_the_floors_and_rows_tie_to_the_priced_sheet(client, tmp_path):
    import openpyxl
    c, _ = client
    put_ann(c, DOC)
    c.post("/api/projects/p1/canvas/commit")
    summary, out, bx = _export(c, tmp_path)
    assert summary["breakdown"]["floors"] == ["1st Floor", "2nd Floor", "Level 1"]
    wb = openpyxl.load_workbook(out, data_only=False)
    assert "By Floor" in wb.sheetnames and "By Room" in wb.sheetnames
    ws = wb["By Floor"]
    header = [c_.value for c_ in ws[1]]
    assert header == ["Line item", "Unit", "1st Floor", "2nd Floor", "Level 1", "Floors ∑", "Job"]
    rows = [[c_.value for c_ in r] for r in ws.iter_rows(min_row=3)]
    assert rows, "the tab has line items"
    # every row names a line that is on the priced sheet, and the Total column is the sum
    # of the floor columns
    priced = openpyxl.load_workbook(out, data_only=False)[bx.SHEET]

    def clean(v):
        v = str(v or "")
        for f in ("[set price]", "[needs qty]", "[by owner]"):
            v = v.replace(f, "")
        return v.strip().lower()
    named = {clean(priced.cell(row=r, column=1).value) for r in range(1, priced.max_row + 1)}
    for r in rows:
        name, qtys, floors_sum, job = r[0], r[2:-2], r[-2], r[-1]
        assert str(name).strip().lower() in named, f"{name!r} is not a line on {bx.SHEET}"
        assert round(sum(q for q in qtys if q is not None), 2) == round(floors_sum, 2), name
        # containers round per floor, so the floors can only ever run AT or ABOVE the job
        if job is not None:
            assert floors_sum >= job - 0.01, f"{name}: floors {floors_sum} < job {job}"

    by_name = {str(r[0]).lower(): r for r in rows}
    # the sheet-vinyl finish: each floor's own SF + the estimator's 8% waste, and no container
    # rounding on a coverage-less line — so Floors ∑ equals the Job number exactly
    sv = by_name["sheet vinyl"]
    assert sv[2] == pytest.approx(4120 * 1.08, abs=1)
    assert sv[3] == pytest.approx(3880 * 1.08, abs=1)
    assert sv[4] is None, "sheet vinyl was never traced on Level 1"
    assert sv[-2] == pytest.approx(sv[-1], abs=0.01)
    # VCT only exists on Level 1
    vct = by_name["vct labor"]
    assert vct[2] is None and vct[3] is None and vct[4] == 500


def test_by_room_tab_lists_each_room_under_its_floor(client, tmp_path):
    import openpyxl
    c, _ = client
    put_ann(c, DOC)
    c.post("/api/projects/p1/canvas/commit")
    _, out, _ = _export(c, tmp_path)
    ws = openpyxl.load_workbook(out, data_only=False)["By Room"]
    rows = [[c_.value for c_ in r] for r in ws.iter_rows(min_row=2)]
    assert [r[:4] for r in rows if r[0] == "2nd Floor"] == [
        ["2nd Floor", "202 Corridor", "SV-1 — 2nd Floor", 880.0],
        ["2nd Floor", "204 Break", "SV-1 — 2nd Floor", 3000.0],
    ]
    # Unassigned sorts last within its floor
    first = [r[1] for r in rows if r[0] == "1st Floor"]
    assert first == ["101 Lobby", "103 Corridor", "Unassigned"]
    # and the rooms sum to the scope item's measure
    assert round(sum(r[3] for r in rows if r[2] == "SV-1 — 1st Floor"), 2) == 4120.0


def test_the_priced_sheet_is_untouched_by_the_breakdown(client, tmp_path):
    """No rates copied, no spare rows consumed, no formulas written: the Bid Total must be
    identical with and without the tabs."""
    import openpyxl
    c, _ = client
    put_ann(c, DOC)
    c.post("/api/projects/p1/canvas/commit")
    _, with_tabs, bx = _export(c, tmp_path, "with.xlsx")
    # export the same model with its buckets stripped — that is the pre-feature workbook
    from modules.estimator_guide.model import WorksheetModel
    stripped = WorksheetModel.model_validate(_model(c))
    for si in stripped.scope_items:
        si.measure_by = []
    plain = str(tmp_path / "plain.xlsx")
    summary = bx.export(stripped, plain)
    assert summary["breakdown"] == {"floors": [], "by_floor_rows": 0, "by_room_rows": 0}
    a = openpyxl.load_workbook(plain, data_only=False)
    b = openpyxl.load_workbook(with_tabs, data_only=False)
    assert a.sheetnames == [n for n in b.sheetnames if n not in ("By Floor", "By Room")]
    wa, wb_ = a[bx.SHEET], b[bx.SHEET]
    diffs = [(r, col) for r in range(1, wa.max_row + 1) for col in range(1, 12)
             if wa.cell(row=r, column=col).value != wb_.cell(row=r, column=col).value]
    assert not diffs, f"the priced sheet changed at {diffs[:5]}"


@pytest.mark.parametrize('trade,custom,heading', [('general',False,'Materials'),('flooring',False,'Flooring materials'),('general',True,'Flooring materials')])
def test_standard_sections_describe_general_materials_without_rewriting_company_templates(trade, custom, heading):
    import bidsheet_export,company_library,settings
    from modules.estimator_guide.model import WorksheetModel
    settings.update_settings(trades_in_scope=['flooring','paint'])   # a flooring company's built-in template
    template=company_library.builtin_template('estimate')
    if custom:template={**template,'id':'company-custom','builtin':False}
    lines=[{'id':'l1','scope_item_ref':'s1','finish_tag':'FC-200','trade':trade,'role':'finish',
            'item':'Fictional count allowance','qty':8,'unit':'ea','unit_price':100,'extended':800}]
    result=bidsheet_export.build_rows(WorksheetModel(project_id='p1'),{'lines':lines},template)
    assert result[0]['description']==heading
    assert result[1]['qty']==8 and result[1]['unit']=='ea' and result[1]['unit_price']==100
    assert template['sections'][0]['name']=='Flooring materials', 'export never mutates the library template'
