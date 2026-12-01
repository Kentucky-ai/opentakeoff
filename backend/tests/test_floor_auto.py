"""The automatic floor takeoff when plans are first read (floor_auto.py).

Pinned here:
- the trigger: an index pass that builds the sheet graph queues ONE run for that index version; a pass that changes
  nothing queues none; a re-index (new files) queues again; a finished run on the same key is never repeated;
- a re-run never duplicates shapes, transitions, conditions or build-up rows;
- the schedule check: every room-finish row has a floor shape and every floor shape a row, the rest is needs_you;
- build-up rows are cited (src document, source kind spec, the section/note reference) and nothing is added when no
  document states a material;
- the whole run makes no model call.
"""
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import floor_auto
import main
import plan_index
import store
from agent_runtime.transport import backend_transport

FIX = Path(__file__).resolve().parents[2] / "scripts" / "fixtures"
needs_indexer = pytest.mark.skipif(not plan_index.available(), reason="Node or the frontend packages are not installed")
needs_node = pytest.mark.skipif(not main._node_bin(), reason="derive_transitions needs node")


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("OTP_FLOOR_AUTO", "1")


def _project(tmp_path, monkeypatch, files=("room-plan-set.pdf",), owner="Pat Manager"):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    rec = store.create_project("Auto floors", "", "", "")
    pid = rec["id"]
    rows = []
    import hashlib
    for name in files:
        shutil.copyfile(FIX / name, tmp_path / pid / "source" / name)
        rows.append({"name": name, "sha256": hashlib.sha256((tmp_path / pid / "source" / name).read_bytes()).hexdigest()})
    store.update_project(pid, source_files=rows, owner=owner)
    return pid


# ── the trigger ──────────────────────────────────────────────────────────────


def test_a_finished_run_on_the_same_index_is_not_repeated(tmp_path, monkeypatch, on):
    pid = _project(tmp_path, monkeypatch)
    (tmp_path / pid / "index").mkdir(exist_ok=True)
    calls = []
    monkeypatch.setattr(floor_auto, "_submit", lambda p, key, only: calls.append(key) or True)
    floor_auto._save(pid, {"version": floor_auto.VERSION, "index_key": "k1", "state": "done"})
    assert floor_auto.on_index_ready(pid, "k1") is False
    assert floor_auto.on_index_ready(pid, "k2") is True and calls == ["k2"]


def test_the_trigger_never_raises_into_the_index_pass(tmp_path, monkeypatch, on):
    pid = _project(tmp_path, monkeypatch)
    monkeypatch.setattr(floor_auto, "read", lambda p: 1 / 0)
    assert floor_auto.on_index_ready(pid, "k1") is False


def test_off_by_setting_and_floor_model_only_where_it_cannot_surprise_charge(tmp_path, monkeypatch, on):
    pid = _project(tmp_path, monkeypatch)
    import floor_model
    monkeypatch.setattr(floor_model, "configured", lambda: False)
    assert floor_auto.policy(pid)["floor_model"] is True                    # no hosted models: nothing billed
    monkeypatch.setattr(floor_model, "configured", lambda: True)            # hosted models: billed, so asked for
    p = floor_auto.policy(pid)
    assert p["run"] is True and p["floor_model"] is False and "metered" in p["why"]
    store.update_project(pid, auto_floor_takeoff="off")
    assert floor_auto.policy(pid)["run"] is False


def test_a_project_without_a_flooring_package_gets_no_automatic_floor_takeoff(tmp_path, monkeypatch, on):
    """Live 2026-10-19 (tester): a General takeoff project opened with CPT1/CPT2/LVT1/LVT2 conditions and their materials
    from the plans' finish legend. Only a project with a Flooring package (or one older than packages) gets the run."""
    pid = _project(tmp_path, monkeypatch)
    assert floor_auto.policy(pid)["run"] is True                             # legacy record = flooring
    store.update_project(pid, work_packages=[{"id": "general", "label": "General", "trade": "general"}],
                         active_work_package_id="general", work_package_version=1)
    p = floor_auto.policy(pid)
    assert p["run"] is False and "no Flooring work package" in p["why"]
    rec = floor_auto.run(pid, "k1")
    assert rec["state"] == "skipped" and not (main._read_annotations(pid).get("conditions") or [])
    store.update_project(pid, work_packages=SET_F_PACKAGES, active_work_package_id="general", work_package_version=2)
    assert floor_auto.policy(pid)["run"] is True                             # Flooring enabled beside General


def test_adding_flooring_after_the_index_runs_the_skipped_conditions(tmp_path, monkeypatch, on):
    """Live 2026-10-27, Office Building: the index pass ran while the project was General only (skipped, rightly), Flooring
    was added afterwards, and nothing ever made its conditions. Saving the trades queues the skipped run once; a
    General-only project still queues nothing."""
    pid = _project(tmp_path, monkeypatch)
    store.update_project(pid, work_packages=[{"id": "general", "label": "General", "trade": "general"}],
                         active_work_package_id="general", work_package_version=1)
    monkeypatch.setattr(floor_auto, "index_key", lambda project_id: "k1")
    (store.PROJECTS_DIR / pid / "index").mkdir(parents=True, exist_ok=True)
    queued = []
    monkeypatch.setattr(floor_auto, "_submit", lambda project_id, key, only: queued.append((project_id, key)) or True)
    floor_auto.run(pid, "k1")
    assert floor_auto.on_trades_changed(pid) is False and not queued      # still General only
    store.update_project(pid, work_packages=SET_F_PACKAGES, active_work_package_id="general", work_package_version=2)
    assert floor_auto.on_trades_changed(pid) is True and queued == [(pid, "k1")]
    floor_auto._save(pid, {"version": floor_auto.VERSION, "index_key": "k1", "state": "done"})
    assert floor_auto.on_trades_changed(pid) is False                      # a run that went ahead is not repeated


# ── the schedule check ───────────────────────────────────────────────────────

def _graph():
    rows = [{"key": k, "sheet": "s.pdf#2", "cells": {"ROOM NAME": {"text": n}, "FLOOR": {"text": f}, "BASE": {"text": b}}}
            for k, n, f, b in (("101", "OFFICE", "CPT-1", "RB-1"), ("102", "CORRIDOR", "VCT-1", "RB-1"),
                               ("103", "STORAGE", "VCT-1", "N/A"))]
    return {"tables": [{"kind": "room-finish", "sheet": "s.pdf#2", "rows": rows, "region": [0.6, 0.6, 0.9, 0.9]}],
            "rooms": [{"tag": t, "sheet": "s.pdf", "bbox": [x - 0.01, 0.49, x + 0.01, 0.51]}
                      for t, x in (("101", 0.2), ("102", 0.5), ("103", 0.8))]}


def test_schedule_check_lists_rows_without_shapes_and_shapes_without_rows(tmp_path):
    sq = lambda x0, x1: [[x0, 0.4], [x1, 0.4], [x1, 0.6], [x0, 0.6]]  # noqa: E731
    ann = {"conditions": [{"id": "c1", "finish_tag": "CPT-1"}, {"id": "c2", "finish_tag": "VCT-1"}],
           "shapes": [{"id": "a", "sheet_id": "s.pdf", "condition_id": "c1", "measure_role": "floor_area", "verts_norm": sq(0.1, 0.3)},
                      {"id": "b", "sheet_id": "s.pdf", "condition_id": "c2", "measure_role": "floor_area", "verts_norm": sq(0.4, 0.6)},
                      {"id": "x", "sheet_id": "s.pdf", "condition_id": "c2", "measure_role": "floor_area",
                       "verts_norm": [[0.1, 0.05], [0.2, 0.05], [0.2, 0.1], [0.1, 0.1]]}]}
    out = floor_auto.schedule_check(_graph(), tmp_path, ann, ["s.pdf"])
    assert out["rows"] == 3 and out["rows_with_shape"] == 2
    assert [r["room"] for r in out["rows_without_shape"]] == ["103"]
    assert [s["shape_id"] for s in out["shapes_without_row"]] == ["x"]
    assert out["by_shape"]["a"] == ["101"] and out["by_shape"]["b"] == ["102"]
    assert floor_auto.schedule_rows(_graph())["103"]["base_codes"] == []      # N/A is no base, not codes N and A


# ── build-ups: cited, from the documents only ────────────────────────────────

TEXTS = [
    {"text": "A. Adhesives: Water-resistant type; Basis of Design: Taylor Meta-Tec 2091.", "ref": "09 65 19 2.3.A",
     "section": "09 65 19 RESILIENT TILE FLOORING", "family": "resilient", "kind": "manual", "sheet_id": "spec.pdf#14",
     "bbox_norm": [0.1, 0.2, 0.8, 0.25]},
    {"text": "6. WHERE FLOOR FINISH CHANGES FROM ONE ROOM TO ANOTHER, SET JOINT OF THE MATERIALS AT THE THRESHOLD, "
             "ALIGNING THE TRANSITION STRIP TOWARDS THE INTERIOR OF THE ROOM.", "ref": "A801 note 6",
     "section": "A801 notes", "family": "notes", "kind": "note", "sheet_id": "s.pdf"},
    {"text": "1. ALL DRYWALL IS TO BE PRIMED AND PAINTED. ONE COAT OF PRIMER.", "ref": "A801 note 1",
     "section": "A801 notes", "family": "notes", "kind": "note", "sheet_id": "s.pdf"},
]
CONDS = [{"id": "c-vct", "finish_tag": "VCT-1", "flooring_type": "vct"},
         {"id": "c-cpt", "finish_tag": "CPT-1", "flooring_type": "carpet_tile"},
         {"id": "c-tr", "finish_tag": "FLOOR TRANSITION", "flooring_type": "transition"}]


def test_buildup_rows_are_cited_to_the_spec_paragraph_or_note():
    rows = floor_auto.plan_buildups(TEXTS, CONDS, {})
    got = {(r["condition_id"], r["fn"]): r for r in rows}
    vct = got[("c-vct", "adhesive")]
    assert vct["source"]["kind"] == "spec" and vct["source"]["ref"] == "09 65 19 2.3.A"
    assert "Taylor Meta-Tec 2091" in vct["item"] and vct["source"]["sheet_id"] == "spec.pdf#14"
    strip = got[("c-tr", "trim")]
    assert strip["source"]["ref"] == "A801 note 6" and strip["item"].startswith("Transition strip per A801 note 6")
    # the paint primer note states nothing for a floor, and the carpet has no spec line: nothing added for them
    assert ("c-vct", "primer") not in got and not any(c == "c-cpt" for c, _ in got)


def test_no_spec_no_row():
    assert floor_auto.plan_buildups([], CONDS, {}) == []


def _seed(tmp_path, monkeypatch, ann):
    pid = _project(tmp_path, monkeypatch)
    d = tmp_path / pid / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps({"schema": "spline.takeoff_canvas.v1", "project_id": pid, **ann}))
    return pid


def test_buildups_land_as_pencil_fill_a_placeholder_and_never_twice(tmp_path, monkeypatch):
    placeholder = {"key": "bld-ph", "item": "Adhesive — not named in reviewed condition evidence", "role": "adhesive",
                   "basis": "manual", "src": "decision", "needs_product": True, "need": "adhesive"}
    pid = _seed(tmp_path, monkeypatch, {"sheets": [], "shapes": [],
                                        "conditions": [{**CONDS[0], "buildup": [placeholder]}, CONDS[2]]})
    planned = floor_auto.plan_buildups(TEXTS, [CONDS[0], CONDS[2]], {})
    for row in planned:
        row['source'].update(text_sources=['ocr'],confidence_min=.71,recognition_status='ocr_unverified')
    assert floor_auto.apply_buildups(pid, planned) == {"added": 1, "patched": 1, "already": 0}
    conds = {c["id"]: c for c in main._read_annotations(pid)["conditions"]}
    ph = conds["c-vct"]["buildup"][0]
    assert ph["origin"]["reviewed"] is False and ph["origin"]["op"] == "patch"
    assert ph["origin"]["patch"]["source"]["ref"] == "09 65 19 2.3.A" and ph["origin"]["patch"]["src"] == "document"
    assert ph['origin']['patch']['source']['recognition_status']=='ocr_unverified'
    assert ph['origin']['patch']['source']['confidence_min']==.71
    new = conds["c-tr"]["buildup"][-1]
    assert new["src"] == "document" and new["source"]["kind"] == "spec" and new["origin"]["reviewed"] is False
    assert new['source']['text_sources']==['ocr'] and new['source']['recognition_status']=='ocr_unverified'
    assert floor_auto.apply_buildups(pid, planned) == {"added": 0, "patched": 0, "already": 2}


# ── the whole run: in-process loopback, no model call, a re-run duplicates nothing ───────────────────────────────

PENCIL = {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}


def _factory(**kw):
    c = TestClient(main.app, follow_redirects=kw.get("follow_redirects", False))
    c.cookies.clear()                       # the run authenticates with its turn token only
    return c


# Live 2026-10-18 (Multi-Trade): General + Flooring + Drywall ticked, General active. The run's derive_base and
# derive_transitions were refused (the suite followed only the active package); they follow the enabled packages now.
SET_F_PACKAGES = [{"id": "general", "label": "General takeoff", "trade": "general"},
                     {"id": "flooring", "label": "Flooring", "trade": "flooring", "suite_id": "flooring"},
                     {"id": "drywall", "label": "Drywall", "trade": "drywall", "suite_id": "drywall"}]


@needs_node
def test_derive_transitions_skip_existing_never_proposes_twice(tmp_path, monkeypatch):
    pid = _seed(tmp_path, monkeypatch, {
        "sheets": [{"sheet_id": "room-plan-set.pdf", "units_per_px": 0.05}],
        "conditions": [{"id": "ca", "finish_tag": "CPT-1"}, {"id": "cb", "finish_tag": "PT-1"}, {"id": "ct", "finish_tag": "T-1"}],
        "shapes": [{"id": "sa", "sheet_id": "room-plan-set.pdf", "condition_id": "ca", "measure_role": "floor_area",
                    "verts_norm": [[0.1, 0.2], [0.5, 0.2], [0.5, 0.8], [0.1, 0.8]]},
                   {"id": "sb", "sheet_id": "room-plan-set.pdf", "condition_id": "cb", "measure_role": "floor_area",
                    "verts_norm": [[0.5005, 0.2], [0.9, 0.2], [0.9, 0.8], [0.5005, 0.8]]}]})
    monkeypatch.setattr(config, "AGENT_TOKEN", "tok")
    monkeypatch.setattr(main, "_wall_backed_share", lambda *a, **k: None)   # a butt joint with no wall read behind it
    c = TestClient(main.app)
    c.cookies.clear()
    body = {"condition_a": "ca", "condition_b": "cb", "condition_id": "ct", "propose": True, "skip_existing": True}
    one = c.post(f"/api/projects/{pid}/canvas/derive-transitions", json=body, headers={"X-Spline-Agent-Token": "tok"}).json()
    two = c.post(f"/api/projects/{pid}/canvas/derive-transitions", json=body, headers={"X-Spline-Agent-Token": "tok"}).json()
    assert one["proposed"] >= 1 and two["proposed"] == 0
    assert any(s.get("reason") == "already_proposed" for s in two["skipped"])
    off = c.post(f"/api/projects/{pid}/canvas/derive-transitions", headers={"X-Spline-Agent-Token": "tok"},
                 json={**body, "sheet_ids": ["other.pdf"], "skip_existing": False}).json()
    assert off["proposed"] == 0 and off["runs"] == []                    # limited to the named sheets


def test_a_shared_edge_along_drawn_wall_linework_is_withheld_not_proposed(tmp_path, monkeypatch):
    """Demo 2026-11-21: rooms traced to their wall faces (doors crossed on the centerline) got their full shared walls
    proposed as transitions (63.3 LF where ~33 LF of thresholds exist). A run backed by wall linework is withheld."""
    pid = _seed(tmp_path, monkeypatch, {
        "sheets": [{"sheet_id": "room-plan-set.pdf", "units_per_px": 0.05}],
        "conditions": [{"id": "ca", "finish_tag": "CPT-1"}, {"id": "cb", "finish_tag": "PT-1"}, {"id": "ct", "finish_tag": "T-1"}],
        "shapes": [{"id": "sa", "sheet_id": "room-plan-set.pdf", "condition_id": "ca", "measure_role": "floor_area",
                    "verts_norm": [[0.1, 0.2], [0.5, 0.2], [0.5, 0.8], [0.1, 0.8]]},
                   {"id": "sb", "sheet_id": "room-plan-set.pdf", "condition_id": "cb", "measure_role": "floor_area",
                    "verts_norm": [[0.5005, 0.2], [0.9, 0.2], [0.9, 0.8], [0.5005, 0.8]]}]})
    monkeypatch.setattr(config, "AGENT_TOKEN", "tok")
    monkeypatch.setattr(main, "_wall_backed_share", lambda *a, **k: 0.95)
    monkeypatch.setattr(main, "_sheet_doorways", lambda *a, **k: [])
    c = TestClient(main.app)
    c.cookies.clear()
    out = c.post(f"/api/projects/{pid}/canvas/derive-transitions", headers={"X-Spline-Agent-Token": "tok"},
                 json={"condition_a": "ca", "condition_b": "cb", "condition_id": "ct", "propose": True}).json()
    assert out["proposed"] == 0
    held = [w for w in out["withheld"] if w["reason"] == "wall_backed"]
    assert held and held[0]["verts_norm"] and held[0]["wall_share"] == 0.95


# ── the assistant starts from the automatic result ───────────────────────────

from test_assistant_tools import _json_response, text_block


# ── base per room, from the schedule or the plan's callout stacks ────────────

def _stack_graph():
    """No room schedule: the finish legend names the base codes and the plan carries callout stacks (Multi-Trade A1.1)."""
    legend = [{"key": k, "sheet": "s.pdf", "cells": {"DESCRIPTION": {"text": d}}} for k, d in (
        ("T-M1", "PORCELAIN TILE"), ("T-M2", "PORCELAIN TILE 6X24"), ("B-M1", "TILE COVE BASE"), ("B-M2", "VINYL COVE BASE"))]
    tag = lambda text, x, y: {"sheet": "s.pdf", "text": text, "bbox": [x - 0.004, y - 0.003, x + 0.004, y + 0.003]}  # noqa: E731
    return {"tables": [{"kind": "finish", "sheet": "s.pdf", "title": {"text": "FINISH LEGEND"}, "rows": legend,
                        "region": [0.0, 0.0, 0.08, 0.3]}],
            "rooms": [], "tags": [tag("T-M1", 0.20, 0.50), tag("B-M1", 0.20, 0.512),      # kitchen: a stack in the room
                                  tag("T-M2", 0.70, 0.50), tag("B-M2", 0.70, 0.488),      # lobby: a stack in the room
                                  tag("B-M1", 0.04, 0.10)]}                              # the legend's own row: not plan


def test_room_base_codes_from_callout_stacks_and_a_room_without_its_own_callout_is_listed(tmp_path):
    sq = lambda x0, x1, y0=0.4, y1=0.6: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]  # noqa: E731
    ann = {"conditions": [{"id": "c1", "finish_tag": "T-M1"}, {"id": "c2", "finish_tag": "T-M2"}],
           "shapes": [{"id": "kitchen", "sheet_id": "s.pdf", "condition_id": "c1", "measure_role": "floor_area", "verts_norm": sq(0.1, 0.3)},
                      {"id": "lobby", "sheet_id": "s.pdf", "condition_id": "c2", "measure_role": "floor_area", "verts_norm": sq(0.6, 0.8)},
                      {"id": "cooler", "sheet_id": "s.pdf", "condition_id": "c1", "measure_role": "floor_area",
                       "verts_norm": sq(0.35, 0.45)}]}
    got = floor_auto.room_base_codes(tmp_path, _stack_graph(), ann, "s.pdf")
    skipped = got.pop("_skipped")
    assert {k: v["code"] for k, v in got.items()} == {"kitchen": "B-M1", "lobby": "B-M2"}
    assert skipped["cooler"]["code"] == "B-M1" and "no base callout in this room" in skipped["cooler"]["why"]
    ann["shapes"] = ann["shapes"][2:]                     # a finish none of whose rooms has its own callout: the stack pairs
    got = floor_auto.room_base_codes(tmp_path, _stack_graph(), ann, "s.pdf")
    assert got["cooler"]["code"] == "B-M1" and "callouts carry" in got["cooler"]["why"]


def test_room_base_codes_take_the_schedule_base_first(tmp_path):
    sq = lambda x0, x1: [[x0, 0.4], [x1, 0.4], [x1, 0.6], [x0, 0.6]]  # noqa: E731
    ann = {"conditions": [{"id": "c1", "finish_tag": "CPT-1"}],
           "shapes": [{"id": "a", "sheet_id": "s.pdf", "condition_id": "c1", "measure_role": "floor_area", "verts_norm": sq(0.1, 0.3)},
                      {"id": "c", "sheet_id": "s.pdf", "condition_id": "c1", "measure_role": "floor_area", "verts_norm": sq(0.7, 0.9)}]}
    got = floor_auto.room_base_codes(tmp_path, _graph(), ann, "s.pdf")
    got.pop("_skipped")
    assert got["a"]["code"] == "RB-1" and "schedule BASE" in got["a"]["why"]
    assert "c" not in got                                 # room 103: BASE N/A


def test_a_schedule_with_one_base_gives_it_to_every_room_unassigned_and_untagged_too(tmp_path):
    """Live 2026-10-19, Sierra A8.1: every schedule row says BASE 276, but 27 of 28 rooms (UNASSIGNED floors, numbering at
    odds with the schedule) got no base at all: 432 of the owner's 1,417 LF."""
    graph = _graph()
    for r in graph["tables"][0]["rows"]:
        r["cells"]["BASE"] = {"text": "RB-1"}
    sq = lambda x0, x1: [[x0, 0.4], [x1, 0.4], [x1, 0.6], [x0, 0.6]]  # noqa: E731
    ann = {"conditions": [{"id": "c1", "finish_tag": "CPT-1"}, {"id": "u", "finish_tag": floor_auto.UNASSIGNED}],
           "shapes": [{"id": "a", "sheet_id": "s.pdf", "condition_id": "c1", "measure_role": "floor_area", "verts_norm": sq(0.1, 0.3)},
                      {"id": "x", "sheet_id": "s.pdf", "condition_id": "u", "measure_role": "floor_area",
                       "verts_norm": [[0.1, 0.05], [0.2, 0.05], [0.2, 0.1], [0.1, 0.1]]}]}
    got = floor_auto.room_base_codes(tmp_path, graph, ann, "s.pdf")
    got.pop("_skipped")
    assert got["a"]["code"] == "RB-1" and "schedule BASE" in got["a"]["why"]
    assert got["x"]["code"] == "RB-1" and "3 of its 3 rows" in got["x"]["why"]
    # a schedule whose rooms differ gives an untagged room nothing
    assert "x" not in {k for k in floor_auto.room_base_codes(tmp_path, _graph(), ann, "s.pdf") if k != "_skipped"}


def test_room_base_codes_read_the_base_line_of_a_stacked_room_tag(tmp_path, monkeypatch):
    """Live 2026-10-19, Bank A-121: no schedule rows; each room tag is "106 / PT-500 / CPT-420 / WB-402" and the floor
    turn ended with no base. The tag's BASE line answers for its room; a room whose stack has no base line is listed."""
    sq = lambda x0, x1: [[x0, 0.4], [x1, 0.4], [x1, 0.6], [x0, 0.6]]  # noqa: E731
    ann = {"conditions": [{"id": "c1", "finish_tag": "CPT-420"}, {"id": "c2", "finish_tag": "T-402"}],
           "shapes": [{"id": "office", "sheet_id": "s.pdf", "condition_id": "c1", "measure_role": "floor_area", "verts_norm": sq(0.1, 0.3)},
                      {"id": "restroom", "sheet_id": "s.pdf", "condition_id": "c2", "measure_role": "floor_area", "verts_norm": sq(0.6, 0.8)}]}
    monkeypatch.setattr(floor_auto, "_stack_bases", lambda pdir, sid: {"106": {"base": "WB-402", "x": 0.2, "y": 0.5}})
    got = floor_auto.room_base_codes(tmp_path, {"tables": [], "rooms": [], "tags": []}, ann, "s.pdf")
    got.pop("_skipped")
    assert got == {"office": {"code": "WB-402", "why": "the BASE line of room tag 106"}}


def test_conditions_a_run_made_and_left_empty_are_withdrawn(tmp_path, monkeypatch):
    pid = _seed(tmp_path, monkeypatch, {"sheets": [], "conditions": [
        {"id": "keep", "finish_tag": "B-M1 BASE LF"}, {"id": "empty", "finish_tag": "B-M1"}, {"id": "old", "finish_tag": "B-M2"}],
        "shapes": [{"id": "s1", "sheet_id": "s.pdf", "condition_id": "keep", "measure_role": "linear", "verts_norm": [[0, 0], [1, 1]]}]})
    assert floor_auto.withdraw_empty_conditions(pid, ["keep", "empty"]) == ["B-M1"]
    assert [c["id"] for c in main._read_annotations(pid)["conditions"]] == ["keep", "old"]   # not made by this run: kept


def test_a_turns_count_conditions_survive_the_cleanup_for_the_symbol_sweep(tmp_path, monkeypatch):
    """Live 2026-10-19, AU Associates: count_takeoff made fixture conditions A-D for the symbol sweep (it places no markers
    itself) and the end-of-turn cleanup removed all four as empty."""
    pid = _seed(tmp_path, monkeypatch, {"sheets": [], "shapes": [], "conditions": [
        {"id": "a", "finish_tag": "A", "measure_kind": "count"}, {"id": "cpt", "finish_tag": "CPT-1"}]})
    assert floor_auto.withdraw_empty_conditions(pid, ["a", "cpt"], keep_counts=True) == ["CPT-1"]
    assert [c["id"] for c in main._read_annotations(pid)["conditions"]] == ["a"]


# ── the assistant routes base and transition asks to the rooms ───────────────


def test_floor_callouts_are_the_plans_floor_codes_and_the_most_called_out_one_wins(tmp_path):
    from shapely.geometry import Polygon
    g = _stack_graph()
    g["tags"].append({"sheet": "s.pdf", "text": "T-M2", "bbox": [0.226, 0.547, 0.234, 0.553]})   # a second code in the kitchen
    g["tags"].append({"sheet": "s.pdf", "text": "T-M1", "bbox": [0.146, 0.447, 0.154, 0.453]})
    calls = floor_auto.floor_callouts(tmp_path, "s.pdf", g)
    assert sorted(c["text"] for c in calls) == ["T-M1", "T-M1", "T-M2", "T-M2"]          # base tags and the legend row out
    box = lambda x0, x1: Polygon([(x0, 0.4), (x1, 0.4), (x1, 0.6), (x0, 0.6)])  # noqa: E731
    assert floor_auto.callout_code(box(0.1, 0.3), calls) == ("T-M1", {"T-M1": 2, "T-M2": 1})
    assert floor_auto.callout_code(box(0.6, 0.8), calls)[0] == "T-M2"
    assert floor_auto.callout_code(box(0.35, 0.45), calls) == (None, {})


def test_transition_types_come_from_finish_rows_never_mechanical_notes():
    """Live 2026-10-18, Multi-Trade: the mechanical key note "GASKET ... TRANSITION TO EF-2 ... DUCT" (M-sheet) was listed
    as a floor transition type."""
    legend = {"GASKET": {"code": "GASKET", "type": "transition", "sheet": "m.pdf", "text": "HOOD UP THRU ROOF AND TRANSITION TO EF-2"},
              "T1": {"code": "T1", "type": "transition", "sheet": "a.pdf", "text": "SCHLUTER RENO-T"},
              "T2": {"code": "T2", "type": "transition", "sheet": "a.pdf", "text": "TRANSITION AT DUCT CHASE"},
              "T3": {"code": "T3", "type": "transition", "sheet": "m.pdf", "text": "METAL REDUCER"},
              "CPT1": {"code": "CPT-1", "type": "carpet_tile", "sheet": "a.pdf", "text": "CARPET TILE"}}
    got = floor_auto.transition_kinds(legend, {"m.pdf": "M1.1", "a.pdf": "A130"})
    assert sorted(got) == ["T1"]


def test_schedule_check_spells_a_callout_code_as_the_plan_does(tmp_path):
    g = {"tables": [], "rooms": []}
    out = floor_auto.schedule_check(g, tmp_path, {"conditions": [], "shapes": []}, ["s.pdf"], extra_codes=["T-M1"])
    assert [r["code"] for r in out["rows_without_shape"]] == ["T-M1"]


def test_a_partial_rerun_drops_earlier_project_wide_items():
    """Live 2026-10-19, Office run 3: after the scale was confirmed the re-run kept 27 "no floor shape" schedule rows from the
    first pass next to its own "24 of 27", and the chat reported the record as contradicting itself."""
    rec = {"needs_you": [{"step": "schedule", "room": "200.01", "why": "no floor shape for this schedule row"},
                         {"step": "floors", "sheet_id": "a.pdf#2", "why": "confirm the scale"},
                         {"step": "floors", "sheet_id": "a.pdf#8", "why": "confirm the scale"}]}
    assert floor_auto.kept_needs(rec, ["a.pdf#8"]) == [rec["needs_you"][1]]
    assert floor_auto.kept_needs(rec, None) == []


def test_a_plan_skipped_only_as_a_duplicate_is_still_a_floor_plan_when_picked(monkeypatch):
    """Live 2026-10-19, Set R: the person picked A1.0 (scaled plan) and A1.1 (finish plan, same rooms); the
    automatic pick keeps one sheet per building and skipped A1.0 as a duplicate, so the pre-step skipped the plan the person
    wanted and ran on the unscaled one."""
    import plan_index
    monkeypatch.setattr(plan_index, "graph", lambda pdir: {"tables": []})
    monkeypatch.setattr(plan_index, "summary", lambda pid: {"sheets": [{"sheet_id": "a.pdf#7"}]})
    monkeypatch.setattr(floor_auto, "pick_sheets", lambda *a: (
        [{"sheet_id": "a.pdf#8"}],
        [{"sheet_id": "a.pdf#7", "why": "the same rooms as A1.1 (one building, one floor takeoff)"},
         {"sheet_id": "a.pdf#9", "why": "the index reads it as a detail sheet"}]))
    out = floor_auto.not_a_floor_plan("p", ["a.pdf#7", "a.pdf#8", "a.pdf#9", "a.pdf#10"])
    assert set(out) == {"a.pdf#9", "a.pdf#10"} and "detail" in out["a.pdf#9"]


def test_a_sheet_without_a_scale_is_named_so_the_floor_step_skips_it_instead_of_failing(monkeypatch):
    # live 2026-10-19, Restaurant A120 on a fresh trial upload: the floor step ran on an unscaled sheet and showed red
    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid})
    ann = {"sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.0278}, {"sheet_id": "plan.pdf#2"}]}
    monkeypatch.setattr(main, "_read_annotations", lambda pid: ann)
    assert floor_auto.scale_missing("p1", "plan.pdf") is False
    assert floor_auto.scale_missing("p1", "plan.pdf#1") is False          # page one: the canvas keeps the bare name
    assert floor_auto.scale_missing("p1", "plan.pdf#2") is True           # opened, never scaled
    assert floor_auto.scale_missing("p1", "plan.pdf#3") is True           # never opened


def test_a_numbered_base_reads_through_the_sheets_finish_key(monkeypatch):
    """Live 2026-10-20, Retail Store A3.1: the room finish schedule's BASE column says 1 / 2 / 3 and the key under it
    "BASES: 1. WOOD (WB-1) 2. RESILIENT 3. TILE (CT-2) 4. EXISTING"; base came out 0 LF."""
    import floor_model_check
    words = []
    def put(text, x, y):
        for i, w in enumerate(text.split()):
            words.append({"text": w, "bbox": [x + 0.012 * i, y, x + 0.012 * i + 0.01, y + 0.008]})
    put("BASES:", 0.50, 0.10)
    put("1. WOOD (WB-1)", 0.50, 0.11)
    put("2. RESILIENT", 0.50, 0.12)
    put("3. TILE (CT-2)", 0.50, 0.13)
    put("4. EXISTING", 0.50, 0.14)
    put("WALLS:", 0.62, 0.10)
    put("1. PAINTED GYPSUM", 0.62, 0.11)
    put("2. EPOXY PAINT", 0.62, 0.12)
    monkeypatch.setattr(floor_model_check, "native_words", lambda src, sid: words)
    keys = floor_model_check.numbered_keys(None, "a.pdf#4")
    assert keys == {"BASE": {"1": "WOOD (WB-1)", "2": "RESILIENT", "3": "TILE (CT-2)", "4": "EXISTING"}}
    legend = {"RB1": {"code": "RB-1", "type": "base", "text": "RESILIENT BASE FLEXCO #1"}}
    assert floor_auto.numbered_base("1", keys, legend) == ["WB-1"]
    assert floor_auto.numbered_base("2", keys, legend) == ["RB-1"]
    assert floor_auto.numbered_base("3", keys, legend) == ["CT-2"]
    assert floor_auto.numbered_base("4", keys, legend) == []          # existing: no new base
    assert floor_auto.numbered_base("2", keys, {}) == ["BASE 2"]       # no legend entry: as the documents number it
    assert floor_auto.numbered_base("RB-1", keys, legend) is None and floor_auto.numbered_base("7", keys, legend) is None


# ── base codes read off the sheet's own text: a WALL BASE legend the index missed, and general notes ────────────────

def _text_sheet(tmp_path, lines, name="s.pdf"):
    """A one-page project source with text lines [(x, y, text)] in points (1224 x 792)."""
    import pdf_fixtures as fitz
    (tmp_path / "source").mkdir(exist_ok=True)
    doc = fitz.Document()
    page = doc.new_page(width=1224, height=792)
    for x, y, text in lines:
        page.insert_text((x, y), text, fontsize=7)
    doc.save(tmp_path / "source" / name)


def test_a_wall_base_legend_the_index_did_not_read_names_its_codes_as_base(tmp_path):
    """Live 2026-10-20, Ice Cream Shop A115: WALL BASE B-01..B-05 printed beside the finish schedule (each word printed twice) and
    the plan's B-0x callouts were taken for floor tags; no room got base."""
    _text_sheet(tmp_path, [(560, 340, "WALL BASE"),
                           (560, 350, "B-01 B-01"), (580, 350, "TILE TILE BASE BASE"),
                           (560, 366, "B-02 QUARRY TILE COVE DALTILE QUARRY TEXTURES"), (575, 371, "BASE"),
                           (560, 382, "B-04 COVE TILE BASE"),
                           (560, 400, "WALL FINISH"), (560, 410, "T-01 PORCELAIN TILE"),
                           (300, 600, "BASE B-7")])
    assert floor_auto.text_base_codes(tmp_path, "s.pdf") == {"B01", "B02", "B04", "B7"}


def test_general_notes_give_typical_bases_by_floor_family(tmp_path):
    """Live 2026-10-20, Mixed-Use Williamsburg I101: base was taken off only in the five rooms with their own B-1 callout."""
    _text_sheet(tmp_path, [(900, 700, "ALL CARPET AND TILE TO RECEIVE B-1 BASE UNLESS OTHERWISE NOTED."),
                           (900, 720, "SEALED CONCRETE FLOOR WITH B-3 BASE.")])
    notes = floor_auto.typical_bases(tmp_path, "s.pdf")
    assert [(n["code"], sorted(n["floors"] or [])) for n in notes] == [("B-1", ["carpet", "tile"]), ("B-3", ["concrete"])]
    legend = {}
    pick = lambda tag, ft="": (floor_auto._note_base(notes, {"finish_tag": tag, "flooring_type": ft}, legend) or {}).get("code")  # noqa: E731
    assert pick("CPT-1", "carpet_tile") == "B-1" and pick("PT-2", "porcelain") == "B-1"
    assert pick("SC-1", "sealed_concrete") == "B-3"
    assert pick(floor_auto.UNASSIGNED) == "B-1"          # floor not known yet: the note naming the most floor families
    assert pick("VCT-1", "vct") is None                  # a resilient floor the notes do not name gets no assumed base


def test_room_base_codes_use_the_notes_for_rooms_nothing_else_answers(tmp_path):
    _text_sheet(tmp_path, [(900, 700, "ALL CARPET AND TILE TO RECEIVE B-1 BASE UNLESS OTHERWISE NOTED.")])
    sq = lambda x0, x1: [[x0, 0.4], [x1, 0.4], [x1, 0.6], [x0, 0.6]]  # noqa: E731
    ann = {"conditions": [{"id": "c1", "finish_tag": "CPT-1", "flooring_type": "carpet_tile"}],
           "shapes": [{"id": "a", "sheet_id": "s.pdf", "condition_id": "c1", "measure_role": "floor_area", "verts_norm": sq(0.1, 0.3)}]}
    got = floor_auto.room_base_codes(tmp_path, {"tables": [], "rooms": [], "tags": []}, ann, "s.pdf")
    assert got["a"]["code"] == "B-1" and got["a"]["why"].startswith("the sheet's note: ALL CARPET AND TILE")


def test_a_room_whose_schedule_row_has_no_base_gets_none_from_the_schedules_one_base(tmp_path):
    """Live 2026-10-20, Sierra A8.1: 116 PROCESSING ROOM and 117 ELECTRIC ROOM leave BASE blank; the schedule's one base
    276 ran around both."""
    graph = _graph()
    for r in graph["tables"][0]["rows"][:2]:
        r["cells"]["BASE"] = {"text": "RB-1"}
    graph["tables"][0]["rows"].append({"key": "104", "sheet": "s.pdf#2", "cells": {
        "ROOM NAME": {"text": "LOBBY"}, "FLOOR": {"text": "CPT-1"}, "BASE": {"text": "RB-1"}}})
    sq = lambda x0, x1: [[x0, 0.4], [x1, 0.4], [x1, 0.6], [x0, 0.6]]  # noqa: E731
    ann = {"conditions": [{"id": "c1", "finish_tag": "VCT-1"}],
           "shapes": [{"id": "storage", "sheet_id": "s.pdf", "condition_id": "c1", "measure_role": "floor_area", "verts_norm": sq(0.7, 0.9)}]}
    got = floor_auto.room_base_codes(tmp_path, graph, ann, "s.pdf")
    assert "storage" not in got and "gives room 103 no base" in got["_skipped"]["storage"]["why"]


def test_a_base_code_drawn_with_two_letters_swapped_is_carried_as_the_scheduled_base():
    """Office Building A461A, 2026-11-07: the finish plan's callouts read PBT-1, the porcelain schedule defines PTB-1 and no
    PBT-1. The rooms take PTB-1, carried and said so: no question, no second base condition."""
    legend = {"PTF1": {"code": "PTF-1", "type": "tile"}, "PTB1": {"code": "PTB-1", "type": "base"}}
    out = {"a102": {"code": "PBT-1", "why": "a finish plan callout points into the room"},
           "a203": {"code": "PTB-1", "why": "printed inside the room"}}
    skipped = {"a103": {"code": "PBT-1", "why": "x"}}
    floor_auto.typo_twins(out, skipped, legend, {}, {})
    assert out["a102"]["code"] == "PTB-1" and out["a102"]["typo_of"] == "PBT-1" and out["a102"]["carried"]
    assert "drawn as PBT-1, carried as PTB-1" in out["a102"]["why"]
    assert out["a203"] == {"code": "PTB-1", "why": "printed inside the room"}           # already right: untouched
    assert skipped["a103"]["code"] == "PTB-1"


def test_a_swapped_code_stays_as_drawn_when_it_is_defined_or_the_swap_is_ambiguous():
    legend = {"PTB1": {"code": "PTB-1", "type": "base"}, "PBT1": {"code": "PBT-1", "type": "base"}}
    out = {"r": {"code": "PBT-1", "why": "w"}}
    floor_auto.typo_twins(out, {}, legend, {}, {})
    assert out["r"]["code"] == "PBT-1" and "typo_of" not in out["r"]          # both defined: two products, not a typo
    out = {"r": {"code": "RB-12", "why": "w"}}
    floor_auto.typo_twins(out, {}, {"RB1": {"code": "RB-1", "type": "base"}}, {}, {})
    assert out["r"]["code"] == "RB-12"                                           # different number: never a twin
