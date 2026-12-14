"""A pair door counts as 2 leaves on a per-leaf condition (coordinator decision 2026-11-21, doors trade check: the
Assistant's door takeoff counted the 109 pair as one HM-1 leaf). Fictional data only."""
import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import doors_windows_takeoff as dwt
import main


@pytest.mark.parametrize("group, leaves", [
    ({"type": "HM-1", "size": "PR 3'-0\" x 7'-0\""}, 2),       # the schedule's pair width
    ({"type": "AL-1", "size": "PAIR 3'-0\" x 7'-0\""}, 2),
    ({"type": "", "size": "P 3'-0\" x 7'-0\""}, 2),
    ({"type": "HM pair", "size": "6'-0\" x 7'-0\""}, 2),          # "pair" in the type
    ({"type": "", "size": "3'-0\" x 7'-0\"", "leaves": 2}, 2),    # a schedule row naming two leaves
    ({"type": "HM-1", "size": "3'-0\" x 7'-0\""}, 1),
    ({"type": "PR-1", "size": "3'-0\" x 7'-0\""}, 1),             # a type MARK that starts with PR is not a pair
    ({"type": "F 2", "size": "6'-0\" x 7'-0\""}, 2),             # a type then its leaf count
    ({"type": "FG 2", "size": "6'-0\" x 7'-0\""}, 2),
    ({"type": "F2", "size": "3'-0\" x 7'-0\""}, 1),              # a type named F2 is no count
    ({"type": "FG, W5", "size": "3'-0\" x 7'-0\""}, 1),
])
def test_a_pair_is_two_leaves(group, leaves):
    assert dwt.leaves_per_door(group) == leaves


def test_a_count_mark_may_carry_two_leaves_and_nothing_else_may():
    ok = main._validated_agent_shape(0, {"sheet_id": "s", "condition_id": "c", "measure_role": "count", "verts_norm": [[0.5, 0.5]],
                                         "leaves": 2}, {"s"}, {"c"})
    assert ok["role"] == "count"
    for bad in ({"measure_role": "count", "leaves": 3}, {"measure_role": "count", "leaves": True},
                {"measure_role": "linear", "leaves": 2, "verts_norm": [[0.1, 0.1], [0.2, 0.2]]}):
        with pytest.raises(HTTPException) as e:
            main._validated_agent_shape(0, {"sheet_id": "s", "condition_id": "c", "verts_norm": [[0.5, 0.5]], **bad}, {"s"}, {"c"})
        assert e.value.status_code == 422 and "leaves" in str(e.value.detail)


def test_a_pair_mark_counts_two_in_the_takeoff(tmp_path, monkeypatch):
    import config
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    (tmp_path / "p1" / "takeoff_canvas").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional openings", "work_packages": [
        {"id": "general", "label": "General", "trade": "general"}], "active_work_package_id": "general"}))
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.05}],
        "conditions": [{"id": "c-hm", "finish_tag": "DR-HM-1 PR 3-0x7-0", "measure_kind": "count", "work_package_id": "general"}],
        "shapes": []}))
    client = TestClient(main.app)
    client.cookies.clear()
    mark = lambda x, **kw: {"sheet_id": "plan.pdf", "condition_id": "c-hm", "measure_role": "count", "verts_norm": [[x, 0.5]], **kw}  # noqa: E731
    r = client.post("/api/projects/p1/canvas/agent-shapes", json={"shapes": [mark(0.2, leaves=2, label="109"), mark(0.6, label="102")]},
                    headers={"X-Spline-Agent-Token": "test-agent-token"})
    assert r.status_code == 200, r.text
    shapes = json.loads((tmp_path / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"]
    assert sorted(s["computed"]["count"] for s in shapes) == [1, 2]
