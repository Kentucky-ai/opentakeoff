"""Estimate workbench (UI rewrite workstream B, 2026-10-30): counted items reach the price, lines say why they carry
their item and price, labor is never guessed against the condition's own product, and the grid's own edits —
quantity override, description, reviewed mark — are keyed so a re-run of the takeoff keeps them."""
import json

import pytest
from fastapi.testclient import TestClient

import costbook
import estimate_diff
import estimate_matching
import estimate_summary
import main
import pricing
import store
from modules.estimator_guide import doc_conditions as D
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import BuildupComponent, EstimateLine, Measure, ScopeItem, SpecLine, WorksheetModel

FLAT = {"source": "fictional", "items": {}}


def bare(**kw):
    return WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0,
                          freight_rate_pct=0, **kw)


def test_a_count_with_no_build_up_is_a_priceable_each_line():
    m = bare(scope_items=[ScopeItem(id="ft", trade="general", finish_tag="FT-1 floor transition strip",
                                    measure=Measure(count=4))])
    takeoff.run_takeoff(m)
    [line] = m.estimate_lines
    assert (line.qty, line.unit, line.needs_qty, line.recipe) == (4.0, "ea", False, "_count")
    priced = pricing.price_model(m, FLAT)["lines"][0]
    assert priced["qty"] == 4.0 and priced["unit_price"] is None and priced["extended"] is None
    assert "type a price" in priced["match_reason"]
    m.finish_price_overrides = {pricing._norm("FT-1 floor transition strip"): 12.5}
    assert pricing.price_model(m, FLAT)["lines"][0]["extended"] == 50.0


def test_a_measured_condition_with_no_build_up_keeps_its_quantity_and_needs_a_price():
    # owner decision 2026-11-21 (electrical trade check): 214.5 LF of trench on the canvas read "Needs quantity"
    m = bare(scope_items=[ScopeItem(id="t", trade="electrical", finish_tag="E-TRENCH", measure=Measure(perimeter_lf=214.5, source="canvas")),
                          ScopeItem(id="p", trade="paint", finish_tag="P-1", measure=Measure(area_sf=100, source="manual")),
                          ScopeItem(id="x", trade="paint", finish_tag="P-2", measure=Measure(area_sf=90))])   # parsed
    takeoff.run_takeoff(m)
    trench, paint, parsed = m.estimate_lines
    assert parsed.recipe == "_needs_takeoff" and parsed.qty is None
    assert (trench.qty, trench.unit, trench.needs_qty, trench.recipe) == (214.5, "lf", False, "_measured")
    assert (paint.qty, paint.unit) == (100.0, "sf")
    priced = pricing.price_model(m, FLAT)["lines"][0]
    assert priced["qty"] == 214.5 and priced["unit_price"] is None and priced["extended"] is None
    m.finish_price_overrides = {pricing._norm("E-TRENCH"): 9.25}
    assert pricing.price_model(m, FLAT)["lines"][0]["extended"] == 1984.13


def test_a_room_measured_two_ways_with_no_build_up_still_waits_for_its_takeoff():
    m = bare(scope_items=[ScopeItem(id="p", trade="paint", finish_tag="P-1", measure=Measure(area_sf=100, perimeter_lf=40, source="canvas"))])
    takeoff.run_takeoff(m)
    assert m.estimate_lines[0].recipe == "_needs_takeoff" and m.estimate_lines[0].qty is None


def test_a_trade_area_with_only_its_outline_lf_keeps_its_area():
    # review 2026-12-03: LVT-1, 8,077.7 SF booked to General, read "needs quantity": the commit adds a trade area's outline
    # LF (for wall angle), which made it two measures
    m = bare(scope_items=[ScopeItem(id="l", trade="general", finish_tag="LVT-1",
                                    measure=Measure(area_sf=8077.7, perimeter_lf=612.4, outline_lf=612.4, source="canvas"))])
    takeoff.run_takeoff(m)
    [line] = m.estimate_lines
    assert (line.qty, line.unit, line.basis, line.recipe) == (8077.7, "sf", "area_sf", "_measured")


@pytest.mark.parametrize("measure, want", [(dict(area_sf=403.84), (403.84, "sf", "area_sf")),
                                            (dict(perimeter_lf=86.5), (86.5, "lf", "perimeter_lf"))])
def test_a_traced_custom_area_or_run_carries_its_measured_quantity(measure, want):
    # decision b (flooring trade check 2026-11-21): FP-1, 403.84 SF traced on the canvas with no build-up, reached the
    # estimate as "Needs quantity" with no unit
    m = bare(scope_items=[ScopeItem(id="fp", trade="", finish_tag="FP-1", measure=Measure(source="canvas", **measure))])
    m.recipe_pricing = "retired"        # every project since 2026-09-27
    takeoff.run_takeoff(m)
    [line] = m.estimate_lines
    assert (line.qty, line.unit, line.basis, line.needs_qty, line.recipe) == (*want, False, "_measured")
    m.finish_price_overrides = {pricing._norm("FP-1"): 2.0}
    assert pricing.price_model(m, FLAT)["lines"][0]["extended"] == pytest.approx(want[0] * 2.0)


def test_a_traced_item_with_nothing_measured_still_needs_its_takeoff():
    m = bare(scope_items=[ScopeItem(id="fp", trade="", finish_tag="FP-1", measure=Measure(source="canvas"))])
    m.recipe_pricing = "retired"
    takeoff.run_takeoff(m)
    assert m.estimate_lines[0].recipe == "_needs_takeoff" and m.estimate_lines[0].needs_qty


def test_an_area_with_no_build_up_still_waits_for_its_takeoff():
    m = bare(scope_items=[ScopeItem(id="p", trade="paint", finish_tag="P-1", measure=Measure(area_sf=100))])
    takeoff.run_takeoff(m)
    assert m.estimate_lines[0].recipe == "_needs_takeoff" and m.estimate_lines[0].qty is None


def test_a_general_condition_takes_the_package_it_is_booked_to(tmp_path, monkeypatch):
    import package_cost_policy
    scope = ScopeItem(id="ft", trade="general", work_package_id="flooring", finish_tag="W2", measure=Measure(count=7))
    line = EstimateLine(id="EL-1", scope_item_ref="ft", item="W2", role="finish", unit="ea", qty=7)
    packages = {"flooring": {"id": "flooring", "trade": "flooring", "scope_ownership": "contractor"}}
    policy = package_cost_policy.for_line(line, {"ft": scope}, packages, "material")
    assert not policy["responsibility_pending"] and policy["scope_ownership"] == "contractor"
    paint = scope.model_copy(update={"trade": "paint"})
    assert package_cost_policy.for_line(line, {"ft": paint}, packages, "material")["responsibility_pending"]


def test_a_trade_assembly_labor_item_says_it_was_chosen_on_the_build_up(monkeypatch):
    """Trade check 2026-10-30: an electrician's assembly (device + its labor item) priced the labor row "matched by name
    · the company's general install labor; the condition's type is not set" — flooring words on a receptacle whose
    labor item the build-up names."""
    book = {"items": {"dev": {"id": "dev", "name": "Fictional receptacle", "category": "material", "unit": "ea", "unit_cost": 4.1},
                      "lab": {"id": "lab", "name": "Fictional receptacle labor", "category": "labor", "unit": "ea", "unit_cost": 31.5}},
            "equipment": {}, "labor_classes": {}, "crews": {}, "productivity": {}, "cost_codes": {}, "taxes": {}}
    monkeypatch.setattr(costbook, "for_project", lambda *a, **k: book)
    m = bare(scope_items=[ScopeItem(id="r", trade="electrical", finish_tag="Receptacle", measure=Measure(count=5), buildup=[
        BuildupComponent(item="Fictional receptacle", role="finish", unit="ea", basis="count", cost_item_ref="dev"),
        BuildupComponent(item="Fictional receptacle labor", role="labor", unit="ea", basis="count", cost_item_ref="lab")])])
    takeoff.run_takeoff(m)
    lines = {ln["role"]: ln for ln in pricing.price_model(m, FLAT)["lines"]}
    assert lines["labor"]["extended"] == 157.5 and lines["finish"]["extended"] == 20.5
    assert lines["labor"]["match_reason"] == "Company cost item “Fictional receptacle labor”, chosen on the build-up"
    assert "item_reason" not in lines["labor"]


def test_a_linear_trade_wall_with_a_height_gives_its_wall_area():
    """Trade check 2026-10-30: a CMU wall drawn as a 100 LF run at H 12' with a wall-SF assembly read "needs a wall area
    measure". Its wall area is the run × the stated height; no height still needs the measure, and a flooring scope (no
    trade) is untouched."""
    rows = [BuildupComponent(item="Fictional CMU", role="finish", unit="sf", basis="wall_sf"),
            BuildupComponent(item="Fictional CMU labor", role="labor", unit="sf", basis="wall_sf")]
    m = bare(scope_items=[ScopeItem(id="w", trade="masonry", finish_tag="CMU-1", buildup=rows,
                                    measure=Measure(perimeter_lf=100, params={"height_ft": 12}))])
    takeoff.run_takeoff(m)
    assert [(ln.qty, ln.needs_qty) for ln in m.estimate_lines] == [(1200.0, False), (1200.0, False)]
    m = bare(scope_items=[ScopeItem(id="w", trade="masonry", finish_tag="CMU-1", buildup=rows, measure=Measure(perimeter_lf=100))])
    takeoff.run_takeoff(m)
    assert all(ln.qty is None and ln.needs_qty for ln in m.estimate_lines)
    m = bare(scope_items=[ScopeItem(id="w", finish_tag="WB-1", buildup=rows, measure=Measure(perimeter_lf=100, params={"height_ft": 12}))])
    takeoff.run_takeoff(m)
    assert all(ln.qty is None for ln in m.estimate_lines)


@pytest.mark.parametrize("trade", ["electrical", "plumbing", "bollards"])
def test_the_general_package_owns_any_trade_booked_to_it(trade):
    """Plumbing and electrical ride with General, and a trade with no package of its own is booked to it: its counts
    price under General's responsibility instead of "Who supplies this is not set" at $0 (trade check 2026-10-30)."""
    import package_cost_policy
    scope = ScopeItem(id="r", trade=trade, work_package_id="general", finish_tag="Duplex receptacle", measure=Measure(count=5))
    line = EstimateLine(id="EL-1", scope_item_ref="r", item="Duplex receptacle", role="finish", unit="ea", qty=5)
    packages = {"general": {"id": "general", "trade": "general", "scope_ownership": "contractor"},
                "flooring": {"id": "flooring", "trade": "flooring", "scope_ownership": "contractor"}}
    policy = package_cost_policy.for_line(line, {"r": scope}, packages, "material")
    assert not policy["responsibility_pending"] and policy["scope_ownership"] == "contractor"
    # booked to another trade's package: General owns it (package_cost_policy, trade check 1) ...
    on_flooring = scope.model_copy(update={"work_package_id": "flooring"})
    assert not package_cost_policy.for_line(line, {"r": on_flooring}, packages, "material")["responsibility_pending"]
    # ... and with no package that serves it, it stays a question — a missing package is never guessed
    assert package_cost_policy.for_line(line, {"r": on_flooring}, {"flooring": packages["flooring"]}, "material")["responsibility_pending"]


@pytest.mark.parametrize("labor, product, conflict", [
    ("Rubber Tile Labor", "TARKETT - LVT iD LATITUDE STONE & CONCRETE", True),
    ("Vinyl Base Labor", "RB-1 rubber base", True),
    ("Rubber Tile Labor", "ARMSTRONG - STATIC CONTROL FLOORING EXCELON SDT", True),
    ("Vinyl Base Labor", "TARKETT - JOHNSONITE TRADITIONAL VINYL", False),
    ("Vinyl Base Labor", "Luxury vinyl LVT plank", False),
    ("Rubber Tile Labor", "ROPPE - RENEW FIESTA", False),   # the product names no family: nothing to contradict
    ("Install labor", "TARKETT LVT", False),
])
def test_labor_is_checked_against_the_condition_product(labor, product, conflict):
    assert bool(estimate_matching.labor_conflict(labor, [product])) is conflict


def _floor(flooring_type, labor, product, tag="RF-1"):
    return bare(scope_items=[ScopeItem(id="s", finish_tag=tag, flooring_type=flooring_type, measure=Measure(area_sf=100),
                                       buildup=[BuildupComponent(item=labor, role="labor", unit="sf"),
                                                BuildupComponent(item=product, role="finish", unit="sf")])])


def test_priced_lines_say_why_and_flag_a_contradicted_labor_item():
    m = _floor("rubber", "Rubber Tile Labor", "TARKETT - LVT iD LATITUDE")
    m.labor_rate_overrides = {"rubber tile labor": 2.0}
    takeoff.run_takeoff(m)
    lines = {ln["role"]: ln for ln in pricing.price_model(m, FLAT)["lines"]}
    assert lines["labor"]["match_reason"] == "Your price for “Rubber Tile Labor”"
    assert "LVT" in lines["labor"]["match_issue"]
    assert lines["labor"]["extended"] == 200.0          # flagged, never silently repriced
    assert "No price source" in lines["finish"]["match_reason"]


def test_an_unset_type_never_guesses_the_install_labor():
    # a floor whose type is not set (a tag of its own: floor held under UNASSIGNED FLOOR is in no total at all, item 33)
    m = _floor("unknown", "Install labor", "Floor finish", tag="F-9")
    takeoff.run_takeoff(m)
    labor = next(ln for ln in pricing.price_model(m, {"source": "stub", "stub": True, "flat": 1.0, "items": {}})["lines"]
                 if ln["role"] == "labor")
    assert labor["matched_by"] == "choose_item" and labor["extended"] is None
    assert "type is not set" in labor["match_reason"]
    m.labor_rate_overrides = {"install labor": 1.5}    # the estimator's own rate is a choice, not a guess
    labor = next(ln for ln in pricing.price_model(m, FLAT)["lines"] if ln["role"] == "labor")
    assert labor["matched_by"] == "override" and labor["extended"] == 150.0
    held = _floor("unknown", "Install labor", "UNASSIGNED FLOOR", tag="UNASSIGNED FLOOR")
    held.labor_rate_overrides = {"install labor": 1.5}
    takeoff.run_takeoff(held)
    labor = next(ln for ln in pricing.price_model(held, FLAT)["lines"] if ln["role"] == "labor")
    assert labor["matched_by"] == "unassigned" and labor["extended"] is None    # held until it has a finish


def test_a_labor_row_contradicted_by_its_own_legend_is_left_to_choose():
    import doc_conditions_api
    built = {"rows": [{"role": "labor", "src": "labor", "item": "Rubber Tile Labor"},
                      {"role": "finish", "src": "document", "item": "TARKETT - LVT iD LATITUDE",
                       "source": {"kind": "schedule", "text": "RF-1 · TARKETT · LVT iD LATITUDE"}}]}
    doc_conditions_api._check_labor_against_product(built, "finish")
    assert built["rows"][0]["item"] == estimate_matching.CHOOSE_LABOR and "LVT" in built["rows"][0]["note"]


def test_another_codes_legend_entry_never_rides_this_condition():
    model = WorksheetModel(project_id="p1", spec_lines=[
        SpecLine(id="a", section="A631 legend · RF-2", text="RF-2 UNDERLAYMENT: Armstrong S-194", requirement_type="material"),
        SpecLine(id="b", section="A631 legend · RF-1", text="RF-1 ADHESIVE: Tarkett 901", requirement_type="material"),
        SpecLine(id="c", section="09 65 19 Resilient tile", text="Adhesive: Fictional 100", requirement_type="material")])
    items = D.gather(model, "RF-1", "lvt")["items"]
    texts = {i["source"]["text"] for i in items}
    assert not any("Armstrong" in t for t in texts)
    assert any("Tarkett 901" in t for t in texts) and any("Fictional 100" in t for t in texts)


def test_quantity_override_description_and_review_survive_a_takeoff_rerun():
    from estimating_edits import apply, validate
    m = _floor("lvt", "Luxury Vinyl Tile Labor", "Fictional LVT", tag="LVT-1")
    m.finish_price_overrides = {"fictional lvt": 3.0}
    takeoff.run_takeoff(m)
    finish = next(ln for ln in pricing.price_model(m, FLAT)["lines"] if ln["role"] == "finish")
    key = finish["line_key"]
    validate("line_override", key, {"qty": 120, "description": "LVT plank, corridors"}, m)
    apply(m, "line_override", key, {"qty": 120, "description": "LVT plank, corridors"})
    apply(m, "line_review", None, {"keys": {key: "stale"}, "by": "Dana", "at": "2026-10-30T12:00:00+00:00"})
    takeoff.run_takeoff(m)                       # new sequential ids, same keys
    finish = next(ln for ln in pricing.price_model(m, FLAT)["lines"] if ln["role"] == "finish")
    assert finish["qty"] == 120 and finish["takeoff_qty"] == 100 and finish["qty_override"] is True
    assert finish["extended"] == 360.0 and finish["description"] == "LVT plank, corridors"
    assert finish["review"] == {"by": "Dana", "at": "2026-10-30T12:00:00+00:00", "current": False}
    apply(m, "line_review", None, {"keys": {key: finish["review_sig"]}, "by": "Dana", "at": "x"})
    finish = next(ln for ln in pricing.price_model(m, FLAT)["lines"] if ln["role"] == "finish")
    assert finish["review"]["current"] is True
    apply(m, "line_override", key, {"qty": None})
    finish = next(ln for ln in pricing.price_model(m, FLAT)["lines"] if ln["role"] == "finish")
    assert finish["qty"] == 100 and "qty_override" not in finish
    assert finish["review"]["current"] is False  # the line moved since it was reviewed


def test_a_labor_item_chosen_for_one_line_prices_it_and_settles_the_warning(monkeypatch):
    m = _floor("base", "Vinyl Base Labor", "RB-1 rubber base", tag="RB-1 rubber base")
    m.scope_items[0].measure = Measure(perimeter_lf=60)
    m.scope_items[0].buildup[0].basis = "perimeter_lf"
    m.scope_items[0].buildup[0].unit = "lf"
    m.labor_rate_overrides = {"vinyl base labor": 1.5}
    takeoff.run_takeoff(m)
    labor = next(ln for ln in m.estimate_lines if ln.role == "labor")
    book = {"items": {}, "equipment": {}, "labor_classes": {"c": {"id": "c", "base_wage": 30, "burden_pct": 0, "fringe": 0, "overtime_multiplier": 1}},
            "crews": {"crew": {"id": "crew", "members": [{"labor_class_id": "c", "count": 1}], "equipment": []}},
            "productivity": {"p": {"id": "p", "name": "Rubber base install", "labor_label": "Rubber Base Labor", "crew_id": "crew", "units_per_hour": 60, "unit": "lf"}},
            "cost_codes": {}, "taxes": {}}
    monkeypatch.setattr(costbook, "for_project", lambda *a, **k: book)
    before = next(ln for ln in pricing.price_model(m, FLAT)["lines"] if ln["role"] == "labor")
    assert before["matched_by"] == "override" and before["match_issue"]
    m.labor_bindings = {labor.id: {"productivity_id": "p"}}
    after = next(ln for ln in pricing.price_model(m, FLAT)["lines"] if ln["role"] == "labor")
    assert after["matched_by"] == "productivity" and after["unit_price"] == pytest.approx(0.5) and after["hours"] == pytest.approx(1.0)
    assert "match_issue" not in after and "Rubber base install" in after["item_reason"]


def test_a_typed_price_names_what_clearing_it_returns_to():
    m = _floor("lvt", "Luxury Vinyl Tile Labor", "Fictional LVT", tag="LVT-1")
    m.finish_price_overrides = {"fictional lvt": 3.0}
    takeoff.run_takeoff(m)
    finish = next(ln for ln in pricing.price_model(m, {"source": "card", "items": {"fictional lvt": 2.25}})["lines"]
                  if ln["role"] == "finish")
    assert finish["unit_price"] == 3.0 and finish["library_price"] == 2.25
    assert finish["library_source"] == "Price list row “Fictional LVT”, matched by name"


def test_placeholder_lines_are_named_including_rows_with_no_quantity():
    m = bare(scope_items=[ScopeItem(id="s", finish_tag="CPT-1", flooring_type="carpet_tile", measure=Measure(area_sf=90),
                                    buildup=[BuildupComponent(item="Fictional carpet", role="finish", unit="sf"),
                                             BuildupComponent(item="Fictional adhesive", role="adhesive", unit="gal",
                                                              basis="manual")])])
    takeoff.run_takeoff(m)
    out = pricing.price_model(m, {"source": "stub", "stub": True, "flat": 1.0, "items": {}})
    names = {(p["item"], p["in_total"]) for p in out["placeholder_lines"]}
    assert ("Fictional carpet", True) in names and ("Fictional adhesive", False) in names
    assert estimate_summary.summarize(out)["state"] == "placeholder"


def test_a_template_and_the_company_defaults_carry_profit():
    import company_library
    import settings
    plan = company_library.estimate_plan(bare(), {"markups": {"profit_pct": 6.0, "overhead_pct": 8.0}, "items": []})
    recs = company_library.estimate_decisions(plan)
    assert {"target": "markup", "id": None, "fields": {"profit_pct": 6.0}} in recs
    assert any(r["target"] == "margin" and r["fields"] == {"overhead_pct": 8.0} for r in recs)
    assert settings.MARKUP_DEFAULTS["default_profit_pct"] == ("profit_pct", 100.0)


@pytest.fixture
def client(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "projects/p1").mkdir(parents=True)
    (tmp_path / "projects/p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional"}))
    m = _floor("lvt", "Luxury Vinyl Tile Labor", "Fictional LVT", tag="LVT-1")
    m.finish_price_overrides = {"fictional lvt": 3.0}
    takeoff.run_takeoff(m)
    pipeline.save_model("p1", m)
    return TestClient(main.app)


def test_project_list_carries_the_last_priced_headline_and_versions_list_totals(client):
    assert client.get("/api/projects").json()[0]["estimate_summary"] is None
    total = client.get("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"]
    summary = client.get("/api/projects").json()[0]["estimate_summary"]
    assert summary["bid_total"] == total and summary["currency"] == "USD"
    versions = client.get("/api/projects/p1/estimate-versions").json()
    assert versions["current_total"] == total and versions["versions"] == []


def test_line_edits_go_through_the_edit_route_with_who_and_when(client):
    line = next(ln for ln in client.get("/api/projects/p1/priced-estimate").json()["lines"] if ln["role"] == "finish")
    response = client.post("/api/projects/p1/edit", json={"target": "line_review", "fields": {"keys": {line["line_key"]: line["review_sig"]}}})
    assert response.status_code == 200, response.text
    line = next(ln for ln in client.get("/api/projects/p1/priced-estimate").json()["lines"] if ln["role"] == "finish")
    assert line["review"]["current"] is True and line["review"]["at"]
    bad = client.post("/api/projects/p1/edit", json={"target": "line_override", "id": line["line_key"], "fields": {"qty": -1}})
    assert bad.status_code == 400


def test_a_trade_labor_line_says_it_is_the_build_ups_own_cost_item():
    # trade check 2026-10-30: an acoustical ceiling's labor read "matched by name · the company's general install
    # labor; the condition's type is not set" though its assembly chose the item
    costbook.put("items", "actm", {"name": "Fictional ceiling tile", "category": "material", "unit": "sf", "unit_cost": 2.3})
    costbook.put("items", "actl", {"name": "Fictional ceiling tile", "category": "labor", "unit": "sf", "unit_cost": 1.7})
    rows = [BuildupComponent(item="Fictional ceiling tile", role="finish", unit="sf", basis="area_sf", cost_item_ref="actm"),
            BuildupComponent(item="Fictional ceiling tile", role="labor", unit="sf", basis="area_sf", cost_item_ref="actl")]
    m = bare(scope_items=[ScopeItem(id="act", trade="acoustical ceiling", finish_tag="ACT-1", measure=Measure(area_sf=100),
                                    buildup=rows)])
    takeoff.run_takeoff(m)
    lines = {ln["role"]: ln for ln in pricing.price_model(m, FLAT)["lines"]}
    assert [(lines[r]["extended"], lines[r]["matched_by"]) for r in ("finish", "labor")] == [(230.0, "costbook_ref"), (170.0, "costbook_ref")]
    assert "chosen on the build-up" in lines["labor"]["match_reason"] and not lines["labor"].get("item_reason")


def test_bulk_percentage_update_previews_then_applies_with_dates(client):
    costbook.put("items", "a", {"name": "Fictional tile", "category": "material", "unit": "sf", "unit_cost": 2.0})
    costbook.put("items", "b", {"name": "Fictional labor", "category": "labor", "unit": "sf", "unit_cost": 1.0})
    assert costbook.load()["items"]["a"]["price_updated_at"]
    preview = client.post("/api/library/costbook/bulk-adjust", json={"kind": "items", "category": "material", "pct": 10}).json()
    assert [(r["id"], r["before"], r["after"]) for r in preview["rows"]] == [("a", 2.0, 2.2)] and not preview["applied"]
    assert costbook.load()["items"]["a"]["unit_cost"] == 2.0
    applied = client.post("/api/library/costbook/bulk-adjust", json={"kind": "items", "category": "material", "pct": 10, "apply": True})
    assert applied.status_code == 200, applied.text
    assert costbook.load()["items"]["a"]["unit_cost"] == 2.2 and costbook.load()["items"]["b"]["unit_cost"] == 1.0
    assert client.post("/api/library/costbook/bulk-adjust", json={"kind": "items", "pct": -100}).status_code == 400


def test_bulk_price_change_with_an_empty_scope_changes_nothing(client):
    # QA 2026-11-30: "Change price…" on a selection whose scope matched nothing sent ids: [] and repriced the whole library
    costbook.put("items", "a", {"name": "Fictional tile", "category": "material", "unit": "sf", "unit_cost": 2.0})
    costbook.put("items", "b", {"name": "Fictional labor", "category": "labor", "unit": "sf", "unit_cost": 1.0})
    for body in ({"kind": "items", "pct": 10, "ids": []}, {"kind": "items", "pct": 10, "ids": [], "apply": True}):
        r = client.post("/api/library/costbook/bulk-adjust", json=body)
        assert r.status_code == 200, r.text
        assert r.json()["rows"] == [] and r.json()["applied"] is False
    assert costbook.load()["items"]["a"]["unit_cost"] == 2.0 and costbook.load()["items"]["b"]["unit_cost"] == 1.0
    # an empty list stays empty even with a category beside it
    r = client.post("/api/library/costbook/bulk-adjust", json={"kind": "items", "pct": 10, "ids": [], "category": "material", "apply": True})
    assert r.json()["rows"] == [] and costbook.load()["items"]["a"]["unit_cost"] == 2.0
    # no scope at all is refused, not read as "everything"
    r = client.post("/api/library/costbook/bulk-adjust", json={"kind": "items", "pct": 10, "apply": True})
    assert r.status_code == 400 and "all: true" in r.json()["detail"]
    assert client.post("/api/library/costbook/bulk-adjust", json={"kind": "items", "pct": 10, "ids": "a", "apply": True}).status_code == 400
    assert costbook.load()["items"]["a"]["unit_cost"] == 2.0 and costbook.load()["items"]["b"]["unit_cost"] == 1.0
    # the listed rows only
    r = client.post("/api/library/costbook/bulk-adjust", json={"kind": "items", "pct": 10, "ids": ["b"], "apply": True})
    assert [x["id"] for x in r.json()["rows"]] == ["b"] and costbook.load()["items"]["a"]["unit_cost"] == 2.0
    assert costbook.load()["items"]["b"]["unit_cost"] == 1.1
    # the whole library only when asked for in so many words
    r = client.post("/api/library/costbook/bulk-adjust", json={"kind": "items", "pct": 10, "all": True, "apply": True})
    assert {x["id"] for x in r.json()["rows"]} == {"a", "b"}
    assert costbook.load()["items"]["a"]["unit_cost"] == 2.2 and costbook.load()["items"]["b"]["unit_cost"] == 1.21


def test_bulk_adjust_function_needs_a_scope():
    import company_library as lib
    costbook.put("items", "a", {"name": "Fictional tile", "category": "material", "unit": "sf", "unit_cost": 2.0})
    assert costbook.bulk_adjust("items", 10, ids=[], apply=True)["rows"] == []
    with pytest.raises(lib.LibraryError):
        costbook.bulk_adjust("items", 10, apply=True)
    assert costbook.load()["items"]["a"]["unit_cost"] == 2.0
