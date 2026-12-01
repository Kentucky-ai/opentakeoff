"""Answering a decision withdraws the build-up rows it leaves out (trade round 2026-11-21, roof A1.1)."""
from types import SimpleNamespace as NS

import decision_apply

ANN = {"conditions": [{"id": "c1", "finish_tag": "RF-FIELD", "buildup": [
    {"key": "k0", "item": "Roof covering (squares, waste included)"}, {"key": "k1", "item": "Underlayment"},
    {"key": "k2", "item": "Drip edge"}, {"key": "k3", "item": "Starter strip"}, {"key": "k4", "item": "Ridge / hip cap"}]}],
    "shapes": []}


def q(*labels):
    return NS(relates_to={}, options=[NS(label=l, detail="") for l in labels])


def keys(p):
    return sorted(r["row_key"] for r in p.get("remove") or [])


def test_leave_out_underlayment_and_starter_withdraws_those_rows_only():
    p = decision_apply.plan(ANN, q("Leave out the 9,618 SF of underlayment and the starter (open purlins, no deck)",
                                   "Carry underlayment and starter as figured"), 0)
    assert p["applicable"] and keys(p) == ["k1", "k3"]


def test_carry_eave_trim_and_dont_count_drip_edge_withdraws_drip_edge():
    p = decision_apply.plan(ANN, q("Carry 363 LF of 24 GA eave trim and don't count drip edge again on the rakes"), 0)
    assert keys(p) == ["k2"]


def test_an_answer_that_carries_everything_changes_nothing():
    p = decision_apply.plan(ANN, q("1:12 pitch with 10% waste, which gives 105.8 SQ"), 0)
    assert p["applicable"] is False
    p = decision_apply.plan(ANN, q("Leave out the 9,618 SF of underlayment", "Carry underlayment and starter as figured"), 1)
    assert p["applicable"] is False
