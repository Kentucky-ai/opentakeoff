"""Model first, then check and fix: agent_core.review (no sheet data)."""
from agent_core import review


def test_trade_of():
    assert review.trade_of("do a wall takeoff") == "walls"
    assert review.trade_of("do a door takeoff") == "doors"
    assert review.trade_of("do a floor takeoff") == "floors"
    assert review.trade_of("do an electrical takeoff") == "electrical"
    assert review.trade_of("count the sprinkler heads") == "generic"


def test_check_after_a_placed_takeoff():
    step = review.review_step("walls", {"json": {"status": "done", "proposed_count": 15}})
    assert step.startswith("Model first, now check and fix.")
    assert "get_sheet_vectors" in step and "withdraw_proposal" in step and "Re-check ONCE" in step


def test_fallback_when_nothing_saved():
    for res in ({"json": {"status": "not_run", "proposed_count": 0}}, {"json": {"error": "model off"}, "is_error": True},
                {"json": {"status": "none_proposed"}}):
        step = review.review_step("floor", res)
        assert "saved nothing" in step and "by hand" in step and "Never flood fill" in step


def test_no_review_while_waiting():
    for st in ("needs_model_ok", "still_running", "needs_scale"):
        assert review.review_step("walls", {"json": {"status": st}}) == ""


def test_multi_receipt_counts():
    res = {"json": {"status": "partial", "receipts": [{"proposed_count": 0}, {"proposed_count": 3}]}}
    assert review.saved_nothing(res) == ""


def test_retry_once_only_for_refused_writes():
    assert "Retry that save ONCE" in review.refused_save("propose_takeoff", {"is_error": True, "json": {"error": "bad key"}})
    assert review.refused_save("propose_takeoff", {"json": {"ok": True}}) == ""
    assert review.refused_save("get_sheet_image", {"is_error": True, "json": {}}) == ""


def test_generic_check_per_measure_kind():
    placed = {"json": {"status": "done", "proposed_count": 2}}
    assert "ring it on its own drawn edge" in review.review_step("roofing", placed, "area")
    assert "line on its drawn path" in review.review_step("conduit", placed, "linear")
    assert "symbol_sweep per legend symbol" in review.review_step("sprinkler heads", placed, "count")
    assert "thickness" in review.review_step("concrete", placed, "volume")
    # the receipt's own measure_kind when the words give none
    assert "drawn path" in review.review_step("storm water", {"json": {"status": "done", "proposed_count": 1,
                                                                       "measure_kind": "linear"}})
    # never-fail: nothing saved still gets the hand path for any kind
    assert "saved nothing" in review.review_step("insulation", {"json": {"status": "none_proposed"}}, "area")


def test_kind_of_reads_the_trade_specs():
    assert review.kind_of("concrete") == "volume"
    assert review.kind_of("roofing") == "area"
    assert review.kind_of("plumbing piping") == "linear"


def test_heights_asked_for_where_a_height_matters():
    placed = {"json": {"status": "done", "proposed_count": 3}}
    assert "set_condition_height" in review.review_step("do a wall takeoff", placed)
    assert "mounting heights" in review.review_step("do an electrical takeoff", placed)
    assert "fixture mounting" in review.review_step("plumbing fixtures", placed, "count")
    assert "tile / wainscot" in review.review_step("wall tile takeoff", placed, "area")
    assert "backsplash" in review.review_step("casework", placed, "count")
    assert "HEIGHTS" not in review.review_step("do a floor takeoff", placed)


def test_condition_height_entry_cites_or_labels():
    import pytest
    from condition_height import ConditionHeightBody, condition_height_entry
    cond = {"id": "c1", "finish_tag": "W1"}
    out = condition_height_entry(cond, ConditionHeightBody(condition_id="c1", height_ft=14, source="A1.0 wall types: to deck"))
    assert out["height_ft"] == 14 and cond["params"]["height_ft"] == 14
    assert cond["parameter_metadata"]["height_ft"]["origin"] == "source"
    dev = {"id": "c2"}
    condition_height_entry(dev, ConditionHeightBody(condition_id="c2", height_ft=1.5, assumed=True, param="mount_height_ft"))
    meta = dev["parameter_metadata"]["mount_height_ft"]
    assert meta["origin"] == "inferred" and meta["source_refs"][0]["ref"].startswith("ASSUMED")
    with pytest.raises(ValueError):
        condition_height_entry({"id": "c3"}, ConditionHeightBody(condition_id="c3", height_ft=8))


def test_electrical_splits_by_printed_height_and_resolves_near_matches():
    step = review.review_step("do an electrical takeoff", {"json": {"status": "done", "proposed_count": 4}})
    assert "never a condition per height or per code" in step and "switches" in step and "near-matches" in step
    assert "mount_height_ft on EVERY device condition" in step


def test_fallback_reads_existing_shapes_first():
    step = review.review_step("do a floor takeoff", {"json": {"status": "not_run"}})
    assert "FIRST get_annotations" in step and "already covered" in step


def test_placed_any():
    assert not review.placed_any([("takeoff", {"json": {"status": "done", "proposed_count": 0}}),
                                  ("add_condition", {"json": {"condition_id": "c"}}), ("symbol_sweep", {"json": {}})])
    assert review.placed_any([("propose_candidates", {"json": {"ok": True}})])
    assert not review.placed_any([("propose_candidates", {"is_error": True, "json": {}})])
    assert review.placed_any([("takeoff", {"json": {"proposed_count": 3}})])


def test_no_condition_per_height_or_catalog_code():
    from procedures.engine import documented
    assert not documented({"label": "C-951", "rows": [], "legends": []})        # a catalog / equipment code
    assert documented({"label": "FD-1", "rows": ["r1"], "legends": []})         # a schedule row names it
    assert documented({"label": "S1", "rows": [], "legends": ["lg1"]})          # a legend names it
    step = review.review_step("do an electrical takeoff", {"json": {"status": "done", "proposed_count": 1}})
    assert "ONE condition per device TYPE" in step and "never a condition per height" in step
    assert "per device TYPE AND" not in step
    assert "reuse an existing condition with the same tag" in step


def test_coinciding_runs_are_duplicates():
    import canvas_dupes
    a = {"id": "a", "sheet_id": "s#1", "condition_id": "c", "measure_role": "linear", "verts_norm": [[0.1, 0.1], [0.5, 0.1]]}
    b = {**a, "id": "b", "verts_norm": [[0.5, 0.1005], [0.1, 0.1]]}             # same wall, drawn the other way
    other = {**a, "id": "o", "condition_id": "c2"}                               # another condition: not a double count
    moved = {**a, "id": "m", "verts_norm": [[0.1, 0.2], [0.5, 0.2]]}
    assert canvas_dupes.duplicate_of(b, [a]) == "a"
    assert canvas_dupes.duplicate_of(other, [a]) is None
    assert canvas_dupes.duplicate_of(moved, [a]) is None
    assert canvas_dupes.double_counts([a, other, b, moved]) == [("a", "b")]
    cnt = {"id": "p", "sheet_id": "s#1", "condition_id": "d", "measure_role": "count", "verts_norm": [[0.3, 0.3]]}
    assert canvas_dupes.duplicate_of({**cnt, "id": "q", "verts_norm": [[0.301, 0.3]]}, [cnt]) == "p"
    area = {**a, "measure_role": "floor_area"}
    assert canvas_dupes.duplicate_of(area, [area]) is None                      # areas keep their own IoU rule


def test_review_withdraws_double_counts_first():
    res = {"json": {"status": "done", "proposed_count": 0, "already_on_canvas": 15,
                    "double_counts": [{"keep": "a", "withdraw": "b", "condition_id": "c"}]}}
    step = review.review_step("do a wall takeoff", res)
    assert step.startswith("Model first") and "DOUBLE COUNTS FIRST" in step and "withdraw_proposal" in step
