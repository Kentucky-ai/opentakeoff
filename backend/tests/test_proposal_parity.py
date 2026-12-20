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
        "Sampleco Field Grey 12x24 tile: Lobby 101 and Corridor 102",
        "Demo Floors Oak Plank 7x48 luxury vinyl tile: Break Room 110",
        "Example Mills Quiet Grid Slate carpet: Office 104 and Office 105",
        "4in rubber cove base, black"]
    by = {c["tag"]: c for c in ctx["conditions"]}
    assert by["TL1"]["product"] == "Sampleco Field Grey 12x24" and by["TL1"]["name"] == ""     # never "TL1 / TL1"
    assert by["TL1"]["type"] == "tile" and by["LVT1"]["type"] == "luxury vinyl tile"          # from the tag's letters
    # the scope sentence names every kind, never just "base"
    assert ctx["scope_line"] == "tile, luxury vinyl tile, carpet, base"
    # with no inclusions of its own, the proposal includes each finish by product and rooms (R8: never the raw tag)
    assert ctx["inclusions"][0] == "Sampleco Field Grey 12x24 tile: Lobby 101 and Corridor 102"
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
    assert "PROPOSAL" in html and "Sampleco Field Grey 12x24 tile: Lobby 101 and Corridor 102" in html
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
    assert ctx["scope_by_tag"] == ["HM frame 3'-0 x 7'-0 fictional", "Fixed window W1 fictional"]
    assert {c["tag"]: c["type"] for c in ctx["conditions"]} == {"F1": "Doors & windows", "W1": "Glazing & storefront"}


def test_scope_lines_are_client_words_not_codes_and_print_once():
    """Live test #48 (fictional): the proposal's Inclusions read "LVT lvt", "GWB WALL-1" and "GWB drywall" — tags and
    codes, not what the work is. A schedule row whose only words are a type code is no product, an item named by a code
    is no name, and two conditions that read the same are included once."""
    m = WorksheetModel(project_id="client-words-proposal")
    m.finish_schedule = [FinishScheduleRow(id="fs-gwb", tag="GWB", description="WALL-1")]
    m.scope_items = [ScopeItem(id="lvt", finish_tag="LVT", flooring_type="lvt", measure=Measure(area_sf=500.0)),
                     ScopeItem(id="gwb", finish_tag="GWB", measure=Measure(wall_sf=900.0)),
                     ScopeItem(id="w1", finish_tag="WALL-1", trade="drywall", measure=Measure(perimeter_lf=90.0)),
                     ScopeItem(id="w2", finish_tag="WALL-1", trade="drywall", measure=Measure(perimeter_lf=40.0))]
    m.estimate_lines = [
        EstimateLine(id="a", item="LVT", role="finish", unit="sf", qty=500, finish_tag="LVT", scope_item_ref="lvt"),
        EstimateLine(id="b", item="Gypsum board 5/8 in type X", role="finish", unit="sf", qty=900, finish_tag="GWB", scope_item_ref="gwb"),
        EstimateLine(id="c", item="Wall framing, 3-5/8 in studs", role="finish", unit="lf", qty=90, finish_tag="WALL-1", scope_item_ref="w1"),
        EstimateLine(id="d", item="Wall framing, 3-5/8 in studs", role="finish", unit="lf", qty=40, finish_tag="WALL-1", scope_item_ref="w2")]
    m.finish_price_overrides = {"lvt": 4.0, "gypsum board 5/8 in type x": 1.0, "wall framing, 3-5/8 in studs": 1.1}
    ctx = px.build_context(m, {"name": "Fictional suites", "work_packages": []}, {}, pricing_mod.price_model(m, PRICING))
    assert ctx["inclusions"] == ["Luxury vinyl tile", "Gypsum board 5/8 in type X", "Wall framing, 3-5/8 in studs"]
    assert not any(x.endswith((" lvt", " WALL-1", " drywall")) for x in ctx["inclusions"])


def test_the_default_expiry_falls_after_the_bid_is_due_and_an_earlier_one_warns():
    """Live test #63 (fictional): the default expiry (today + 30 days) read Jan 13 on a bid due Jan 15, with no warning."""
    from datetime import date
    today = date(2026, 12, 14)
    assert px.proposal_expiration({"bid_due_date": "2027-01-15"}, 30, today) == ("2027-02-14", False)
    assert px.proposal_expiration({"bid_due_date": "2026-12-01"}, 30, today) == ("2027-01-13", False)   # due already past
    assert px.proposal_expiration({}, 30, today) == ("2027-01-13", False)
    assert px.proposal_expiration({"bid_due_date": "2027-01-15", "bid_expiration_date": "2027-01-13"}, 30, today) == ("2027-01-13", True)
    assert px.proposal_expiration({"bid_due_date": "2027-01-15", "bid_expiration_date": "2027-03-01"}, 30, today) == ("2027-03-01", False)
    ctx = _ctx(unassigned=False)
    assert not any(i["key"] == "expiration_before_due" for i in ctx["issues"])
    model = _model(unassigned=False)
    record = {**RECORD, "bid_due_date": "2099-01-15", "bid_expiration_date": "2099-01-13"}
    ctx = px.build_context(model, record, {}, pricing_mod.price_model(model, PRICING))
    hit = [i for i in ctx["issues"] if i["key"] == "expiration_before_due"]
    assert hit and hit[0]["severity"] == "warn" and "2099-01-15" in hit[0]["detail"]
    model = _model(unassigned=False)
    ctx = px.build_context(model, {**RECORD, "bid_due_date": "2099-01-15"}, {"proposal_valid_days": 30}, pricing_mod.price_model(model, PRICING))
    assert ctx["expiration"] == "2099-02-14"


def _op_ctx(settings=None, internal=False):
    model = _model(unassigned=False)
    model.overhead_pct, model.profit_pct = 10.0, 5.0
    priced = pricing_mod.price_model(model, PRICING)
    ctx = px.build_context(model, RECORD, settings or {}, priced)
    return {**ctx, "mode": "internal"} if internal else {**ctx, "mode": "client"}


def test_the_client_copy_rolls_overhead_and_profit_into_the_work_to_the_cent():
    """Live test #64 (fictional): the client PDF itemized Overhead and Profit as their own lines. The client copy now
    carries them inside the labor and materials rows and their lines; the bid total is the Estimate's, to the cent, and
    every printed row and line still adds up. The Internal draft (and a company that chose to) itemizes them."""
    ctx = _op_ctx()
    t = ctx["totals"]
    assert t.get("overhead") and t.get("profit")
    itemized = px.breakdown(t)
    rows = px.client_rows(ctx)
    names = [r["name"] for r in rows]
    assert "Overhead" not in names and "Profit" not in names
    assert round(sum(r["amount"] for r in rows), 2) == round(t["bid_total"], 2)
    assert round(sum(r["amount"] for r in itemized), 2) == round(t["bid_total"], 2)
    fields = px.template_fields(ctx)
    text = fields["cost_breakdown"].text
    assert "Overhead" not in text and "Profit" not in text
    assert px._money(t["bid_total"]) in text
    # each itemized section's lines add up to its (marked-up) row, line by line, with and without unit prices
    for unit_prices in (False, True):
        for s in px.itemized_sections(ctx, rows, unit_prices=unit_prices):
            printed, rounding = px._section_lines(s["lines"], s["delta"], unit_prices=unit_prices)
            row = next(r for r in rows if r["section"] == s["key"])
            assert round(sum(r["amount"] for r in printed if r["amount"] is not None) + rounding, 2) == row["amount"]
            assert abs(rounding) < 0.05 * max(len(printed), 1)    # the markups are in the unit prices, not the rounding line
    internal = px.template_fields(_op_ctx(internal=True))["cost_breakdown"].text
    assert "Overhead" in internal and "Profit" in internal
    chosen = px.template_fields(_op_ctx({"proposal_client_markups": "itemized"}))["cost_breakdown"].text
    assert "Overhead" in chosen and "Profit" in chosen


def test_a_condition_reads_as_its_finish_never_its_adhesive_a_review_note_or_its_tag():
    """R8 (fictional): the client proposal's Inclusions printed "LVT Adhesive — not named in reviewed condition evidence"
    — the adhesive line, the takeoff's review note and the tag. One bullet names the finish, with no note and no tag."""
    m = WorksheetModel(project_id="r8-main-item")
    m.scope_items = [ScopeItem(id="lvt", finish_tag="VF2-WALL", flooring_type="lvt", measure=Measure(area_sf=400.0))]
    m.estimate_lines = [
        EstimateLine(id="adh", item="Adhesive — not named in reviewed condition evidence", role="adhesive", unit="gal",
                     qty=4, finish_tag="VF2-WALL", scope_item_ref="lvt"),
        EstimateLine(id="fin", item="Sampleco Harbor plank 7x48 — not named in reviewed condition evidence", role="finish",
                     unit="sf", qty=420, finish_tag="VF2-WALL", scope_item_ref="lvt"),
        EstimateLine(id="lab", item="LVT install", role="labor", unit="sf", qty=420, finish_tag="VF2-WALL", scope_item_ref="lvt")]
    m.finish_price_overrides = {"sampleco harbor plank 7x48 — not named in reviewed condition evidence": 4.0,
                                "adhesive — not named in reviewed condition evidence": 30.0}
    m.labor_rate_overrides = {"lvt install": 2.0}
    ctx = px.build_context(m, {"name": "Fictional suite", "work_packages": []}, {}, pricing_mod.price_model(m, PRICING))
    assert ctx["inclusions"] == ["Sampleco Harbor plank 7x48"]
    assert ctx["scope_by_tag"] == ["Sampleco Harbor plank 7x48"]
    # a list saved by Fill from the scope before the fix prints without its note
    m.inclusions = ["LVT Adhesive — not named in reviewed condition evidence"]
    ctx = px.build_context(m, {"name": "Fictional suite", "work_packages": []}, {}, pricing_mod.price_model(m, PRICING))
    assert ctx["inclusions"] == ["LVT Adhesive"]
    assert "reviewed condition evidence" not in px.render_html(ctx)


def test_an_unpriced_condition_is_named_by_its_main_item_and_a_group_name_never_prints():
    """Tester 2026-12-15 (fictional doors): Fill from the scope printed "General" and "Doors" as inclusions for unpriced
    conditions — the work package's name, not the work. An unpriced condition is named by its main item like a priced
    one (its estimate line, else its build-up); one nothing names is left out, and the pre-flight says why."""
    from modules.estimator_guide.model import BuildupComponent
    m = WorksheetModel(project_id="unpriced-scope-proposal")
    m.scope_items = [
        ScopeItem(id="g1", finish_tag="GEN-1", trade="general", measure=Measure(count=1)),
        ScopeItem(id="d1", finish_tag="D-101", trade="doors", measure=Measure(count=3), buildup=[
            BuildupComponent(item="Door install", role="labor", unit="ea"),
            BuildupComponent(item="Hollow metal door 3070 18ga", role="material", unit="ea")]),
        ScopeItem(id="d2", finish_tag="D-102", trade="doors", measure=Measure(count=2)),
        ScopeItem(id="d4", finish_tag="D-104", trade="doors", measure=Measure(count=1))]
    m.estimate_lines = [
        EstimateLine(id="d2-m", item="Wood door 3070 solid core", role="finish", unit="ea", qty=2, finish_tag="D-102", scope_item_ref="d2"),
        EstimateLine(id="d4-m", item="Aluminum storefront door", role="finish", unit="ea", qty=1, finish_tag="D-104", scope_item_ref="d4")]
    m.finish_price_overrides = {"aluminum storefront door": 1500.0}     # D-104 priced; the rest unpriced
    record = {"name": "Fictional openings", "work_packages": [
        {"id": "general", "trade": "general", "label": "General"}, {"id": "doors", "trade": "doors", "label": "Doors"}]}
    priced = pricing_mod.price_model(m, PRICING)
    ctx = px.build_context(m, record, {}, priced)
    texts = {c["tag"]: c["scope_text"] for c in ctx["conditions"]}
    assert texts == {"GEN-1": "", "D-101": "Hollow metal door 3070 18ga", "D-102": "Wood door 3070 solid core",
                     "D-104": "Aluminum storefront door"}
    assert not any(x.split(" — ")[0] in ("General", "Doors") for x in ctx["scope_by_tag"] + ctx["inclusions"])
    assert "General" not in ctx["scope_by_tag"] and ctx["inclusions"] == ["Aluminum storefront door"]
    issue = next(i for i in ctx["issues"] if i["key"] == "unnamed_scope")
    assert issue["severity"] == "warn" and issue["items"] == ["GEN-1"] and "left out of the proposal's scope" in issue["detail"]
    # the money is untouched: the proposal still totals the estimate to the cent
    assert ctx["totals"]["bid_total"] == priced["totals"]["bid_total"]
    assert round(sum(r["amount"] for r in px.client_rows(ctx)), 2) == round(ctx["totals"]["bid_total"], 2)
