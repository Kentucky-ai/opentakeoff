import canvas_dupes as C


def test_only_the_leg_on_a_drawn_wall_is_covered_and_an_end_leg_is_trimmed():
    lobby = [[0.5, 0.6], [0.8, 0.6]]                         # the lobby south wall already drawn
    run = [[0.5, 0.4], [0.5, 0.6], [0.8, 0.6]]               # a new L: west leg new, south leg repeats it
    assert C.duplicate_of({"measure_role": "linear", "verts_norm": run, "sheet_id": "s", "condition_id": "c"},
                          [{"measure_role": "linear", "verts_norm": lobby, "sheet_id": "s", "condition_id": "c"}]) is None
    legs = C.covered_legs(run, [lobby])
    assert legs == [1]
    assert C.trim_legs(run, [lobby]) == [[0.5, 0.4], [0.5, 0.6]]


def test_a_covered_middle_leg_is_flagged_not_trimmed():
    run = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.9, 0.5]]
    legs = C.covered_legs(run, [[[0.5, 0.1], [0.5, 0.5]]])
    assert legs == [1] and C.trim_legs(run, [[[0.5, 0.1], [0.5, 0.5]]]) is None


def test_wall_lines_reads_wall_runs_of_any_condition_on_the_sheet():
    shapes = [{"sheet_id": "s", "measure_role": "linear", "wall_band": {"kind": "interior"}, "verts_norm": [[0, 0], [1, 0]]},
              {"sheet_id": "s", "measure_role": "linear", "verts_norm": [[0, 0], [1, 0]]},          # a base line
              {"sheet_id": "t", "measure_role": "linear", "wall_band": {}, "verts_norm": [[0, 0], [1, 0]]}]
    assert C.wall_lines(shapes, "s") == [[[0, 0], [1, 0]]]
