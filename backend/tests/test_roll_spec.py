"""Roll goods from the documents (floor_auto.roll_spec / roll_step, Flooring suite only).

Pinned here:
- a broadloom / sheet goods finish row's roll width, pattern repeat (W x L, inches or feet) and match (half drop,
  quarter / fractional drop, straight) are read off its own text; nothing it does not state is filled in;
- a carpet row that sells by the tile ('12" x 36" Tile') is carpet tile, never roll goods;
- the automatic run writes the stated spec over the Roll box defaults (default_roll_setup = rollgoods.js
  defaultRollSetup), never over a spec already on the condition, never when the row states nothing, and not at all
  on a project without the Flooring suite;
- the spec it writes is one the roll-setup endpoint accepts.
"""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import floor_auto
import main
import store
import suites

# Finish legend rows as an interiors set prints them (a hospital interiors set I-901, 2026-09, manufacturer names removed)
CPT1 = ("Carpet Mfr A BC581 Collection: Heritage II; Pattern: Spirit, Solution Dyed; Backing: Unibond Plus; "
        "12' Broadloom; 48oz Weight; Pattern Rpt: 72\"W x 66\"L 928 Stoneware")
CPT2 = ("Carpet Mfr A BC594 Collection: Alliance; Pattern: Layered Lines, Solution Dyed; Backing: Unibond Plus; "
        "12' Broadloom; 42oz Weight; Pattern  Rpt: 72\"W x 124.4\"L 938 Cascade")
CPT5 = ("Carpet Mfr B I0443 Collection: Stories Chapter 2; Pattern: Tested, Solution Dyed; Backing: Classicbac; "
        "12' Broadloom; 28oz Weight; Installation  Pattern Rpt: 12'W x 12'L 43530 Faultless")
TCPT1 = ("Carpet Mfr A BT637 Collection: Alliance; Pattern: Pixelated Path, Solution Dyed; Backing: Ecoflex One; "
         "12\" x 36\" Tile; 22oz Weight 739 Birdsong Install Method: Brick Ashlar")


@pytest.mark.parametrize("text,want", [
    (CPT1, {"roll_width_ft": 12, "pattern_repeat_width_in": 72, "pattern_repeat_length_in": 66}),
    (CPT2, {"roll_width_ft": 12, "pattern_repeat_width_in": 72, "pattern_repeat_length_in": 124.4}),
    (CPT5, {"roll_width_ft": 12, "pattern_repeat_width_in": 144, "pattern_repeat_length_in": 144}),
    ("BROADLOOM CARPET, 13'-6\" WIDE, PATTERN REPEAT 36\"L X 24\"W, QUARTER DROP MATCH",
     {"roll_width_ft": 13.5, "pattern_repeat_width_in": 24, "pattern_repeat_length_in": 36, "pattern_match": "drop",
      "pattern_drop_fraction": 0.25}),
    ("BROADLOOM, ROLL WIDTH: 12 FT, PATTERN REPEAT: L 27\" W 27\", HALF-DROP",
     {"roll_width_ft": 12, "pattern_repeat_width_in": 27, "pattern_repeat_length_in": 27, "pattern_match": "half_drop"}),
    ("CARPET 12' BROADLOOM, STRAIGHT MATCH, PATTERN REPEAT: 24\"W x 24\"L",
     {"roll_width_ft": 12, "pattern_repeat_width_in": 24, "pattern_repeat_length_in": 24, "pattern_match": "straight"}),
    ("BROADLOOM, 1/3 DROP MATCH", {"pattern_match": "drop", "pattern_drop_fraction": 0.3333}),
    ("SHEET VINYL, 6'-7\" WIDE ROLL, HEAT WELDED SEAMS", {"roll_width_ft": 6.5833}),
    ("HETEROGENEOUS SHEET VINYL 2 M ROLL", {"roll_width_ft": 6.5617}),
    # a hospital interiors set SV-1 / SV-2: width x the physical roll length
    ("Sheet Vinyl Mfr C VMI2019P Walkway 20; Roll Dimensions: 6'7\" x 65'5\"; 2.0mm Thickness",
     {"roll_width_ft": 6.5833, "roll_length_ft": 65.42}),
    ("Sheet Vinyl Mfr D 0796V Tatami Sheet; Roll Dimensions:6.56 ft x 68.5", {"roll_width_ft": 6.56, "roll_length_ft": 68.5}),
    ("RUBBER SHEET FLOORING, 4 FT WIDE ROLLS", {"roll_width_ft": 4}),
    # a count is not a repeat, and a row that states nothing gets nothing
    ("12' BROADLOOM, REPEAT 2 TIMES AT CORRIDOR", {"roll_width_ft": 12}),
    ("CARPET, SEE SPECIFICATIONS", {}),
])
def test_roll_spec_reads_what_the_row_states(text, want):
    got = floor_auto.roll_spec(text)
    assert set(got) == set(want), got
    for k, v in want.items():
        assert got[k] == pytest.approx(v, abs=1e-3), (k, got)


def test_carpet_sold_by_the_tile_is_carpet_tile_and_broadloom_is_roll_goods():
    assert floor_auto.flooring_type("TCPT-1", TCPT1) == "carpet_tile"
    assert floor_auto.flooring_type("CPT-1", CPT1) == "carpet"
    assert floor_auto.flooring_type("CPT-1", "CARPET TILE, 24\" X 24\"") == "carpet_tile"


def test_legend_rows_carry_their_roll_spec_only_for_roll_goods():
    graph = {"tables": [{"kind": "finish-legend", "title": "FINISH LEGEND", "sheet": "i901.pdf", "rows": [
        {"key": "CPT-1", "cells": {"DESCRIPTION": {"text": CPT1}}},
        {"key": "TCPT-1", "cells": {"DESCRIPTION": {"text": TCPT1}}},
    ]}]}
    legend = floor_auto.finish_legend(graph)
    assert legend["CPT1"]["type"] == "carpet" and legend["CPT1"]["roll"]["pattern_repeat_length_in"] == 66
    assert legend["TCPT1"]["type"] == "carpet_tile" and legend["TCPT1"]["roll"] == {}


def test_default_roll_setup_is_the_roll_box_default():
    js = (Path(__file__).resolve().parents[2] / "frontend/src/suites/flooring/lib/rollgoods.js").read_text()
    body = re.search(r"export function defaultRollSetup\(ft\) \{\s*return \{(.*?)\};", js, re.S).group(1)
    pairs = dict(re.findall(r"(\w+):\s*([^,]+?)(?=,\s*\w+:|\s*$)", body.strip()))
    for ft in ("carpet", "sheet_vinyl"):
        py = floor_auto.default_roll_setup(ft)
        assert set(py) == set(pairs), sorted(set(py) ^ set(pairs))
        for k, v in pairs.items():
            want = ("sy" if ft == "carpet" else "sf") if k == "price_unit" else json.loads(v.replace('"', '"'))
            assert py[k] == want, (ft, k)


class _Caller:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def tool(self, name, args):
        if self.fail:
            raise floor_auto.ToolFailed("409 suite_off")
        self.calls.append((name, args))
        return {"ok": True}


def _ann(monkeypatch, conditions, flooring=True):
    monkeypatch.setattr(main, "_read_annotations", lambda pid: {"conditions": conditions})
    monkeypatch.setattr(suites, "is_available", lambda name, pid=None: flooring and name == "flooring")


LEGEND = {"CPT1": {"code": "CPT-1", "type": "carpet", "roll": floor_auto.roll_spec(CPT1)},
          "CPT2": {"code": "CPT-2", "type": "carpet", "roll": floor_auto.roll_spec(CPT2 + " HALF DROP")},
          "SV1": {"code": "SV-1", "type": "sheet_vinyl", "roll": {}},
          "TCPT1": {"code": "TCPT-1", "type": "carpet_tile", "roll": {}}}


def test_the_run_writes_the_stated_spec_and_never_over_the_estimators(monkeypatch):
    mine = {"roll_width_ft": 15, "roll_length_ft": 0, "seam_allowance_in": 2, "wall_overage_in": 3,
            "doorway_overage_in": 1, "direction": "ns", "price_unit": "sy"}
    _ann(monkeypatch, [{"id": "c1", "finish_tag": "CPT-1", "flooring_type": "carpet"},
                       {"id": "c2", "finish_tag": "CPT-2", "flooring_type": "carpet", "roll_setup": mine},
                       {"id": "c3", "finish_tag": "SV-1", "flooring_type": "sheet_vinyl"},
                       {"id": "c4", "finish_tag": "TCPT-1", "flooring_type": "carpet_tile"}])
    caller, needs = _Caller(), []
    out = floor_auto.roll_step("p1", caller, LEGEND, needs)
    assert [c[1]["condition_id"] for c in caller.calls] == ["c1"]          # c2 is the estimator's; SV-1 states nothing
    rs = caller.calls[0][1]["roll_setup"]
    assert rs == {**floor_auto.default_roll_setup("carpet"), "roll_width_ft": 12.0,
                  "pattern_repeat_width_in": 72.0, "pattern_repeat_length_in": 66.0}
    assert out == [{"condition_id": "c1", "tag": "CPT-1", "roll_setup": rs}]
    # a repeat with no stated match is figured straight and said so
    assert [n["code"] for n in needs] == ["CPT-1"] and "no match" in needs[0]["why"]


def test_no_flooring_suite_no_roll_step(monkeypatch):
    _ann(monkeypatch, [{"id": "c1", "finish_tag": "CPT-1", "flooring_type": "carpet"}], flooring=False)
    caller = _Caller()
    assert floor_auto.roll_step("p1", caller, LEGEND, []) == [] and caller.calls == []


def test_a_refused_write_is_listed_not_raised(monkeypatch):
    _ann(monkeypatch, [{"id": "c1", "finish_tag": "CPT-1", "flooring_type": "carpet"}])
    needs = []
    assert floor_auto.roll_step("p1", _Caller(fail=True), LEGEND, needs) == []
    assert needs and needs[0]["step"] == "roll" and "set_roll_setup failed" in needs[0]["why"]


def test_the_written_spec_is_one_the_endpoint_accepts(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "t")
    (tmp_path / "p1" / "takeoff_canvas").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Clinic"}))
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(
        {"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [], "shapes": [],
         "conditions": [{"id": "c1", "finish_tag": "CPT-1", "flooring_type": "carpet"}]}))
    rs = {**floor_auto.default_roll_setup("carpet"), **floor_auto.roll_spec(CPT5 + " QUARTER DROP")}
    c = TestClient(main.app)
    c.cookies.clear()
    r = c.post("/api/projects/p1/canvas/roll-setup", json={"condition_id": "c1", "roll_setup": rs},
               headers={"X-Spline-Agent-Token": "t"})
    assert r.status_code == 200, r.text
    stored = json.loads((tmp_path / "p1" / "takeoff_canvas" / "annotations.json").read_text())["conditions"][0]
    assert stored["roll_setup"]["pattern_match"] == "drop" and stored["roll_setup"]["pattern_drop_fraction"] == 0.25


def test_the_assistant_note_says_what_roll_spec_was_read(monkeypatch):
    rs = {**floor_auto.default_roll_setup("carpet"), **floor_auto.roll_spec(CPT2 + " QUARTER DROP")}
    monkeypatch.setattr(floor_auto, "read", lambda pid: {"state": "done", "index_key": "k", "finished_at": 0,
                                                         "roll_specs": [{"condition_id": "c1", "tag": "CPT-2", "roll_setup": rs}]})
    monkeypatch.setattr(floor_auto, "index_key", lambda pid: "k")
    assert "CPT-2 12' roll, repeat 72\"W x 124.4\"L drop 0.25" in floor_auto.note("p1")


# ── the specifications fill what the legend row leaves out ──────────────────────
# Clause wording is standard spec-section phrasing (09 68 16 Sheet Carpeting / 09 65 16 Resilient Sheet Flooring); the
# clauses are what floor_auto._manual_clauses returns from a project's parsed specifications.
CARPET_SEC = "09 68 16 SHEET CARPETING"


def test_spec_wording_with_words_for_the_axes_is_read():
    got = floor_auto.roll_spec("Pattern Repeat: 24 inches wide by 36 inches long; half-drop match. Roll Width: 12 feet.")
    assert got == {"roll_width_ft": 12.0, "pattern_repeat_width_in": 24.0, "pattern_repeat_length_in": 36.0, "pattern_match": "half_drop"}


def test_the_spec_section_fills_only_what_the_row_left_out_and_never_another_carpets_clause(monkeypatch):
    clauses = [{"section": CARPET_SEC, "ref": "09 68 16 2.1.A", "text": "CPT-2: Pattern Repeat: 36 inches wide by 48 inches long, quarter drop."},
               {"section": CARPET_SEC, "ref": "09 68 16 2.1.B", "text": "CPT-1: Roll Width: 13 feet 6 inches. Pattern repeat 24\"W x 24\"L, half drop match."},
               {"section": "09 65 13 RESILIENT BASE", "ref": "09 65 13 2.1", "text": "Pattern repeat 99\"W x 99\"L"}]
    rs, refs = floor_auto.spec_roll(clauses, "carpet", "CPT-1", only_one=False)
    assert rs == {"roll_width_ft": 13.5, "pattern_repeat_width_in": 24.0, "pattern_repeat_length_in": 24.0, "pattern_match": "half_drop"}
    assert refs == ["09 68 16 2.1.B"]
    # a clause naming no tag applies only when this is the project's one carpet
    plain = [{"section": CARPET_SEC, "ref": "09 68 16 2.2", "text": "Roll width: 12 feet. Pattern Repeat: 18 inches wide by 18 inches long."}]
    assert floor_auto.spec_roll(plain, "carpet", "CPT-1", only_one=False) == ({}, [])
    assert floor_auto.spec_roll(plain, "carpet", "CPT-1", only_one=True)[0]["pattern_repeat_length_in"] == 18.0
    # the legend row wins where both state a field; the spec fills the rest
    _ann(monkeypatch, [{"id": "c1", "finish_tag": "CPT-1", "flooring_type": "carpet"}])
    legend = {"CPT1": {"code": "CPT-1", "type": "carpet", "roll": {"roll_width_ft": 12.0}}}
    caller = _Caller()
    out = floor_auto.roll_step("p1", caller, legend, [], clauses=clauses)
    rs = caller.calls[0][1]["roll_setup"]
    assert rs["roll_width_ft"] == 12.0 and rs["pattern_repeat_length_in"] == 24.0 and rs["pattern_match"] == "half_drop"
    assert out[0]["spec_refs"] == ["09 68 16 2.1.B"]
