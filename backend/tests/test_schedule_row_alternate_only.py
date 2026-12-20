"""A schedule condition set to "Only in ALT 1" is priced in ALT 1 only: its schedule row never brings it back into the base.

Tester 2026-12-18 (blocker): the door schedule accepted, two DR-A openings measured against the schedule's three, each at
$100, DR-A set to "Only in ALT 1", 2% freight and 30% margin. The client preview showed a $1,535.00 base and a $145.71
deduct where the bid is a $1,097.86 base and a $291.43 add (both $1,389.29). The schedule-row fallback ("a schedule
condition with nothing measured carries the schedule's count") looked only at what the base measured, so DR-A, measured
only in the alternate, came back into the base at the schedule's three ($437.14), and ALT 1 read as 2 - 3 doors. The area
version left an empty LVT line in the base ("needs quantity") that dragged the priced share down.

Fictional project, tags and prices.
"""
import csv
import io
import json

import openpyxl
import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import BidAlternate, WorksheetModel

TOKEN = "test-agent-token"
SHEET = "fictional-set.pdf#2"
# DR-B is base work (four on the schedule, four counted); DR-A lives only in ALT 1 (three on the schedule, two measured)
BASE_DOORS = round(4 * 100 * 1.02 / 0.7, 2)          # 582.86
ALT_DOORS = round(2 * 100 * 1.02 / 0.7, 2)           # 291.43: what the tester expected for ALT 1
WRONG_BASE_DR_A = round(3 * 100 * 1.02 / 0.7, 2)     # 437.14: the schedule's three, wrongly in the base


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional clinic", "status": "in_review"}))
    model = WorksheetModel(project_id="p1", labor_margin_pct=30, material_margin_pct=30, freight_rate_pct=2,
                           alternates=[BidAlternate(id="alt-1", label="ALT 1", kind="add", description="Fictional add")])
    (tmp_path / "p1/model.json").write_text(json.dumps(model.model_dump(by_alias=True)))
    return TestClient(main.app)


def _counts(cond_id, n, prefix):
    return [{"id": f"{prefix}{i}", "sheet_id": SHEET, "condition_id": cond_id, "measure_role": "count",
             "verts_norm": [[0.05 * (i + 1), 0.2]], "computed": {"count": 1}} for i in range(n)]


def _doors(alternate=True, measured_alt=2):
    dr_a = {"id": "c-a", "finish_tag": "DR-A", "trade": "doors", "measure_kind": "count", "params": {}, "buildup": [],
            "schedule_row": {"title": "DOOR SCHEDULE", "marks": ["101", "102", "103"], "qty": 3, "qty_from": "schedule"}}
    if alternate:
        dr_a["alternate"] = "alt-1"
    dr_b = {"id": "c-b", "finish_tag": "DR-B", "trade": "doors", "measure_kind": "count", "params": {}, "buildup": [],
            "schedule_row": {"title": "DOOR SCHEDULE", "marks": ["201", "202", "203", "204"], "qty": 4, "qty_from": "schedule"}}
    return {"sheets": [{"sheet_id": SHEET}], "conditions": [dr_a, dr_b],
            "shapes": _counts("c-a", measured_alt, "a") + _counts("c-b", 4, "b")}


def _commit(client, doc):
    rev = client.get("/api/projects/p1/canvas/annotations/rev").json().get("rev")
    r = client.put("/api/projects/p1/canvas/annotations", json=dict(doc, base_rev=rev) if rev else doc)
    assert r.status_code == 200, r.text
    r = client.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200, r.text
    return r.json()


def _price(client, label, price):
    r = client.post("/api/projects/p1/edit", json={"target": "finish_price", "id": "", "fields": {"label": label, "price": price}})
    assert r.status_code == 200, r.text


def _priced(client):
    return client.get("/api/projects/p1/priced-estimate?optional=1").json()


def _alt(priced, label="ALT 1"):
    return next(a for a in priced["alternates"] if a["label"] == label)


def _assert_doors(priced):
    tags = [ln["finish_tag"] for ln in priced["lines"]]
    assert "DR-A" not in tags, [ln for ln in priced["lines"] if ln["finish_tag"] == "DR-A"]    # no base line for ALT-only work
    assert priced["totals"]["bid_total"] == BASE_DOORS, priced["totals"]
    assert priced["totals"]["unpriced"] == 0
    alt = _alt(priced)
    assert alt["sign"] == "add" and alt["total"] == ALT_DOORS, alt
    assert [(ln["item"], ln["base_qty"], ln["alt_qty"], ln["delta_qty"]) for ln in alt["lines"]] == [("DR-A", 0.0, 2.0, 2.0)], alt["lines"]


def test_doors_only_in_an_alternate_are_never_in_the_base_from_the_schedule(client):
    _commit(client, _doors())
    _price(client, "DR-A", 100)
    _price(client, "DR-B", 100)
    priced = _priced(client)
    _assert_doors(priced)
    # the wrong answer, for the record: the base would be DR-B + the schedule's three DR-A, and ALT 1 a deduct
    assert priced["totals"]["bid_total"] != round(BASE_DOORS + WRONG_BASE_DR_A, 2)
    m = pipeline.load_model("p1")
    dr_a = next(s for s in m.scope_items if s.finish_tag == "DR-A")
    assert dr_a.alternate_only and dr_a.measure.count is None
    assert [(a.alternate, a.count) for a in dr_a.alternate_measures] == [("alt-1", 2.0)]
    # the result survives a reload and a second send
    _commit(client, _doors())
    _assert_doors(_priced(client))


def test_without_the_alternate_the_schedule_row_and_the_count_still_price_the_base(client):
    """The same job with DR-A in the base: its two counted doors replace the schedule's three (the fallback's own rule)."""
    _commit(client, _doors(alternate=False))
    _price(client, "DR-A", 100)
    _price(client, "DR-B", 100)
    priced = _priced(client)
    assert priced["totals"]["bid_total"] == round(BASE_DOORS + ALT_DOORS, 2)
    assert {ln["finish_tag"]: ln["qty"] for ln in priced["lines"]}["DR-A"] == 2


def test_an_unmeasured_schedule_condition_only_in_an_alternate_waits_in_the_alternate(client):
    """Nothing counted yet: the schedule's three DR-A price in ALT 1 (from the schedule), never in the base."""
    _commit(client, _doors(measured_alt=0))
    _price(client, "DR-A", 100)
    _price(client, "DR-B", 100)
    priced = _priced(client)
    assert "DR-A" not in [ln["finish_tag"] for ln in priced["lines"]]
    assert priced["totals"]["bid_total"] == BASE_DOORS
    alt = _alt(priced)
    assert alt["total"] == WRONG_BASE_DR_A and [ln["alt_qty"] for ln in alt["lines"]] == [3.0], alt


def test_a_schedule_condition_deducted_by_an_alternate_is_deducted_from_its_schedule_count(client):
    """Nothing counted, DR-B in the base at the schedule's four, and ALT 1 deducts it: ALT 1 is minus those four."""
    doc = _doors(alternate=False, measured_alt=2)
    doc["shapes"] = [s for s in doc["shapes"] if s["condition_id"] != "c-b"]
    doc["conditions"][1]["deduct_alternates"] = ["alt-1"]
    _commit(client, doc)
    _price(client, "DR-A", 100)
    _price(client, "DR-B", 100)
    priced = _priced(client)
    by = {ln["finish_tag"]: ln for ln in priced["lines"]}
    assert by["DR-B"]["qty"] == 4 and by["DR-B"]["qty_from"] == "schedule"
    assert priced["totals"]["bid_total"] == round(BASE_DOORS + ALT_DOORS, 2)
    alt = _alt(priced)
    assert alt["sign"] == "deduct" and alt["total"] == -BASE_DOORS, alt


def test_the_preview_the_bid_sheet_the_csv_and_the_proposal_agree(client):
    import bidsheet_export as bx
    import proposal_export as px
    _commit(client, _doors())
    _price(client, "DR-A", 100)
    _price(client, "DR-B", 100)
    priced = _priced(client)
    # the client preview (the Bid tab's proposal HTML)
    html = client.get("/api/projects/p1/proposal?format=html").text
    assert f"${BASE_DOORS:,.2f}" in html and f"${ALT_DOORS:,.2f}" in html, html[-3000:]
    assert f"${BASE_DOORS + WRONG_BASE_DR_A:,.2f}" not in html and "DEDUCT" not in html
    ctx = px.build_context(pipeline.load_model("p1"), {"name": "Fictional clinic"}, {}, priced)
    assert ctx["totals"]["bid_total"] == BASE_DOORS
    assert {a["label"]: a["total"] for a in ctx["alternates"]} == {"ALT 1": ALT_DOORS}
    # the bid sheet: DR-A is not booked on the base sheet; its alternates tab carries the add
    r = client.get("/api/projects/p1/bidsheet")
    assert r.status_code == 200, r.text[:300]
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    base = wb[bx.SHEET]
    assert not any(str(c.value or "").startswith("DR-A") for row in base.iter_rows() for c in row)
    alts = wb[bx.ALT_SHEET]
    summary = {alts.cell(row=i, column=1).value: alts.cell(row=i, column=4).value
               for i in range(1, alts.max_row + 1) if alts.cell(row=i, column=3).value in ("ADD", "DEDUCT")}
    assert summary == {"ALT 1": ALT_DOORS}, summary
    # the estimate CSV: DR-B in the base at its four; DR-A only under ALT 1, at its two, as an add
    r = client.get("/api/projects/p1/exports/takeoff.csv?prices=bid&view=estimate")
    assert r.status_code == 200, r.text[:300]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    alt_at = next(i for i, row in enumerate(rows) if row and row[0].startswith("ALT 1"))
    assert [row[4] for row in rows[:alt_at] if row and row[0] == "DR-B"] == ["4.0"]
    assert not [row for row in rows[:alt_at] if row and row[0] == "DR-A"], rows
    assert [float(row[8]) for row in rows[:alt_at] if row and row[0] == "Bid total"] == [BASE_DOORS]
    assert [row[4] for row in rows[alt_at:] if row and row[0] == "DR-A"] == ["2.0"]
    assert [float(row[8]) for row in rows[alt_at:] if row and row[0] == "ALT 1 ADD total"] == [ALT_DOORS]
    assert [row for row in rows if row and row[0] == "DR-B"], rows


# ── the area version: LVT drawn only in ALT 1, on a room finish schedule's row ──

_LVT_BU = [{"key": "f", "item": "Fictional LVT field", "role": "finish", "unit": "sf"}]


def _lvt(shapes=True):
    lvt = {"id": "c-lvt", "finish_tag": "LVT-1", "flooring_type": "lvt", "alternate": "alt-1", "buildup": _LVT_BU,
           "schedule_row": {"title": "ROOM FINISH SCHEDULE", "text": "Finish legend · LUXURY VINYL TILE"}}
    doors = _doors(alternate=False, measured_alt=0)
    doors["conditions"] = [doors["conditions"][1]]                         # DR-B: the base
    doors["conditions"].append(lvt)
    if shapes:
        doors["shapes"].append({"id": "r1", "condition_id": "c-lvt", "measure_role": "floor_area",
                                "computed": {"area_sf": 100.0, "perimeter_lf": 40.0}})
    return doors


def _assert_lvt(priced):
    assert "LVT-1" not in [ln["finish_tag"] for ln in priced["lines"]], priced["lines"]      # no empty base line
    assert not [ln for ln in priced["lines"] if ln.get("needs_qty")]
    assert priced["totals"]["unpriced"] == 0 and priced["totals"]["bid_total"] == BASE_DOORS
    alt = _alt(priced)
    assert alt["sign"] == "add" and alt["total"] == round(100 * 2 * 1.02 / 0.7, 2) and alt["unpriced"] == 0, alt


def test_an_area_only_in_an_alternate_leaves_no_empty_base_line(client):
    _commit(client, _lvt())
    _price(client, "DR-B", 100)
    _price(client, "Fictional LVT field", 2)
    _assert_lvt(_priced(client))
    m = pipeline.load_model("p1")
    lvt = next(s for s in m.scope_items if s.finish_tag == "LVT-1")
    assert lvt.alternate_only and lvt.measure.area_sf is None
    assert not any(ln.scope_item_ref == lvt.id for ln in m.estimate_lines)
    _commit(client, _lvt())                                                 # a reload / second send changes nothing
    _assert_lvt(_priced(client))
