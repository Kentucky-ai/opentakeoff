"""Fictional parsed-room comparison and a long PDF for local browser checks."""
import os
from pathlib import Path
import sys

if len(sys.argv) != 3:
    raise SystemExit("Usage: seed-room-schedule.py <disposable UI directory> <project id>")
root = Path(sys.argv[1]).resolve()
if not root.is_relative_to(Path("/tmp")) or not (root / "seats.json").is_file():
    raise SystemExit("Use a disposable /tmp UI fixture.")
os.environ["SPLINE_WORKSPACE"] = str(root / "workspace")
os.environ["SPLINE_PRODUCT"] = "opentakeoff"
os.environ["OTP_COLLAB_STORE"] = "files"
os.environ.pop("DATABASE_URL", None)
repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo / "backend"))
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel, Room
from pypdf import PdfReader, PdfWriter

pid = sys.argv[2]
if not store.is_safe_id(pid) or not (store.PROJECTS_DIR / pid / "project.json").is_file():
    raise SystemExit("Create a fictional local project first.")
pipeline.save_model(pid, WorksheetModel(project_id=pid, rooms=[
    Room(id="r101", number="101", name="OFFICE", finish_floor=["CPT-1"], finish_base=["RB-1"], finish_wall=["P-1", "P-2"], finish_tags=["CPT-1", "RB-1", "P-1", "P-2"]),
    Room(id="r103", number="103", name="OFFICE", finish_floor=["CPT-1"], finish_tags=["CPT-1"]),
    Room(id="r201", number="201", name="Fictional additional room", finish_floor=["LVT-1"], finish_tags=["LVT-1"]),
]), by="system:browser-test")
source = PdfReader(repo / "scripts/fixtures/room-plan-set.pdf")
writer = PdfWriter()
writer.add_page(source.pages[1])
for _ in range(40):
    writer.add_blank_page(width=600, height=600)
writer.add_page(source.pages[0])  # page 42 must not be skipped by overlapping Continue reads.
writer.add_blank_page(width=600, height=600)
writer.write(root / "room-long-set.pdf")
