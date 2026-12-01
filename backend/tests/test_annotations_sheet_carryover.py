"""A canvas save keeps the sheet entries it does not list (audit 2026-10-22: the assistant's printed-scale set on P1.01
vanished under the canvas's next save, and the assistant set it again every turn)."""
import json

from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann


def test_a_canvas_save_keeps_a_scale_the_server_set_on_a_sheet_it_never_opened(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    canvas = TestClient(main.app)
    put_ann(canvas, {"sheets": [{"sheet_id": "set.pdf#13", "units_per_px": 0.25}], "conditions": [], "shapes": []})
    main.set_verified_scale("p1", "set.pdf#45", {"label": '1/8" = 1\'-0"', "printed": True, "verified": True, "source": "note", "why": "printed"})
    # the canvas's next save lists only the sheet it has open, and changes that one
    put_ann(canvas, {"sheets": [{"sheet_id": "set.pdf#13", "units_per_px": 0.5}], "conditions": [], "shapes": []})
    sheets = {s["sheet_id"]: s for s in canvas.get("/api/projects/p1/canvas/annotations").json()["sheets"]}
    assert sheets["set.pdf#13"]["units_per_px"] == 0.5                      # the browser's own sheet: its change lands
    assert sheets["set.pdf#45"]["units_per_px"] and sheets["set.pdf#45"]["scale_origin"]["actor"] == "assistant"
