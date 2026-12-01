"""Verification engine (EVALUATOR pass) — the 588-SF plausibility backstop.

Confirms: a complete scope passes clean; an implausibly small area for a multi-unit
or multi-building job sets the partial-scope flag AND raises one idempotent Decision (never an RFI);
the flag fires even when the model never enumerated buildings (the real failure mode).
"""
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import verification
from modules.estimator_guide.model import (
    Building, FinishScheduleRow, GeneralConditions, Measure, ProductRef, RFIStatus, Room,
    ScopeItem, WorksheetModel,
)


def _model(scope, **general):
    m = WorksheetModel(project_id="p")
    m.scope_items = scope
    if general:
        m.general = GeneralConditions(**{k: v for k, v in general.items() if k != "buildings"})
    if "buildings" in general:
        m.buildings = general["buildings"]
    return m


def test_complete_single_building_is_plausible():
    m = _model([ScopeItem(id="s1", measure=Measure(area_sf=8200.0))])
    basis = verification.run_verification(m, market="commercial")
    assert basis["incomplete"] is False
    assert not m.general.scope_may_be_partial
    assert not m.questions and not m.rfis


def test_588_trap_units_sets_flag_and_raises_a_decision():
    # 588 SF across 40 units (~15 SF/unit) is implausibly low → partial scope.
    m = _model([ScopeItem(id="s1", measure=Measure(area_sf=588.0))], unit_count=40)
    basis = verification.run_verification(m, market="multifamily")
    assert basis["incomplete"] is True
    assert m.general.scope_may_be_partial is True
    vq = [q for q in m.questions if q.source == "engine:verification"]
    assert len(vq) == 1 and vq[0].status == "open" and vq[0].carried == "A" and len(vq[0].options) == 2
    assert not m.rfis   # nothing becomes an RFI on its own


def test_flag_fires_even_without_building_enumeration():
    # The real 588-SF failure: model NEVER enumerated buildings, just a tiny MF area.
    m = _model([ScopeItem(id="s1", measure=Measure(area_sf=900.0))])
    basis = verification.run_verification(m, market="apartment complex")
    assert basis["building_count"] is None       # model didn't know
    assert basis["incomplete"] is True           # plausibility floor caught it anyway
    assert m.general.scope_may_be_partial is True


def test_multi_building_scope_on_one_building():
    m = _model(
        [ScopeItem(id="s1", building_id="b1", measure=Measure(area_sf=12000.0))],
        building_count=3,
        buildings=[Building(id="b1", number="A"), Building(id="b2", number="B"), Building(id="b3", number="C")],
    )
    basis = verification.run_verification(m, market="commercial")
    assert basis["incomplete"] is True
    assert any("buildings" in r.lower() for r in basis["reasons"])
    assert m.general.scope_may_be_partial is True


def test_idempotent_no_duplicate_decision():
    m = _model([ScopeItem(id="s1", measure=Measure(area_sf=588.0))], unit_count=40)
    verification.run_verification(m, market="multifamily")
    verification.run_verification(m, market="multifamily")   # second pass
    assert len([q for q in m.questions if q.source == "engine:verification"]) == 1


# ── finish-schedule extraction → structured rows ───────────────────────────────

def test_assemble_captures_finish_schedule_rows():
    raw = {"finish_schedule": [
        {"tag": "CPT-1", "description": "Carpet tile", "manufacturer": "Shaw",
         "source_sheet": "A-601 Finish Schedule", "source_page": 12},
        {"tag": "CPT-1", "description": "duplicate row"},          # same tag → deduped
        {"tag": "LVT-2", "description": "Luxury vinyl plank"},
        {"description": "no tag — dropped"},                        # no tag → skipped
    ]}
    m = pipeline.assemble(raw, "p", "Proj", [])
    assert [r.tag for r in m.finish_schedule] == ["CPT-1", "LVT-2"]
    row = m.finish_schedule[0]
    assert row.manufacturer == "Shaw" and row.source_sheet == "A-601 Finish Schedule" and row.source_page == 12


def test_reconcile_flags_scheduled_tag_with_no_scope():
    m = WorksheetModel(project_id="p")
    m.finish_schedule = [FinishScheduleRow(id="FS-1", tag="CPT-1", source_sheet="A-601"),
                         FinishScheduleRow(id="FS-2", tag="LVT-2", source_sheet="A-601")]
    m.scope_items = [ScopeItem(id="s1", finish_tag="CPT-1")]      # LVT-2 never scoped
    missing = verification.reconcile_finish_schedule(m)
    assert missing == ["LVT-2"]
    rq = [q for q in m.questions if q.source == "engine:reconciliation"]
    assert len(rq) == 1 and rq[0].status == "open" and not m.rfis
    assert "LVT-2" in rq[0].context and "A-601" in rq[0].context


def test_reconcile_no_false_positive_when_tag_used_anywhere():
    # A scheduled tag referenced by a product OR a room (not just a scope item) is covered.
    m = WorksheetModel(project_id="p")
    m.finish_schedule = [FinishScheduleRow(id="FS-1", tag="RB-1"),
                         FinishScheduleRow(id="FS-2", tag="TR-1")]
    m.products = [ProductRef(id="pr1", finish_tag="RB-1", name="4in vinyl base")]
    m.rooms = [Room(id="r1", name="101", finish_tags=["TR-1"])]
    assert verification.reconcile_finish_schedule(m) == []
    assert not m.questions


def test_reconcile_flags_unscoped_owner_furnished():
    # Owner-furnished / OFCI is still the flooring contractor's INSTALL scope — an unscoped OFCI tag must
    # be flagged, not skipped (the owner buys it; we install it).
    m = WorksheetModel(project_id="p")
    m.finish_schedule = [FinishScheduleRow(id="FS-1", tag="LVT-7", remarks="Owner-furnished (OFCI)")]
    assert verification.reconcile_finish_schedule(m) == ["LVT-7"]
    assert [q for q in m.questions if q.source == "engine:reconciliation"]


def test_reconcile_skips_installed_by_others():
    # Only finishes ANOTHER party installs (by others / by GC / NIC) are out of takeoff.
    m = WorksheetModel(project_id="p")
    m.finish_schedule = [
        FinishScheduleRow(id="FS-1", tag="WT-9", remarks="Wall tile — by others"),
        FinishScheduleRow(id="FS-2", tag="QT-3", remarks="NIC"),
    ]
    assert verification.reconcile_finish_schedule(m) == []
    assert not m.rfis and not m.questions


def test_reconcile_idempotent():
    m = WorksheetModel(project_id="p")
    m.finish_schedule = [FinishScheduleRow(id="FS-1", tag="LVT-2")]
    verification.reconcile_finish_schedule(m)
    verification.reconcile_finish_schedule(m)
    assert len([q for q in m.questions if q.source == "engine:reconciliation"]) == 1


def test_shared_ceiling_and_wall_planes_do_not_inflate_flooring_basis():
    model = _model([
        ScopeItem(id='floor', trade='', measure=Measure(area_sf=65.49)),
        ScopeItem(id='ceiling', trade='ceiling', measure=Measure(area_sf=66.32)),
        ScopeItem(id='wall', trade='drywall', measure=Measure(area_sf=400)),
    ])
    assert verification.sf_basis(model)['sf'] == 65
