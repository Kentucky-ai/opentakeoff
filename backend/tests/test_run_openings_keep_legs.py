"""The backend's quantity ruler (canvas_metrics.recompute, the canvas's own lib/shapeMetrics over Node) keeps a linear
run's rise when the run carries openings (Linear tool check 2026-12-16: 13.23 LF plan + 6.56 ft rise read 11.23 with 2 LF
of openings, and 13.23 once they were cleared to an empty origin.derived). scripts/test_run_openings_keep_legs.mjs pins the
canvas side."""
import pytest

import canvas_metrics
from agent_runtime import candidates
from agent_runtime.calibration import context as calibration_context
from run_openings import run_openings_lf

SHEET = {"sheet_id": "A1.pdf", "units_per_px": 0.05,
         "scale_origin": {"confirmed": True, "actor": "Local estimator", "method": "standard_select"}}


def _run(origin=None):
    return {"id": "r", "sheet_id": "A1.pdf", "condition_id": "e1", "measure_role": "linear",
            "verts_norm": [[0.1, 0.1], [0.1 + 13.23 * 20 / 1000, 0.1]], **({"origin": origin} if origin is not None else {})}


@pytest.mark.parametrize("origin, lf", [
    (None, 19.79),
    ({"openings": {"lf": 2, "text": "2", "by": "hand"}}, 17.79),
    ({"derived": {}}, 19.79),                                                          # cleared by the old box
    ({"derived": {"openings_lf": 2, "openings_by": "hand", "openings_text": "2"}}, 17.79),   # typed into the old box
    ({"derived": {"from_shape_id": "room-1", "openings_lf": 3}}, 10.23),              # a derived base: floor level
    ({"derived": {"between_shape_ids": ["a", "b"]}}, 13.23)])                         # a transition: floor level
def test_the_shared_ruler_keeps_a_runs_rise_beside_its_openings(monkeypatch, origin, lf):
    monkeypatch.setattr(candidates, "snapshot", lambda project_id, sheet, annotations: {
        "sheet_id": sheet, "dims": {"w": 1000, "h": 800}, "upp": 0.05, "calibration": calibration_context(SHEET)})
    doc = {"conditions": [{"id": "e1", "finish_tag": "E-1", "rise_ft": 6.56}], "sheets": [SHEET], "shapes": [_run(origin)]}
    canvas_metrics.recompute("p1", doc)
    (shape,) = doc["shapes"]
    assert "quantity_status" not in shape, shape.get("quantity_status")
    assert shape["computed"]["perimeter_lf"] == pytest.approx(lf, abs=0.005)


def test_run_openings_lf_reads_both_places():
    assert run_openings_lf(_run({"openings": {"lf": 2}})) == 2
    assert run_openings_lf(_run({"derived": {"openings_lf": 3}})) == 3
    assert run_openings_lf(_run({"derived": {}, "openings": {"lf": "x"}})) == 0
    assert run_openings_lf(_run()) == 0
