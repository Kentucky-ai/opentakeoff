"""Transitions at doorways where the floor finish changes (doorway_thresholds.py, derive_transitions): one full stick per
doorway, never pooled LF across doorways. Fictional fixture rooms."""
import json
import shutil

import pytest
from shapely.geometry import box

import doorway_thresholds
import main
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import FlooringType, Measure, ScopeItem, WorksheetModel
from test_derive_transitions import ROOM_A, ROOM_C, SHEET, _derive, _seed, ws  # noqa: F401  (fixture)

needs_node = pytest.mark.skipif(not (shutil.which("node") or __import__("os").path.exists("/opt/homebrew/bin/node")),
                                reason="derive_transitions needs node")

# feet: a corridor (A) and a room (B) below it, 0.5 ft of wall between them
CORR = box(0, 0, 30, 6)
ROOM = box(0, 6.5, 12, 18)
OTHER = box(14, 6.5, 30, 18)


def test_a_door_between_two_finishes_is_one_threshold_and_one_stick():
    doors = [((4.0, 6.5), (7.0, 6.5))]                   # a 3'-0" leaf in the wall between corridor and room
    got = doorway_thresholds.thresholds(doors, [("corr", CORR)], [("room", ROOM)])
    assert got == [{"a": "corr", "b": "room", "p": (4.0, 6.5), "q": (7.0, 6.5), "width_ft": 3.0, "sticks": 1}]


def test_a_pair_of_doors_is_one_doorway_and_doors_elsewhere_are_not():
    doors = [((20.0, 6.5), (22.5, 6.5)), ((22.5, 6.5), (25.0, 6.5)),     # a pair of leaves: one 5 ft doorway
             ((40.0, 6.5), (43.0, 6.5)),                                    # a door off both rooms
             ((2.0, 10.0), (2.4, 10.0))]                                    # a cabinet swing: too narrow
    got = doorway_thresholds.thresholds(doors, [("corr", CORR)], [("room", ROOM), ("other", OTHER)])
    assert [(g["b"], g["width_ft"], g["sticks"]) for g in got] == [("other", 5.0, 1)]


def test_a_door_between_rooms_of_one_finish_is_no_transition():
    doors = [((12.0, 8.0), (12.0, 11.0))]
    assert doorway_thresholds.thresholds(doors, [("room", ROOM)], [("room", ROOM)]) == []


@needs_node
def test_derive_transitions_proposes_the_doorway_and_answers_the_wall_question(ws, monkeypatch):  # noqa: F811
    client, tmp = ws
    doc = _seed(tmp)
    doc["shapes"].append({"id": "sc", "sheet_id": SHEET, "condition_id": "cb", "measure_role": "floor_area",
                          "verts_norm": ROOM_C})
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    # the page is 20 x 10 ft; A's bottom edge is at y 8 ft, C's top at 8.5 ft: a 3 ft door in that wall
    monkeypatch.setattr(main, "_sheet_doorways", lambda pid, sid, upp, cache: [((4.0, 8.0), (7.0, 8.0))])
    out = _derive(client, {"condition_a": "CPT-1", "condition_b": "PT-1", "condition_id": "ct", "propose": True}).json()
    assert out["doorways"] == 1 and out["sticks"] == 1
    assert not [w for w in out["withheld"] if w["between_shape_ids"] == ["sa", "sc"]]
    saved = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    door = [s for s in saved["shapes"] if ((s.get("origin") or {}).get("derived") or {}).get("doorway")]
    assert len(door) == 1 and door[0]["label"] == "CPT-1/PT-1 doorway"
    assert door[0]["origin"]["derived"]["doorway"] == {"width_ft": 3.0, "sticks": 1}
    assert door[0]["origin"]["reviewed"] is False                 # pencil
    assert ROOM_A                                                  # the fixture's room A is the corridor side


def _profile_qty(doorways: list[float], other_lf: float = 0.0, rule: str = "per_doorway"):
    m = WorksheetModel(project_id="p", transition_sticks=rule)
    m.scope_items = [ScopeItem(id="s1", finish_tag="TR-1", flooring_type=FlooringType.transition,
                               measure=Measure(perimeter_lf=sum(doorways) + other_lf, doorway_runs_lf=doorways))]
    m.scope_items[0].buildup = [
        {"item": "Transition install labor", "role": "labor", "unit": "lf", "basis": "perimeter_lf"},
        {"item": "Schluter RENO-U Sloped Aluminum 3/8\"", "role": "transition", "unit": "lf", "basis": "perimeter_lf"}]
    takeoff_engine.run_takeoff(m)
    return next(ln for ln in m.estimate_lines if ln.role != "labor")


def test_the_projects_rule_decides_whether_each_doorway_is_its_own_stick():
    pooled = _profile_qty([3.0] * 10, rule="pooled")   # the default: offcuts reused, 30 LF -> 4 x 8 ft sticks
    assert pooled.qty == 32.0
    ln = _profile_qty([3.0] * 10)                    # per_doorway: one whole stick at each of the 10 doorways
    assert ln.qty == 80.0 and ln.qty_note.startswith("10 × 8 ft sticks") and "per doorway" in ln.qty_note
    wide = _profile_qty([3.0, 9.0], other_lf=10.0)   # a 9 ft opening takes 2 sticks; the butt joints pool
    assert wide.qty == (1 + 2 + 2) * 8.0
    plain = _profile_qty([], other_lf=30.0)          # no doorways: pooled exactly as before
    assert plain.qty == 32.0


def test_the_transition_sticks_rule_starts_from_the_company_setting_and_the_project_can_change_it(tmp_path, monkeypatch):
    import settings
    import store
    from modules.estimator_guide import pipeline
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    pid = store.create_project("Fictional Arms")["id"]
    assert pipeline.estimating_rules(pid)["transition_sticks"] == "pooled"
    monkeypatch.setattr(settings, "get_settings", lambda: {"transition_sticks": "per_doorway"})
    assert pipeline.estimating_rules(pid)["transition_sticks"] == "per_doorway"            # the company's default
    pipeline.set_estimating_rule(pid, "transition_sticks", "pooled", by="estimator")
    assert pipeline.estimating_rules(pid)["transition_sticks"] == "pooled"                 # the project's own choice
    m = WorksheetModel(project_id=pid)
    pipeline.apply_estimating_rules(m, pid)
    assert m.transition_sticks == "pooled"
