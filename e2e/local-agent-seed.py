"""Seed a project of a disposable LOCAL (files-mode) server and mint an agent token for it; prints the token.

  SPLINE_WORKSPACE=<the server's workspace> OTP_LOCAL=1 python e2e/local-agent-seed.py <project id> <person name>
"""
import os
import sys
from pathlib import Path

if len(sys.argv) != 3 or not os.environ.get("SPLINE_WORKSPACE"):
    raise SystemExit("Give the synthetic project id, the local person's name and the server's SPLINE_WORKSPACE.")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import agent_tokens
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import Measure, ScopeItem, WorksheetModel

pipeline.save_model(sys.argv[1], WorksheetModel(project_id=sys.argv[1], scope_items=[
    ScopeItem(id="s1", finish_tag="LVT-1", measure=Measure(area_sf=10, perimeter_lf=5))]), by="system:browser-test")
print(agent_tokens.mint(sys.argv[2]))
