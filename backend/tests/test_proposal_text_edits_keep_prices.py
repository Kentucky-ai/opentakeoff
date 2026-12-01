"""Proposal text edits (inclusions, exclusions) never touch priced estimate lines (QA: an inclusion edit re-projected the
estimate from its scope items and a priced line went $473.69 -> $0). Reproduced through the real path: a canvas
condition with a company-costbook build-up, sent to the estimate (canvas/commit), priced, then the proposal's text edited
through POST /edit. Fictional fixtures."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import costbook
import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture(params=["parsed", "canvas_only"])
def client(request, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    project = tmp_path / "projects/p1"
    project.mkdir(parents=True)
    (project / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional proposal project"}))
    if request.param == "parsed":
        pipeline.save_model("p1", WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0,
                                                tax_rate_pct=0, freight_rate_pct=0))
    costbook.put("items", "fictpaint", {"name": "Fictional paint", "unit": "gal", "unit_cost": 47.369})
    return TestClient(main.app)


def _priced(client):
    r = client.post("/api/projects/p1/priced-estimate")
    assert r.status_code == 200, r.text
    return r.json()


def test_inclusion_and_exclusion_edits_keep_every_priced_line(client):
    ann = {"conditions": [{"id": "c", "finish_tag": "P-1", "trade": "paint", "measure_kind": "linear", "params": {"height_ft": 8},
                           "buildup": [{"key": "k1", "cost_item_ref": "fictpaint", "item": "Fictional paint", "unit": "gal",
                                        "role": "finish", "basis": "formula", "qty_formula": "perimeter_lf * height_ft", "coverage": 100}]}],
           "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear",
                       "computed": {"perimeter_lf": 125}}]}
    assert put_ann(client, ann).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    before = _priced(client)
    priced_lines = [(l["id"], l["qty"], l["extended"]) for l in before["lines"] if l.get("extended")]
    assert priced_lines and before["totals"]["bid_total"] > 0
    for target, fields in (("inclusion_add", {"text": "Fictional: prime and two finish coats"}),
                           ("exclusion_add", {"text": "Fictional: no ceilings"}),
                           ("inclusions", {"inclusions": ["Fictional: walls only"]}),
                           ("exclusions", {"exclusions": ["Fictional: no doors", "Fictional: no frames"]})):
        r = client.post("/api/projects/p1/edit", json={"target": target, "fields": fields})
        assert r.status_code == 200, (target, r.text)
        after = _priced(client)
        assert [(l["id"], l["qty"], l["extended"]) for l in after["lines"] if l.get("extended")] == priced_lines, target
        assert after["totals"]["bid_total"] == before["totals"]["bid_total"], target


def test_a_text_edit_before_the_first_send_does_not_leave_an_empty_estimate(client):
    """A takeoff drawn but never sent: the inclusion edit made a bare model, and every later read priced that empty model
    ($0) instead of seeding it from the canvas."""
    if pipeline.load_model("p1") is not None:
        pytest.skip("the project already has an estimate")
    ann = {"conditions": [{"id": "c", "finish_tag": "P-1", "trade": "paint", "measure_kind": "linear", "params": {"height_ft": 8},
                           "buildup": [{"key": "k1", "cost_item_ref": "fictpaint", "item": "Fictional paint", "unit": "gal",
                                        "role": "finish", "basis": "formula", "qty_formula": "perimeter_lf * height_ft", "coverage": 100}]}],
           "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 125}}]}
    assert put_ann(client, ann).status_code == 200
    r = client.post("/api/projects/p1/edit", json={"target": "inclusion_add", "fields": {"text": "Fictional: two coats"}})
    assert r.status_code == 200, r.text
    after = _priced(client)
    assert after["totals"]["bid_total"] > 0 and any(l.get("extended") for l in after["lines"])
    assert "Fictional: two coats" in json.dumps(pipeline.load_model("p1").model_dump(by_alias=True))


def test_a_measured_line_with_no_build_up_says_so_not_no_measured_quantity():
    """QA: the proposal warned "carries no measured quantity" for a condition measured on the plans whose line had no
    build-up row (or price) to quantify it."""
    import proposal_export
    from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem
    m = WorksheetModel(project_id="w", scope_items=[ScopeItem(id="measured", finish_tag="P-1", measure=Measure(area_sf=400)),
                                                    ScopeItem(id="blank", finish_tag="P-2", measure=Measure())],
                       estimate_lines=[EstimateLine(id="a", item="Fictional primer", role="finish", scope_item_ref="measured",
                                                    finish_tag="P-1", unit="gal", basis="area_sf", needs_qty=True),
                                       EstimateLine(id="b", item="Fictional sealer", role="finish", scope_item_ref="blank",
                                                    finish_tag="P-2", unit="gal", basis="area_sf", needs_qty=True)])
    priced = {"lines": [{**l.model_dump(), "extended": None, "unit_price": None} for l in m.estimate_lines],
              "totals": {k: 0.0 for k in ("labor_cost", "material_cost", "labor_bid", "hard_material_bid", "material_bid",
                                          "bid_total", "tax", "cost", "rounding_adj")}, "currency": "USD"}
    ctx = proposal_export.build_context(m, {}, {}, priced)
    said = " | ".join(ctx["warnings"])
    assert "Fictional primer" in said and "no price or build-up" in said
    assert "no measured quantity and is not in the total (Fictional sealer)" in said
    assert "Fictional primer" not in next(w for w in ctx["warnings"] if "no measured quantity" in w)
