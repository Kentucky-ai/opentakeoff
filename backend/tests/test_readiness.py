"""Bid Readiness check — grades a model into ready / warn / block."""
import readiness
from modules.estimator_guide.model import (
    EstimateLine, FlooringType, GeneralConditions, RFI, RFIPriority, RFIStatus,
    Measure, ScopeItem, WorksheetModel,
)


def _model(**kw):
    m = WorksheetModel(project_id="p")
    for k, v in kw.items():
        setattr(m, k, v)
    return m


def test_clean_bid_is_ready():
    m = _model(
        scope_items=[ScopeItem(id="s1", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile)],
        estimate_lines=[EstimateLine(id="EL-1", qty=100.0)],
        margin_pct=30.0,
    )
    r = readiness.compute(m, {"gc_email": "gc@x.com"})
    assert r["level"] == "ready"
    assert all(c["status"] == "ok" for c in r["checks"])


def test_an_open_rfi_is_information_never_a_warning_or_a_stop():
    # An RFI is a question a person sent to the GC; the estimate keeps moving and carries its assumption. Nothing is a
    # "blocking" RFI any more (2026-10-21), even an old record that still says so.
    m = _model(
        scope_items=[ScopeItem(id="s1", flooring_type=FlooringType.lvt)],
        rfis=[RFI(id="R1", title="x", priority=RFIPriority.blocking, status=RFIStatus.open, source="manual")],
        margin_pct=30.0,
    )
    r = readiness.compute(m, {})
    rfi = [c for c in r["checks"] if c["key"].startswith("rfi")]
    assert rfi == [{"key": "rfis_open", "label": "RFIs out", "status": "ok", "detail": rfi[0]["detail"]}]
    assert r["summary"]["open_rfis"] == 1
    # an engine's old unsent suggestion does not count at all
    m.rfis = [RFI(id="R2", title="y", source="missing_spec", status=RFIStatus.open)]
    assert not [c for c in readiness.compute(m, {})["checks"] if c["key"].startswith("rfi")]


def test_tbd_and_no_margin_warn():
    m = _model(
        scope_items=[ScopeItem(id="s1", flooring_type=FlooringType.lvt)],
        estimate_lines=[EstimateLine(id="EL-1", qty=100.0, price_tbd=True)],
        margin_pct=0.0, labor_margin_pct=0.0, material_margin_pct=0.0,
    )
    r = readiness.compute(m, {"gc_email": "gc@x.com"})
    assert r["level"] == "warn"
    keys = {c["key"]: c["status"] for c in r["checks"]}
    assert keys["price_tbd"] == "warn" and keys["margin"] == "warn"
    assert r["summary"]["tbd_lines"] == 1


def test_partial_scope_gates_not_blocks():
    # The 588-SF trap is a GATE (warn), not a hard stop — the estimator can still bid
    # with a stated exclusion. It must never force level "block".
    m = _model(
        scope_items=[ScopeItem(id="s1", flooring_type=FlooringType.lvt)],
        margin_pct=30.0,
        general=GeneralConditions(scope_may_be_partial=True),
    )
    r = readiness.compute(m, {"gc_email": "gc@x.com"})
    assert r["level"] == "warn"
    assert any(c["key"] == "partial" and c["status"] == "warn" for c in r["checks"])


def test_resolved_verification_rfi_clears_partial_gate():
    # Reviewing/resolving the scope RFI clears the gate, even if the flag stays set.
    m = _model(
        scope_items=[ScopeItem(id="s1", flooring_type=FlooringType.lvt)],
        estimate_lines=[EstimateLine(id="EL-1", qty=100.0)],
        margin_pct=30.0,
        general=GeneralConditions(scope_may_be_partial=True),
        rfis=[RFI(id="R1", title="Confirm full project scope", source="verification",
                  priority=RFIPriority.high, status=RFIStatus.resolved)],
    )
    r = readiness.compute(m, {"gc_email": "gc@x.com"})
    assert not any(c["key"] == "partial" for c in r["checks"])   # gate cleared
    assert r["level"] == "ready"


def test_resolved_rfi_does_not_block():
    m = _model(
        scope_items=[ScopeItem(id="s1", flooring_type=FlooringType.lvt)],
        rfis=[RFI(id="R1", title="x", priority=RFIPriority.blocking, status=RFIStatus.resolved)],
        estimate_lines=[EstimateLine(id="EL-1", qty=10.0)],
        margin_pct=30.0,
    )
    r = readiness.compute(m, {"gc_email": "gc@x.com"})
    assert r["level"] == "ready"


# ── traced-but-not-committed ─────────────────────────────────────────────────
# Oakwood 103/113, live: 364 shapes traced across 10 conditions, every scope item still
# source="extracted" with every measure field null, 55 priced lines and not one quantity.
# Readiness graded the bid on the model alone, so the one surface that could have said
# "nothing you drew is in the bid" said nothing at all.

def test_traced_shapes_with_nothing_measured_blocks():
    m = _model(
        scope_items=[ScopeItem(id="s1", finish_tag="CWB1", flooring_type=FlooringType.rubber)],
        estimate_lines=[EstimateLine(id="EL-1", qty=100.0)],
        margin_pct=30.0,
    )
    r = readiness.compute(m, {"gc_email": "gc@x.com"},
                          {"shape_count": 364, "traced_tags": {"CWB1": 142, "RB1": 24}})
    c = next(c for c in r["checks"] if c["key"] == "takeoff_committed")
    assert c["status"] == "block"
    assert "364" in c["detail"]
    assert r["level"] == "block"


def test_a_linear_only_measure_counts_as_committed():
    """A base is bought by perimeter_lf and carries no area — an area_sf-only test would
    report every wall-base condition as never committed."""
    si = ScopeItem(id="s1", finish_tag="CWB1", flooring_type=FlooringType.rubber)
    si.measure.perimeter_lf = 512.0
    m = _model(scope_items=[si], estimate_lines=[EstimateLine(id="EL-1", qty=100.0)], margin_pct=30.0)
    r = readiness.compute(m, {"gc_email": "gc@x.com"},
                          {"shape_count": 142, "traced_tags": {"CWB1": 142}})
    c = next(c for c in r["checks"] if c["key"] == "takeoff_committed")
    assert c["status"] == "ok"


def test_a_partially_committed_takeoff_names_what_is_missing():
    si = ScopeItem(id="s1", finish_tag="LVT1", flooring_type=FlooringType.lvt)
    si.measure.area_sf = 1200.0
    m = _model(scope_items=[si], estimate_lines=[EstimateLine(id="EL-1", qty=100.0)], margin_pct=30.0)
    r = readiness.compute(m, {"gc_email": "gc@x.com"},
                          {"shape_count": 180, "traced_tags": {"LVT1": 40, "CWB1": 140}})
    c = next(c for c in r["checks"] if c["key"] == "takeoff_committed")
    assert c["status"] == "warn"
    assert "CWB1" in c["detail"] and "LVT1" not in c["detail"]


def test_tag_identity_not_spelling_decides_committed():
    """`CWB-1` on the canvas and `CWB1` in the scope are the SAME finish (norm_tag)."""
    si = ScopeItem(id="s1", finish_tag="CWB1", flooring_type=FlooringType.rubber)
    si.measure.perimeter_lf = 512.0
    m = _model(scope_items=[si], estimate_lines=[EstimateLine(id="EL-1", qty=100.0)], margin_pct=30.0)
    r = readiness.compute(m, {"gc_email": "gc@x.com"},
                          {"shape_count": 142, "traced_tags": {"CWB-1": 142}})
    c = next(c for c in r["checks"] if c["key"] == "takeoff_committed")
    assert c["status"] == "ok"


def test_no_canvas_work_leaves_the_check_off():
    m = _model(
        scope_items=[ScopeItem(id="s1", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile)],
        estimate_lines=[EstimateLine(id="EL-1", qty=100.0)], margin_pct=30.0,
    )
    r = readiness.compute(m, {"gc_email": "gc@x.com"})
    assert not any(c["key"] == "takeoff_committed" for c in r["checks"])
    assert r["level"] == "ready"


def test_stub_pricing_warns_when_endpoint_supplies_it():
    # The $1.00 stub prices every unit at a dollar — a plausible Bid Total built on
    # quantity-mirroring math. Endpoint-supplied (readiness stays pure); absent, skipped.
    m = _model(
        scope_items=[ScopeItem(id="s1", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile)],
        estimate_lines=[EstimateLine(id="EL-1", qty=100.0)],
        margin_pct=30.0,
    )
    r = readiness.compute(m, {"gc_email": "gc@x.com"}, pricing={"stub": True})
    assert r["level"] == "warn"
    assert any(c["key"] == "pricing_stub" and c["status"] == "warn" for c in r["checks"])
    # a real source adds no check, and the old 3-arg call shape still works
    r2 = readiness.compute(m, {"gc_email": "gc@x.com"}, pricing={"stub": False})
    assert not any(c["key"] == "pricing_stub" for c in r2["checks"])
    r3 = readiness.compute(m, {"gc_email": "gc@x.com"})
    assert not any(c["key"] == "pricing_stub" for c in r3["checks"])


def test_a_twin_landing_on_its_parents_scope_item_is_committed():
    """A condition can land on a scope item its own tag does not name: "CT — CT shower"
    carries CT's scope_item_id and the commit sums both onto that one item. Checking the
    tag alone told the estimator their 757 SF was "not in the bid" on the card they read right
    before sending — while it was already inside CT's 2,657."""
    m = _model()
    m.scope_items = [ScopeItem(id="SI-ct", finish_tag="CT", flooring_type=FlooringType.ceramic,
                              measure=Measure(area_sf=2657.0, source="takeoff"))]
    takeoff = {"shape_count": 31, "traced_tags": {"CT": 25, "CT — CT shower": 6},
               "traced_links": {"CT — CT shower": "SI-ct"}}
    by_key = {c["key"]: c for c in readiness.compute(m, {}, takeoff)["checks"]}
    assert by_key["takeoff_committed"]["status"] == "ok", by_key["takeoff_committed"]["detail"]
    # a condition landing NOWHERE still reports — the check has not been defanged
    takeoff["traced_tags"]["RB-1"] = 4
    assert readiness.compute(m, {}, takeoff)["checks"]
    by_key = {c["key"]: c for c in readiness.compute(m, {}, takeoff)["checks"]}
    assert by_key["takeoff_committed"]["status"] == "warn"
    assert "RB-1" in by_key["takeoff_committed"]["detail"]
    assert "CT — CT shower" not in by_key["takeoff_committed"]["detail"]


def test_a_condition_changed_since_it_was_sent_warns():
    """Concrete trade check 2026-11-21: a bolt counted, then the canvas left within its 8 s settle — the takeoff saved,
    the estimate kept 16 bolts, and readiness said every condition was committed, so the client copy went out short."""
    si = ScopeItem(id="s1", finish_tag="GRC-050", flooring_type=FlooringType.unknown)
    si.measure.count = 16
    m = _model(scope_items=[si], estimate_lines=[EstimateLine(id="EL-1", qty=16.0)], margin_pct=30.0)
    r = readiness.compute(m, {"gc_email": "gc@x.com"},
                          {"shape_count": 5, "traced_tags": {"GRC-050": 5}, "changed_tags": ["GRC-050"]})
    c = next(c for c in r["checks"] if c["key"] == "takeoff_committed")
    assert c["status"] == "warn" and "changed on the canvas" in c["detail"] and "GRC-050" in c["detail"]
    same = readiness.compute(m, {"gc_email": "gc@x.com"}, {"shape_count": 5, "traced_tags": {"GRC-050": 5}, "changed_tags": []})
    assert next(c for c in same["checks"] if c["key"] == "takeoff_committed")["status"] == "ok"


def test_kept_concrete_volume_with_no_concrete_line_warns_and_a_line_clears_it():
    """Pass 2 sitework: a footing strip and pads (28 CY) were in no line of the bid and nothing said so."""
    from modules.estimator_guide.model import EstimateAddon as Addon
    m = _model(
        scope_items=[ScopeItem(id="SI-1", finish_tag="FTG-STRIP", measure=Measure(volume_cy=14.16)),
                     ScopeItem(id="SI-2", finish_tag="SOG-5", measure=Measure(volume_cy=29.47))],
        estimate_lines=[EstimateLine(id="EL-1", scope_item_ref="SI-2", unit="cy", qty=30.94)],
        margin_pct=30.0,
    )
    r = readiness.compute(m, {})
    c = next(c for c in r["checks"] if c["key"] == "concrete_unpriced")
    assert c["status"] == "warn" and c["detail"].startswith("14.16 CY of concrete not priced") and "FTG-STRIP" in c["detail"]
    m.addons = [Addon(id="a1", name="Ready-mix, footing strip", qty=14.16, unit="cy", unit_cost=151.25, qty_from="SI-1:volume_cy")]
    assert not [c for c in readiness.compute(m, {})["checks"] if c["key"] == "concrete_unpriced"]


def test_a_schedule_item_nothing_counted_warns_by_name():
    # the Schedules tab's "count by hand": a condition taken in from a schedule row that nothing on the plans counted
    m = _model(scope_items=[ScopeItem(id="s1", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile)],
               estimate_lines=[EstimateLine(id="EL-1", qty=100.0)], margin_pct=30.0)
    r = readiness.compute(m, {"gc_email": "gc@x.com"}, {"schedule_uncounted": ["TV-1", "EHC-1"]})
    c = next(c for c in r["checks"] if c["key"] == "schedule_uncounted")
    assert c["status"] == "warn" and "TV-1, EHC-1" in c["detail"] and "no line of the bid" in c["detail"]
    r = readiness.compute(m, {"gc_email": "gc@x.com"}, {"schedule_uncounted": []})
    assert not any(c["key"] == "schedule_uncounted" for c in r["checks"])


def test_suggestions_waiting_on_review_are_named_not_called_unsent():
    m = _model(scope_items=[ScopeItem(id="s1", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile)],
               estimate_lines=[EstimateLine(id="EL-1", qty=100.0)], margin_pct=30.0)
    r = readiness.compute(m, {"gc_email": "gc@x.com"}, {"suggested_tags": {"FCU-1": 5, "FCU-4": 7}})
    c = next(c for c in r["checks"] if c["key"] == "suggestions_review")
    assert c["status"] == "warn" and c["detail"].startswith("12 suggested mark(s) on 2 condition(s) (FCU-1, FCU-4)")
    assert not any(c["key"] == "takeoff_committed" for c in r["checks"])
