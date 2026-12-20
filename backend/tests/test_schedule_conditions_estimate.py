"""A condition made from a drawing schedule's row (the Schedules tab's Yes) is on the estimate before anything is measured:
a line waiting for its quantity ("needs quantity", qty None), never missing and never 0 (live 2026-12-14, a public ADU
set: 20 schedule conditions and an empty estimate until something was measured). A condition made by hand with nothing
drawn stays off the estimate as before. Fictional project and names.

A counted one carries the count its schedule gives (QA 2026-12-15: DR-A, three doors on the schedule, and every window row
read "needs a quantity", and the proposal checklist said "15 schedule items with nothing taken off"): the doors a type
groups, or the row's QTY column, or the tags found on the plans, said on the line ("qty_from") until something is counted."""
import json

import pytest
from fastapi.testclient import TestClient

import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional cottage", "status": "in_review"}))
    return TestClient(main.app)


def test_schedule_conditions_are_estimate_lines_waiting_for_a_quantity(client):
    main._write_annotations("p1", {"sheets": [], "shapes": [], "conditions": [
        {"id": "c1", "finish_tag": "LT-A", "trade": "electrical", "measure_kind": "count", "params": {}, "buildup": [],
         "schedule_row": {"schedule_id": "schedule:t1", "row_id": "row:t1:LT-A", "title": "LIGHT FIXTURE SCHEDULE",
                          "text": "Fictional 2x4 troffer"}},
        {"id": "c3", "finish_tag": "LVP-1", "trade": "flooring", "measure_kind": "area", "params": {}, "buildup": [],
         "schedule_row": {"title": "ROOM FINISH SCHEDULE", "qty": 4}},
        {"id": "c2", "finish_tag": "HAND-1", "trade": "doors", "measure_kind": "count", "params": {}, "buildup": []}]})
    priced = client.get("/api/projects/p1/priced-estimate?optional=1").json()
    lines = priced["lines"]
    # a schedule that gives no count (no QTY column, no rows grouped, no tags found) waits for one
    fixture = [ln for ln in lines if ln["finish_tag"] == "LT-A"]
    assert fixture and all(ln["needs_qty"] and ln["qty"] is None and not ln.get("qty_from") for ln in fixture), fixture
    # an area is measured: a schedule never says how much floor there is
    floor = [ln for ln in lines if ln["finish_tag"] == "LVP-1"]
    assert floor and all(ln["needs_qty"] and not ln.get("qty_from") for ln in floor), floor
    assert not [ln for ln in lines if ln["finish_tag"] == "HAND-1"]       # a hand-made empty condition: as before


def _door_and_windows(shapes=()):
    return {"sheets": [{"sheet_id": "set.pdf#2"}], "shapes": list(shapes), "conditions": [
        # made before Yes wrote a count: the doors its type groups (doors 1, 3 and 5)
        {"id": "c1", "finish_tag": "DR-A 3-0x6-8", "trade": "doors", "measure_kind": "count", "params": {}, "buildup": [],
         "schedule_row": {"schedule_id": "schedule:t1", "row_id": "row:t1:1", "title": "DOOR SCHEDULE", "marks": ["1", "3", "5"],
                          "text": "Door type A, 3'-0\" x 6'-8\""}},
        # written by Yes: a window row is one window; a row whose QTY column says 2 is two
        {"id": "c2", "finish_tag": "WN-1", "trade": "doors", "measure_kind": "count", "params": {}, "buildup": [],
         "schedule_row": {"title": "WINDOW SCHEDULE", "marks": ["1"], "qty": 1, "qty_from": "schedule"}},
        {"id": "c3", "finish_tag": "WN-2", "trade": "doors", "measure_kind": "count", "params": {}, "buildup": [],
         "schedule_row": {"title": "WINDOW SCHEDULE", "marks": ["2"], "qty": 2, "qty_from": "schedule"}},
        # a fixture type: the tags the Plan Indexer found on the plans
        {"id": "c4", "finish_tag": "LT-B", "trade": "electrical", "measure_kind": "count", "params": {}, "buildup": [],
         "schedule_row": {"title": "LIGHT FIXTURE SCHEDULE", "qty": 6, "qty_from": "plans"}}]}


def test_a_counted_schedule_condition_carries_the_schedules_count(client):
    main._write_annotations("p1", _door_and_windows())
    priced = client.get("/api/projects/p1/priced-estimate?optional=1").json()
    by = {ln["finish_tag"]: ln for ln in priced["lines"]}
    assert by["DR-A 3-0x6-8"]["qty"] == 3 and not by["DR-A 3-0x6-8"]["needs_qty"], by["DR-A 3-0x6-8"]
    assert by["DR-A 3-0x6-8"]["unit"] == "ea" and by["DR-A 3-0x6-8"]["qty_from"] == "schedule"
    assert (by["WN-1"]["qty"], by["WN-2"]["qty"]) == (1, 2)
    assert by["WN-1"]["qty_from"] == by["WN-2"]["qty_from"] == "schedule"
    assert by["LT-B"]["qty"] == 6 and by["LT-B"]["qty_from"] == "plans"
    # the proposal checklist: priced at the schedule's count, not "nothing taken off"
    checks = {c["key"]: c for c in client.get("/api/projects/p1/readiness").json()["checks"]}
    assert "schedule_uncounted" not in checks, checks.get("schedule_uncounted")
    assert checks["schedule_counted"]["status"] == "warn"
    assert "4 schedule item(s) priced at the count the schedule gives" in checks["schedule_counted"]["detail"]


def test_a_count_on_the_plans_replaces_the_schedules(client):
    shapes = [{"id": f"s{i}", "sheet_id": "set.pdf#2", "condition_id": "c1", "measure_role": "count",
               "verts_norm": [[0.1 * i, 0.2]], "computed": {"count": 1}} for i in (1, 2)]
    # a mark the Plan Indexer placed and nobody kept yet is no count: the schedule's still stands for WN-1
    shapes.append({"id": "s9", "sheet_id": "set.pdf#2", "condition_id": "c2", "measure_role": "count", "verts_norm": [[0.5, 0.5]],
                   "computed": {"count": 1}, "origin": {"method": "plan_index_tag_v1", "reviewed": False}})
    main._write_annotations("p1", _door_and_windows(shapes))
    by = {ln["finish_tag"]: ln for ln in client.get("/api/projects/p1/priced-estimate?optional=1").json()["lines"]}
    assert by["DR-A 3-0x6-8"]["qty"] == 2 and not by["DR-A 3-0x6-8"].get("qty_from"), by["DR-A 3-0x6-8"]
    assert by["WN-1"]["qty"] == 1 and by["WN-1"]["qty_from"] == "schedule"


def test_the_bid_sheet_and_takeoff_export_say_where_the_count_came_from(client):
    import bidsheet_export
    import schedule_counts
    main._write_annotations("p1", _door_and_windows())
    priced = client.get("/api/projects/p1/priced-estimate?optional=1").json()
    said = schedule_counts.QTY_FROM_NOTE["schedule"]
    rows = bidsheet_export.build_rows(None, priced, None)
    assert [r for r in rows if r.get("tag") == "DR-A 3-0x6-8" and r["qty"] == 3 and r["note"] == said], rows
    import takeoff_export
    from modules.estimator_guide.model import WorksheetModel
    data = takeoff_export.build(WorksheetModel(project_id="p1"), priced, {}, {}, prices="cost")
    rows = takeoff_export.estimate_rows(data)
    door = [r for r in rows[1:] if r[0] == "DR-A 3-0x6-8"]
    assert door and door[0][4] == 3 and said in door[0][-1], door


def test_the_proposal_names_schedule_conditions_by_the_schedules_words(client):
    """QA 2026-12-15: the proposal's scope and pre-flight left out the doors, windows and GWB ("no item names these
    conditions"), and printed LVP as "luxury vinyl tile" where the finish legend says LUXURY VINYL PLANK."""
    ann = _door_and_windows()
    ann["conditions"] += [
        {"id": "c5", "finish_tag": "GWB", "trade": "drywall", "measure_kind": "area", "params": {}, "buildup": [],
         "schedule_row": {"title": "ROOM FINISH SCHEDULE", "text": ""}},
        {"id": "c6", "finish_tag": "LVP", "flooring_type": "lvt", "suite_id": "flooring",
         "schedule_row": {"title": "ROOM FINISH SCHEDULE", "text": "Finish legend · LUXURY VINYL PLANK"}}]
    ann["conditions"][1]["schedule_row"]["text"] = "Window · CASEMENT · 3' - 0\" × 4' - 0\""
    # GWB and LVP are measured: the proposal's scope only names conditions on the estimate (QA 2026-12-15 item 19, a
    # deleted condition kept its scope item measured at nothing)
    ann["shapes"] += [{"id": f"a{c}", "sheet_id": "set.pdf#2", "condition_id": c, "measure_role": "floor_area",
                       "verts_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]], "computed": {"area_sf": 120, "perimeter_lf": 44}}
                      for c in ("c5", "c6")]
    main._write_annotations("p1", ann)
    client.get("/api/projects/p1/priced-estimate?optional=1")
    import proposal_export
    from modules.estimator_guide import pipeline
    model = pipeline.load_model("p1")
    ctx = proposal_export.build_context(model, {"id": "p1"}, {})
    texts = {c["tag"]: c["scope_text"] for c in ctx["conditions"]}
    assert texts["DR-A 3-0x6-8"] == "Door type A, 3'-0\" x 6'-8\"", texts
    assert texts["WN-1"] == "Window · CASEMENT · 3' - 0\" × 4' - 0\"", texts
    assert texts["GWB"] == "Gypsum board", texts
    assert texts["LVP"] == "LUXURY VINYL PLANK", texts
    types = {c["tag"]: c["type"] for c in ctx["conditions"]}
    assert types["LVP"] == "luxury vinyl plank" and types["GWB"] == "Drywall & framing", types   # the tag's letters, not "lvt"
    unnamed = [i for i in ctx["issues"] if i["key"] == "unnamed_scope"]
    assert not unnamed or not set(unnamed[0].get("items") or []) & {"DR-A 3-0x6-8", "WN-1", "GWB", "LVP"}, unnamed


@pytest.mark.parametrize("kind,unit", [("area","sf"), ("linear","lf"), ("count","ea"), ("volume","cy"), (None,"sf")])
def test_typing_before_drawing_keeps_the_schedule_conditions_unit(client, kind, unit):
    import pricing
    from modules.estimator_guide import pipeline
    c = {"id":"s", "finish_tag":"TEST-A", "params":{}, "buildup":[],
         "schedule_row":{"title":"FINISH SCHEDULE"}}
    if kind:
        c.update(measure_kind=kind, trade="general")
    else:
        c["flooring_type"] = "lvt"
    main._write_annotations("p1", {"sheets":[], "shapes":[], "conditions":[c]})
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    model = pipeline.load_model("p1")
    [line] = model.estimate_lines
    assert line.needs_qty
    model.line_overrides[pricing.line_key(line)] = {"qty":2.25}
    [priced] = pricing.price_model(model, {"items":{}, "by_role":{}, "flat":None, "currency":"USD"})["lines"]
    assert (priced["qty"],priced["unit"]) == (2.25,unit)


def test_legacy_draft_restores_only_unambiguous_schedule_units_without_rewrite(client):
    import pricing
    from modules.estimator_guide import pipeline
    cond = {"id": "s1", "finish_tag": "FX", "trade": "general", "measure_kind": "linear",
            "params": {}, "buildup": [], "schedule_row": {"title": "FINISHES"}}
    ann = {"sheets": [], "shapes": [], "conditions": [cond]}
    main._write_annotations("p1", ann)
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    model = pipeline.load_model("p1")
    path = pipeline.model_path("p1")
    raw = json.loads(path.read_text())
    raw["scope_items"][0]["measure"].pop("canvas_unit")
    raw["line_overrides"] = {pricing.line_key(model.estimate_lines[0]): {"qty": 7.25}}
    path.write_text(json.dumps(raw))
    before = path.read_bytes()

    def read():
        resp = client.get("/api/projects/p1/priced-estimate")
        assert resp.status_code == 200
        [line] = resp.json()["lines"]
        assert line["qty"] == 7.25 and path.read_bytes() == before
        return line["unit"]

    assert read() == "lf"
    ann["conditions"].append({**cond, "id": "s2", "measure_kind": "area"})
    main._write_annotations("p1", ann)
    assert not read()
    ann["conditions"] = [{**cond, "trade": "mechanical"}]
    main._write_annotations("p1", ann)
    assert not read()
    ann["conditions"] = [cond]
    main._write_annotations("p1", ann)
    (path.parent / "project.json").write_text(json.dumps({"id": "p1", "status": "submitted"}))
    assert not read()
