"""Vendor RFQ — what reaches a vendor, and what deliberately doesn't.

Every rule here guards a draft that would otherwise go out wrong: finishes quoted with
no quantity while the number sat in the build-up, excluded scope asked for anyway, one
setting material quoted twice, and a rep who carries two lines getting two emails.

Routing reads the company's own vendor directory (workspace vendors.yaml). Tests that
need one write a fictional directory and point the engine at it.
"""
import pytest
import yaml

from modules.estimator_guide.engines import rfq as rfq_engine
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    FlooringType, Measure, ProductRef, ScopeItem, WorksheetModel,
)

VENDORS = {
    "sundries": {"name": "Sample Sundries Supply", "email": "orders@sundries.example"},
    "reps": {
        # one account rep carries both a tile line and a setting-material line
        "sample tile co": {
            "name": "Robin Rep", "email": "robin@sampletile.example",
            "contacts": [{"name": "Casey Spec", "email": "casey@sampletile.example",
                          "note": "spec rep"}],
        },
        "acme setting": {
            "name": "Robin Rep", "email": "robin@sampletile.example",
            "contacts": [{"name": "Casey Spec", "email": "casey@sampletile.example"},
                         {"name": "Robin Rep", "email": "robin@sampletile.example"}],
        },
        "example carpet": {
            "name": "Jordan Account", "email": "jordan@examplecarpet.example",
            "contacts": [{"name": "Taylor Spec", "email": "taylor@examplecarpet.example",
                          "note": "spec rep"}],
        },
        # known manufacturer, nobody assigned yet
        "example base": {"name": "", "email": ""},
    },
}


@pytest.fixture(autouse=True)
def _no_directory(tmp_path, monkeypatch):
    """No vendors.yaml unless a test writes one — the engine's path is resolved at
    import, so pin it to this test's tmp dir instead of the developer's workspace."""
    monkeypatch.setattr(rfq_engine, "VENDORS_FILE", tmp_path / "vendors.yaml")


@pytest.fixture
def directory(tmp_path):
    (tmp_path / "vendors.yaml").write_text(yaml.safe_dump(VENDORS, sort_keys=False))
    return VENDORS


def _model() -> WorksheetModel:
    m = WorksheetModel(project_id="p", project_name="Proj")
    m.scope_items = [
        ScopeItem(id="s1", finish_tag="SPT-1", flooring_type=FlooringType.porcelain,
                  measure=Measure(area_sf=100.0)),
        # the same tile on a toilet wet wall — its own scope, its own tag
        ScopeItem(id="s2", finish_tag="SPT-1 — Wet Wall", flooring_type=FlooringType.porcelain,
                  measure=Measure(area_sf=40.0, wall_sf=40.0)),
        ScopeItem(id="s3", finish_tag="WB-1", flooring_type=FlooringType.base, excluded=True),
    ]
    for si in m.scope_items[:2]:
        si.buildup = [
            {"item": "Sample Tile Co - Porcelain tile", "role": "finish", "unit": "sf",
             "basis": "area_sf", "waste_pct": 0.10},
            {"item": "House thinset (44 lb bag)", "role": "sundry", "unit": "bag",
             "basis": "area_sf", "coverage": 95.0, "sundry": True},
        ]
    return m


def _draft(m, key):
    return next((d for d in m.vendor_rfq.drafts if d["vendor_key"] == key), None)


def _reason(m, needle):
    return next((o["reason"] for o in m.vendor_rfq.omitted if needle in o["material"]), None)


def test_a_blank_role_product_still_gets_its_takeoff_quantity():
    # The finish schedule mints products with no role. Joining on (tag, role) missed
    # every one of them, so a rep was asked to quote 2,400 sf of LVT as "quantity to
    # follow" while the number sat in the build-up.
    m = _model()
    m.products = [ProductRef(id="1", finish_tag="SPT-1", name="Porcelain tile",
                             manufacturer="Sample Tile Co")]
    takeoff_engine.run_takeoff(m)
    rfq_engine.build_rfq(m)
    line = next(l for l in m.vendor_rfq.line_items if l.finish_tag == "SPT-1")
    # 100 sf floor + 40 sf wet wall, each at 10% waste — ONE order, both scopes
    assert line.qty == 154.0 and line.unit == "sf"


def test_an_excluded_scope_is_never_quoted_but_is_always_reported():
    m = _model()
    m.products = [
        ProductRef(id="1", finish_tag="SPT-1", name="Porcelain tile", manufacturer="Sample Tile Co"),
        ProductRef(id="2", finish_tag="WB-1", name="White oak base", manufacturer="Locally Sourced"),
    ]
    takeoff_engine.run_takeoff(m)
    rfq_engine.build_rfq(m)
    assert not any(l.finish_tag == "WB-1" for l in m.vendor_rfq.line_items)
    assert "excluded" in _reason(m, "White oak base")


def test_with_no_directory_finishes_go_to_rep_to_assign_and_sundries_to_the_sundries_vendor():
    # A tenant starts with no vendors.yaml: nothing is routed to a real address, the
    # finish draft names its manufacturer, and the build-up's setting material lands on
    # the sundries draft for the estimator to assign.
    m = _model()
    m.products = [ProductRef(id="1", finish_tag="SPT-1", name="Porcelain tile",
                             manufacturer="Sample Tile Co")]
    takeoff_engine.run_takeoff(m)
    rfq_engine.build_rfq(m)
    sundries = _draft(m, "sundries")
    assert sundries["vendor_name"] == "Sundries vendor (assign)" and sundries["vendor_email"] == ""
    assert "House thinset" in sundries["body"]
    tile = _draft(m, "mfr:sample tile co")
    assert tile["vendor_name"] == "Sample Tile Co — rep to assign" and tile["vendor_email"] == ""
    assert "Porcelain tile" in tile["body"] and "Porcelain tile" not in sundries["body"]


def test_a_specd_setting_material_goes_to_the_rep_who_carries_its_manufacturer(directory):
    # A manufacturer with its own named rep is quoted by that rep AS SPECIFIED, even when
    # the product is a setting material — it does not ride the sundries draft as a
    # substitution ask. The build-up's own thinset row still goes to the sundries vendor,
    # so the two stand side by side for comparison.
    m = _model()
    m.products = [
        ProductRef(id="1", finish_tag="SPT-1", name="Porcelain tile", manufacturer="Sample Tile Co"),
        ProductRef(id="2", role="adhesive", name="3-in-1 Medium-Bed, Modified Dry-Set Mortar",
                   manufacturer="Acme Setting"),
    ]
    takeoff_engine.run_takeoff(m)
    rfq_engine.build_rfq(m)
    sundries = _draft(m, "sundries")
    assert sundries["vendor_email"] == "orders@sundries.example"
    assert sundries["body"].count("House thinset") == 1 and "Acme" not in sundries["body"]
    mortar = next(l for l in m.vendor_rfq.line_items if l.manufacturer == "Acme Setting")
    tile = next(l for l in m.vendor_rfq.line_items if l.finish_tag == "SPT-1")
    # one rep, one email: the tile line and the mortar line share a draft
    assert mortar.vendor_key == tile.vendor_key == "rep:robin@sampletile.example"
    body = _draft(m, mortar.vendor_key)["body"]
    assert "3-in-1 Medium-Bed" in body and "Porcelain tile" in body


def test_the_estimator_can_move_and_drop_a_line_and_it_survives_a_rebuild():
    m = _model()
    m.products = [
        ProductRef(id="1", finish_tag="SPT-1", name="Porcelain tile", manufacturer="Sample Tile Co"),
        ProductRef(id="2", finish_tag="TR-1", role="transition", name="Sloped aluminum transition",
                   manufacturer="Example Profiles"),
    ]
    takeoff_engine.run_takeoff(m)
    rfq_engine.build_rfq(m)
    tile = next(l for l in m.vendor_rfq.line_items if l.finish_tag == "SPT-1")
    trim = next(l for l in m.vendor_rfq.line_items if l.finish_tag == "TR-1")
    target = tile.vendor_key
    m.vendor_rfq.assignments = {trim.key: target, tile.key: "__drop__"}

    rfq_engine.build_rfq(m)   # a Rebuild re-derives, then re-applies the estimator's edits
    assert not any(l.finish_tag == "SPT-1" for l in m.vendor_rfq.line_items)
    assert "dropped by the estimator" in _reason(m, "Porcelain tile")
    moved = next(l for l in m.vendor_rfq.line_items if l.finish_tag == "TR-1")
    assert moved.vendor_key == target

    rfq_engine.build_rfq(m)   # …and again: the edits are the model's, not the build's
    assert not any(l.finish_tag == "SPT-1" for l in m.vendor_rfq.line_items)
    dropped = next(o for o in m.vendor_rfq.omitted if o.get("key") == tile.key)
    assert dropped["restore_vendor"] == target
    m.vendor_rfq.assignments.pop(dropped["key"])
    rfq_engine.build_rfq(m)
    assert any(l.key == tile.key and l.vendor_key == target for l in m.vendor_rfq.line_items)
    assert not any(o.get("key") == tile.key for o in m.vendor_rfq.omitted)


def test_an_unmapped_manufacturer_is_named_in_its_own_draft():
    # Two unmapped manufacturers used to render two drafts both called "Finish
    # manufacturer rep (assign)" — indistinguishable in a list you're about to send from.
    m = _model()
    m.products = [ProductRef(id="1", finish_tag="SPT-1", name="Porcelain tile",
                             manufacturer="Vondom Surfaces")]
    rfq_engine.build_rfq(m)
    assert _draft(m, "mfr:vondom surfaces")["vendor_name"] == "Vondom Surfaces — rep to assign"


def test_a_hand_written_body_and_recipient_replace_the_generated_ones():
    m = _model()
    m.products = [ProductRef(id="1", finish_tag="SPT-1", name="Porcelain tile",
                             manufacturer="Vondom Surfaces")]
    key = "mfr:vondom surfaces"
    rfq_engine.build_rfq(m)
    m.vendor_rfq.name_overrides = {key: "Dana at Vondom"}
    m.vendor_rfq.email_overrides = {key: "dana@example.com"}
    rfq_engine.build_rfq(m)
    d = _draft(m, key)
    assert d["vendor_name"] == "Dana at Vondom" and d["vendor_email"] == "dana@example.com"
    assert d["body"].startswith("Hello Dana at Vondom,")
    assert d["generated_name"] == "Vondom Surfaces — rep to assign"   # the fallback is kept

    m.vendor_rfq.body_overrides = {key: "Dana — one line, 4in ebony base."}
    rfq_engine.build_rfq(m)
    d = _draft(m, key)
    assert d["body"] == "Dana — one line, 4in ebony base." and d["edited"]
    assert d["generated_body"].startswith("Hello Dana at Vondom,")   # revert target survives


def test_the_directory_lists_each_account_rep_once_with_its_people(directory):
    # The RFQ tab reads this so nobody hunts through a mailbox for an address.
    d = rfq_engine.vendor_directory()
    assert d["sundries"] == {"name": "Sample Sundries Supply", "email": "orders@sundries.example"}
    by_email = {v["email"].lower(): v for v in d["vendors"]}
    assert set(by_email) == {"robin@sampletile.example", "jordan@examplecarpet.example"}
    # one rep is one entry however many manufacturers route to them, and nobody — the
    # rep included — is listed twice among the contacts
    robin = by_email["robin@sampletile.example"]
    assert set(robin["routes"]) == {"sample tile co", "acme setting"}
    emails = [c["email"].lower() for c in robin["contacts"]]
    assert emails == ["casey@sampletile.example"]
    # a manufacturer with no rep yet is reported, not silently dropped
    assert d["unassigned"] == ["example base"]


def test_an_empty_directory_is_the_assign_placeholders():
    d = rfq_engine.vendor_directory()
    assert d == {"sundries": {"name": "Sundries vendor (assign)", "email": ""},
                 "vendors": [], "unassigned": []}


def test_a_draft_carries_the_account_rep_and_the_spec_reps_to_pick_from(directory):
    m = WorksheetModel(project_id="p", project_name="Proj")
    m.scope_items = [ScopeItem(id="s1", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile,
                               measure=Measure(area_sf=900.0))]
    m.products = [ProductRef(id="p1", role="finish", finish_tag="CPT-1",
                             manufacturer="Example Carpet Mills", name="Carpet tile")]
    rfq_engine.build_rfq(m)
    d = next(x for x in m.vendor_rfq.drafts if x["kind"] == "finish")
    assert d["vendor_email"] == d["account_email"] == "jordan@examplecarpet.example"
    assert "taylor@examplecarpet.example" in {c["email"] for c in d["vendor_contacts"]}


def test_a_vendor_email_names_the_project_never_its_internal_id(tmp_path, monkeypatch):
    """Redesign v2 audit: RFQs read "Project: county-eoc-20a187". A model without its own name takes the project
    record's name, and with neither the email says "this project" — the internal id never reaches a vendor."""
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    rec = store.create_project("Fictional Library Annex", gc="Fictional Builders")
    def priced(pid):
        m = _model()
        m.project_id, m.project_name = pid, ""
        m.products = [ProductRef(id="1", finish_tag="SPT-1", name="Porcelain tile", manufacturer="Sample Tile Co")]
        takeoff_engine.run_takeoff(m)
        rfq_engine.build_rfq(m)
        return m
    m = priced(rec["id"])
    assert m.vendor_rfq.drafts
    for d in m.vendor_rfq.drafts:
        assert rec["id"] not in d["subject"] and rec["id"] not in d["body"]
        assert "Fictional Library Annex" in d["subject"] and "Project: Fictional Library Annex" in d["body"]
    m2 = priced("no-such-project-1a2b3c")
    assert m2.vendor_rfq.drafts
    assert all("no-such-project-1a2b3c" not in d["subject"] + d["body"] for d in m2.vendor_rfq.drafts)


def test_a_buildup_carpet_line_goes_in_sy_with_net_and_waste_to_its_library_supplier(monkeypatch):
    # Test 2026-11-21 ISSUE-04: a carpet build-up line (no product row) went out as "Carpet tile — 290.91 sf" to
    # "Manufacturer rep (assign)": square feet, waste folded in, and the library item's supplier ignored.
    monkeypatch.setattr(rfq_engine, "_library_suppliers", lambda: {rfq_engine._norm("Fictional carpet tile"): "Fictional Floor Supply"})
    monkeypatch.setattr(rfq_engine, "_supplier_vendor", lambda name: {"name": name, "email": "quotes@floorsupply.example"})
    m = WorksheetModel(project_id="p", project_name="Proj")
    m.scope_items = [ScopeItem(id="s1", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile, measure=Measure(area_sf=264.46))]
    m.scope_items[0].buildup = [{"item": "Fictional carpet tile", "role": "finish", "unit": "sf", "basis": "area_sf", "waste_pct": 0.10}]
    takeoff_engine.run_takeoff(m)
    rfq_engine.build_rfq(m)
    d = next(d for d in m.vendor_rfq.drafts if "Fictional Floor Supply" in d["body"])
    assert d.get("vendor_email", d.get("to", "quotes@floorsupply.example")) == "quotes@floorsupply.example"
    assert "SY" in d["body"] and " sf" not in d["body"].split("Fictional carpet tile", 1)[1].split("\n", 1)[0]
    assert "net: 29.38 SY" in d["body"] and "waste: 2.94 SY (10%)" in d["body"]


def test_a_conditions_main_material_for_another_trade_goes_to_that_trades_supplier_not_sundries(monkeypatch):
    # Retest 2026-11-21: gypsum board and wall paint (each the main line of its condition) went to the sundries vendor
    # as "consumables", because only flooring words counted as a finish.
    monkeypatch.setattr(rfq_engine, "_library_suppliers", lambda: {})
    m = WorksheetModel(project_id="p", project_name="Proj")
    si = ScopeItem(id="s1", finish_tag="GWB-1", measure=Measure(area_sf=1449.0, wall_sf=1449.0))
    si.trade = "drywall"
    si.buildup = [{"item": "Fictional 5/8 gypsum board", "role": "material", "unit": "sf", "basis": "wall_sf", "waste_pct": 0.10}]
    m.scope_items = [si]
    takeoff_engine.run_takeoff(m)
    rfq_engine.build_rfq(m)
    d = next(d for d in m.vendor_rfq.drafts if "Fictional 5/8 gypsum board" in d["body"])
    assert d["vendor_key"] == "trade:drywall" and "supplier (assign)" in d["body"].split("\n", 1)[0]
    assert "attic stock: 0 sf (none called for in the documents reviewed)" in d["body"]


def test_the_subject_names_the_trades_the_estimate_carries_not_the_companys(monkeypatch):
    # Trade round 2026-11-21: a roofing-only job's RFQ read "Division 9 flooring, Drywall & framing, Paint, Electrical,
    # Roofing" (the project has no packages, so it fell back to every company trade).
    import project_scope
    monkeypatch.setattr(project_scope, "trade_label", lambda pid: "Division 9 flooring, Drywall & framing, Paint, Electrical, Roofing")
    m = WorksheetModel(project_id="p", project_name="Proj")
    si = ScopeItem(id="r1", finish_tag="RF-FIELD", flooring_type=FlooringType.porcelain, measure=Measure(area_sf=100.0))
    si.trade = "roofing"
    si.buildup = [{"item": "Sample Roof Co - Standing seam metal roofing", "role": "finish", "unit": "sf", "basis": "area_sf", "waste_pct": 0.10}]
    m.scope_items = [si]
    takeoff_engine.run_takeoff(m)
    rfq_engine.build_rfq(m)
    assert m.vendor_rfq.drafts and all(d["subject"].endswith("— Roofing") for d in m.vendor_rfq.drafts)


def test_an_rfq_line_carries_net_waste_rounding_and_attic_stock_apart():
    """Review 2026-12-03: draft_rfqs wrote "net, no waste added" and a closing "No attic stock" sentence. Each part of the
    order quantity is its own field and its own line."""
    from modules.estimator_guide.model import VendorLineItem
    it = VendorLineItem(material="Plank", manufacturer="Fictional Floors", qty=1000.0, unit="sf", net_qty=900.0,
                        waste_pct=0.10, attic_qty=27.0)
    text = rfq_engine._line(it, True)
    assert (it.waste_qty, it.rounding_qty) == (90.0, 10.0)
    assert text.splitlines()[1:] == ["    net: 900 sf", "    waste: 90 sf (10%)", "    rounding: +10 sf to whole purchase units",
                                     "    attic stock: 27 sf on top of the order quantity (furnished to the owner per the "
                                     "maintenance material submittal)"]
    none = VendorLineItem(material="Board", qty=900.0, unit="sf", net_qty=900.0, waste_pct=0.0)
    assert "    waste: 0 sf (0%)" in rfq_engine._line(none, True) and "no waste added" not in rfq_engine._line(none, True)
    assert rfq_engine._line(none, False) == "- Board — 900 sf"
