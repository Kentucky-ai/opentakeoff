"""A new customer's prices, cartons and waste in one message, and labor that respects the material (2026-11-05).

Fictional fixtures only. What broke on the hosted app:
- seven prices + four carton sizes + pieces per LF + "use 10% waste on tile" in ONE message became one approval card (the
  first material price); after it was approved the rest were gone and the assistant asked for the rates again;
- a tile cove base took the vinyl base labor rate, a quarry floor the porcelain tile rate;
- the total "ran on sample rates for some lines".
"""
import pytest

import price_sources
import stated_changes
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines.takeoff import material_kind, run_takeoff
from modules.estimator_guide.model import (BuildupComponent, EstimateLine, FinishScheduleRow, Measure, ScopeItem,
                                           WorksheetModel)
from test_agent_approvals import env  # noqa: F401 - fixture

# fictional numbers in the shape of the customer's message
MESSAGE = ("FT-1 $3.10 per square foot, 15 SF/ctn; FT-2 $1.95 per square foot, 10 SF/ctn; FTB-1 $7.40 per piece, "
           "1 pc/LF, 20/ctn; FTB-2 $2.50 per piece, 2 pc/LF, 40/ctn; labor floor tile $4.75 per square foot, cove base "
           "$2.25 per linear foot, wall tile $5.50 per square foot. Use 12% waste on tile.")


def _row(item, role, unit, basis):
    return BuildupComponent(item=item, role=role, unit=unit, basis=basis)


def _schedule():
    return [FinishScheduleRow(id="FS-FT-1", tag="FT-1", type="tile", description="PORCELAIN FLOOR TILE",
                              manufacturer="Fictional Tile Co", product="Field 12x24", size="12x24"),
            FinishScheduleRow(id="FS-FT-2", tag="FT-2", type="tile", description="QUARRY TILE",
                              manufacturer="Fictional Tile Co", product="Red 6x6", size="6x6"),
            FinishScheduleRow(id="FS-FTB-1", tag="FTB-1", type="base", description="FLOOR TILE BASE",
                              manufacturer="Fictional Tile Co", product="Cove 6x12"),
            FinishScheduleRow(id="FS-FTB-2", tag="FTB-2", type="base", description="FLOOR TILE BASE",
                              manufacturer="Fictional Tile Co", product="Cove 6x6"),
            FinishScheduleRow(id="FS-WT-1", tag="WT-1", type="tile", description="WALL TILE",
                              manufacturer="Fictional Tile Co", product="Subway 3x6")]


def _scope():
    return [
        ScopeItem(id="ft1", finish_tag="FT-1", flooring_type="porcelain", measure=Measure(area_sf=1000),
                  buildup=[_row("Fictional Porcelain 12x24", "finish", "sf", "area_sf"), _row("Tile Labor", "labor", "sf", "area_sf")]),
        ScopeItem(id="ft2", finish_tag="FT-2", flooring_type="ceramic", measure=Measure(area_sf=200),
                  buildup=[_row("Fictional Quarry 6x6", "finish", "sf", "area_sf"), _row("Tile Labor", "labor", "sf", "area_sf")]),
        ScopeItem(id="ftb1", finish_tag="FTB-1", flooring_type="base", measure=Measure(perimeter_lf=300),
                  buildup=[_row("Fictional Cove 6x12", "finish", "lf", "perimeter_lf"), _row("Vinyl Base Labor", "labor", "lf", "perimeter_lf")]),
        ScopeItem(id="ftb2", finish_tag="FTB-2", flooring_type="base", measure=Measure(perimeter_lf=100),
                  buildup=[_row("Fictional Cove 6x6", "finish", "lf", "perimeter_lf"), _row("Vinyl Base Labor", "labor", "lf", "perimeter_lf")]),
    ]


# ── the message, read deterministically ──────────────────────────────────────────

def test_every_price_pack_and_waste_in_the_message_is_read():
    got = stated_changes.read(MESSAGE)
    kinds = [x["kind"] for x in got]
    assert kinds.count("price") == 7 and kinds.count("container") == 4 and kinds.count("pieces_per_lf") == 2
    assert [x["value"] for x in got if x["kind"] == "waste"] == [12.0]
    assert stated_changes.read("what is $2.10/SY in SF?") == []
    # a request carrying only the first price misses the other thirteen numbers
    first = {"changes": [{"kind": "price", "amount": 3.10, "unit": "sf"}]}
    assert len(stated_changes.missing(got, first)) == 13
    # waste carried as a fraction counts
    assert not stated_changes.missing([x for x in got if x["kind"] == "waste"], {"changes": [{"waste_pct": 0.12}]})


# ── labor and material kinds ─────────────────────────────────────────────────────

def test_tile_base_installs_as_tile_base_and_quarry_has_its_own_labor():
    model = run_takeoff(WorksheetModel(project_id="p", finish_schedule=_schedule(), scope_items=_scope()))
    labor = {ln.finish_tag: ln.item for ln in model.estimate_lines if ln.role == "labor"}
    assert labor["FTB-1"] == "Tile Base Labor" and labor["FTB-2"] == "Tile Base Labor"
    assert labor["FT-2"] == "Quarry Tile Labor" and labor["FT-1"] == "Tile Labor"
    assert material_kind("RUBBER BASE", "Fictional Rubber Co") == "resilient"
    assert material_kind("FLOOR TILE BASE") == "tile" and material_kind("QUARRY TILE") == "quarry"


def _book(**items):
    return {"items": items, "productivity": {}, "crews": {}, "equipment": {}}


def test_a_company_item_for_another_material_never_prices_the_line():
    model = WorksheetModel(project_id="p", finish_schedule=_schedule(), scope_items=_scope())
    scope = {s.id: s for s in model.scope_items}
    base = EstimateLine(id="EL-1", scope_item_ref="ftb1", finish_tag="FTB-1", item="Tile Base Labor", role="labor",
                        unit="lf", qty=300, cost_item_ref="vb")
    vinyl = {"id": "vb", "name": "Vinyl Base Labor", "category": "labor", "unit": "lf", "unit_cost": 0.85}
    price, how, info = price_sources.resolve(base, model, {}, _book(vb=vinyl), [], scope, {})
    assert price is None and how == "kind_mismatch" and "unpriced" in info["rate_issue"]
    quarry = EstimateLine(id="EL-2", scope_item_ref="ft2", finish_tag="FT-2", item="Tile Labor", role="labor",
                          unit="sf", qty=200)
    book = _book(pt={"id": "pt", "name": "Tile Labor", "aliases": ["porcelain tile labor"], "category": "labor",
                     "unit": "sf", "unit_cost": 4.0})
    assert price_sources.resolve(quarry, model, {}, book, [], scope, {})[0] is None
    # the same item still prices the porcelain floor it was made for
    porcelain = quarry.model_copy(update={"id": "EL-3", "scope_item_ref": "ft1", "finish_tag": "FT-1"})
    assert price_sources.resolve(porcelain, model, {}, book, [], scope, {})[0] == 4.0
    # the person's own project rate always wins
    model.labor_rate_overrides["tile base labor"] = 2.5
    assert price_sources.resolve(base, model, {}, _book(vb=vinyl), [], scope, {})[0] == 2.5


def test_a_sample_rate_never_prices_an_estimate_line():
    model = WorksheetModel(project_id="p", finish_schedule=_schedule(), scope_items=_scope())
    scope = {s.id: s for s in model.scope_items}
    line = EstimateLine(id="EL-1", scope_item_ref="ft1", finish_tag="FT-1", item="Tile Labor", role="labor", unit="sf", qty=10)
    book = _book(s={"id": "s", "name": "Tile Labor", "category": "labor", "unit": "sf", "unit_cost": 4.0, "sample": True})
    price, how, info = price_sources.resolve(line, model, {}, book, [], scope, {})
    assert price is None and how == "sample_unpriced" and info["sample_price"] is True
    assert "sample" in info["rate_issue"].lower()


# ── one card for the whole message ───────────────────────────────────────────────

def _project(pid, monkeypatch):
    model = WorksheetModel(project_id=pid, project_name="Fictional Tile Job", finish_schedule=_schedule(), scope_items=_scope())
    pipeline.save_model(pid, run_takeoff(model))


def _label(pid, tag):
    import pricing
    line = next(ln for ln in pipeline.load_model(pid).estimate_lines if ln.finish_tag == tag and ln.role == "finish")
    return pricing._norm(pricing._price_label(line))


def _changes(pid):
    out = []
    for ch in CHANGES:
        if ch.get("label", "").startswith("fictional"):
            ch = {**ch, "label": _label(pid, ch["finish_tags"][0])}
        out.append(ch)
    return out


CHANGES = [
    {"kind": "price", "target": "finish_price", "label": "fictional porcelain 12x24", "amount": 3.10, "unit": "sf", "finish_tags": ["FT-1"]},
    {"kind": "container", "finish_tag": "FT-1", "per_container": 15, "per_container_unit": "sf"},
    {"kind": "price", "target": "finish_price", "label": "fictional quarry 6x6", "amount": 1.95, "unit": "sf", "finish_tags": ["FT-2"]},
    {"kind": "container", "finish_tag": "FT-2", "per_container": 10, "per_container_unit": "sf"},
    {"kind": "price", "target": "finish_price", "label": "fictional cove 6x12", "amount": 7.40, "unit": "pc", "finish_tags": ["FTB-1"]},
    {"kind": "container", "finish_tag": "FTB-1", "per_container": 20, "per_container_unit": "pc", "pieces_per_lf": 1},
    {"kind": "price", "target": "finish_price", "label": "fictional cove 6x6", "amount": 2.50, "unit": "pc", "finish_tags": ["FTB-2"]},
    {"kind": "container", "finish_tag": "FTB-2", "per_container": 40, "per_container_unit": "pc", "pieces_per_lf": 2},
    {"kind": "price", "target": "labor_override", "label": "tile labor", "amount": 4.75, "unit": "sf", "finish_tags": ["FT-1"]},
    {"kind": "price", "target": "labor_override", "label": "tile base labor", "amount": 2.25, "unit": "lf", "finish_tags": ["FTB-1", "FTB-2"]},
    {"kind": "waste", "finish_tags": ["FT-1", "FT-2"], "waste_pct": 12},
]


def test_one_approval_saves_every_price_pack_and_waste_together(env, monkeypatch):  # noqa: F811
    user, agent, pid = env
    _project(pid, monkeypatch)
    r = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": _changes(pid), "source": "the estimator, in the chat"})
    assert r.status_code == 409, r.text
    card = r.json()["detail"]["approval"]
    assert len(card["preview"]["items"]) == 12             # 10 changes, the waste on two finishes
    assert any("x 1 PC/LF" in (i.get("math") or "") for i in card["preview"]["items"])
    assert not pipeline.load_model(pid).finish_price_overrides         # nothing saved before the person decides
    done = user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision", json={"approve": True, "execute": True})
    assert done.status_code == 200 and done.json()["state"] == "committed", done.text
    model = pipeline.load_model(pid)
    assert model.waste_overrides == {"FT-1": 0.12, "FT-2": 0.12}
    assert model.purchase_overrides["FTB-1"]["per_container"] == 20 and model.purchase_overrides["FTB-2"]["per_container"] == 20
    lines = {(ln.finish_tag, ln.role): ln for ln in model.estimate_lines}
    ft1 = lines[("FT-1", "finish")]
    # 1000 SF x 1.12 = 1120 SF / 15 = 74.7 -> 75 whole cartons
    assert (ft1.unit, ft1.qty) == ("ctn", 75)
    ftb2 = lines[("FTB-2", "finish")]
    assert (ftb2.unit, ftb2.qty) == ("ctn", 5)                        # 100 LF / 20 LF per carton
    import bid_freeze
    priced = {(l["finish_tag"], l["role"]): l for l in bid_freeze.priced_for(pid, live=True)["lines"]}
    assert priced[("FT-1", "finish")]["unit_price"] == pytest.approx(3.10 * 15)
    assert priced[("FTB-1", "finish")]["unit_price"] == pytest.approx(7.40 * 20)
    assert priced[("FTB-2", "finish")]["unit_price"] == pytest.approx(2.50 * 2 * 20)
    assert priced[("FT-1", "labor")]["unit_price"] == pytest.approx(4.75)
    assert priced[("FTB-1", "labor")]["unit_price"] == pytest.approx(2.25)
    # the quarry floor has no labor rate of its own: never the porcelain floor's rate
    assert priced[("FT-2", "labor")]["unit_price"] != pytest.approx(4.75)
    assert priced[("FT-2", "labor")]["item"] == "Quarry Tile Labor"


def test_an_item_that_cannot_be_placed_refuses_the_whole_request_with_the_reason(env, monkeypatch):  # noqa: F811
    user, agent, pid = env
    _project(pid, monkeypatch)
    bad = [*_changes(pid)[:4], {"kind": "price", "target": "finish_price", "label": _label(pid, "FTB-1"), "amount": 7.40,
                                "unit": "pc", "finish_tags": ["FTB-1"]}]
    r = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": bad})
    assert r.status_code == 422 and "PC" in r.json()["detail"]["message"]
    assert not pipeline.load_model(pid).finish_price_overrides
    nope = agent.post(f"/api/projects/{pid}/estimate-changes",
                      json={"changes": [{"kind": "container", "finish_tag": "FTB-1", "per_container": 20, "per_container_unit": "pc"}]})
    assert nope.status_code == 422 and "pieces per LF" in nope.text


def test_the_assistant_tool_registry_carries_the_batch():
    import agent_tools
    from agent_runtime import protected_actions
    assert "propose_estimate_changes" in agent_tools.BY_NAME
    assert "propose_estimate_changes" in protected_actions.DIRECT




def test_a_price_that_moves_no_line_is_refused_not_offered_as_a_card(env, monkeypatch):  # noqa: F811
    """Live browser run (sweep 14): door prices approved per finish ($185), then "$150 each" sent without finish_tags
    raised a card whose own rows read $185 -> $185 and total $0.00 delta: an earlier per-finish price outranks a job-wide
    one. The card is refused with how to fix it; naming the finish applies."""
    user, agent, pid = env
    _project(pid, monkeypatch)
    label = _label(pid, "FT-1")
    first = {"kind": "price", "target": "finish_price", "label": label, "amount": 3.10, "unit": "sf", "finish_tags": ["FT-1"]}
    r = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": [first]})
    assert r.status_code == 409, r.text
    done = user.post(f"/api/projects/{pid}/agent-approvals/{r.json()['detail']['approval']['approval_id']}/decision",
                     json={"approve": True, "execute": True})
    assert done.status_code == 200 and done.json()["state"] == "committed", done.text
    unscoped = agent.post(f"/api/projects/{pid}/estimate-changes",
                          json={"changes": [{**first, "amount": 2.00, "finish_tags": []}]})
    assert unscoped.status_code == 422 and "finish_tags" in unscoped.text, unscoped.text
    scoped = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": [{**first, "amount": 2.00}]})
    assert scoped.status_code == 409 and scoped.json()["detail"]["approval"]["preview"]["rows"][0]["to"] != \
        scoped.json()["detail"]["approval"]["preview"]["rows"][0]["from"]


def test_a_plain_label_price_behind_a_per_finish_price_is_refused(env, monkeypatch):  # noqa: F811
    """The single-price card had the same hole: "blank -> 150" approved, nothing moved, because the per-finish price
    saved earlier outranks the plain label (sweep 14, live)."""
    user, agent, pid = env
    _project(pid, monkeypatch)
    label = _label(pid, "FT-1")
    first = {"kind": "price", "target": "finish_price", "label": label, "amount": 3.10, "unit": "sf", "finish_tags": ["FT-1"]}
    r = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": [first]})
    assert user.post(f"/api/projects/{pid}/agent-approvals/{r.json()['detail']['approval']['approval_id']}/decision",
                     json={"approve": True, "execute": True}).status_code == 200
    plain = agent.post(f"/api/projects/{pid}/edit", json={"target": "finish_price", "fields": {"label": label, "price": 2.0}})
    assert plain.status_code == 422 and "price_shadowed" in plain.text and "ft-1" in plain.text.lower(), plain.text


# ── sweep 09: a typed quantity is never silently dropped by a pack ─────────────────────────────────────────────────

def _finish_line(pid, tag):
    return next(ln for ln in pipeline.load_model(pid).estimate_lines if ln.finish_tag == tag and ln.role == "finish")


def test_a_pack_refuses_while_the_line_carries_a_typed_quantity(env, monkeypatch):  # noqa: F811
    """The person typed 1,200 SF over the takeoff's 1,000. A pack makes a different row (its key carries the pack), so the
    typed figure stopped counting and the bid fell by the difference with no word of it (found by hand, sweep 09)."""
    import pricing
    user, agent, pid = env
    _project(pid, monkeypatch)
    key = pricing.line_key(_finish_line(pid, "FT-1"))
    r = user.post(f"/api/projects/{pid}/edit", json={"target": "line_override", "id": key, "fields": {"qty": 1200}})
    assert r.status_code == 200, r.text
    pack = {"changes": [{"kind": "container", "finish_tag": "FT-1", "per_container": 15, "per_container_unit": "sf"}]}
    refused = agent.post(f"/api/projects/{pid}/estimate-changes", json=pack)
    assert refused.status_code == 422, refused.text
    assert "you typed a quantity of 1200 sf" in refused.text and "Clear your quantity" in refused.text
    refused = user.post(f"/api/projects/{pid}/estimate-changes", json=pack)
    assert refused.status_code == 422, refused.text
    model = pipeline.load_model(pid)
    assert not model.purchase_overrides and model.line_overrides[key]["qty"] == 1200      # nothing changed
    # the person clears their figure, and the same pack goes in: 1000 SF / 15 = 66.7 -> 67 cartons
    assert user.post(f"/api/projects/{pid}/edit", json={"target": "line_override", "id": key, "fields": {"qty": None}}).status_code == 200
    done = user.post(f"/api/projects/{pid}/estimate-changes", json=pack)
    assert done.status_code == 200, done.text
    assert _finish_line(pid, "FT-1").qty == 67 and _finish_line(pid, "FT-1").unit == "ctn"


def test_a_pack_card_pluralizes_the_container(env, monkeypatch):  # noqa: F811
    user, agent, pid = env
    _project(pid, monkeypatch)
    done = user.post(f"/api/projects/{pid}/estimate-changes",
                     json={"changes": [{"kind": "container", "finish_tag": "FT-1", "container": "box", "per_container": 12, "per_container_unit": "sf"}]})
    assert done.status_code == 200, done.text
    assert done.json()["items"] == ["FT-1: buy in whole boxes of 12 SF/box"]


def test_a_waste_on_a_line_with_a_typed_quantity_says_it_is_not_applied(env, monkeypatch):  # noqa: F811
    """A typed quantity prices as typed, so waste changes nothing on that line; the card said only "12% waste"."""
    import pricing
    user, agent, pid = env
    _project(pid, monkeypatch)
    key = pricing.line_key(_finish_line(pid, "FT-1"))
    assert user.post(f"/api/projects/{pid}/edit", json={"target": "line_override", "id": key, "fields": {"qty": 1200}}).status_code == 200
    done = user.post(f"/api/projects/{pid}/estimate-changes", json={"changes": [{"kind": "waste", "finish_tags": ["FT-1", "FT-2"], "waste_pct": 12}]})
    assert done.status_code == 200, done.text
    assert done.json()["items"] == ["FT-1: 12% waste; typed quantity used as is, waste not applied", "FT-2: 12% waste"]
