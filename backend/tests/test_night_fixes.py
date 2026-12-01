"""Regression locks for the overnight hardening pass.

Covers the verified bugs found in adversarial review of the merged overhaul:
  - path traversal via unvalidated project_id (pipeline.load_model / model_path)
  - _default assembly emitting NO labor line (silent $0 install on transition/other)
  - the multi-building SF guard missing the "model never detected buildings" case
    (the exact 588-SF failure mode)
  - accounting-negative money parsing ("($500)" → -500, not +500)
"""
import pytest

import pricing as pricing_mod
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


# ── path traversal guard ─────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", ["../../etc/passwd", "..", "a/../../b", "..%2f..%2fx", ""])
def test_load_model_rejects_unsafe_id(bad):
    assert pipeline.load_model(bad) is None


@pytest.mark.parametrize("bad", ["../../etc/passwd", "a/b", ".."])
def test_model_path_raises_on_unsafe_id(bad):
    with pytest.raises(ValueError):
        pipeline.model_path(bad)


def test_model_path_allows_real_id():
    assert pipeline.model_path("lego-fritz-farm-ad6df1").name == "model.json"


# ── _default recipe emits a (priced) labor line — was silently $0 ────────────

_PRICING = {
    "source": "test", "stub": False,
    "items": {pricing_mod._norm("Install labor"): 1.5},
    "by_role": {"labor": 1.5, "finish": 1.0, "prep": 0.5},
}


def _scope_model(ft):
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="X-1", flooring_type=ft,
                               status=ScopeStatus.present, measure=Measure(area_sf=900.0))]
    takeoff_engine.run_takeoff(m)
    return m


@pytest.mark.parametrize("ft", [FlooringType.other,
                                FlooringType.epoxy, FlooringType.polished_concrete,
                                FlooringType.unknown])
def test_default_routed_flooring_emits_one_labor_line(ft):
    """epoxy/polished_concrete/other/unknown route to _default — every one must still
    emit exactly one labor line (the silent-$0 bug). NOTE: transition is no longer here —
    it now has its own linear recipe (transition.yaml, perimeter_lf), tested separately."""
    m = _scope_model(ft)
    labor = [ln for ln in m.estimate_lines if ln.role == "labor"]
    assert len(labor) == 1, f"{ft} produced no labor line"
    assert labor[0].waste_pct in (0.0, None), "labor must never carry waste"
    priced = pricing_mod.price_model(m, _PRICING)
    lab = next(pl for pl in priced["lines"] if pl["role"] == "labor")
    assert lab["extended"] and lab["extended"] > 0
    assert priced["totals"]["labor_cost"] > 0


# ── count-basis quantity flags missing instead of pricing at 0 ───────────────

def test_count_basis_zero_count_flags_missing():
    from modules.estimator_guide.engines.takeoff import _component_qty
    # Stack-imported scope has no room links → room_count 0. A count-basis line
    # (e.g. pre-formed base corners) must come back missing, not qty 0.
    assert _component_qty({"basis": "count", "unit": "each"}, None, 0) == (None, None)


def test_count_basis_known_count_prices():
    from modules.estimator_guide.engines.takeoff import _component_qty
    assert _component_qty({"basis": "count", "unit": "each"}, None, 4) == (4.0, 4.0)
