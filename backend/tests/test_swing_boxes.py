"""A plan door read from its swing is shaded over the swing: the box its arc covers, measured from the linework."""
from __future__ import annotations

import door_suite_fixture as fx
import doors_windows_takeoff as dwt

R = 3 * fx.F


def test_each_swing_gets_the_box_its_arc_covers(tmp_path):
    (tmp_path / "source").mkdir()
    fx.plan_set(tmp_path / "source" / "doors.pdf")
    W, H = 1224, 792
    hinges = [[x / W, 304.5 / H] for x, _ in fx.DOORS]
    boxes = dwt.swing_boxes(tmp_path, "doors.pdf", hinges + [[0.5, 0.9]])
    for (x, _), b in zip(fx.DOORS, boxes):
        assert b is not None
        assert abs(b[0] - x / W) < 0.002 and abs(b[1] - 304.5 / H) < 0.002          # the hinge corner
        assert abs(b[2] - (x + R) / W) < 0.002 and abs(b[3] - (304.5 + R) / H) < 0.002   # the leaf's reach
    assert boxes[-1] is None                    # nothing swings there: the point stays a point


def test_a_missing_sheet_leaves_every_door_a_point(tmp_path):
    assert dwt.swing_boxes(tmp_path, "nope.pdf", [[0.1, 0.1]]) == [None]
