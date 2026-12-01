"""Roll goods through a page turn (page_tools.rotate_rolls): a quarter turn must never silently change a quantity.

The roll direction (per condition) and each room's hand-edited cut layout are page-relative; they turn with the
page. Checked against the real roll planner (frontend/src/suites/flooring/lib/rollgoods.js computeRollLayout, run in
Node): the same room turned, with the turned direction and the turned cut edits, plans the same cuts and the same
order footage. A turn the planner cannot follow exactly (it lays lanes from the low wall, so a turn that reverses the
lane order re-lays them) is flagged for review instead."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import page_tools as PT

ROOT = Path(__file__).resolve().parents[2]
WF, HF = 120.0, 80.0          # the sheet in feet (e.g. 1/8" scale, 2 px per pt, units_per_px = 1/18)
# an L-shaped room (feet), wide enough to need three 12' lanes either way
ROOM = [(10, 10), (40, 10), (40, 25), (25, 25), (25, 36), (10, 36)]


def turn_pt(p, a):
    x, y = p
    if a == 90:
        return (HF - y, x)
    if a == 180:
        return (WF - x, HF - y)
    if a == 270:
        return (y, WF - x)
    return (x, y)


def plan(ring, direction, layout=None):
    """computeRollLayout on one room: per-strip (laneIndex, laneAxis, cut length) and the order footage."""
    script = """
import { computeRollLayout, defaultRollSetup, rollConfigFromSetup, sumStripLengthsFt, rollLayoutOrderLengthFt } from "%s";
const job = JSON.parse(process.argv[1]);
const cfg = rollConfigFromSetup({ ...defaultRollSetup("carpet"), direction: job.direction });
const overrides = {};
if (job.layout) for (const [i, lane] of Object.entries(job.layout.lanes || {}))
  overrides[`room:${i}`] = { ...lane, laneCount: job.layout.laneCount, laneAxis: job.layout.laneAxis };
const out = computeRollLayout([{ id: "room", name: "R", ring: job.ring.map(([x, y]) => ({ x, y })) }], cfg, overrides);
const strips = out.strips.filter((s) => s.srcId === "room");
process.stdout.write(JSON.stringify({
  cuts: strips.map((s) => [s.laneIndex, s.laneAxis, Math.round((s.runMax - s.runMin) * 1e6) / 1e6, s.runMin, s.runMax]),
  total: sumStripLengthsFt(strips), order: rollLayoutOrderLengthFt(out.strips) }));
""" % (ROOT / "frontend/src/suites/flooring/lib/rollgoods.js").as_uri()
    r = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps({"ring": ring, "direction": direction, "layout": layout})],
                       capture_output=True, text=True, timeout=60, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def edited_layout(direction):
    """A hand edit: lane 0's cut pulled 2 ft short at its far end, as the canvas stores it."""
    base = plan(ROOM, direction)
    i, axis, _ln, lo, hi = base["cuts"][0]
    return {"laneCount": len(base["cuts"]), "laneAxis": axis, "lanes": {str(i): {"runMin": lo, "runMax": hi - 2.0}}}


@pytest.mark.parametrize("direction,a", [("ns", 90), ("ew", 270)])
def test_a_turn_that_keeps_the_lane_order_plans_exactly_the_same_cuts(direction, a):
    lay = edited_layout(direction)
    before = plan(ROOM, direction, lay)
    turned_lay, why = PT.rotate_roll_layout(lay, a, WF, HF)
    assert why is None
    after = plan([turn_pt(p, a) for p in ROOM], "ew" if direction == "ns" else "ns", turned_lay)
    assert sorted(c[2] for c in after["cuts"]) == pytest.approx(sorted(c[2] for c in before["cuts"]))
    assert after["total"] == pytest.approx(before["total"]) and after["order"] == pytest.approx(before["order"])
    assert any(c[2] == pytest.approx(before["cuts"][0][2]) for c in after["cuts"])   # the edited cut kept its length


@pytest.mark.parametrize("direction,a", [("ns", 270), ("ew", 90), ("ns", 180)])
def test_a_turn_that_reverses_the_lane_order_is_flagged_not_claimed(direction, a):
    lay = edited_layout(direction)
    turned_lay, why = PT.rotate_roll_layout(lay, a, WF, HF)
    assert why and "check the cuts" in why
    n = lay["laneCount"]
    assert set(turned_lay["lanes"]) == {str(n - 1 - int(i)) for i in lay["lanes"]}


def test_four_quarter_turns_return_the_layout():
    lay = edited_layout("ns")
    cur = lay
    for _ in range(4):
        cur, _ = PT.rotate_roll_layout(cur, 90, WF if cur["laneAxis"] == lay["laneAxis"] else HF, HF if cur["laneAxis"] == lay["laneAxis"] else WF)
    assert cur["laneAxis"] == lay["laneAxis"]
    for k, v in lay["lanes"].items():
        assert cur["lanes"][k]["runMin"] == pytest.approx(v["runMin"]) and cur["lanes"][k]["runMax"] == pytest.approx(v["runMax"])


def _doc(direction, extra_shapes=()):
    lay = edited_layout(direction)
    return {
        "sheets": [{"sheet_id": "a.pdf", "units_per_px": 1 / 18}, {"sheet_id": "b.pdf", "units_per_px": 1 / 18}],
        "conditions": [{"id": "cpt", "finish_tag": "CPT-1", "flooring_type": "carpet",
                        "roll_setup": {"roll_width_ft": 12, "direction": direction}, "roll_setup_revision": "r1"}],
        "shapes": [{"id": "s1", "sheet_id": "a.pdf", "condition_id": "cpt", "verts_norm": [[0.1, 0.1]], "roll_layout": lay},
                   *extra_shapes]}


DIMS = {"a.pdf": (WF * 9, HF * 9)}   # points: 9 pt per foot at 1/18 ft per px


def test_a_condition_on_turned_sheets_only_turns_its_direction_and_marks_the_change_unsent():
    out, review = PT.rotate_rolls(_doc("ns"), {"a.pdf": 90}, DIMS)
    c = out["conditions"][0]
    assert c["roll_setup"]["direction"] == "ew" and c["committed_roll_setup"]["direction"] == "ns"
    assert c["roll_setup_revision"] != "r1" and review == [] and PT.ROLL_REVIEW not in c
    assert out["shapes"][0]["roll_layout"]["laneAxis"] == "y"


def test_a_direction_shared_with_an_unturned_sheet_is_left_and_flagged():
    other = {"id": "s2", "sheet_id": "b.pdf", "condition_id": "cpt", "verts_norm": [[0.5, 0.5]]}
    out, review = PT.rotate_rolls(_doc("ns", [other]), {"a.pdf": 90}, DIMS)
    c = out["conditions"][0]
    assert c["roll_setup"]["direction"] == "ns" and c["roll_setup_revision"] == "r1"
    assert c[PT.ROLL_REVIEW] and any("not all turned" in r["reason"] for r in review)


def test_auto_and_a_half_turn_keep_the_direction():
    out, _ = PT.rotate_rolls(_doc("ns"), {"a.pdf": 180}, DIMS)
    assert out["conditions"][0]["roll_setup"]["direction"] == "ns"
    d = _doc("ns")
    d["conditions"][0]["roll_setup"]["direction"] = "auto"
    out, _ = PT.rotate_rolls(d, {"a.pdf": 90}, DIMS)
    assert out["conditions"][0]["roll_setup"]["direction"] == "auto"
