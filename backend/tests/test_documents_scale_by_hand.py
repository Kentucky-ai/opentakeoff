"""Decision i (flooring trade check 2026-11-21): the Documents card read "No scale printed" on AE-102 after the estimator
set 1/8" = 1'-0" on the canvas. A sheet whose scale a person set says so (scale_by_hand); an agent's unconfirmed scale does not."""
import json

from fastapi.testclient import TestClient

import main
import plan_index
import store


def test_a_sheet_scaled_on_the_canvas_says_scale_set_by_hand(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    c = TestClient(main.app)
    pid = store.create_project("Scale", "", "", "")["id"]
    rows = [{"sheet_id": f"set.pdf#{n}", "page": n, "sheet_no": f"A-10{n}", "title": "FLOOR PLAN", "scale": None} for n in (1, 2, 3)]
    monkeypatch.setattr(plan_index, "summary", lambda p, sheets=True: {"state": "ready", "sheets": [dict(r) for r in rows]})
    d = tmp_path / pid / "takeoff_canvas"
    d.mkdir(parents=True)
    (d / "annotations.json").write_text(json.dumps({"schema": "spline.takeoff_canvas.v1", "project_id": pid, "shapes": [], "conditions": [], "sheets": [
        {"sheet_id": "set.pdf#1", "units_per_px": 0.0556, "scale_origin": {"actor": "human", "confirmed": True, "selected_label": "1/8\" = 1'-0\""}},
        {"sheet_id": "set.pdf#2", "units_per_px": 0.0556, "scale_origin": {"actor": "agent", "confirmed": False}},
    ]}))
    got = {s["sheet_id"]: s.get("scale_by_hand") for s in c.get(f"/api/projects/{pid}/plan-index").json()["sheets"]}
    assert got == {"set.pdf#1": {"label": "1/8\" = 1'-0\""}, "set.pdf#2": None, "set.pdf#3": None}
