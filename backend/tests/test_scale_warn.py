"""scale_warn.py: the mixed-scale warning and the seed-too-common guard ported from the open-source MCP server."""
import scale_labels
import scale_warn

QUARTER = scale_labels.label_upp('1/4" = 1\'-0"')
HALF = scale_labels.label_upp('1/2" = 1\'-0"')


def _note(label, box):
    return {"label": label, "box": box}


def test_labels_resolve():
    assert QUARTER and HALF and abs(QUARTER / HALF - 2) < 1e-9


def test_a_disagreeing_note_just_below_the_region_warns():
    region = (100, 100, 200, 200)
    msg = scale_warn.mixed_scale_warning([_note('1/2" = 1\'-0"', (120, 220, 180, 228))], region, QUARTER, '1/4" = 1\'-0"')
    assert msg and '1/2" = 1\'-0"' in msg and "enlarged plan" in msg


def test_no_warning_for_an_agreeing_far_or_missing_note():
    region = (100, 100, 200, 200)
    assert scale_warn.mixed_scale_warning([_note('1/4" = 1\'-0"', (120, 220, 180, 228))], region, QUARTER) is None
    assert scale_warn.mixed_scale_warning([_note('1/2" = 1\'-0"', (800, 800, 900, 810))], region, QUARTER) is None
    assert scale_warn.mixed_scale_warning([], region, QUARTER) is None
    assert scale_warn.mixed_scale_warning([_note('1/2" = 1\'-0"', (120, 150, 180, 160))], region, None) is None


def test_the_reach_runs_further_below_than_above():
    region = (100, 100, 200, 200)
    below = _note('1/2" = 1\'-0"', (140, 225, 160, 230))    # center 227.5: inside +35% below
    above = _note('1/2" = 1\'-0"', (140, 70, 160, 75))      # center 72.5: outside the 10% above
    assert scale_warn.mixed_scale_warning([below], region, QUARTER)
    assert scale_warn.mixed_scale_warning([above], region, QUARTER) is None


def test_sweep_guard():
    refuse = scale_warn.sweep_commit_refusal
    assert refuse(31, 104, False, 0) and "31 segment" in refuse(31, 104, False, 0)
    assert refuse(31, 104, True, 0) is None          # variant_guard: the caller says the seed IS the symbol
    assert refuse(31, 104, False, 2) is None         # exclude rects: the caller discriminates by hand
    assert refuse(40, 104, False, 0) is None         # enough of the symbol's own linework
    assert refuse(31, 50, False, 0) is None          # not that common
    assert refuse(None, 500, False, 0) is None       # an engine that does not say how big the seed is
