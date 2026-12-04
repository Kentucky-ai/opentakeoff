"""Condition heights: read from the documents with their source; an assumption never replaces a documented height
(live 2026-12-04: a second wall run overwrote 10'-0" read from the sections with an assumed 12'-0")."""
from condition_height import ConditionHeightBody, condition_height_entry


def test_an_assumption_never_replaces_a_documented_height():
    cond = {"id": "c1", "finish_tag": "WT-1"}
    condition_height_entry(cond, ConditionHeightBody(condition_id="c1", height_ft=10, source="A8.0 section 2: 10'-0\""))
    out = condition_height_entry(cond, ConditionHeightBody(condition_id="c1", height_ft=12, assumed=True))
    assert cond["height_ft"] == 10 and cond["params"]["height_ft"] == 10 and "kept" in out and out["height_ft"] == 10
    assert cond["parameter_metadata"]["height_ft"]["origin"] == "source"


def test_a_documented_height_replaces_an_assumption_and_a_new_document_wins():
    cond = {"id": "c1"}
    condition_height_entry(cond, ConditionHeightBody(condition_id="c1", height_ft=12, assumed=True))
    assert cond["parameter_metadata"]["height_ft"]["origin"] == "inferred"
    condition_height_entry(cond, ConditionHeightBody(condition_id="c1", height_ft=9, source="A3.1 wall types"))
    assert cond["height_ft"] == 9 and cond["parameter_metadata"]["height_ft"]["state"] == "resolved"
    condition_height_entry(cond, ConditionHeightBody(condition_id="c1", height_ft=10, source="A8.0 section 2"))
    assert cond["height_ft"] == 10


def test_an_assumed_mount_height_is_labelled_as_one():
    cond = {"id": "e1"}
    out = condition_height_entry(cond, ConditionHeightBody(condition_id="e1", height_ft=1.5, assumed=True, param="mount_height_ft"))
    assert out["assumed"] and out["source"].startswith("ASSUMED:") and "height_ft" not in cond
