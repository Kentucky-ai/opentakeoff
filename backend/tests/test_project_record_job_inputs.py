"""An index job's record answers for the plans only (flooring trade check 2026-11-21): set 011 was indexed after its
takeoff, the record was stamped with the canvas's current rev though the job never saw the canvas, no refresh ever ran,
and the Assistant told the estimator that CPT1, CPT2, LVT1 and LVT2 did not exist."""
import json

import plan_indexer_client as pic
from project_record import inputs, storage

RECORD = {"schema": "opentakeoff.project_record.v1", "state": "ready", "entities": {}, "links": {}}


def _canvas(d, rev):
    p = inputs.canvas_path(d)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"schema": "spline.takeoff_canvas.v1", "rev": rev, "conditions": [{"id": "c1", "finish_tag": "CPT1"}],
                             "shapes": [], "sheets": []}))


def test_a_job_record_on_a_project_with_a_takeoff_is_refreshed_with_the_canvas(tmp_path):
    d = tmp_path / "p1"
    d.mkdir()
    _canvas(d, 57)
    pic.store_result("p1", d, {"record": dict(RECORD)})
    assert storage.stale_parts(storage.load(d), storage.current_key(d)) == ["canvas"]
    pic.store_result("", d, {"record": dict(RECORD)}, inputs_sent=True)      # the refresh that carried the canvas
    assert storage.stale_parts(storage.load(d), storage.current_key(d)) == []


def test_a_job_record_on_a_project_with_no_inputs_is_not_refreshed_for_nothing(tmp_path):
    d = tmp_path / "p2"
    d.mkdir()
    pic.store_result("p2", d, {"record": dict(RECORD)})
    assert storage.stale_parts(storage.load(d), storage.current_key(d)) == []
