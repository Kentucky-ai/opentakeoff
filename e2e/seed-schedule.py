"""Seed an existing fictional project for local schedule-control checks."""
import os
from pathlib import Path
import sys

if len(sys.argv) != 3:
    raise SystemExit("Usage: seed-schedule.py <disposable UI directory> <project id>")
root = Path(sys.argv[1]).resolve()
if not root.is_relative_to(Path("/tmp")) or not (root / "seats.json").is_file():
    raise SystemExit("Use a disposable /tmp UI fixture with fictional seats.")
os.environ["SPLINE_WORKSPACE"] = str(root / "workspace")
os.environ["SPLINE_PRODUCT"] = "opentakeoff"
os.environ["OTP_COLLAB_STORE"] = "files"
os.environ.pop("DATABASE_URL", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel, FinishScheduleRow

pid = sys.argv[2]
if not store.is_safe_id(pid) or not (store.PROJECTS_DIR / pid / "project.json").is_file():
    raise SystemExit("Create the fictional project through the local UI first.")
pipeline.save_model(pid, WorksheetModel(project_id=pid, finish_schedule=[
    FinishScheduleRow(id="FS-LVTUI", tag="LVT-UI", type="resilient", description="Fictional luxury vinyl",
                      manufacturer="Fictional mill", product="Fictional finish", color="Ash", size="9x48",
                      source_sheet="A601", needs_review=True, review_reasons=["single_model"], confidence="review"),
    FinishScheduleRow(id="FS-CPTUI", tag="CPT-UI", type="carpet", description="Fictional carpet tile",
                      manufacturer="Fictional mill", product="Fictional tile", source_sheet="A601",
                      needs_review=True, review_reasons=["single_model"], confidence="review"),
]), by="system:browser-test")

# A real text-layer PDF for the canvas's separate marquee importer. No AI is used.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend/tests"))
import pdf_fixtures
pdf = pdf_fixtures.open()
page = pdf.new_page(width=740, height=400)
page.insert_text((30, 55), "Fictional finish schedule - UI test only", fontsize=13)
columns = [30, 110, 245, 365, 455, 550, 620]
for x, value in zip(columns, ["CODE", "MATERIAL", "MANUFACTURER", "STYLE", "COLOR", "SIZE", "REMARKS"]):
    page.insert_text((x, 95), value, fontsize=8)
for y, section in [(120, "FLOORING"), (215, "BASE"), (270, "CEILINGS")]:
    page.insert_text((30, y), section, fontsize=9)
for y, values in [
    (145, ["CPT-1", "Carpet tile", "Fictional mill", "Weave", "Gray", "24x24", ""]),
    (175, ["LVT-1", "Luxury vinyl", "Fictional mill", "Plank", "Ash", "9x48", ""]),
    (240, ["RB-1", "Rubber base", "Fictional mill", "Cove", "Black", "4 inch", ""]),
    (295, ["ACT-1", "Acoustic tile", "Fictional mill", "Grid", "White", "24x24", ""]),
]:
    for x, value in zip(columns, values):
        if value:
            page.insert_text((x, y), value, fontsize=8)
pdf.save(root / "finish-schedule.pdf")
