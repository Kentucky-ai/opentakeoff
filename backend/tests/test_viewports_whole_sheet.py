"""Whole-sheet tools on a sheet with a plan at the sheet scale plus a detail viewport (Pass 2 coordinator rule): they do not
answer "no scale" because a viewport exists; they measure what lies outside every viewport at the sheet's scale and say
"N viewport(s) measured separately" for what they left to the viewport's own scale."""
import json

import pytest

from test_agent_shapes import HDR, _read_doc, ws  # noqa: F401  (ws is a fixture)
from test_framing_takeoff import _sheet
from test_roof_takeoff import _roof_sheet


def _viewport(root, box, upp):
    p = root / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(p.read_text())
    doc["sheets"][0]["calibration_regions"] = [{"schema_version": "opentakeoff.calibration_region.v1", "id": "detail",
                                                "bounds_norm": box, "units_per_px": upp, "confirmed": True}]
    p.write_text(json.dumps(doc))


def test_framing_frames_the_plan_outside_a_detail_viewport_and_says_what_it_left_out(ws):
    client, root = ws
    (root / "p1" / "source").mkdir()
    _sheet(root / "p1" / "source" / "plan.pdf")
    _viewport(root, [0.05, 0.30, 0.25, 0.45], 0.1)     # a 1/4" detail boxed round the 12 ft 6" wall (x 100-220, y 300 of 1200 x 800 pt)
    out = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#16", "height_ft": 9}, headers=HDR).json()
    assert out["status"] == "done" and out["proposed_count"] == 3                   # 4 without the viewport; the boxed wall is left out
    assert out["viewports_measured_separately"] == "1 viewport measured separately"
    assert sum(t["lf"] for t in out["types"] if t["ours"]) == pytest.approx(42.5, abs=0.6)   # 20 + 15 + 8 ft at the sheet scale; the boxed 12 ft is left out


def test_framing_is_unchanged_on_a_sheet_whose_viewport_holds_no_walls(ws):
    client, root = ws
    (root / "p1" / "source").mkdir()
    _sheet(root / "p1" / "source" / "plan.pdf")
    _viewport(root, [0.60, 0.80, 0.95, 0.99], 0.1)     # empty corner
    out = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#16", "height_ft": 9}, headers=HDR).json()
    assert out["status"] == "done" and out["proposed_count"] == 4 and "viewports_measured_separately" not in out


def test_roof_takeoff_measures_the_plan_and_leaves_a_boxed_detail_to_its_own_scale(ws):
    client, root = ws
    (root / "p1" / "source").mkdir()
    _roof_sheet(root / "p1" / "source" / "plan.pdf")
    _viewport(root, [0.15, 0.62, 0.32, 0.78], 0.0556)  # the 16 x 8 ft canopy drawn as a 1/4" detail (x 200-360, y 520-600 of 1200 x 800 pt)
    out = client.post("/api/projects/p1/canvas/roof-takeoff", json={"sheet_id": "plan.pdf#16"}, headers=HDR).json()
    assert out["status"] == "done" and out["kind"] == "low-slope"                 # no refusal
    assert out["plan_sf"] == pytest.approx(2400.0)                                # the 60 x 40 field at the sheet scale
    assert out["proposed_count"] == 1                                             # the canopy is the viewport's own
    assert out["viewports_measured_separately"] == "1 viewport measured separately"
