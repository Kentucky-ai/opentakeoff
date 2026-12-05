"""Punch list 2026-12-04: the repeat check reads overlapping collinear runs with slightly different vertices as the
same run (the A1.0 lobby south wall), and overlap_share tells the existing-to-remain check one wall from two."""
import canvas_dupes as D


def _s(i, verts, cid="c1", role="linear", sheet="s#7"):
    return {"id": i, "sheet_id": sheet, "condition_id": cid, "measure_role": role, "verts_norm": verts}


def test_the_same_wall_with_slightly_different_ends_is_a_repeat():
    have = [_s("a", [[0.606, 0.3408], [0.6855, 0.3408]])]
    # the re-read: ends moved 0.002, a hair off the line, one extra vertex mid-run
    again = _s("n", [[0.6058, 0.3411], [0.64, 0.3412], [0.6872, 0.3411]])
    assert D.duplicate_of(again, have) == "a"


def test_a_wall_split_differently_is_a_repeat_of_its_pieces():
    have = [_s("a", [[0.1, 0.5], [0.3, 0.5]]), _s("b", [[0.3, 0.5], [0.5, 0.5]])]
    assert D.duplicate_of(_s("n", [[0.1, 0.5005], [0.5, 0.5005]]), have) in ("a", "b")


def test_a_longer_run_that_only_partly_overlaps_is_new_work():
    have = [_s("a", [[0.606, 0.3408], [0.6855, 0.3408]])]
    longer = _s("n", [[0.6261, 0.1986], [0.5808, 0.2059], [0.5808, 0.3413], [0.6865, 0.3413]])
    assert D.duplicate_of(longer, have) is None


def test_other_condition_or_a_parallel_wall_is_not_a_repeat():
    have = [_s("a", [[0.1, 0.5], [0.5, 0.5]])]
    assert D.duplicate_of(_s("n", [[0.1, 0.5], [0.5, 0.5]], cid="c2"), have) is None
    assert D.duplicate_of(_s("n", [[0.1, 0.51], [0.5, 0.51]]), have) is None


def test_overlap_share_is_the_shorter_runs_share_on_the_other():
    assert D.overlap_share([[0.2526, 0.3086], [0.2526, 0.4504]], [[0.2551, 0.4509], [0.2551, 0.308]]) > 0.95
    assert D.overlap_share([[0.0, 0.0], [0.1, 0.0]], [[0.0, 0.0], [1.0, 0.0]]) > 0.95
    assert D.overlap_share([[0.0, 0.0], [0.1, 0.0]], [[0.0, 0.2], [1.0, 0.2]]) == 0.0


def test_the_longer_runs_lobby_south_leg_is_the_one_trimmed():
    have = [[[0.606, 0.3408], [0.6855, 0.3408]]]
    longer = [[0.6261, 0.1986], [0.5808, 0.2059], [0.5808, 0.3413], [0.6865, 0.3413]]
    legs = D.covered_legs(longer, have)
    assert legs == [2]
    cut = D.trim_legs(longer, have)
    # the south leg is cut back to where the drawn run starts (0.606), not dropped: its west part is new wall
    assert cut[:3] == longer[:3] and abs(cut[3][0] - 0.606) < 0.004 and abs(cut[3][1] - 0.3413) < 1e-6
