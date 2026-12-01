"""Fictional document/alternate fixture for a disposable local browser tenant."""
import os
from pathlib import Path
import sys

if len(sys.argv) != 2 or not os.environ.get("SPLINE_WORKSPACE"):
    raise SystemExit("Provide the synthetic project ID and disposable SPLINE_WORKSPACE.")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines.takeoff import run_takeoff
from modules.estimator_guide.model import BidAlternate, BuildupComponent, Measure, ScopeItem, WorksheetModel

model = WorksheetModel(project_id=sys.argv[1], labor_margin_pct=0, material_margin_pct=0,
    equipment_margin_pct=50, tax_rate_pct=0, freight_rate_pct=0,
    finish_price_overrides={"fictional material": 1, "fictional equipment": 1},
    labor_rate_overrides={"fictional alternate labor": 2},
    scope_items=[
        ScopeItem(id="base", finish_tag="F-1", measure=Measure(area_sf=100), buildup=[
            BuildupComponent(item="Fictional material", role="finish", unit="sf", cost_code="M"),
            BuildupComponent(item="Fictional equipment", role="equipment", unit="day", cost_category="equipment",
                             cost_code="E", basis="manual", basis_qty=100)]),
        ScopeItem(id="alternative", finish_tag="ALT-1", measure=Measure(), buildup=[
            BuildupComponent(item="Fictional alternate labor", role="labor", unit="sf", alternate="altx")])],
    alternates=[BidAlternate(id="altx", label="ALT X")])
run_takeoff(model)
pipeline.save_model(sys.argv[1], model, by="system:browser-test")
