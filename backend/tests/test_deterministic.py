"""Unit tests for the deterministic logic — no Claude calls.

These cover the exact code paths that broke live this session (null-manufacturer
crash, str-not-dict crash, RFQ routing, scope exclusions) so regressions get
caught before deploy.
"""
import pytest
import yaml

from modules.estimator_guide import pipeline as P
from modules.estimator_guide.engines import compliance, rfq, risk
from modules.estimator_guide.model import (
    FlooringType, ProductRef, ScopeItem, ScopeStatus, WorksheetModel,
)


@pytest.fixture(autouse=True)
def _no_vendor_directory(tmp_path, monkeypatch):
    """RFQ routing reads the tenant's vendors.yaml, resolved at import — pin it to this
    test's tmp dir so the developer's workspace never leaks in. Tests that need a
    directory write one there."""
    monkeypatch.setattr(rfq, "VENDORS_FILE", tmp_path / "vendors.yaml")
    return tmp_path / "vendors.yaml"


def _directory(path, **reps):
    path.write_text(yaml.safe_dump({"sundries": {"name": "Sample Sundries Supply", "email": "orders@sundries.example"},
                                    "reps": reps}))


# ── model null/str tolerance (the crashes we hit) ───────────────────────────

def test_product_null_fields_coerce():
    p = ProductRef(id="x", manufacturer=None, name=None, role=None, standard_refs=None)
    assert p.manufacturer == "" and p.name == "" and p.role == "" and p.standard_refs == []


def test_worksheet_schema_alias():
    d = WorksheetModel(project_id="p").model_dump(by_alias=True)
    assert d["schema"] == "tessera.worksheet.v1"


def test_safe_id_blocks_traversal():
    import store
    assert store.is_safe_id("sample-office-abc123")
    assert not store.is_safe_id("..")
    assert not store.is_safe_id("../etc")
    assert not store.is_safe_id("a/b")
    assert not store.is_safe_id("")


def test_dicts_skips_non_dicts():
    raw = {"products": [{"name": "ok"}, "a bare string", None, 5]}
    assert P._dicts(raw, "products") == [{"name": "ok"}]


# ── exclusions / classification ─────────────────────────────────────────────

def test_exclusions_panels_paint_frp():
    assert P._is_excluded(name="Corian Acrylic Panels")
    assert P._is_excluded(name="Kilz Interior Primer for acrylic panel")
    assert P._is_excluded(tag="FRP-1")
    assert P._is_excluded(tag="AC-1")      # acrylic wall panel, by tag
    assert P._is_excluded(tag="P-1")       # paint, by tag
    assert P._is_excluded(tag="ACT-1")     # acoustical ceiling tile
    assert P._is_excluded(name="Ceiling grid 2x2")
    assert not P._is_excluded(tag="PT-1", name="porcelain floor tile")  # porcelain kept
    assert not P._is_excluded(tag="PC-1")  # polished concrete kept
    assert not P._is_excluded(tag="WT-1", name="Stone Peak wall tile")  # wall TILE stays
    assert not P._is_excluded(tag="LVT-1", name="Mohawk LVT")


def test_exclusions_decking_but_not_hardwood():
    # Exterior/framed decking is a framer's scope, dropped as by-others...
    assert P._is_excluded(name="Composite Decking — Trex Transcend")
    assert P._is_excluded(name="Pressure-Treated Deck Boards")
    assert P._is_excluded(name="Interlocking Deck Tile")
    # ...but interior hardwood/wood FLOORING is NOT caught by the deck terms.
    assert not P._is_excluded(tag="WD-1", name="Engineered Wood Flooring")
    assert not P._is_excluded(tag="HW-1", name="Oak Hardwood Flooring")


def test_owner_furnished_detection():
    assert P._is_owner_furnished(False, name="LEGO Brick", manufacturer="LEGO (owner-supplied)")
    assert P._is_owner_furnished(True, name="x")
    assert not P._is_owner_furnished(False, name="Mohawk LVT", manufacturer="Mohawk")


def test_flooring_from_tag():
    cases = {"LVT-1": "lvt", "CPT-1": "carpet_tile", "VS-1": "sheet_vinyl", "WB-2": "base",
             "PT-1": "porcelain", "CON-1": "polished_concrete", "WO-1": "other", "RB-1": "base"}
    for tag, expect in cases.items():
        assert P._flooring_from_tag(tag).value == expect, tag


# ── assemble(): exclusion + derivation + substrate + source (no API) ────────

def _assemble_sample():
    raw = {
        "title_block": {"address": "1 Main St", "architect": "L&F", "plan_date": "2026-01-21"},
        "general": {"substrate_type": "plywood"},
        "rooms": [{"number": "101", "name": "Office", "finish_tags": ["LVT-1", "AC-1"], "substrate": "plywood"}],
        "products": [
            {"role": "finish", "tag": "LVT-1", "name": "Mohawk LVT", "manufacturer": "Mohawk",
             "astm_refs": ["ASTM F1700"], "source_sheet": "A-160"},
            {"role": "finish", "tag": "AC-1", "name": "Corian Acrylic Panels", "manufacturer": "Corian"},
            {"role": "adhesive", "name": "Mapei thinset", "manufacturer": "Mapei"},
        ],
        "scope_items": [],  # force deterministic derivation
    }
    return P.assemble(raw, "p1", "Proj", [{"name": "a.pdf", "kind": "plan", "sha256": "abc"}])


def test_assemble_dedups_repeated_products():
    raw = {
        "rooms": [{"number": "1", "name": "A", "finish_tags": ["LVT-1"]}],
        "products": [
            {"role": "primer", "name": "Mapei Primer T", "manufacturer": "Mapei"},
            {"role": "primer", "name": "Mapei Primer T", "manufacturer": "Mapei"},  # dup
            {"role": "finish", "tag": "LVT-1", "name": "Mohawk LVT", "manufacturer": "Mohawk"},
        ],
        "scope_items": [],
    }
    m = P.assemble(raw, "p", "P", [{"name": "a.pdf", "kind": "plan", "sha256": "x"}])
    primers = [p for p in m.products if "primer" in p.name.lower()]
    assert len(primers) == 1   # the repeat collapsed


def test_assemble_excludes_panels_and_derives_scope():
    m = _assemble_sample()
    tags = {s.finish_tag for s in m.scope_items}
    assert "LVT-1" in tags and "AC-1" not in tags          # panel excluded
    assert not any(p.finish_tag == "AC-1" for p in m.products)
    assert m.general.substrate_type == "plywood"
    assert m.project_meta.architect == "L&F"
    lvt = next(s for s in m.scope_items if s.finish_tag == "LVT-1")
    assert lvt.flooring_type == FlooringType.lvt and lvt.status == ScopeStatus.present
    assert lvt.source_sheet == "A-160"                      # traceability carried from product


# ── room finish tags split by surface (extraction-time; feeds the room binder) ──

def test_room_finish_split_lands_on_model():
    raw = {
        "rooms": [{"number": "101", "name": "Toilet",
                   "finish_tags": ["PT-1"],
                   "finish_floor": ["PT-1"],
                   "finish_base": ["RB-1", "AC-1"],   # AC-1 (acrylic panel) must be excluded from the split too
                   "finish_wall": ["WT-1"]}],
        "products": [], "scope_items": [],
    }
    m = P.assemble(raw, "p", "P", [{"name": "a.pdf", "kind": "plan", "sha256": "x"}])
    r = m.rooms[0]
    assert r.finish_floor == ["PT-1"]
    assert r.finish_base == ["RB-1"]                    # _excl applies to the split lists
    assert r.finish_wall == ["WT-1"]
    # union invariant: finish_tags = flat ∪ splits, order-preserving, deduped
    assert r.finish_tags == ["PT-1", "RB-1", "WT-1"]


def test_room_split_fields_default_empty():
    raw = {
        "rooms": [{"number": "1", "name": "Office", "finish_tags": ["LVT-1", "LVT-1", "RB-1"]}],
        "products": [], "scope_items": [],
    }
    m = P.assemble(raw, "p", "P", [{"name": "a.pdf", "kind": "plan", "sha256": "x"}])
    r = m.rooms[0]
    assert r.finish_floor == [] and r.finish_base == [] and r.finish_wall == []
    assert r.finish_tags == ["LVT-1", "RB-1"]           # flat list deduped, order kept


def test_merge_raw_merges_room_split_lists():
    a = {"rooms": [{"number": "101", "name": "Office", "finish_tags": ["LVT-1"], "finish_floor": ["LVT-1"]}]}
    b = {"rooms": [{"number": "101", "name": "Office", "finish_tags": ["RB-1"], "finish_base": ["RB-1"], "finish_floor": ["LVT-1"]}]}
    merged = P._merge_raw([a, b])
    rm = merged["rooms"][0]
    assert rm["finish_tags"] == ["LVT-1", "RB-1"]
    assert rm["finish_floor"] == ["LVT-1"]              # deduped across batches
    assert rm["finish_base"] == ["RB-1"]


# ── RFQ routing: finishes -> manufacturer rep, sundries -> the sundries vendor ─

def test_rfq_routing():
    m = WorksheetModel(project_id="p", project_name="Proj")
    m.products = [
        ProductRef(id="1", role="finish", finish_tag="LVT-1", name="LVT", manufacturer="Mohawk"),
        ProductRef(id="2", role="adhesive", name="Mapei thinset", manufacturer="Mapei"),
        ProductRef(id="3", role="transition", name="Schluter Reno", manufacturer="Schluter"),
    ]
    rfq.build_rfq(m)
    keys = [d["vendor_key"] for d in m.vendor_rfq.drafts]
    assert "sundries" in keys                               # thinset + transition -> sundries vendor
    # Mohawk finish -> its own vendor group. The key is the VENDOR (one email per person,
    # not per manufacturer), so a rep-backed line keys "rep:…" and an unmapped one "mfr:…".
    assert any(k.startswith(("rep:", "mfr:")) for k in keys)
    sundries = next(d for d in m.vendor_rfq.drafts if d["vendor_key"] == "sundries")
    assert sundries["item_count"] == 2                      # adhesive + transition


def test_rfq_sundry_classification():
    assert rfq._is_sundry("adhesive", "x") and rfq._is_sundry("transition", "x")
    assert rfq._is_sundry("finish", "Mapei Thinset Mortar")  # keyword catch
    assert not rfq._is_sundry("finish", "Mohawk Carpet Tile")


# ── RFQ quantities: a rep quotes the number the takeoff actually books ──────

def _rfq_qty_model():
    from modules.estimator_guide.model import EstimateLine as _EL, Measure as _M
    m = WorksheetModel(project_id="p", project_name="Proj")
    m.scope_items = [ScopeItem(id="s1", finish_tag="SPT-1", flooring_type=FlooringType.porcelain,
                               measure=_M(area_sf=46.59)),
                     ScopeItem(id="s2", finish_tag="NOBASE", measure=_M())]
    m.products = [
        ProductRef(id="1", role="finish", finish_tag="SPT-1", name="Porcelain Tile", manufacturer="Concord Atlas"),
        ProductRef(id="2", role="adhesive", name="TEC 3-in-1 Medium-Bed Mortar", manufacturer="TEC"),
    ]
    m.estimate_lines = [
        _EL(id="EL-1", scope_item_ref="s1", finish_tag="SPT-1", role="finish",
            item="Porcelain Tile", unit="sf", qty=46.59),
        _EL(id="EL-2", scope_item_ref="s1", finish_tag="SPT-1", role="sundry", sundry=True,
            item="Mapei Keraflex SG Gray (mortar)", unit="bag", qty=1.0),
        _EL(id="EL-3", scope_item_ref="s1", finish_tag="SPT-1", role="labor",
            item="Tile Labor", unit="sf", qty=46.59),
        _EL(id="EL-4", scope_item_ref="s2", finish_tag="NOBASE", role="adhesive", sundry=True,
            item="Base adhesive / cove cement", unit="tube", qty=None, needs_qty=True),
    ]
    rfq.build_rfq(m)
    return m


def test_rfq_carries_takeoff_quantities():
    m = _rfq_qty_model()
    finish = next(d for d in m.vendor_rfq.drafts if d["vendor_key"].startswith(("rep:", "mfr:")))
    assert "46.59 sf" in finish["body"]                     # spec'd finish quotes its order qty
    assert "Quantities to follow." not in finish["body"]    # the blanket disclaimer is gone
    sundries = next(d for d in m.vendor_rfq.drafts if d["vendor_key"] == "sundries")
    assert "Mapei Keraflex SG Gray (mortar) — 1 bag" in sundries["body"]
    assert "Tile Labor" not in sundries["body"]             # labor is never purchased
    assert "cove cement" not in sundries["body"]            # its scope has no measure — not a vendor's problem


def test_a_specd_material_goes_to_the_rep_who_carries_its_manufacturer(_no_vendor_directory):
    # A spec'd setting material whose manufacturer has its own rep is quoted AS SPECIFIED
    # by that rep, and the build-up's own mortar row stands on the sundries draft — two
    # vendors, one comparison, no substitution ask.
    _directory(_no_vendor_directory, tec={"name": "Sample Tile Supply", "email": "quotes@sampletile.example"})
    m = _rfq_qty_model()
    sundries = next(d for d in m.vendor_rfq.drafts if d["vendor_key"] == "sundries")
    assert sundries["body"].count("Mapei Keraflex SG Gray (mortar)") == 1
    assert "TEC" not in sundries["body"]
    tec = next(it for it in m.vendor_rfq.line_items if it.manufacturer == "TEC")
    assert tec.vendor_key.startswith("rep:") and not tec.not_stocked
    rep = next(d for d in m.vendor_rfq.drafts if d["vendor_key"] == tec.vendor_key)
    assert "TEC 3-in-1 Medium-Bed Mortar" in rep["body"]
    assert rep["vendor_name"] == "Sample Tile Supply"


def test_rfq_two_buildup_rows_of_one_function_fold_nothing(_no_vendor_directory):
    from modules.estimator_guide.model import EstimateLine as _EL, Measure as _M
    _directory(_no_vendor_directory, tec={"name": "Sample Tile Supply", "email": "quotes@sampletile.example"})
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="T-1", measure=_M(area_sf=100.0))]
    m.products = [ProductRef(id="1", role="finish", name="TEC PowerGrout", manufacturer="TEC")]
    m.estimate_lines = [
        _EL(id="EL-1", scope_item_ref="s1", finish_tag="T-1", role="sundry", sundry=True,
            item="Mapei Ultracolor Plus FA (grout)", unit="bag", qty=1.0),
        _EL(id="EL-2", scope_item_ref="s1", finish_tag="T-1", role="sundry", sundry=True,
            item="Mapei Kerapoxy CQ (grout)", unit="unit", qty=1.0),
    ]
    rfq.build_rfq(m)
    body = next(d for d in m.vendor_rfq.drafts if d["vendor_key"] == "sundries")["body"]
    assert "specified:" not in body                         # ambiguous host — nothing folded
    assert "Mapei Ultracolor Plus FA" in body and "Mapei Kerapoxy CQ" in body
    # the spec'd grout is its manufacturer's rep's to quote, and stands as its own line
    tec = next(it for it in m.vendor_rfq.line_items if it.material == "TEC PowerGrout")
    assert tec.vendor_key.startswith("rep:")


def test_rfq_function_precedence():
    assert rfq._function("Tile Floor Sealer (grout joint sealer)") == "sealer"
    assert rfq._function("TEC PowerGrout High-Performance Tile Grout") == "grout"
    assert rfq._function("TEC 3-in-1 Medium-Bed, Modified Dry-Set Mortar") == "mortar"
    assert rfq._function("Metal Edge Strips") == ""


def test_finish_identity_does_not_double_the_manufacturer():
    from modules.estimator_guide import identity
    p = ProductRef(id="1", role="membrane", name="TEC Roll-On Crack Isolation", manufacturer="TEC")
    assert identity.finish_identity("", p, {}, {}) == "TEC Roll-On Crack Isolation"
    q = ProductRef(id="2", role="finish", name="Crack Isolation", manufacturer="TEC")
    assert identity.finish_identity("", q, {}, {}) == "TEC Crack Isolation"


# ── compliance: warrantability + ASTM + epoxy-skip ──────────────────────────

def test_compliance_warrantability_and_astm():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, status=ScopeStatus.present)]
    m.products = [ProductRef(id="p1", role="finish", finish_tag="LVT-1", name="LVT")]  # no astm, no mitigation
    compliance.run_compliance(m)
    checks = {c.check for c in m.compliance}
    assert "warrantability" in checks and "astm_match" in checks


def test_compliance_skips_fluid_applied_epoxy():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="EP-1", flooring_type=FlooringType.epoxy, status=ScopeStatus.present)]
    compliance.run_compliance(m)
    assert not any(c.check == "astm_match" for c in m.compliance)  # epoxy flooring rarely bid -> no ASTM fuss


# ── risk baseline backstop ──────────────────────────────────────────────────

def test_risk_baseline_backstop():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, status=ScopeStatus.present)]
    risk._ensure_rule_risks(m)
    assert any(r.category == "moisture" for r in m.risks)
    assert len(m.rfis) >= 1


def test_risk_wood_resilient_rule():
    m = WorksheetModel(project_id="p")
    m.general.substrate_type = "plywood"
    m.scope_items = [ScopeItem(id="s1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, status=ScopeStatus.present)]
    risk._ensure_rule_risks(m)
    assert any("underlayment" in (r.title + r.detail).lower() for r in m.risks)


def test_risk_tile_over_wood_rule():
    m = WorksheetModel(project_id="p")
    m.general.substrate_type = "osb"
    m.scope_items = [ScopeItem(id="s1", finish_tag="PT-1", flooring_type=FlooringType.porcelain, status=ScopeStatus.present)]
    risk._ensure_rule_risks(m)
    assert any("uncoupling" in (r.title + r.detail).lower() or "backer" in (r.title + r.detail).lower() for r in m.risks)


def test_risk_gypcrete_rule():
    m = WorksheetModel(project_id="p")
    m.general.substrate_type = "gypcrete"
    m.scope_items = [ScopeItem(id="s1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, status=ScopeStatus.present)]
    risk._ensure_rule_risks(m)
    assert any(r.category == "substrate" and ("gypsum" in (r.title + r.detail).lower() or "gypcrete" in (r.title + r.detail).lower()) for r in m.risks)


def test_risk_slab_condition_unconfirmed():
    m = WorksheetModel(project_id="p")
    m.general.substrate_type = "concrete"  # slab_on_grade left None
    m.scope_items = [ScopeItem(id="s1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, status=ScopeStatus.present)]
    risk._ensure_rule_risks(m)
    assert any("on-grade" in (r.title + r.detail).lower() or "suspended" in (r.title + r.detail).lower() for r in m.risks)


# ── takeoff assembly engine (Phase A) — recipe explosion + qty math ─────────

from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import Measure


def test_recipes_load_and_alias():
    r = takeoff_engine.load_recipes()
    assert "sheet_vinyl" in r and "carpet_tile" in r and "_default" in r
    # ceramic/stone alias porcelain -> identical component sets
    assert r["ceramic"]["components"] == r["porcelain"]["components"]
    assert r["stone"]["components"] == r["porcelain"]["components"]


# A heat-welded sheet vinyl condition once its materials are in (the shipped recipe is the
# labor line only; the rest comes from the documents).
SV_BUILDUP = [
    {"item": "Sheet Vinyl Labor", "role": "labor", "unit": "sf", "basis": "area_sf"},
    {"item": "Sheet vinyl field material", "role": "finish", "unit": "sf", "basis": "area_sf", "waste_pct": 0.10},
    {"item": "Sheet adhesive", "role": "adhesive", "unit": "gal", "basis": "area_sf", "coverage": 180,
     "sundry": True},
    {"item": "Heat-weld rod", "role": "weld_rod", "unit": "lf", "basis": "seam_lf", "waste_pct": 0.05},
    {"item": "Metal cove cap", "role": "trim", "unit": "lf", "basis": "perimeter_lf", "waste_pct": 0.05},
    {"item": "Moisture-tolerant primer", "role": "primer", "unit": "gal", "basis": "area_sf", "coverage": 300,
     "sundry": True},
]


def _sv_model():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(
        id="s1", finish_tag="VS-1", flooring_type=FlooringType.sheet_vinyl,
        status=ScopeStatus.present, measure=Measure(area_sf=1000, perimeter_lf=130),
        buildup=[dict(r) for r in SV_BUILDUP],
    )]
    return m


def test_takeoff_sheet_vinyl_waste_seam_coverage():
    m = _sv_model()
    m.scope_items[0].measure.seam_lf = 96.0     # what the canvas figured off the roll layout
    takeoff_engine.run_takeoff(m)
    by_role = {ln.role: ln for ln in m.estimate_lines}
    assert round(by_role["finish"].qty, 2) == 1100.0          # 1000 × 1.10 waste
    # weld rod rides the FIGURED seam length now (was 130 LF perimeter × a 1.30 seam factor —
    # a guess that had nothing to do with where the cuts actually fall)
    assert by_role["weld_rod"].basis == "seam_lf"
    assert round(by_role["weld_rod"].qty, 2) == 100.8         # 96 × 1.05 waste
    assert round(by_role["trim"].qty, 2) == 136.5             # 130 × 1.05
    assert by_role["adhesive"].qty == 6                       # ceil(1000 / 180) — coverage over actual area, no waste
    assert by_role["primer"].qty == 4                         # ceil(1000 / 300)
    assert by_role["adhesive"].sundry is True                 # routes to the sundries vendor
    assert all(not ln.needs_qty for ln in m.estimate_lines)


def test_sheet_vinyl_weld_rod_flags_when_no_layout_was_figured():
    """A roll-goods condition with no roll spec has no seam length — the rod line says so
    instead of pricing a fraction of the perimeter."""
    m = _sv_model()                                  # measure carries no seam_lf
    takeoff_engine.run_takeoff(m)
    rod = next(ln for ln in m.estimate_lines if ln.role == "weld_rod")
    assert rod.needs_qty and rod.qty is None


def test_takeoff_flags_missing_quantity():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                               status=ScopeStatus.present)]  # no measure
    takeoff_engine.run_takeoff(m)
    assert m.estimate_lines and all(ln.needs_qty and ln.qty is None for ln in m.estimate_lines)


def test_takeoff_default_recipe_for_unknown_finish():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="WO-1", flooring_type=FlooringType.other,
                               status=ScopeStatus.present, measure=Measure(area_sf=500))]
    takeoff_engine.run_takeoff(m)
    assert all(ln.recipe == "_default" for ln in m.estimate_lines)
    assert any("assign" in " ".join(ln.notes).lower() for ln in m.estimate_lines)


def test_missing_status_scope_flows_as_price_tbd():
    # Under-specified finish: the quantity STILL flows (bid stays structurally complete)
    # and ONLY the finish line is flagged price_tbd — labor and sundries price off the
    # rate card regardless of the open RFI. An RFI is informational, never a hold.
    m = _sv_model()
    m.scope_items[0].status = ScopeStatus.missing
    takeoff_engine.run_takeoff(m)
    assert m.estimate_lines != []                              # not skipped any more
    finish = [ln for ln in m.estimate_lines if ln.role == "finish"]
    rest = [ln for ln in m.estimate_lines if ln.role != "finish"]
    assert finish and all(ln.price_tbd for ln in finish)      # the unknown waits
    assert rest and not any(ln.price_tbd for ln in rest)      # everything else prices


def test_join_takeoff_quantities_high_precision():
    m = WorksheetModel(project_id="p")
    m.scope_items = [
        ScopeItem(id="s1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, status=ScopeStatus.present),
        ScopeItem(id="s2", finish_tag="VS-1", flooring_type=FlooringType.sheet_vinyl, status=ScopeStatus.present),
    ]
    takeoff = {"pages": [{"items": [
        {"takeoff": "LVT-1 field", "item": "Luxury Vinyl", "assembly": "Floors", "qty": "820.5", "unit": "SF"},
        {"takeoff": "VS-1 sheet",  "item": "Sheet Vinyl",  "assembly": "Floors", "qty": "640",   "unit": "sf"},
        {"takeoff": "VS-1 weld",   "item": "Heat weld",    "assembly": "Floors", "qty": "95",    "unit": "LF"},
        {"takeoff": "CPT-9 misc",  "item": "Carpet",       "assembly": "Floors", "qty": "300",   "unit": "SF"},  # no scope -> ignored
    ]}]}
    matched = takeoff_engine.join_takeoff_quantities(m, takeoff)
    assert matched == 2
    lvt = next(s for s in m.scope_items if s.finish_tag == "LVT-1")
    vs = next(s for s in m.scope_items if s.finish_tag == "VS-1")
    assert lvt.measure.area_sf == 820.5 and lvt.measure.source == "takeoff"
    assert vs.measure.area_sf == 640.0 and vs.measure.perimeter_lf == 95.0


# ── bid-archive shared 'pass' log (Phase: bids dismissal) ───────────────────


# ── pricing overlay (Phase B) — stub + local-file join, no dollars in git ───

import pricing as pricing_mod
import json as _json

from modules.estimator_guide.model import EstimateLine


def _priced_model():
    m = WorksheetModel(project_id="p")
    m.estimate_lines = [
        EstimateLine(id="EL-1", scope_item_ref="s1", finish_tag="LVT-1", flooring_type="lvt",
                     item="LVT field material", role="finish", unit="sf", qty=1100.0),
        EstimateLine(id="EL-2", scope_item_ref="s1", finish_tag="LVT-1", flooring_type="lvt",
                     item="LVT adhesive", role="adhesive", unit="gal", qty=6.0),
        EstimateLine(id="EL-3", scope_item_ref="s2", finish_tag="VS-1", flooring_type="sheet_vinyl",
                     item="Sheet vinyl field material", role="finish", unit="sf", qty=None, needs_qty=True),
    ]
    return m


def test_pricing_stub_is_flat_one():
    p = pricing_mod.price_model(_priced_model(), dict(pricing_mod.STUB))
    assert p["stub"] is True
    # flat $1.00 → extended mirrors qty; needs_qty line stays unpriced
    by_id = {ln["id"]: ln for ln in p["lines"]}
    assert by_id["EL-1"]["extended"] == 1100.0 and by_id["EL-1"]["unit_price"] == 1.0
    assert by_id["EL-3"]["extended"] is None and by_id["EL-3"]["needs_qty"] is True
    t = p["totals"]
    assert t["material_cost"] == 1106.0 and t["labor_cost"] == 0.0   # 1100 + 6, needs_qty excluded
    assert t["by_finish"]["LVT-1"] == 1106.0


def test_price_tbd_line_carries_qty_but_is_excluded_from_total():
    # A price-TBD line (unspecified finish) shows its quantity but never lands in the
    # bid total — the RFI flags it, it doesn't silently zero or inflate the bid.
    m = _priced_model()
    m.estimate_lines.append(
        EstimateLine(id="EL-9", scope_item_ref="s3", finish_tag="FLR-RR", flooring_type="unknown",
                     item="Unspecified floor finish", role="finish", unit="sf", qty=500.0, price_tbd=True))
    p = pricing_mod.price_model(m, dict(pricing_mod.STUB))
    tbd = next(ln for ln in p["lines"] if ln["id"] == "EL-9")
    assert tbd["qty"] == 500.0                       # quantity flows
    assert tbd["price_tbd"] is True
    assert tbd["unit_price"] is None and tbd["extended"] is None
    t = p["totals"]
    assert t["tbd"] == 1
    assert t["material_cost"] == 1106.0              # unchanged — TBD line excluded
    assert "FLR-RR" not in t["by_finish"]


def test_pricing_local_file_item_and_role_match(tmp_path, monkeypatch):
    f = tmp_path / "pricing.local.json"
    f.write_text(_json.dumps({"items": {"LVT field material": 3.25}, "by_role": {"adhesive": 40}}))
    monkeypatch.setenv("SPLINE_PRICING_FILE", str(f))
    monkeypatch.delenv("SPLINE_PRICING_URL", raising=False)
    p = pricing_mod.price_model(_priced_model())
    assert p["stub"] is False
    by_id = {ln["id"]: ln for ln in p["lines"]}
    assert by_id["EL-1"]["unit_price"] == 3.25 and by_id["EL-1"]["matched_by"] == "item"   # 1100 × 3.25
    assert by_id["EL-1"]["extended"] == 3575.0
    # no role-rate guess: an unkeyed adhesive stays unpriced and is COUNTED as such
    assert by_id["EL-2"]["matched_by"] == "unmatched" and by_id["EL-2"]["unit_price"] is None
    assert p["totals"]["unpriced"] == 1


# ── substrate-aware add-ons (gypcrete sealer / concrete joint filler) ─────────
# No add-on file ships; a company that keeps one (assemblies/_substrate.yaml) gets these
# appended by what the finish sits on. The fixture stands in for that file.

from modules.estimator_guide.model import Room as _Room

PRIMER = "Gypsum primer"
GRIP = "Bond primer"
JOINT = "Control/movement joint filler"
SUBSTRATE_ADDONS = {
    "concrete": [{"item": JOINT, "role": "prep", "unit": "lf", "basis": "joint_lf",
                  "allowance_if_missing": True, "sundry": True}],
    "gypcrete": [{"item": PRIMER, "role": "primer", "unit": "gal", "basis": "area_sf", "coverage": 600,
                  "sundry": True},
                 {"item": "Minimal prep / skim (gypcrete)", "role": "prep", "unit": "sf", "basis": "area_sf",
                  "waste": 0.0, "minimal": True}],
    "existing": [{"item": GRIP, "role": "primer", "unit": "gal", "basis": "area_sf", "coverage": 150,
                  "sundry": True}],
}


@pytest.fixture
def addons(monkeypatch):
    monkeypatch.setattr(takeoff_engine, "load_substrate_addons", lambda: SUBSTRATE_ADDONS)


def test_no_addon_file_means_the_substrate_adds_nothing():
    m = WorksheetModel(project_id="p")
    m.scope_items = [_scope(FlooringType.lvt, "LVT-1", area_sf=1000, substrate="gypcrete")]
    takeoff_engine.run_takeoff(m)
    assert {l.role for l in m.estimate_lines} == {"labor"}


def _scope(ft, tag, **measure):
    return ScopeItem(id="s1", finish_tag=tag, flooring_type=ft, status=ScopeStatus.present,
                     measure=Measure(**measure))


def _items(model):
    return {ln.item for ln in model.estimate_lines}


def test_substrate_gypcrete_adds_sealer_and_minimal_prep(addons):
    m = WorksheetModel(project_id="p")
    m.scope_items = [_scope(FlooringType.lvt, "LVT-1", area_sf=1000, substrate="gypcrete")]
    takeoff_engine.run_takeoff(m)
    items = _items(m)
    assert PRIMER in items
    assert any("Minimal prep" in i for i in items)
    assert JOINT not in items                                     # not on gypcrete
    sealer = next(l for l in m.estimate_lines if l.item == PRIMER)
    assert sealer.qty == 2 and sealer.sundry is True              # ceil(1000/600)


def test_manual_buildup_suppresses_substrate_addons(addons):
    # The estimator's build-up carried the primer on the gypcrete floors by hand; the
    # substrate add-on then put a primer + minimal prep on every scope item again, slab
    # floors and wall tile included. A manual build-up is the whole statement — nothing
    # is appended behind it.
    from modules.estimator_guide.model import BuildupComponent
    m = WorksheetModel(project_id="p")
    si = _scope(FlooringType.lvt, "LVT-1", area_sf=1000, substrate="gypcrete")
    si.buildup = [BuildupComponent(key="k1", item="Sample resilient adhesive", role="adhesive",
                                   unit="gal", basis="area_sf", coverage=140)]
    m.scope_items = [si]
    takeoff_engine.run_takeoff(m)
    items = _items(m)
    assert "Sample resilient adhesive" in items
    assert PRIMER not in items
    assert not any("Minimal prep" in i for i in items)


def test_manual_row_prices_off_its_stated_quantity():
    # basis:manual + basis_qty (the commit's sum of the carriers' manual_qty) → a real
    # line; waste and coverage apply on top like any measured basis. Unstated → flags.
    from modules.estimator_guide.model import BuildupComponent
    m = WorksheetModel(project_id="p")
    si = _scope(FlooringType.lvt, "LVT-1", area_sf=1000, substrate="concrete")
    si.buildup = [
        BuildupComponent(key="k1", item="Tack strip", role="trim", unit="box", basis="manual",
                         coverage=400, waste_pct=0.10, basis_qty=4361),
        BuildupComponent(key="k2", item="Seam tape", role="weld_rod", unit="roll", basis="manual",
                         coverage=66),
    ]
    m.scope_items = [si]
    takeoff_engine.run_takeoff(m)
    lines = {l.item: l for l in m.estimate_lines}
    assert lines["Tack strip"].qty == 12 and not lines["Tack strip"].needs_qty   # ceil(4361 × 1.1 ÷ 400)
    assert lines["Seam tape"].needs_qty is True


def test_substrate_existing_adds_bond_primer(addons):
    # nonporous (bonded tile / terrazzo / VCT / cutback) needs a grip primer
    m = WorksheetModel(project_id="p")
    m.scope_items = [_scope(FlooringType.lvt, "LVT-1", area_sf=1500, substrate="existing tile")]
    takeoff_engine.run_takeoff(m)
    grip = next(l for l in m.estimate_lines if l.item == GRIP)
    assert grip.qty == 10 and grip.sundry is True                # ceil(1500/150)
    assert PRIMER not in _items(m)                                # not a gypsum job


def test_substrate_concrete_joint_filler_allowance_when_no_lf(addons):
    m = WorksheetModel(project_id="p")
    m.scope_items = [_scope(FlooringType.lvt, "LVT-1", area_sf=1000, substrate="concrete")]
    takeoff_engine.run_takeoff(m)
    jf = next(l for l in m.estimate_lines if l.item == JOINT)
    assert jf.needs_qty is True and jf.unit == "lf"
    assert any("allowance" in n.lower() for n in jf.notes)


# ── bid math — GROSS margin (cost / (1-m)), split labor/material, default 30% ─

def test_pricing_margin_default_30_pct():
    m = _priced_model()
    m.tax_rate_pct = 6.0   # a new company starts at 0% tax until it types a rate; this sheet's math is at 6%
    t = pricing_mod.price_model(m, dict(pricing_mod.STUB))["totals"]
    # gross margin, NOT markup: 1106 material @30% → 1106 / 0.70 = 1580.00
    assert t["material_cost"] == 1106.0 and t["labor_cost"] == 0.0
    assert t["material_margin_pct"] == 30.0 and t["labor_margin_pct"] == 30.0
    # THE SHEET'S MATH: freight rides inside Hard Material Cost (1106 + 2% = 1128.12),
    # that is marked up (/ 0.70 = 1611.60) and taxed (6% = 96.70); no separate freight line
    assert t["freight"] == 22.12 and t["hard_material_cost"] == 1128.12
    assert t["hard_material_bid"] == 1611.6
    assert t["tax"] == 96.7
    assert t["bid_total"] == 1708.3                          # 1611.60 + tax


def test_pricing_margin_custom_and_clamped():
    m = _priced_model()
    m.material_margin_pct = 20.0
    m.tax_rate_pct = 0.0
    m.freight_rate_pct = 0.0
    t = pricing_mod.price_model(m, dict(pricing_mod.STUB))["totals"]
    assert t["hard_material_bid"] == round(1106 / 0.8, 2)    # 1382.50, no tax/freight
    assert t["tax"] == 0.0 and t["freight"] == 0.0
    m.material_margin_pct = 150.0                            # clamps to 95% (no div-by-zero)
    t2 = pricing_mod.price_model(m, dict(pricing_mod.STUB))["totals"]
    assert t2["hard_material_bid"] == round(1106 / 0.05, 2)  # 22120.00


# ── RFI plan citations (Track 2) — deref ids → sheet/section + page ──────────

from modules.estimator_guide.engines import rfi_doc
from modules.estimator_guide.model import RFI, SpecLine


def _cited_model():
    m = WorksheetModel(project_id="p", project_name="Maple Apartments")
    m.scope_items = [ScopeItem(id="SI-1", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                               status=ScopeStatus.missing, source_sheet="A-160 Finish Schedule",
                               source_page=4)]
    m.spec_lines = [SpecLine(id="SL-1", section="09 65 19", page=12, text="moisture limit")]
    m.rfis = [RFI(id="rfi-1", title="Confirm LVT moisture limit",
                  relates_to={"scope_items": ["SI-1"], "spec_lines": ["SL-1"]})]
    return m


def test_rfi_citations_dereference_to_sheet_and_section():
    m = _cited_model()
    cites = rfi_doc._citations(m, m.rfis[0])
    assert "A-160 Finish Schedule, p.4" in cites
    assert "Spec 09 65 19, p.12" in cites


def test_rfi_email_uses_citations_not_raw_ids():
    m = _cited_model()
    body = rfi_doc.render_rfi_email(m, m.rfis[0], {"name": "Maple", "gc_email": "gc@x.com"})["body"]
    assert "A-160 Finish Schedule, p.4" in body
    assert "SI-1" not in body                                 # raw id no longer leaks


def test_rfi_citation_falls_back_to_raw_reference():
    # a manual RFI carries a free-text reference (not an id) — keep it verbatim
    m = WorksheetModel(project_id="p")
    m.rfis = [RFI(id="r", title="t", relates_to={"spec_lines": ["Detail 5/A-501"]})]
    assert rfi_doc._citations(m, m.rfis[0]) == ["Detail 5/A-501"]


# ── multi-building SF basis (Track 3) — under-count detection ────────────────

from modules.estimator_guide.engines import verification as _verification


def _multi_building_raw():
    return {
        "buildings": [{"number": "A"}, {"number": "B"}],
        "rooms": [{"number": "101", "name": "Unit 101", "building_number": "A",
                   "finish_tags": ["LVT-1"], "area_sf": 588}],
        "products": [{"name": "Acme LVT", "role": "finish", "tag": "LVT-1"}],
        "spec_lines": [],
        "scope_items": [{"finish_tag": "LVT-1", "flooring_type": "lvt",
                         "room_numbers": ["101"], "area_sf": 588, "status": "present"}],
        "general": {"building_count": 2},
    }


def test_assemble_wires_buildings_and_building_id():
    m = P.assemble(_multi_building_raw(), "p", "Maple", [])
    assert {b.number for b in m.buildings} == {"A", "B"}
    room = m.rooms[0]
    assert room.building_id and room.building_id.startswith("BLDG-")
    si = m.scope_items[0]
    assert si.building_id == room.building_id                 # derived from its room


def test_sf_basis_flags_partial_multibuilding_scope():
    m = P.assemble(_multi_building_raw(), "p", "Maple", [])
    basis = _verification.sf_basis(m)
    assert basis["sf"] == 588 and basis["building_count"] == 2
    assert basis["incomplete"] is True                        # 2 buildings, 1 has scope
    assert any("building" in r.lower() for r in basis["reasons"])


def test_sf_basis_complete_single_building():
    raw = {"rooms": [{"number": "1", "name": "Lobby", "finish_tags": ["LVT-1"], "area_sf": 5000}],
           "products": [{"name": "LVT", "role": "finish", "tag": "LVT-1"}], "spec_lines": [],
           "scope_items": [{"finish_tag": "LVT-1", "flooring_type": "lvt",
                            "room_numbers": ["1"], "area_sf": 5000, "status": "present"}],
           "general": {}}
    basis = _verification.sf_basis(P.assemble(raw, "p", "Solo", []))
    assert basis["incomplete"] is False and basis["sf"] == 5000


def test_substrate_concrete_joint_filler_uses_joint_lf(addons):
    m = WorksheetModel(project_id="p")
    m.scope_items = [_scope(FlooringType.lvt, "LVT-1", area_sf=1000, substrate="concrete", joint_lf=250)]
    takeoff_engine.run_takeoff(m)
    jf = next(l for l in m.estimate_lines if l.item == JOINT)
    assert jf.needs_qty is False and jf.qty == 250.0


def test_substrate_resolved_from_room_then_general(addons):
    # from room.substrate
    m = WorksheetModel(project_id="p")
    m.rooms = [_Room(id="R1", substrate="lightweight gypcrete")]
    si = _scope(FlooringType.lvt, "LVT-1", area_sf=500); si.room_ids = ["R1"]
    m.scope_items = [si]
    takeoff_engine.run_takeoff(m)
    assert PRIMER in _items(m)
    # general fallback when no room substrate
    m2 = WorksheetModel(project_id="p")
    m2.general.substrate_type = "concrete slab on grade"
    m2.scope_items = [_scope(FlooringType.lvt, "LVT-1", area_sf=500)]
    takeoff_engine.run_takeoff(m2)
    assert JOINT in _items(m2)


def test_substrate_spanning_two_floors_flags_area_split(addons):
    m = WorksheetModel(project_id="p")
    m.rooms = [_Room(id="R1", substrate="concrete"), _Room(id="R2", substrate="gypcrete")]
    si = _scope(FlooringType.lvt, "LVT-1", area_sf=1000); si.room_ids = ["R1", "R2"]
    m.scope_items = [si]
    takeoff_engine.run_takeoff(m)
    sealer = next(l for l in m.estimate_lines if l.item == PRIMER)
    assert sealer.needs_qty is True                       # can't split 1000 total → ask for gypcrete area
    assert any("spans" in n for n in sealer.notes)


def test_polished_concrete_skips_substrate_addons(addons):
    m = WorksheetModel(project_id="p")
    m.scope_items = [_scope(FlooringType.polished_concrete, "PC-1", area_sf=1000, substrate="concrete")]
    takeoff_engine.run_takeoff(m)
    assert JOINT not in _items(m)                                  # slab IS the finish


def test_pricing_finish_matches_product_then_category():
    m = WorksheetModel(project_id="p")
    m.products = [ProductRef(id="P1", role="finish", finish_tag="LVT-1", name="MSI Nove LVP 9x48 6mil"),
                  ProductRef(id="P2", role="finish", finish_tag="LVT-2", name="Generic glue-down LVT")]
    m.scope_items = [ScopeItem(id="s1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, product_ref="P1", status=ScopeStatus.present),
                     ScopeItem(id="s2", finish_tag="LVT-2", flooring_type=FlooringType.lvt, product_ref="P2", status=ScopeStatus.present)]
    m.estimate_lines = [
        EstimateLine(id="EL-1", scope_item_ref="s1", finish_tag="LVT-1", flooring_type="lvt", item="LVT field material", role="finish", unit="sf", qty=1000.0),
        EstimateLine(id="EL-2", scope_item_ref="s2", finish_tag="LVT-2", flooring_type="lvt", item="LVT field material", role="finish", unit="sf", qty=500.0),
    ]
    pricing = {"source": "test", "stub": False, "finish_products": {"nove": {"price_sf": 0.65}},
               "finish_by_category": {"vinyl": 1.13}, "by_role": {}, "items": {}}
    p = pricing_mod.price_model(m, pricing)
    by_id = {ln["id"]: ln for ln in p["lines"]}
    assert by_id["EL-1"]["unit_price"] == 0.65 and by_id["EL-1"]["matched_by"] == "product:nove"  # MSI product match
    assert by_id["EL-1"]["extended"] == 650.0
    # NO category-median fallback: a finish nobody quoted stays unpriced, never $1.13 "vinyl"
    assert by_id["EL-2"]["unit_price"] is None and by_id["EL-2"]["matched_by"] == "unmatched"
    assert p["totals"]["unpriced"] == 1


# ── spec-gap RFIs: unspecified finish → blocking RFI (the GE DD-set case) ────

from modules.estimator_guide.engines import spec_gaps


def test_unspecified_finish_drives_high_rfi_but_skips_specified():
    m = WorksheetModel(project_id="p")
    m.products = [
        ProductRef(id="P1", role="finish", finish_tag="FLR-RR", name="New Flooring — Restrooms (type unspecified)"),
        ProductRef(id="P2", role="finish", finish_tag="EPOXY-1", name="Industrial Grade Epoxy Mortar Floor"),
        ProductRef(id="P3", role="finish", finish_tag="CPT-1", name="Carpet (Office Renovation)"),
    ]
    m.scope_items = [
        ScopeItem(id="s1", finish_tag="FLR-RR", flooring_type=FlooringType.other, product_ref="P1", status=ScopeStatus.present),
        ScopeItem(id="s2", finish_tag="EPOXY-1", flooring_type=FlooringType.other, product_ref="P2", status=ScopeStatus.present),
        ScopeItem(id="s3", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile, product_ref="P3", status=ScopeStatus.present),
        ScopeItem(id="s4", finish_tag="MISSING - ALL INTERIOR FINISH FLOORS", flooring_type=FlooringType.other, status=ScopeStatus.present),
    ]
    spec_gaps.flag_unspecified_finishes(m)
    assert not m.rfis                                           # never an RFI on its own (2026-10-21)
    gaps = [q for q in m.questions if q.source == "engine:spec_gaps"]
    flagged = {sid for q in gaps for sid in q.relates_to["scope_items"]}
    assert flagged == {"s1", "s4"}                              # unspecified + the MISSING catch-all
    # a Decision carrying an allowance: pricing still flows, nothing waits
    assert all(q.status == "open" and q.carried == "A" and "allowance" in q.options[0].label for q in gaps)
    # specified finishes untouched (epoxy is 'other' but real; carpet is real)
    assert next(s for s in m.scope_items if s.id == "s2").status == ScopeStatus.present
    assert next(s for s in m.scope_items if s.id == "s3").status == ScopeStatus.present
    # gaps marked missing → takeoff carries the qty but flags the line price-TBD
    assert next(s for s in m.scope_items if s.id == "s1").status == ScopeStatus.missing


def test_unspecified_rfi_is_idempotent():
    m = WorksheetModel(project_id="p")
    m.products = [ProductRef(id="P1", role="finish", finish_tag="FLR-X", name="Floor (Unspecified)")]
    m.scope_items = [ScopeItem(id="s1", finish_tag="FLR-X", flooring_type=FlooringType.other, product_ref="P1", status=ScopeStatus.present)]
    spec_gaps.flag_unspecified_finishes(m)
    spec_gaps.flag_unspecified_finishes(m)   # second pass must not duplicate
    assert len([q for q in m.questions if q.source == "engine:spec_gaps"]) == 1 and not m.rfis


def test_flooring_spec_gap_engine_does_not_reclassify_foreign_ceiling_scope():
    ceiling = ScopeItem(id='ceiling', trade='ceiling', finish_tag='C-1',
                        flooring_type=FlooringType.unknown, status=ScopeStatus.present)
    model = WorksheetModel(project_id='p', scope_items=[ceiling])
    spec_gaps.flag_unspecified_finishes(model)
    assert ceiling.status == ScopeStatus.present
    assert not model.rfis
