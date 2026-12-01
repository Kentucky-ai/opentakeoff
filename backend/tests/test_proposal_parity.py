"""Proposals come out like the estimator's own (proposal parity, 2026-11-05).

Breaks found on a real flooring bid: the scope printed bare codes ("TL1 / LVT1 / CPT1 / UNASSIGNED FLOOR / RB1 — base"),
Materials & Quantities printed "TL1 / TL1" with no product, "UNASSIGNED FLOOR 323 SF" went to the GC, the scope line
read "Division 9 flooring — base." and only one letterhead format existed. Fictional data only.
"""
import pricing as pricing_mod
import proposal_export as px
from modules.estimator_guide.model import (EstimateLine, FinishScheduleRow, Measure, MeasureBucket, ProductRef, Room,
                                           ScopeItem, WorksheetModel)
from test_proposal_reconciliation import PRICING

RECORD = {"name": "Maple Street Clinic (fictional)", "gc": "Example Builders GC",
          "work_packages": [{"id": "flooring", "trade": "flooring", "label": "Flooring"}]}


def _model(unassigned=True):
    m = WorksheetModel(project_id="parity-proposal")
    m.finish_schedule = [
        FinishScheduleRow(id="FS-TL1", tag="TL1", type="tile", manufacturer="Sampleco", product="Field Grey",
                          size="12x24", location="Lobby, corridors"),
        FinishScheduleRow(id="FS-CPT1", tag="CPT1", type="carpet", manufacturer="Example Mills", product="Quiet Grid",
                          color="Slate"),
        FinishScheduleRow(id="FS-RB1", tag="RB1", type="base", description="4in rubber cove base, black"),
    ]
    m.rooms = [Room(id="r1", name="Office", number="104"), Room(id="r2", name="Office", number="105")]
    m.products = [ProductRef(id="p-lvt", finish_tag="LVT1", manufacturer="Demo Floors", name="Oak Plank 7x48")]
    m.scope_items = [
        ScopeItem(id="tl1", finish_tag="TL1", measure=Measure(area_sf=640.0),
                  measure_by=[MeasureBucket(room="Lobby 101", area_sf=400.0), MeasureBucket(room="Corridor 102", area_sf=240.0)]),
        ScopeItem(id="lvt1", finish_tag="LVT1", product_ref="p-lvt", measure=Measure(area_sf=300.0),
                  measure_by=[MeasureBucket(room="Break Room 110", area_sf=300.0)]),
        ScopeItem(id="cpt1", finish_tag="CPT1", room_ids=["r1", "r2"], measure=Measure(area_sf=420.0)),
        ScopeItem(id="rb1", finish_tag="RB1", flooring_type="base", measure=Measure(perimeter_lf=210.0)),
    ]
    if unassigned:
        m.scope_items.append(ScopeItem(id="un", finish_tag="UNASSIGNED FLOOR", measure=Measure(area_sf=323.0)))
    lines = []
    for si, unit, qty in (("tl1", "sf", 640.0), ("lvt1", "sf", 300.0), ("cpt1", "sf", 420.0), ("rb1", "lf", 210.0),
                          ("un", "sf", 323.0)):
        if si == "un" and not unassigned:
            continue
        tag = next(x.finish_tag for x in m.scope_items if x.id == si)
        # the finish line named only by its tag: what printed as "TL1 / TL1"
        lines += [EstimateLine(id=f"{si}-m", item=tag, role="finish", unit=unit, qty=qty, finish_tag=tag, scope_item_ref=si),
                  EstimateLine(id=f"{si}-l", item=f"{tag} install", role="labor", unit=unit, qty=qty, finish_tag=tag,
                               scope_item_ref=si)]
    m.estimate_lines = lines
    m.finish_price_overrides = {t.lower(): 3.0 for t in ("TL1", "LVT1", "CPT1", "RB1", "UNASSIGNED FLOOR")}
    m.labor_rate_overrides = {f"{t.lower()} install": 2.0 for t in ("TL1", "LVT1", "CPT1", "RB1", "UNASSIGNED FLOOR")}
    m.labor_margin_pct, m.material_margin_pct, m.tax_rate_pct = 30.0, 30.0, 6.0
    return m


def _ctx(settings=None, **kw):
    model = _model(**kw)
    priced = pricing_mod.price_model(model, PRICING)
    return px.build_context(model, RECORD, settings or {}, priced)


def test_each_finish_prints_by_tag_product_and_rooms():
    ctx = _ctx(unassigned=False)
    assert ctx["scope_by_tag"] == [
        "TL1 Sampleco Field Grey 12x24 tile: Lobby 101 and Corridor 102",
        "LVT1 Demo Floors Oak Plank 7x48 luxury vinyl tile: Break Room 110",
        "CPT1 Example Mills Quiet Grid Slate carpet: Office 104 and Office 105",
        "RB1 4in rubber cove base, black"]
    by = {c["tag"]: c for c in ctx["conditions"]}
    assert by["TL1"]["product"] == "Sampleco Field Grey 12x24" and by["TL1"]["name"] == ""     # never "TL1 / TL1"
    assert by["TL1"]["type"] == "tile" and by["LVT1"]["type"] == "luxury vinyl tile"          # from the tag's letters
    # the scope sentence names every kind, never just "base"
    assert ctx["scope_line"] == "tile, luxury vinyl tile, carpet, base"
    # with no inclusions of its own, the proposal includes each finish by tag, product and rooms
    assert ctx["inclusions"][0] == "TL1 Sampleco Field Grey 12x24 tile: Lobby 101 and Corridor 102"
    html = px.render_html(ctx)
    assert "Sampleco Field Grey 12x24" in html and ">TL1<div" not in html.replace(" ", "")   # no tag-only name row


def test_unassigned_quantities_block_the_client_copy_and_never_print():
    ctx = _ctx()
    blocking = {i["key"]: i for i in ctx["issues"] if i["severity"] == "block"}
    assert "unassigned_quantities" in blocking and "323 SF" in blocking["unassigned_quantities"]["detail"]
    assert ctx["mode"] == "internal"                                        # the INTERNAL DRAFT watermark stays
    assert all(c["tag"] != "UNASSIGNED FLOOR" for c in ctx["conditions"])
    assert not any("UNASSIGNED" in x for x in ctx["scope_by_tag"] + ctx["inclusions"])
    fields = px.template_fields(ctx)
    assert "UNASSIGNED" not in fields["materials_table"].html and "UNASSIGNED" not in fields["scope_by_tag"].html
    # an estimator's inclusion line copied from the scope before the fix is dropped too
    model = _model()
    model.inclusions = ["TL1 — tile", "UNASSIGNED FLOOR — floor"]
    ctx = px.build_context(model, RECORD, {}, pricing_mod.price_model(model, PRICING))
    assert ctx["inclusions"] == ["TL1 — tile"]


def test_the_tax_line_states_its_rate_and_a_rate_unlike_the_companys_is_flagged():
    ctx = _ctx(settings={"default_tax_rate_pct": 6.0}, unassigned=False)
    labels = [r["label"] for r in px.breakdown(ctx["totals"])]
    assert "Sales tax (6% of materials)" in labels
    assert not any(i["key"] == "tax_rate" for i in ctx["issues"])
    ctx = _ctx(settings={"default_tax_rate_pct": 7.0}, unassigned=False)
    flag = next(i for i in ctx["issues"] if i["key"] == "tax_rate")
    assert flag["severity"] == "warn" and "6%" in flag["detail"] and "7%" in flag["detail"]


def test_a_tax_on_material_cost_says_so_instead_of_a_percent_of_the_printed_materials():
    rows = [px._row("Materials", 1000.0, "material"),
            px._row("Kentucky sales tax", 42.0, pct=6.0, check="cats", base=700.0, cats=("material",), step="tax")]
    rows[1]["basis"] = "cost"
    assert [r["label"] for r in px._labelled(rows)] == ["Materials", "Kentucky sales tax (6% on material cost)"]


def test_the_letterhead_proposal_is_a_selectable_builtin_beside_the_submittal_form(tmp_path, monkeypatch):
    import company_library as lib
    monkeypatch.setattr(lib, "root", lambda: tmp_path)
    rows = lib.list_templates("proposal")
    assert [r["id"] for r in rows[:2]] == [lib.BUILTIN, lib.LETTERHEAD] and all(r["builtin"] for r in rows[:2])
    lib.set_default("proposal", lib.LETTERHEAD)
    tpl = lib.resolve_template("proposal", None)
    assert tpl["id"] == lib.LETTERHEAD and tpl["doc_title"] == "Proposal"
    ctx = _ctx(unassigned=False)
    model_excl = ["Moisture mitigation", "Clarification: Base carried at 4 in. per the finish schedule"]
    ctx = {**ctx, "exclusions": model_excl}
    html = px.render_html(ctx, tpl)
    order = [html.index(h) for h in ("<h2>Base Bid</h2>", "<h2>Scope</h2>", "<h2>Exclusions</h2>", "<h2>Clarifications</h2>")]
    assert order == sorted(order)
    assert "PROPOSAL" in html and "TL1 Sampleco Field Grey 12x24 tile: Lobby 101 and Corridor 102" in html
    exclusions = html.split("<h2>Exclusions</h2>")[1].split("<h2>")[0]
    assert "Moisture mitigation" in exclusions and "Clarification" not in exclusions
    assert "Base carried at 4 in." in html.split("<h2>Clarifications</h2>")[1]
    import library_render
    assert not library_render.unknown_fields(library_render.LETTERHEAD_PROPOSAL, "proposal")


def test_a_trade_condition_scope_line_names_what_it_is_not_its_trade():
    """Doors trade check 2026-11-21 (fictional openings): the client proposal's scope list read "F1 Doors & windows",
    "HW-04 Doors & windows", "W1 Glazing" — every line the trade word, none what the condition is — while the table under
    it printed the same trade as "Glazing" and the sentence above as "Glazing & storefront"."""
    m = WorksheetModel(project_id="trade-scope-proposal")
    m.scope_items = [ScopeItem(id="f1", finish_tag="F1", trade="doors_windows", measure=Measure(count=2)),
                     ScopeItem(id="w1", finish_tag="W1", trade="glazing", measure=Measure(area_sf=244.6))]
    m.estimate_lines = [
        EstimateLine(id="f1-m", item="HM frame 3'-0 x 7'-0 fictional", role="finish", unit="ea", qty=2, finish_tag="F1", scope_item_ref="f1"),
        EstimateLine(id="w1-m", item="Fixed window W1 fictional", role="finish", unit="sf", qty=244.6, finish_tag="W1", scope_item_ref="w1")]
    m.finish_price_overrides = {"f1": 300.0, "w1": 100.0}
    record = {"name": "Fictional openings", "gc": "Example GC", "work_packages": [
        {"id": "doors_windows", "trade": "doors_windows", "label": "Doors & windows"},
        {"id": "glazing", "trade": "glazing", "label": "Glazing & storefront"}]}
    ctx = px.build_context(m, record, {}, pricing_mod.price_model(m, PRICING))
    assert ctx["scope_by_tag"] == ["F1 HM frame 3'-0 x 7'-0 fictional", "W1 Fixed window W1 fictional"]
    assert {c["tag"]: c["type"] for c in ctx["conditions"]} == {"F1": "Doors & windows", "W1": "Glazing & storefront"}
