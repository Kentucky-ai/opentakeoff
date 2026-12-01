"""Cost categories outside the known set never crash v2 pricing (review finding on #42).

Every figure and name here is fictitious. Each test failed before its fix.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import costbook
import pricing
import store
from modules.estimator_guide.model import BuildupComponent, EstimateAddon, EstimateLine, WorksheetModel


def model(**kw):
    kw.setdefault("project_id", "p")
    return WorksheetModel(labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0, **kw)


def seed_project(tmp_path, monkeypatch, record):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / record["id"]).mkdir(exist_ok=True)
    (tmp_path / record["id"] / "project.json").write_text(json.dumps(record))


# ── 1. a cost category outside the known set never crashes pricing ────────────────────

def test_cost_category_case_is_normalized_on_the_model():
    line = EstimateLine(id="M", item="Fictional glue", role="adhesive", cost_category=" Material ", qty=10)
    row = BuildupComponent(item="Fictional glue", cost_category="EQUIPMENT")
    assert line.cost_category == "material" and row.cost_category == "equipment"
    assert EstimateLine(id="X", item="x", cost_category="widgets").cost_category == ""


def test_capitalised_cost_category_prices_instead_of_raising():
    m = model(estimate_lines=[EstimateLine(id="M", item="Fictional glue", role="adhesive", unit="gal",
                                           cost_category="Material", qty=10)])
    out = pricing.price_model(m, pricing.STUB)
    assert out["totals"]["material_cost"] == 10
    assert out["lines"][0]["cost_category"] == "material"


@pytest.mark.parametrize("role,expected", [("adhesive", "material"), ("labor", "labor")])
def test_unknown_category_at_pricing_time_falls_back_to_the_role_default(role, expected):
    # Bypass the model validator the way stored/legacy data or a direct assignment can.
    line = EstimateLine(id="L", item="Fictional row", role=role, unit="ea", qty=4)
    line.cost_category = "Bogus"
    out = pricing.price_model(model(estimate_lines=[line]), pricing.STUB)
    assert out["lines"][0]["cost_category"] == expected
    assert out["totals"]["by_category"][expected] == 4


def test_hand_edited_costbook_item_category_cannot_break_pricing():
    costbook.put("items", "glue", {"name": "Fictional glue", "unit": "gal", "unit_cost": 3})
    book = costbook.load()
    book["items"]["glue"]["category"] = "Materials"     # not a category; written outside the API
    costbook._path().write_text(json.dumps(book))
    m = model(estimate_lines=[EstimateLine(id="M", item="Fictional glue", role="adhesive", unit="gal", qty=10)])
    out = pricing.price_model(m, pricing.STUB)
    assert out["totals"]["material_cost"] == 30 and out["lines"][0]["cost_category"] == "material"


def test_costbook_item_category_is_case_normalized_on_write():
    costbook.put("items", "tape", {"name": "Fictional tape", "category": "Other", "unit": "ea", "unit_cost": 1})
    assert costbook.load()["items"]["tape"]["category"] == "other"


def test_addon_with_unknown_section_prices_like_main():
    addon = EstimateAddon(id="a", name="Fictional add-on", qty=1, unit_cost=25)
    addon.section = "Widgets"
    out = pricing.price_model(model(addons=[addon]), pricing.STUB)
    assert out["totals"]["material_cost"] == 25 and out["totals"]["by_category"]["material"] == 25


TOKEN = "test-agent-token"


def test_agent_condition_edit_rejects_unknown_category_and_normalizes_case(tmp_path, monkeypatch):
    import main
    seed_project(tmp_path, monkeypatch, {"id": "p1", "name": "Fictional clinic"})
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir()
    (d / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [], "shapes": [],
        "conditions": [{"id": "c1", "finish_tag": "F-1", "buildup": [{"key": "b1", "item": "Fictional tape", "role": "sundry"}]}]}))
    client = TestClient(main.app)
    client.cookies.clear()
    url, hdr = "/api/projects/p1/canvas/propose-condition-edit", {"X-Spline-Agent-Token": TOKEN}
    bad = client.post(url, json={"condition_id": "c1", "patch": [{"key": "b1", "fields": {"cost_category": "Widgets"}}]}, headers=hdr)
    assert bad.status_code == 422 and "cost_category" in bad.text
    ok = client.post(url, json={"condition_id": "c1", "patch": [{"key": "b1", "fields": {"cost_category": "Material"}}]}, headers=hdr)
    assert ok.status_code == 200
    assert ok.json()["buildup"][0]["origin"]["patch"] == {"cost_category": "material"}


