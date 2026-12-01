"""Steel is bought by weight: a linear condition's lb/ft and a count's lb each turn LF / EA into lb and tons, priced to the cent.
Pass 2 steel check: a ton-priced item on a linear condition had no way to get tons from the takeoff."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import costbook
import main
import store
import steel_weight
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    path = tmp_path / "projects/p1"
    path.mkdir(parents=True)
    (path / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional steel project", "status": "in_review"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0,
                                            freight_rate_pct=0, tax_rate_pct=0))
    costbook.put("items", "beamton", {"name": "Fictional beam by the ton", "unit": "ton", "unit_cost": 2180})
    costbook.put("items", "platelb", {"name": "Fictional base plate by the pound", "unit": "lb", "unit_cost": 1.35})
    return TestClient(main.app)


def row(item, ref, unit, basis):
    return {"item": item, "role": "finish", "unit": unit, "basis": basis, "cost_item_ref": ref, "cost_category": "material"}


def commit(client, conds, shapes):
    assert put_ann(client, {"conditions": conds, "shapes": shapes}).status_code == 200
    r = client.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200, r.text
    return client.post("/api/projects/p1/priced-estimate").json()


def beam(**extra):
    return {"id": "b1", "finish_tag": "W14-BM", "trade": "structural steel", "measure_kind": "linear",
            "buildup": [row("Fictional beam by the ton", "beamton", "ton", "perimeter_lf")], **extra}


RUN = [{"id": "s1", "condition_id": "b1", "measure_role": "linear", "computed": {"perimeter_lf": 484.433382}}]


def test_lb_per_ft_prices_a_ton_item_to_the_cent(client):
    line = commit(client, [beam(weight_lb_per_ft=30)], RUN)["lines"][0]
    # 484.433382 LF x 30 lb/ft = 14,533.00 lb = 7.2665 ton, stated to the hundredth (7.27) like every carrier quantity
    assert line["qty"] == 7.27 and line["unit"] == "ton"
    assert line["extended"] == pytest.approx(7.27 * 2180, abs=0.005) == pytest.approx(15848.60)


def test_a_lb_priced_item_takes_pounds(client):
    c = beam(weight_lb_per_ft=30)
    c["buildup"] = [row("Fictional base plate by the pound", "platelb", "lb", "perimeter_lf")]
    line = commit(client, [c], RUN)["lines"][0]
    assert line["qty"] == 14532.99 or line["qty"] == 14533.0 or abs(line["qty"] - 14533.0) < 0.02
    assert line["extended"] == pytest.approx(round(line["qty"] * 1.35, 2))


def test_no_weight_is_needs_weight_never_lf_as_tons(client):
    line = commit(client, [beam()], RUN)["lines"][0]
    assert line["qty"] is None and line["needs_qty"] is True
    assert "Needs weight (lb/ft)" in line["quantity_path"]["rationale"]
    # the NWD designation leaves the weight empty: the same answer
    nwd = steel_weight.parse_designation("W14X(NWD)")
    assert nwd["weight_lb_per_ft"] is None
    line = commit(client, [beam(weight_designation="W14X(NWD)")], RUN)["lines"][0]
    assert line["qty"] is None and "Needs weight" in line["quantity_path"]["rationale"]


def test_counts_use_each_weighs(client):
    c = {"id": "b1", "finish_tag": "BP-1", "trade": "structural steel", "measure_kind": "count", "each_lb": 62.5,
         "buildup": [row("Fictional beam by the ton", "beamton", "ton", "count")]}
    shapes = [{"id": f"s{i}", "condition_id": "b1", "measure_role": "count", "computed": {"count": 1}} for i in range(8)]
    line = commit(client, [c], shapes)["lines"][0]
    assert line["qty"] == 0.25 and line["extended"] == pytest.approx(545.0)      # 8 x 62.5 lb = 500 lb = 0.25 ton
    del c["each_lb"]
    line = commit(client, [c], shapes)["lines"][0]
    assert line["qty"] is None and "Needs weight (each weighs lb)" in line["quantity_path"]["rationale"]


def test_a_plain_lf_row_is_untouched_by_weight(client):
    c = beam(weight_lb_per_ft=30)
    c["buildup"] = [row("Fictional beam by the ton", "beamton", "lf", "perimeter_lf")]
    line = commit(client, [c], RUN)["lines"][0]
    assert line["qty"] == 484.43 and line["unit"] == "lf"


def test_designations():
    p = steel_weight.parse_designation
    assert p("W14X22")["weight_lb_per_ft"] == 22 and p("w14 x 30")["weight_lb_per_ft"] == 30
    assert p("C10X15.3")["weight_lb_per_ft"] == 15.3 and p("MC12X10.6")["weight_lb_per_ft"] == 10.6
    assert p("W14X(NWD)")["weight_lb_per_ft"] is None and "NWD" in p("W14X(NWD)")["reason"]
    assert p("HSS6X6X1/4")["weight_lb_per_ft"] == 19.02 and p("HSS8X4X1/4")["weight_lb_per_ft"] == 19.02
    assert p("HSS4X4X3/8")["weight_lb_per_ft"] == 17.27
    assert p("L4X4X3/8")["weight_lb_per_ft"] == 9.8 and p("L4X4X0.375")["weight_lb_per_ft"] == 9.8
    assert p("PIPE4STD")["weight_lb_per_ft"] == 10.79 and p("PIPE1-1/2STD")["weight_lb_per_ft"] == 2.72
    assert p("PL1/2X8")["weight_lb_per_ft"] == 13.61
    for unknown in ("HSS7X7X1/4", "L6X4X3/8", "XYZ", ""):
        r = p(unknown)
        assert r["weight_lb_per_ft"] is None and r["reason"], unknown


def test_the_weight_endpoint_answers_without_an_account(client):
    r = client.get("/api/steel/weight", params={"designation": "W14X30"})
    assert r.status_code == 200 and r.json()["weight_lb_per_ft"] == 30
    r = client.get("/api/steel/weight", params={"designation": "W14X(NWD)"})
    assert r.status_code == 200 and r.json()["weight_lb_per_ft"] is None


def test_exports_show_lf_weight_pounds_and_tons(client):
    import takeoff_export, condition_report
    commit(client, [beam(weight_lb_per_ft=30)], RUN)
    model = pipeline.load_model("p1")
    priced = client.post("/api/projects/p1/priced-estimate").json()
    data = takeoff_export.build(model, priced, prices="cost")
    head, *body = takeoff_export.rows(data)
    line = dict(zip(head, body[0]))
    assert line["perimeter_lf"] == pytest.approx(484.433382) and line["weight_lb_per_ft"] == 30
    assert line["total_lb"] == pytest.approx(14533, abs=1) and line["total_tons"] == pytest.approx(7.2665, abs=0.001)
    est = takeoff_export.estimate_rows(data)
    assert "484.43 LF × 30 lb/ft = 14,533 lb" in est[1][-1]
    cond = condition_report.condition_rows(model)[0]
    assert cond["weight_lb_per_ft"] == 30 and cond["total_lb"] == pytest.approx(14533, abs=1) and cond["total_tons"] == pytest.approx(7.2665, abs=0.002)
    # no weight stated: blank, never zero
    commit(client, [beam()], RUN)
    cond = condition_report.condition_rows(pipeline.load_model("p1"))[0]
    assert cond["weight_lb_per_ft"] == "" and cond["total_lb"] == ""
