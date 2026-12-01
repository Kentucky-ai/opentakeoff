"""Give the disposable browser project a known $20 bid, without any provider call."""
import os
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("Usage: seed-bid.py <disposable UI directory>")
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
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel

pid = (root / "project-id").read_text()
project = store.get_project(pid)
if not project or not project.get("name", "").startswith("Fictional "):
    raise SystemExit("Create a fictional local project first.")
if (store.PROJECTS_DIR / pid / "bids").exists():
    raise SystemExit("Use a fresh project with no frozen bids.")
pipeline.save_model(pid, WorksheetModel(
    project_id=pid, labor_margin_pct=0, material_margin_pct=0,
    tax_rate_pct=0, freight_rate_pct=0,
    finish_price_overrides={"fictional material": 2},
    scope_items=[ScopeItem(id="s1", finish_tag="CPT-1", measure=Measure(area_sf=10))],
    estimate_lines=[EstimateLine(id="m1", item="Fictional material", role="finish",
                                scope_item_ref="s1", finish_tag="CPT-1", unit="sf", qty=10)],
), by="system:browser-test")
print("Seeded fictional 10 SF at a fictional unit price of 2; expected bid $20.")
