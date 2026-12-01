"""Count markers: the tools place them again, and the symbol sweep's (or any non-tag) markers are the ground truth
(owner 2026-10-20: "we need count markers ... the ones [the estimator] produces should count and be the ground truth ones that go
into conditions")."""
import json

import main
import store


def _seed(tmp_path, monkeypatch, shapes):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Count"}))
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir()
    (d / "annotations.json").write_text(json.dumps({"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [],
                                                    "conditions": [{"id": "A", "finish_tag": "A"}], "shapes": shapes}))


def marker(sid, x, y, method, reviewed=False):
    return {"id": sid, "sheet_id": "e.pdf", "condition_id": "A", "measure_role": "count", "verts_norm": [[x, y]],
            "origin": {"method": "mcp_agent_v1", "reviewed": reviewed, "sweep": {"method": method}}}


def test_the_tools_place_markers_again():
    assert main.TOOL_COUNT_MARKERS is True


def test_the_sweeps_markers_are_ground_truth_and_retire_tag_markers_near_them(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, [marker("tag1", 0.100, 0.100, "schedule_tag"), marker("tag2", 0.500, 0.500, "schedule_tag"),
                                  marker("tagok", 0.105, 0.102, "schedule_tag", reviewed=True),
                                  marker("sw", 0.300, 0.300, "symbol_sweep")])
    ann = main._read_annotations("p1")
    assert main._sweep_points(ann, "e.pdf", "A") == [[0.3, 0.3]]          # tag markers are not ground truth
    assert main._near((0.31, 0.29), main._sweep_points(ann, "e.pdf", "A"), main.SWEEP_REACH)   # a tag beside the symbol
    # the sweep lands a marker on the fixture tag1 points at: tag1 (pending) goes, tag2 (elsewhere) and an accepted one stay
    assert main._retire_tag_markers("p1", "e.pdf", "A", [[0.108, 0.104]]) == 1
    left = {s["id"] for s in main._read_annotations("p1")["shapes"]}
    assert left == {"tag2", "tagok", "sw"}
    tomb = main._read_annotations("p1")["rejected_proposals"][-1]
    assert tomb["shape_id"] == "tag1" and "symbol sweep" in tomb["reason"]
