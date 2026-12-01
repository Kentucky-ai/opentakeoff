"""Write a tiny fictional estimate model into a workspace so the proposal export has something to print.

    SPLINE_WORKSPACE=<workspace> python seed_proposal_model.py <project_id>      (run with cwd = backend/)
"""
import sys

from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel

pid = sys.argv[1]
model = WorksheetModel(project_id=pid, labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0,
                       scope_items=[ScopeItem(id="s", finish_tag="X", measure=Measure(area_sf=10))],
                       estimate_lines=[EstimateLine(id="m", item="Fictional material", role="finish",
                                                    scope_item_ref="s", finish_tag="X", unit="sf", qty=10)])
pipeline.save_model(pid, model)
print("seeded", pid)
