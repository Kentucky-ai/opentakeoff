"""The server's scale labels agree with the canvas's Standard scale list, to the last digit: a scale the person picks on
the canvas (or the chat's one-click chip) confirms on the server for the same feet per pixel. The metric ratios were
missing server-side: the canvas offered "1:100", POST canvas/confirm-scale answered 422 "not a standard scale" (tests/test_plan_scale.py)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import scale_labels

ROOT = Path(__file__).resolve().parents[2]


def _canvas_scales():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    code = ("import('./frontend/src/lib/sheets.js').then(m=>console.log(JSON.stringify(m.STANDARD_SCALES)))"
            ".catch(e=>{console.error(e);process.exit(1)})")
    out = subprocess.run([node, "-e", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    if out.returncode:
        pytest.skip(f"the canvas module did not load here: {out.stderr[-200:]}")
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_every_canvas_standard_scale_has_the_same_server_feet_per_pixel():
    rows = _canvas_scales()
    assert len(rows) >= 26
    for row in rows:
        upp = scale_labels.label_upp(row["label"])
        assert upp is not None, f"{row['label']} is on the canvas's list and unknown to the server"
        assert upp == pytest.approx(row["upp"], rel=1e-12), row["label"]


def test_metric_ratio_is_one_paper_unit_to_r_real_units():
    # 1:100 on a 36 in wide sheet: 36 in of paper = 3600 in = 300 ft; the canvas draws it 36 * 72 * 2 = 5184 px wide
    assert scale_labels.label_upp("1:100") * 36 * 72 * 2 == pytest.approx(300.0, abs=1e-9)
    assert scale_labels.label_upp("1:50") * 36 * 72 * 2 == pytest.approx(150.0, abs=1e-9)
    assert scale_labels.label_upp("1:7") is None and scale_labels.label_upp("") is None
