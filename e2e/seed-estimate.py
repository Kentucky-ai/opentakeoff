"""Seed an existing synthetic browser project in a disposable local test tenant."""
import os
from pathlib import Path
import sys
from urllib.parse import urlparse

if len(sys.argv) != 2 or not os.environ.get("SPLINE_WORKSPACE"):
    raise SystemExit("Provide the synthetic project ID and disposable SPLINE_WORKSPACE.")
if urlparse(os.environ.get("DATABASE_URL", "")).hostname not in {"localhost", "127.0.0.1"}:
    raise SystemExit("Use a disposable local Postgres database.")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import config
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel, ScopeItem, Measure

pipeline.save_model(sys.argv[1], WorksheetModel(project_id=sys.argv[1], scope_items=[
    ScopeItem(id="s1", finish_tag="LVT-1", measure=Measure(area_sf=10, perimeter_lf=5)),
    ScopeItem(id="s2", finish_tag="LVT-2", measure=Measure(area_sf=20, perimeter_lf=7)),
]), by="system:browser-test")
