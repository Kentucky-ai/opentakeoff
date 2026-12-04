"""Door takeoff correctness fixes from a live walkthrough (2026-12-03, a restaurant CD set): the reply's schedule-match
line, walk-in box doors, a pair of leaves from the door model, and the drawn-door reader's box over the opening.
Fictional data only."""
from __future__ import annotations

import sys
from types import SimpleNamespace

import httpx
import pytest

import doors_windows_takeoff as dwt
from procedures import receipt, reconcile
from procedures.measure import schedule_matched_marks
from project_record import doors_placed
from test_door_detect import V2_SUBTYPES, FakeKA


# ── #12: "none of the counts match a door schedule row" only when none did ──────────────────────────────────────────

def _run(items, matched):
    record = SimpleNamespace(code_rows=lambda _c: [], code_legends=lambda _c: [])
    spec = SimpleNamespace(reconcile=("quantity_without_row",))
    return SimpleNamespace(spec=spec, items=items, sheets=[], record=record, schedule_matched_marks=matched)


def _item(label, cond):
    return {"kind": "count", "label": label, "condition_id": cond, "assignment": {"status": "booked", "condition_id": cond}}


def test_doors_matched_to_schedule_rows_are_said_and_not_listed_as_rowless():
    res = {"doors": {"groups": [{"marks": ["2"], "refs": ["door schedule row 2"]},
                                {"marks": ["3"], "refs": ["door schedule row 3"]},
                                {"marks": ["drawn 1", "drawn 2"], "refs": []}]}}
    matched = schedule_matched_marks(res)
    assert matched == {"2", "3"}
    items = [_item("2", "c-b"), _item("3", "c-c"), _item("drawn 1", "c-d"), _item("drawn 2", "c-d"), _item("check", "c-x")]
    run = _run(items, matched)
    q = {"rows": [{"code": t, "condition_id": c, "qty": n, "unit": "EA"}
                  for t, c, n in (("DR-B", "c-b", 1), ("DR-C", "c-c", 1), ("DR 2-8", "c-d", 2), ("DR-CHECK", "c-x", 1))]}
    out = reconcile.reconcile(run, q)
    assert [r["condition"] for r in out["quantity_without_row"]] == ["DR 2-8", "DR-CHECK"]
    assert run.schedule_matched == {"matched": 2, "of": 5}
    assert receipt.schedule_matched_text(run.schedule_matched) == "2 of 5 doors matched to door schedule rows"
    assert receipt.schedule_matched_text({"matched": 0, "of": 3}).startswith("none of the 3 doors")


def test_without_a_schedule_match_reconcile_is_unchanged():
    run = _run([_item("drawn 1", "c-d")], set())
    out = reconcile.reconcile(run, {"rows": [{"code": "DR 2-8", "condition_id": "c-d", "qty": 1, "unit": "EA"}]})
    assert len(out["quantity_without_row"]) == 1 and not hasattr(run, "schedule_matched")


# ── #15: walk-in cooler / freezer box doors are not building doors ──────────────────────────────────────────────────

def test_a_swing_by_a_walk_in_label_goes_to_needs_you_not_the_count(tmp_path, monkeypatch):
    page_ft = [100.0, 80.0]
    swings = [{"sheet_id": "p.pdf", "at": [0.20, 0.50], "leaves": 1, "width_in": 36, "tag": None, "kind": "swing", "page_ft": page_ft},
              {"sheet_id": "p.pdf", "at": [0.70, 0.50], "leaves": 1, "width_in": 36, "tag": None, "kind": "swing", "page_ft": page_ft}]
    monkeypatch.setattr(dwt, "plan_doors", lambda *a, **k: {"doors": [dict(s) for s in swings], "untagged": []})
    monkeypatch.setattr(dwt, "_screened_ends", lambda *a: [])
    monkeypatch.setattr(dwt, "_walkin_words", lambda *a: [(0.73, 0.52)])     # a WALK-IN COOLER label 3.7 ft away
    doors = {"located": {"2": ("p.pdf", [[0.5, 0.1]])}}
    got = dwt._drawn_not_scheduled(tmp_path, {}, doors, {}, set(), [])
    assert [d["at"] for d in got["doors"]] == [[0.20, 0.50]]
    assert got["walkin"] == [{"at": [0.70, 0.50], "width_in": 36}]


@pytest.mark.parametrize("word, hit", [("COOLER", True), ("FREEZER", True), ("WALK-IN", True), ("WALKIN", True),
                                       ("Cooler", True), ("OFFICE", False), ("WALKWAY", False)])
def test_walk_in_words(word, hit):
    assert bool(dwt._WALKIN.match(word)) is hit


# ── #16: a pair of leaves is one opening box, never one leaf ────────────────────────────────────────────────────────

def _answer(doors):
    def answer(path, body):
        return httpx.Response(200, json={"doors": doors, "openings": [], "boxes": [],
                                          "endpoint": {"model": {"version": "r12-e01-v1", "subtypes": V2_SUBTYPES}}})
    return answer


def test_two_leaves_meeting_on_one_wall_are_one_pair_box(monkeypatch):
    import door_detect
    # 20 px/ft: two 3'-0" leaves (60 px) meeting at x=160 on the wall y=100, and a lone door further along
    leaves = [{"subtype": "single_swing", "bbox_pt": [100, 100, 160, 160], "conf": 0.9, "cls_id": 0, "p1": [100, 100], "p2": [160, 100]},
              {"subtype": "single_swing", "bbox_pt": [160, 100, 220, 160], "conf": 0.8, "cls_id": 0, "p1": [220, 100], "p2": [161, 101]},
              {"subtype": "single_swing", "bbox_pt": [400, 100, 460, 160], "conf": 0.9, "cls_id": 0, "p1": [400, 100], "p2": [460, 100]}]
    monkeypatch.setitem(sys.modules, "kentucky_ai", FakeKA(predict=_answer(leaves)))
    out = door_detect.predict(b"png", 20)
    kinds = sorted((out["classes"][b[5]], [round(v) for v in b[:4]]) for b in out["boxes"])
    assert kinds == [("double_swing", [90, 90, 230, 111]), ("single_swing", [390, 90, 470, 110])]
    assert door_detect.DOOR_KIND["double_swing"] == "pair"


def test_two_doors_with_a_pier_between_stay_two_doors():
    import door_detect
    a = (((100.0, 100.0), (160.0, 100.0)), [0, 0, 0, 0, 0.9, 0])
    b = (((180.0, 100.0), (240.0, 100.0)), [0, 0, 0, 0, 0.9, 0])        # 1 ft of wall between them
    c = (((160.0, 100.0), (160.0, 160.0)), [0, 0, 0, 0, 0.9, 0])        # a leaf at right angles (a corner)
    assert door_detect.pair_leaves([a, b], 20) == []
    assert door_detect.pair_leaves([a, c], 20) == []


# ── #11: the drawn-door reader's box spans the opening ──────────────────────────────────────────────────────────────

def test_opening_box_spans_jamb_to_jamb_half_a_foot_either_side():
    # a page of 100 x 80 ft at 1 ft per point: half a foot is 0.005 / 0.00625 of the page
    b = dwt.opening_box([(0.40, 0.50), (0.43, 0.50)], 0.5 / 100, 0.5 / 80)
    assert b == pytest.approx([0.395, 0.49375, 0.435, 0.50625])
    assert dwt.opening_box([(0.4, 0.5)], 0.01, 0.01) is None


def test_indexed_door_rows_carry_the_opening_from_hinge_to_closed_end():
    leaf = {"hinge_norm": [0.40, 0.50], "tip_norm": [0.40, 0.47], "ends_norm": [[0.40, 0.47], [0.43, 0.50]], "hand": "LH",
            "width_in": 36}
    read = {"doors": [{"leaves": [leaf]}], "fpp": 1.0, "page_pt": [100.0, 80.0]}
    row = doors_placed.plan_door_rows(read)[0]
    assert row["opening_norm"] == pytest.approx([0.395, 0.49375, 0.435, 0.50625])     # not the arc's swing into the room


# ── #25: the receipt names each door's source and whether the paid door model ran ───────────────────────────────────

def test_door_sources_name_the_schedule_tag_the_drawn_reader_and_the_door_model():
    shapes = [{"label": "2", "sweep": {"method": "schedule_tag"}}, {"label": "drawn 1", "sweep": {"method": "schedule_tag"}},
              {"label": "check", "sweep": {"method": "door_model:swing", "score": 0.9}},
              {"label": "check", "sweep": {"method": "door_model:pair"}}]
    assert dwt.door_sources(shapes) == {"schedule tag": 1, "drawn door reader": 1, "Kentucky AI door model": 2}


@pytest.mark.parametrize("dm, says", [
    ({"ran": True, "found": 3, "sheets": [{"sheet_id": "A1.0", "status": "ok", "found": 3}]},
     "The Kentucky AI door model ran on A1.0: 3 door(s)"),
    ({"ran": True, "found": 0, "sheets": [{"sheet_id": "A1.0", "status": "error", "why": "the door detector answered 502"}]},
     "did not run (A1.0: the door detector answered 502)"),
    ({"ran": False, "needs_ok": True, "note": "Your company's door model ($1.00 a sheet) can also read…"},
     "did not run (its cost was not approved for this turn)"),
    ({"ran": False, "note": "Sign in to Kentucky AI to use the door model."},
     "did not run (Sign in to Kentucky AI to use the door model)"),
])
def test_the_door_model_line_says_plainly_whether_it_ran(dm, says):
    assert says in dwt.door_model_line(dm)


def test_the_receipt_carries_the_sources_and_the_model_line():
    r = {"door_sources": {"schedule tag": 2, "drawn door reader": 0, "Kentucky AI door model": 3},
         "door_model_line": "The Kentucky AI door model did not run (no scale)."}
    assert receipt.door_source_lines(r) == ["Doors by source: 2 from the schedule tag, 3 from the Kentucky AI door model",
                                            "The Kentucky AI door model did not run (no scale)"]


def test_the_doors_takeoff_runs_the_door_model_and_reports_its_source(monkeypatch):
    """The model call mocked: the tool's result carries its finds by source and the ran line, which the procedure keeps."""
    from procedures import measure
    dm = {"ran": True, "found": 1, "sheets": [{"sheet_id": "A1.0", "status": "ok"}]}
    res = {"doors": {"groups": []}, "door_model": dm, "door_model_line": dwt.door_model_line(dm),
           "door_sources": {"schedule tag": 0, "drawn door reader": 0, "Kentucky AI door model": 1}}
    run = SimpleNamespace(options={}, sheets=["A1.0"], platform=SimpleNamespace(canvas=lambda: {"shapes": [], "conditions": []}),
                          measured_without_shapes={}, condition_is_trade=lambda c: True)
    monkeypatch.setattr(measure, "_call", lambda run_, tool, call: res)
    measure.m_tool_job(run, {"tool": "doors_windows_takeoff"})
    assert run.door_sources["Kentucky AI door model"] == 1 and run.door_model_line.startswith("The Kentucky AI door model ran")
