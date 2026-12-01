"""The grout/base-grout math exists twice — the two copies must agree numerically.

`lib/buildup.js` needs the rate synchronously in the canvas; `sourcebook.py` needs it
server-side when a recipe or an export figures a line. Same "one rule, two copies that
must agree" shape as normUnit / norm_unit, except this pair is ARITHMETIC, so a text
comparison proves nothing: the drift that matters is a factor of two in a divisor, not a
renamed key. So this one actually EXECUTES the JS and compares numbers.

Deliberately its own file rather than an addition to test_uom_parity.py — that module
states as policy that it needs no JS runtime in the pytest path, and this one does. It
skips (never fails) when node is unavailable, so the no-node path stays intact.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from modules.estimator_guide.sourcebook import (
    base_grout_coverage_lf_per_bag,
    grout_coverage_sf_per_bag,
)

BUILDUP_JS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "buildup.js"

# (height_ft, piece_w_in, tile_t_in, joint_in, bag_lbs, piece_h_in|None)
CASES = [
    (0.5, 6, 0.375, 0.125, 25, None),        # 6" catalog cove, 6" pieces
    (1 / 3, 12, 0.375, 0.125, 25, None),     # 4" bullnose off a 4x12
    (0.5, 24, 0.375, 0.125, 25, None),       # 6" field-cut from a 12x24 (ripped across the 12)
    (0.5, 12, 0.3125, 0.0625, 25, None),     # thin joint, thinner tile
    (0.75, 8, 0.375, 0.1875, 10, None),      # 9" base, small bag, wide joint
    (0.5, 2, 0.25, 0.25, 25, 2),             # 6" mosaic band — MULTI-COURSE
    (0.5, 6, 0.375, 0.125, 25, 3),           # a stated half-height piece: two courses
    (1 / 3, 2, 0.25, 0.125, 17, 2),          # 4" mosaic band, 17 lb box
]


def _node_rates() -> list:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available — the JS half of the parity check cannot run")
    # tile_l_in carries the PIECE height; groutParamsForRow defaults it to the base
    # height when it is unset or >= the base, which is the single-course case.
    payload = json.dumps([
        {"g": {"tile_l_in": ph, "tile_w_in": w, "tile_t_in": t, "joint_in": j, "bag_lbs": b},
         "h": h}
        for (h, w, t, j, b, ph) in CASES
    ])
    src = (
        f"import {{ groutCoverageForRow, groutCoverageSfPerBag }} from {json.dumps(str(BUILDUP_JS))};\n"
        f"const cases = {payload};\n"
        "const out = cases.map(({ g, h }) => [\n"
        "  groutCoverageForRow(g, 'perimeter_lf', h),\n"
        "  groutCoverageSfPerBag({ ...g, tile_l_in: g.tile_l_in || 12 }),\n"
        "]);\n"
        "process.stdout.write(JSON.stringify(out));\n"
    )
    r = subprocess.run([node, "--input-type=module", "-e", src],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, f"node failed: {r.stderr[-2000:]}"
    return json.loads(r.stdout)


def test_base_grout_rate_agrees_across_the_two_implementations():
    """The number that reaches a buy list. A divisor that drifts here doesn't raise on
    either side — it just orders a different quantity of grout depending on whether the
    canvas or the engine figured the line."""
    js = _node_rates()
    for (h, w, t, j, b, ph), (js_lf, _) in zip(CASES, js):
        py_lf = base_grout_coverage_lf_per_bag(h, w, t, j, b, piece_h_in=ph)
        assert js_lf == pytest.approx(py_lf, rel=1e-9), (
            f"base grout drift at height {h} ft, piece {ph or h * 12}x{w}, "
            f"{t}\" thick @ {j}\" joint, {b} lb: js {js_lf} vs py {py_lf}")


def test_field_grout_rate_still_agrees_too():
    """The pre-existing area_sf rate, pinned in the same pass so a change to the shared
    formula can't fix one side and quietly break the other."""
    js = _node_rates()
    for (h, w, t, j, b, ph), (_, js_sf) in zip(CASES, js):
        py_sf = grout_coverage_sf_per_bag(ph or 12, w, t, j, b)
        assert js_sf == pytest.approx(py_sf, rel=1e-9)


def test_the_js_actually_ran():
    """A silently-empty node result would make both comparisons above vacuous."""
    js = _node_rates()
    assert len(js) == len(CASES)
    assert all(pair[0] > 0 and pair[1] > 0 for pair in js), js
