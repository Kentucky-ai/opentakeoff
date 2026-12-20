"""Windows already reviewed stay reviewed when the Plan Indexer's read lands (live test 2026-12-15, item 14a). Fictional set."""
from project_record import model_suites
from test_plan_models import SHEET, _graph, _windows_read


def _untagged_read():
    read = _windows_read()
    read[SHEET]["windows"].append({"box_norm": [0.49, 0.495, 0.51, 0.505], "kind": "window", "score": 0.92, "width_ft": 3.0})
    return read


def _plan_only(s):
    return {q["window_id"] for q in s["questions"] if q["kind"] == "plan_only"}


def test_a_window_added_to_the_estimate_does_not_flip_to_needs_a_check_when_the_index_lands(tmp_path):
    untagged, low = f"window:{SHEET}:4", f"window:{SHEET}:3"
    # before the index: only the low score asks; the person adds the sheet's windows to the estimate
    assert _plan_only(model_suites.windows(tmp_path, _untagged_read(), None)) == {low}
    model_suites.save_answer(tmp_path, "windows", f"added:{SHEET}", "2026-12-15T10:00:00Z")
    # the index lands and finds no tag beside the well-scored window: it stays counted, the low one still asks
    s = model_suites.windows(tmp_path, _untagged_read(), _graph())
    assert _plan_only(s) == {low}
    assert next(w for w in s["windows"] if w["id"] == untagged)["mark"] is None


def test_on_a_sheet_never_added_an_untagged_window_still_asks(tmp_path):
    assert f"window:{SHEET}:4" in _plan_only(model_suites.windows(tmp_path, _untagged_read(), _graph()))
