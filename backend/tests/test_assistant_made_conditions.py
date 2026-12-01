"""A condition an agent creates says so (created_via "assistant"); a person's does not. Doors trade check 2026-11-21: the
Assistant's door takeoff made ten "DR-..." conditions, and when every suggestion was dismissed they stayed, empty, with
nothing to tell them from a person's own. Fictional data only."""
import json

import main


def _project(tmp_path, monkeypatch):
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1" / "takeoff_canvas").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional openings", "work_packages": [
        {"id": "general", "label": "General", "trade": "general"},
        {"id": "doors-windows", "label": "Doors & windows", "trade": "doors_windows"}], "active_work_package_id": "doors-windows"}))
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [], "conditions": [], "shapes": []}))


def _conditions(tmp_path):
    return {c["finish_tag"]: c for c in json.loads((tmp_path / "p1" / "takeoff_canvas" / "annotations.json").read_text())["conditions"]}


def test_a_condition_the_assistant_creates_is_marked_and_a_persons_is_not(tmp_path, monkeypatch):
    _project(tmp_path, monkeypatch)
    body = lambda tag: main.AddConditionBody(tag=tag, trade="doors_windows", measure_kind="count")   # noqa: E731
    main._add_condition_locked("p1", body("DR-HM-1 3-0x7-0"), "DR-HM-1 3-0x7-0", actor={"by": "assistant", "actor_kind": "agent"})
    main._add_condition_locked("p1", body("HM-1"), "HM-1", actor={"by": "Fictional Estimator", "actor_kind": "user"})
    main._add_condition_locked("p1", body("F2"), "F2")
    got = _conditions(tmp_path)
    assert got["DR-HM-1 3-0x7-0"].get("created_via") == "assistant"
    assert got["HM-1"].get("created_via") != "assistant" and got["F2"].get("created_via") != "assistant"
    # the agent asking again for a condition that exists changes nothing about whose it is
    again = main._add_condition_locked("p1", body("HM-1"), "HM-1", actor={"by": "assistant", "actor_kind": "agent"})
    assert again.get("already") and _conditions(tmp_path)["HM-1"].get("created_via") != "assistant"
