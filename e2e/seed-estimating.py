"""Seed durable authored costs for local pricing-control regression."""
import os
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("Usage: seed-estimating.py <disposable UI directory>")
root = Path(sys.argv[1]).resolve()
if not root.is_relative_to(Path("/tmp")) or not (root / "seats.json").is_file():
    raise SystemExit("Use a disposable /tmp UI fixture.")
os.environ["SPLINE_WORKSPACE"] = str(root / "workspace")
os.environ["SPLINE_PRODUCT"] = "opentakeoff"
os.environ["OTP_COLLAB_STORE"] = "files"
os.environ.pop("DATABASE_URL", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateAddon, WorksheetModel

pid = (root / "project-id").read_text()
project = store.get_project(pid)
if not project or not project.get("name", "").startswith("Fictional ") or (store.PROJECTS_DIR / pid / "bids").exists():
    raise SystemExit("Use a fresh fictional project without frozen bids.")
pipeline.save_model(pid, WorksheetModel(
    project_id=pid, labor_margin_pct=0, material_margin_pct=0,
    tax_rate_pct=0, freight_rate_pct=0,
    addons=[EstimateAddon(id="fictional-cost", name="Fictional allowance", qty=10, unit_cost=2, section="material")],
), by="system:browser-test")
print("Seeded durable authored allowance: 10 times 2 = 20.")
