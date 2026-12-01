"""Materials-tab prices must be unit-compatible, and a submitted bid keeps its cost library (review finding on #42).

Every figure and name here is fictitious. Each test failed before its fix.
"""
import json

from fastapi.testclient import TestClient

import costbook
import pricing
import store
from modules.estimator_guide.model import EstimateLine, WorksheetModel


def model(**kw):
    kw.setdefault("project_id", "p")
    return WorksheetModel(labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0, **kw)


def seed_project(tmp_path, monkeypatch, record):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / record["id"]).mkdir(exist_ok=True)
    (tmp_path / record["id"] / "project.json").write_text(json.dumps(record))


# ── 4. Materials-tab rows must be unit-compatible with the line ───────────────────────

def _materials_model(tmp_path, monkeypatch, row, unit="sf", qty=900):
    seed_project(tmp_path, monkeypatch, {"id": "p", "materials": [row]})
    return model(estimate_lines=[EstimateLine(id="M", item="Fictional plank", role="finish", unit=unit, qty=qty)])


def test_materials_row_with_blank_unit_does_not_price_a_unit_line(tmp_path, monkeypatch):
    m = _materials_model(tmp_path, monkeypatch, {"name": "Fictional plank", "unit": "", "price": 27})
    out = pricing.price_model(m, {"source": "t", "items": {}})
    assert out["lines"][0]["matched_by"] == "unmatched" and out["totals"]["material_cost"] == 0


def test_materials_row_per_sy_converts_to_a_per_sf_line(tmp_path, monkeypatch):
    m = _materials_model(tmp_path, monkeypatch, {"name": "Fictional plank", "unit": "SY", "price": 27})
    out = pricing.price_model(m, {"source": "t", "items": {}})
    # 900 SF = 100 SY, so the row prices 2,700 in total (not 900 × 27 = 24,300)
    assert out["lines"][0]["unit_price"] == 3 and out["totals"]["material_cost"] == 2700


def test_materials_row_per_sf_converts_to_a_per_sy_line(tmp_path, monkeypatch):
    m = _materials_model(tmp_path, monkeypatch, {"name": "Fictional plank", "unit": "sf", "price": 3}, unit="sy", qty=100)
    out = pricing.price_model(m, {"source": "t", "items": {}})
    assert out["lines"][0]["unit_price"] == 27 and out["totals"]["material_cost"] == 2700


def test_materials_row_with_an_incompatible_unit_does_not_match(tmp_path, monkeypatch):
    m = _materials_model(tmp_path, monkeypatch, {"name": "Fictional plank", "unit": "lf", "price": 3})
    assert pricing.price_model(m, {"source": "t", "items": {}})["lines"][0]["matched_by"] == "unmatched"


# ── 4b. a submitted (locked) bid does not reprice when the company library changes ────

def test_locked_bid_keeps_the_cost_library_it_was_submitted_with(tmp_path, monkeypatch):
    costbook.put("items", "glue", {"name": "Fictional glue", "unit": "gal", "unit_cost": 5})
    seed_project(tmp_path, monkeypatch, {"id": "p", "status": "submitted", "submitted_at": "2026-01-01"})
    m = model(estimate_lines=[EstimateLine(id="M", item="Fictional glue", role="adhesive", unit="gal", qty=10)])
    assert pricing.price_model(m, pricing.STUB)["totals"]["material_cost"] == 50
    costbook.put("items", "glue", {"name": "Fictional glue", "unit": "gal", "unit_cost": 8})
    assert pricing.price_model(m, pricing.STUB)["totals"]["material_cost"] == 50
    # An open bid reads the live library.
    seed_project(tmp_path, monkeypatch, {"id": "q", "status": "active"})
    m.project_id = "q"
    assert pricing.price_model(m, pricing.STUB)["totals"]["material_cost"] == 80


def test_submitting_a_bid_freezes_its_cost_library(tmp_path, monkeypatch):
    import main
    seed_project(tmp_path, monkeypatch, {"id": "p", "name": "Fictional", "status": "active"})
    costbook.put("items", "glue", {"name": "Fictional glue", "unit": "gal", "unit_cost": 5})
    client = TestClient(main.app)
    assert client.post("/api/projects/p/status", json={"status": "submitted"}).status_code == 200
    costbook.put("items", "glue", {"name": "Fictional glue", "unit": "gal", "unit_cost": 8})
    m = model(estimate_lines=[EstimateLine(id="M", item="Fictional glue", role="adhesive", unit="gal", qty=10)])
    assert pricing.price_model(m, pricing.STUB)["totals"]["material_cost"] == 50


