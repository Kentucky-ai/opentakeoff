"""What the plan prints inside a drawn area decides its finish (Office Building A161A, 2026-10-27: seven pencil rooms with
their tag box inside sat under UNASSIGNED FLOOR). Fictional values; the tag box layout is the set's: wall paint / base /
floor stacked under the room number."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import plan_index
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
SHEET = "plan.pdf#10"
PENCIL = {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}


def _box(x, y):
    return [x, y, x + 0.01, y + 0.005]


def _graph():
    cell = lambda t: {"text": t, "bbox": _box(0.9, 0.9)}   # noqa: E731
    tables = [
        {"kind": "finish", "sheet": SHEET, "title": {"text": "CARPET SCHEDULE"}, "region": [0.8, 0.8, 1.0, 0.95],
         "rows": [{"key": "CPT-9", "cells": {"FINISH CODE": cell("CPT-9"), "TYPE": cell("CARPET TILE")}}]},
        {"kind": "finish", "sheet": SHEET, "title": {"text": "VINYL TILE SCHEDULE"}, "region": [0.8, 0.8, 1.0, 0.95],
         "rows": [{"key": "LVT-9", "cells": {"FINISH CODE": cell("LVT-9"), "TYPE": cell("LUXURY VINYL TILE")}}]},
        {"kind": "finish", "sheet": SHEET, "title": {"text": "RUBBER BASE SCHEDULE"}, "region": [0.8, 0.8, 1.0, 0.95],
         "rows": [{"key": "RB-9", "cells": {"FINISH CODE": cell("RB-9"), "TYPE": cell("VINYL")}}]},
        {"kind": "equipment", "sheet": SHEET, "title": {"text": "PAINT SCHEDULE"}, "region": [0.8, 0.8, 1.0, 0.95],
         "rows": [{"key": "PTL-9", "cells": {"FINISH CODE": cell("PTL-9"), "COLOR": cell("CHALK")}}]},
        {"kind": "reference", "sheet": "plan.pdf#17", "title": {"text": "DOOR SCHEDULE"}, "region": [0, 0, 1, 1],
         "rows": [{"key": "B301", "cells": {"MARK": cell("B301"), "REMARKS": cell("PAINT DOOR PANEL")}}]},
    ]
    tag = lambda t, x, y: {"sheet": SHEET, "role": "plan", "text": t, "bbox": _box(x, y)}   # noqa: E731
    tags = [tag("PTL-9", 0.2, 0.2), tag("RB-9", 0.2, 0.21), tag("CPT-9", 0.2, 0.22),   # office B301's box
            tag("CPT-9", 0.55, 0.2), tag("LVT-9", 0.65, 0.2),                         # merged across two finishes
            tag("CPT-9", 0.9, 0.9)]                                                   # the schedule's own cell
    rooms = [{"tag": "B301", "name": "OFFICE", "sheet": SHEET, "bbox": _box(0.2, 0.18)}]
    return {"sheets": [{"key": SHEET, "sheet_no": "A101"}], "tables": tables, "tags": tags, "rooms": rooms}


def _ring(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    monkeypatch.setattr(plan_index, "graph", lambda project_dir: _graph())
    (tmp_path / "p1" / "takeoff_canvas").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional"}))
    shape = lambda sid, ring, cond, origin: {"id": sid, "sheet_id": SHEET, "condition_id": cond,   # noqa: E731
                                             "measure_role": "floor_area", "verts_norm": ring, "origin": origin}
    doc = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [{"sheet_id": SHEET, "units_per_px": 0.05}],
           "conditions": [{"id": "c-un", "finish_tag": "UNASSIGNED FLOOR"}, {"id": "c-cpt", "finish_tag": "CPT-9"},
                          {"id": "c-lvt", "finish_tag": "LVT-9"}],
           "shapes": [shape("office", _ring(0.15, 0.15, 0.3, 0.3), "c-un", dict(PENCIL)),
                      shape("merged", _ring(0.5, 0.15, 0.7, 0.3), "c-un", dict(PENCIL)),
                      shape("accepted", _ring(0.15, 0.15, 0.3, 0.3), "c-un", {**PENCIL, "reviewed": True}),
                      shape("empty", _ring(0.15, 0.5, 0.3, 0.6), "c-un", dict(PENCIL))]}
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    c = TestClient(main.app)
    c.cookies.clear()
    return c, tmp_path


def test_the_tag_box_inside_a_room_gives_its_floor_base_and_paint(ws):
    client, _ = ws
    r = client.post("/api/projects/p1/canvas/plan-finishes", json={}, headers=HDR)
    assert r.status_code == 200, r.text
    rows = {x["shape_id"]: x for x in r.json()["rows"]}
    office = rows["office"]
    assert (office["action"], office["floor"], office["base"], office["paint"]) == ("assign", ["CPT-9"], ["RB-9"], ["PTL-9"])
    assert office["rooms"] == [{"tag": "B301", "name": "OFFICE"}] and office["condition_id"] == "c-cpt"
    assert rows["merged"]["action"] == "mixed" and set(rows["merged"]["floor"]) == {"CPT-9", "LVT-9"}
    assert rows["empty"]["action"] == "none"
    assert "B301" not in office["paint"]     # a door schedule row keyed like a room is not a paint code
    assert r.json()["moved"] == 0             # reading moves nothing


def test_apply_moves_only_pencil_rooms_with_one_floor_code(ws):
    client, tmp = ws
    r = client.post("/api/projects/p1/canvas/plan-finishes", json={"apply": True}, headers=HDR)
    assert r.status_code == 200 and r.json()["moved"] == 1
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    by = {s["id"]: s for s in doc["shapes"]}
    assert by["office"]["condition_id"] == "c-cpt" and by["office"]["origin"]["reviewed"] is False
    assert by["office"]["origin"]["proposed_condition_id"] == "c-un"    # Accept banks the move as a correction
    assert by["merged"]["condition_id"] == by["accepted"]["condition_id"] == by["empty"]["condition_id"] == "c-un"
