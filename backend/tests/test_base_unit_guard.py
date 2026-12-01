"""Base is bought by the LF (a parsed base row once arrived at unit `sf`).

The one legitimate sf-denominated base line is FIELD-CUT base, which always
carries a coverage (LF of base per SF of parent tile). A base-role `sf` with no
conversion is parse noise and must not reach the bid sheet as an SF quantity.
"""
from modules.estimator_guide.engines import takeoff as T
from modules.estimator_guide.model import (
    BuildupComponent, FlooringType, Measure, ScopeItem, WorksheetModel,
)


def _model(unit="sf", coverage=None):
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(
        id="s1", finish_tag="RB-1", flooring_type=FlooringType.base,
        measure=Measure(source="takeoff", perimeter_lf=100.0),
        buildup=[BuildupComponent(key="b1", item="Armstrong R41EB", role="base",
                                  unit=unit, basis="perimeter_lf", coverage=coverage)],
    )]
    return m


def _base_line(m):
    T.run_takeoff(m)
    return next(l for l in m.estimate_lines if l.role == "base")


def test_sf_base_with_no_coverage_corrects_to_lf():
    ln = _base_line(_model(unit="sf"))
    assert ln.unit == "lf"
    assert any("unit corrected" in n for n in ln.notes)


def test_field_cut_sf_base_with_coverage_is_legitimate():
    ln = _base_line(_model(unit="sf", coverage=2.0))
    assert ln.unit == "sf"


def test_lf_base_untouched():
    ln = _base_line(_model(unit="lf"))
    assert ln.unit == "lf"
    assert not any("unit corrected" in n for n in ln.notes)
