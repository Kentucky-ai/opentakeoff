"""Provenance resolver — cited vs assumption, source sheet/spec/rooms. Pure, no network."""
from modules.estimator_guide.engines import provenance as prov
from modules.estimator_guide.model import (
    FlooringType, Measure, ProductRef, Risk, Room, ScopeItem, ScopeStatus,
    Severity, SpecLine, WorksheetModel,
)


def _model() -> WorksheetModel:
    m = WorksheetModel(project_id="p1", project_name="Maple")
    m.rooms = [
        Room(id="R1", number="101", name="Lobby", finish_tags=["LVT-1"]),
        Room(id="R2", number="102", name="Corridor", finish_tags=["LVT-1"]),
        Room(id="R3", number="201", name="Office", finish_tags=["CPT-1"]),
    ]
    m.spec_lines = [SpecLine(id="SL-1", section="09 65 19", page=12, text="LVT resilient flooring", source_path="specs.pdf")]
    m.products = [ProductRef(id="P1", role="finish", finish_tag="LVT-1", name="Acme LVT",
                             manufacturer="Acme", source_sheet="A003", owner_furnished=False)]
    m.scope_items = [
        ScopeItem(id="SI-cited", finish_tag="LVT-1", flooring_type=FlooringType.lvt, status=ScopeStatus.present,
                  room_ids=["R1"], spec_line_refs=["SL-1"], product_ref="P1", source_sheet="A003", source_page=3,
                  measure=Measure(area_sf=100, source="extracted")),
        ScopeItem(id="SI-assumed", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile, status=ScopeStatus.present,
                  room_ids=["R3"], measure=Measure(area_sf=50, source="assumed")),
    ]
    m.risks = [
        Risk(id="RISK-cited", category="moisture", severity=Severity.high, title="Slab moisture",
             affects_scope=["SI-cited"], affects_standards=["ASTM F2170"], drives_rfi=["RFI-001"]),
        Risk(id="RISK-assumed", category="substrate", severity=Severity.high,
             title="Existing concrete condition unknown (renovation, no site visit)", affects_scope=[]),
    ]
    return m


def test_cited_scope_resolves_sheet_spec_rooms():
    r = prov.resolve_scope_provenance(_model(), "SI-cited")
    assert r["cited"] is True and r["badge"] == "cited"
    assert r["source_sheet"] == "A003" and r["source_page"] == 3
    assert r["product"]["name"] == "Acme LVT"
    nums = {rm["number"] for rm in r["rooms"]}
    assert nums == {"101", "102"}  # both rooms whose schedule lists LVT-1
    assert r["applies_to_count"] == 2


def test_assumed_scope_flagged_verify():
    r = prov.resolve_scope_provenance(_model(), "SI-assumed")
    assert r["cited"] is False and "assumption" in r["badge"]
    assert any("no document anchor" in w for w in r["why"])


def test_risk_with_source_sheet_is_cited():
    r = prov.resolve_risk_provenance(_model(), "RISK-cited")
    assert r["cited"] is True and r["drives_rfi"] == ["RFI-001"]


def test_risk_no_site_visit_is_assumption():
    r = prov.resolve_risk_provenance(_model(), "RISK-assumed")
    assert r["cited"] is False and "assumption" in r["badge"]


def test_unknown_ids_return_none():
    m = _model()
    assert prov.resolve_scope_provenance(m, "nope") is None
    assert prov.resolve_risk_provenance(m, "nope") is None
