"""Profiles are bought in STICKS.

A transition run is cut out of whole sticks and the drop is scrap, so the buy rounds
up to the next stick — a 3'-3" threshold is one stick, not 3.27 lf of profile.
Metal profiles are always figured at 8 ft even though the published
stick is 8'2-5/8": that couple of inches is not something you plan work off.
"""
import pytest

from modules.estimator_guide.engines import rfq as rfq_engine
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    FlooringType, Measure, ProductRef, ScopeItem, WorksheetModel,
)


def _model(run_lf: float, item: str = "Schluter RENO-U Sloped Aluminum 3/8\"",
           role: str = "transition", **row):
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="TR-1", flooring_type=FlooringType.transition,
                               measure=Measure(perimeter_lf=run_lf))]
    m.scope_items[0].buildup = [
        {"item": "Transition install labor", "role": "labor", "unit": "lf", "basis": "perimeter_lf"},
        {"item": item, "role": role, "unit": "lf", "basis": "perimeter_lf", **row},
    ]
    takeoff_engine.run_takeoff(m)
    return m


def _profile(m):
    return next(l for l in m.estimate_lines if l.role != "labor")


@pytest.mark.parametrize("run,expect_lf,sticks", [
    (3.27, 8.0, 1),        # a doorway threshold is one stick
    (8.0, 8.0, 1),         # exactly a stick is a stick, not two
    (8.01, 16.0, 2),
    (20.0, 24.0, 3),
    (16.0, 16.0, 2),       # exact multiple — no phantom extra
])
def test_run_rounds_up_to_whole_sticks(run, expect_lf, sticks):
    ln = _profile(_model(run))
    assert ln.qty == expect_lf
    assert ln.coverage == 8.0
    assert f"{sticks} × 8 ft stick" in ln.qty_note
    assert str(run).rstrip("0").rstrip(".") in ln.qty_note   # the measured run is still stated


def test_labor_is_paid_by_the_foot_installed_not_by_the_stick():
    m = _model(3.27)
    labor = next(l for l in m.estimate_lines if l.role == "labor")
    assert labor.qty == 3.27 and labor.unit == "lf" and not labor.qty_note


def test_an_estimator_set_stick_length_wins():
    # A row already carrying a coverage IS a stated stick length — 12 ft here.
    ln = _profile(_model(20.0, coverage=12.0))
    assert ln.coverage == 12.0
    assert ln.qty == 2.0        # 20 lf / 12 -> 2 sticks, booked by the existing coverage math
    assert not ln.qty_note      # untouched by the stick pass


def test_a_jolly_cap_filed_as_base_is_still_a_stick():
    ln = _profile(_model(10.0, item="Schluter JOLLY cap (field-cut base)", role="base"))
    assert ln.qty == 16.0 and "2 × 8 ft sticks" in ln.qty_note


def test_a_non_profile_linear_row_is_left_alone():
    ln = _profile(_model(10.0, item="Vinyl wall base", role="base"))
    assert ln.qty == 10.0 and not ln.qty_note


def test_an_unmeasured_run_rounds_nothing():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="TR-1", flooring_type=FlooringType.transition,
                               measure=Measure())]
    m.scope_items[0].buildup = [{"item": "Schluter RENO-U", "role": "transition",
                                 "unit": "lf", "basis": "perimeter_lf"}]
    takeoff_engine.run_takeoff(m)
    ln = _profile(m)
    assert ln.needs_qty and ln.qty is None and not ln.qty_note


def test_the_rfq_states_the_stick_count():
    m = _model(3.27)
    m.products = [ProductRef(id="1", role="transition", finish_tag="TR-1",
                             name="Schluter RENO-U Sloped Aluminum 3/8\"", manufacturer="Schluter")]
    rfq_engine.build_rfq(m)
    body = next(d for d in m.vendor_rfq.drafts if d["vendor_key"] == "sundries")["body"]
    assert "8 lf" in body and "1 × 8 ft stick" in body and "3.27 lf of run" in body
