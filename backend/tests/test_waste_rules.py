"""The waste ladder: layout → this condition → the estimator's default → the company's.

One estimator keeps their own default while everyone else runs the company's. Mirrors
scripts/test_waste.mjs (lib/waste.js) case for case on apply_to_condition, plus the parts
only the backend owns: per-person prefs, the company setting, the server-side condition mint,
and the rationale that names the rung. The standing guarantee under every test: a condition
minted before the ladder existed is never touched, so no existing bid re-prices.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import settings as settings_mod
import store
import users
import waste_rules
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import FlooringType, Measure, ScopeItem, WorksheetModel


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    return tmp_path


def _lvt(row=None, **cond):
    return {"id": "c1", "finish_tag": "LVP-01", "flooring_type": "lvt", **cond,
            "buildup": [{"key": "f", "role": "finish", "item": "LVP-01", "unit": "sf", "basis": "area_sf",
                         "waste_pct": 0.0, "src": "recipe", **(row or {})},
                        {"key": "a", "role": "adhesive", "item": "Acme Adhesive 100", "unit": "pail", "waste_pct": 0.0}]}


def _fin(c):
    return next(r for r in c["buildup"] if r["role"] in ("finish", "base", "transition"))


# ── rungs 3 and 4: whose default ────────────────────────────────────────────────────

def test_a_new_tenant_starts_with_no_waste_until_the_company_sets_one(ws):
    # A blank tenant carries no company waste: nothing rides on a quantity until the
    # company decides what it runs.
    assert settings_mod.get_settings()["default_waste_pct"] == 0.0
    r = waste_rules.resolve("Sam Estimator")
    assert (r["pct"], r["source"], r["by"]) == (0.0, "company", "")


def test_nobody_starts_with_a_personal_default(ws):
    for name in ("Pat Manager", "Sam Estimator", "Lee Lead"):
        r = waste_rules.resolve(name)
        assert (r["source"], r["mine_pct"]) == ("company", None), name


def test_each_estimator_sets_their_own_and_can_clear_it(ws):
    settings_mod.update_settings(default_waste_pct=8)
    waste_rules.set_prefs("Sam Estimator", default_waste_pct=10)
    assert waste_rules.resolve("Sam Estimator")["pct"] == 0.1
    assert waste_rules.resolve("Pat Manager")["pct"] == 0.08            # nobody else moves
    r = waste_rules.resolve("Sam Estimator")
    assert (r["source"], r["by"], r["mine_pct"]) == ("estimator", "Sam Estimator", 10.0)
    waste_rules.set_prefs("Sam Estimator", default_waste_pct=None)
    assert waste_rules.resolve("Sam Estimator")["source"] == "company"
    with pytest.raises(ValueError):
        waste_rules.set_prefs("Sam Estimator", default_waste_pct=800)
    with pytest.raises(ValueError):
        waste_rules.set_prefs("", default_waste_pct=8)


def test_clearing_a_seeded_default_sticks(ws, monkeypatch):
    # A seeded default must not come straight back after the person clears it.
    monkeypatch.setattr(waste_rules, "SEED_PREFS", {"Lee Lead": {"default_waste_pct": 8.0}})
    assert waste_rules.resolve("Lee Lead")["source"] == "estimator"
    waste_rules.set_prefs("Lee Lead", default_waste_pct=None)
    assert waste_rules.resolve("Lee Lead")["source"] == "company"


def test_company_default_is_editable_and_bounded(ws):
    settings_mod.update_settings(default_waste_pct=10)
    assert waste_rules.resolve("Sam Estimator")["pct"] == 0.1
    settings_mod.update_settings(default_waste_pct=250)                  # a typo, refused
    assert settings_mod.get_settings()["default_waste_pct"] == 10.0


def test_actor_for_agent_is_the_projects_estimator(ws):
    assert waste_rules.actor_for({"name": "Sam Estimator", "role": "estimator"}) == "Sam Estimator"
    rec = {"owner": "Lee Lead"}
    assert waste_rules.actor_for({"name": "agent:mcp", "role": "agent"}, rec) == "Lee Lead"
    assert waste_rules.actor_for({"name": "", "role": "precon_manager"}, {}) == ""
    # a name that is not a seat never becomes the actor
    assert waste_rules.actor_for({"name": "Nobody Here", "role": "estimator"}, {}) == ""


# ── apply_to_condition — mirrors scripts/test_waste.mjs ─────────────────────────────

def test_legacy_condition_is_never_touched():
    c = _lvt()
    assert waste_rules.apply_to_condition(c) is False and _fin(c)["waste_pct"] == 0.0
    c10 = _lvt({"waste_pct": 0.1})
    assert waste_rules.apply_to_condition(c10) is False and "waste_src" not in _fin(c10)


def test_new_condition_takes_the_stamp_and_is_idempotent():
    c = _lvt(waste_default={"pct": 0.08, "source": "estimator", "by": "Sam Estimator"})
    assert waste_rules.apply_to_condition(c) is True
    assert (_fin(c)["waste_pct"], _fin(c)["waste_src"], _fin(c)["waste_by"]) == (0.08, "estimator", "Sam Estimator")
    assert c["buildup"][1]["waste_pct"] == 0.0
    assert waste_rules.apply_to_condition(c) is False


def test_the_estimators_own_number_is_never_overwritten():
    c = _lvt({"waste_pct": 0.0, "waste_src": "condition"}, waste_default={"pct": 0.08, "source": "company", "by": ""})
    assert waste_rules.apply_to_condition(c) is False and _fin(c)["waste_pct"] == 0.0
    played = _lvt({"waste_pct": 0.12}, waste_default={"pct": 0.08, "source": "company", "by": ""})
    assert waste_rules.apply_to_condition(played) is True
    assert (_fin(played)["waste_pct"], _fin(played)["waste_src"]) == (0.12, "condition")


def test_roll_goods_take_the_layout_rung_and_retyping_follows():
    c = _lvt(waste_default={"pct": 0.1, "source": "estimator", "by": "Lee Lead"})
    waste_rules.apply_to_condition(c)
    c["flooring_type"] = "sheet_vinyl"
    waste_rules.apply_to_condition(c)
    assert (_fin(c)["waste_pct"], _fin(c)["waste_src"]) == (0.0, "layout")
    c["flooring_type"] = "lvt"
    waste_rules.apply_to_condition(c)
    assert (_fin(c)["waste_pct"], _fin(c)["waste_src"], _fin(c)["waste_by"]) == (0.1, "estimator", "Lee Lead")


def test_base_takes_it_transitions_do_not():
    base = {"flooring_type": "base", "waste_default": {"pct": 0.08, "source": "company", "by": ""},
            "buildup": [{"role": "base", "item": "Rubber base", "waste_pct": 0.0}]}
    assert waste_rules.apply_to_condition(base) and _fin(base)["waste_pct"] == 0.08
    tr = {"flooring_type": "transition", "waste_default": {"pct": 0.08, "source": "company", "by": ""},
          "buildup": [{"role": "transition", "item": "Metal reducer", "waste_pct": 0.0}]}
    assert waste_rules.apply_to_condition(tr) is False


def test_counts_take_no_default_waste():
    """Trade checks 2026-11-21 (concrete, painting): the company's 5% default made 32 anchor bolts 33.6."""
    for kind in ("count", "each"):
        bolts = {"measure_kind": kind, "waste_default": {"pct": 0.05, "source": "company", "by": ""},
                 "buildup": [{"role": "finish", "item": "Fictional anchor bolt", "waste_pct": 0.0}]}
        assert waste_rules.apply_to_condition(bolts) is False and _fin(bolts)["waste_pct"] == 0.0


# ── the engine: the % is the quantity, the source is only words ─────────────────────

def _price_once(row):
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s", finish_tag="LVP-01", flooring_type=FlooringType.lvt,
                               measure=Measure(area_sf=1000.0),
                               buildup=[{"item": "LVP-01", "role": "finish", "unit": "sf", "basis": "area_sf", **row}])]
    takeoff_engine.run_takeoff(m)
    return m.estimate_lines[0]


def test_engine_quantity_reads_waste_pct_and_rationale_names_the_rung():
    legacy = _price_once({"waste_pct": 0.08})
    mine = _price_once({"waste_pct": 0.08, "waste_src": "estimator", "waste_by": "Sam Estimator"})
    co = _price_once({"waste_pct": 0.08, "waste_src": "company"})
    assert legacy.qty == mine.qty == co.qty == 1080.0
    assert legacy.rationale.count("+ 8% waste →") == 1                   # word for word as before
    assert "+ 8% waste (Sam Estimator's default)" in mine.rationale
    assert "+ 8% waste (company default)" in co.rationale


def test_waste_source_survives_the_commit_boundary():
    from modules.estimator_guide.model import BuildupComponent
    b = BuildupComponent(**{"item": "LVP", "role": "finish", "waste_pct": 0.08, "waste_src": "estimator",
                            "waste_by": "Sam Estimator", "some_unknown_key": 1})
    assert (b.waste_src, b.waste_by) == ("estimator", "Sam Estimator")


# ── the API ─────────────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    settings_mod.update_settings(default_waste_pct=8)
    (tmp_path / "projects" / "p1").mkdir(parents=True)
    (tmp_path / "projects" / "p1" / "project.json").write_text(
        json.dumps({"id": "p1", "name": "Maple", "owner": "Lee Lead"}))
    return TestClient(main.app)


def _as(c, name):
    c.cookies.set("spline_session", users.make_token(name))
    return c


def test_me_prefs_roundtrip_is_per_person(client):
    c = _as(client, "Lee Lead")
    r = c.get("/api/me/prefs").json()
    assert (r["default_waste_pct"], r["company_default_waste_pct"], r["source"]) == (None, 8.0, "company")
    r = c.post("/api/me/prefs", json={"default_waste_pct": 10}).json()
    assert (r["default_waste_pct"], r["effective_waste_pct"], r["source"], r["by"]) == (10.0, 10.0, "estimator", "Lee Lead")
    m = _as(client, "Sam Estimator").get("/api/me/prefs").json()
    assert (m["effective_waste_pct"], m["source"]) == (8.0, "company")   # nobody else moves
    assert _as(client, "Lee Lead").post("/api/me/prefs", json={"default_waste_pct": 500}).status_code == 422


def test_anonymous_cannot_save_a_personal_default(client):
    client.cookies.clear()
    assert client.post("/api/me/prefs", json={"default_waste_pct": 9}).status_code == 401


def test_server_minted_condition_is_stamped_with_the_callers_default(client):
    c = _as(client, "Lee Lead")
    c.post("/api/me/prefs", json={"default_waste_pct": 10})
    c.post("/api/projects/p1/canvas/add-condition", json={"tag": "LVT-1", "flooring_type": "lvt"})
    c.post("/api/projects/p1/canvas/add-condition", json={"tag": "CPT-1", "flooring_type": "carpet"})
    conds = {x["finish_tag"]: x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"]}
    lvt, cpt = conds["LVT-1"], conds["CPT-1"]
    assert lvt["waste_default"] == {"pct": 0.1, "source": "estimator", "by": "Lee Lead"}
    assert (_fin(lvt)["waste_pct"], _fin(lvt)["waste_src"]) == (0.1, "estimator")
    assert (_fin(cpt)["waste_pct"], _fin(cpt)["waste_src"]) == (0.0, "layout")



@pytest.mark.plan_reading_locked
def test_a_condition_builds_without_reading_the_drawings_when_the_indexer_is_off(ws, monkeypatch):
    # Test 2026-11-21 ISSUE-05: with nothing parsed, the build-up read the legend/schedule off the drawings (the Plan
    # Indexer) and the whole add failed 402 for an agent on the person's own subscription. Adding a condition is free.
    import doc_conditions_api
    import kentucky_ai
    import plan_reading
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)
    def reads(*a, **k):
        raise kentucky_ai.PaidFeatureLocked(plan_reading.FEATURE, signed_in=False)
    monkeypatch.setattr(doc_conditions_api, "legend_evidence", reads)
    monkeypatch.setattr(doc_conditions_api, "indexed_schedule_row", reads)
    pid = store.create_project("Fictional Clinic")["id"]
    built = doc_conditions_api.build_for(pid, tag="CPT-9", flooring_type="carpet_tile", mint_key=lambda: "k")
    roles = {row["role"]: row for row in built["rows"]}
    assert "labor" in roles
    assert (roles["finish"].get("source") or {}).get("kind") != "schedule"   # no schedule was read, none is claimed


def test_an_agent_added_condition_takes_the_company_library_pricing(client, monkeypatch):
    # Test 2026-11-21: the person's own agent added FLR-1 and got the recipe's unpriced "Carpet Tile Labor" while the
    # library's FLR-1 condition carried its carpet and labor items; the typed product was not linked either.
    import condition_library
    item = {"id": "it-cpt", "name": "Fictional carpet tile", "unit": "sy", "category": "material", "code": "FLR-1"}
    labor = {"id": "it-cpt-l", "name": "Fictional carpet tile labor", "unit": "sy", "category": "labor", "code": "FLR-1"}
    monkeypatch.setattr(condition_library, "library_pricing_for",
                        lambda tag, product="", trade="": {"item": item, "labor": labor, "waste_frac": 0.05} if tag == "CPT-7" else None)
    c = _as(client, "Lee Lead")
    assert c.post("/api/projects/p1/canvas/add-condition", json={"tag": "CPT-7", "trade": "flooring", "flooring_type": "carpet_tile"}).status_code == 200
    cond = next(x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"] if x["finish_tag"] == "CPT-7")
    refs = {r.get("role"): r.get("cost_item_ref") for r in cond["buildup"]}
    assert refs.get("finish") == "it-cpt" and refs.get("labor") == "it-cpt-l"
    assert not any(r.get("role") == "labor" and not r.get("cost_item_ref") for r in cond["buildup"])   # no unpriced recipe labor


def test_an_agent_added_trade_condition_takes_the_library_pricing_too(client, monkeypatch):
    # Trade round 2026-11-21: the agent's PNT-1 "Wall paint, two coats" came out unpriced with no labor line.
    import condition_library
    item = {"id": "it-pnt", "name": "Fictional wall paint", "unit": "sf", "category": "material", "code": "PNT-1"}
    labor = {"id": "it-pnt-l", "name": "Fictional wall paint labor", "unit": "sf", "category": "labor", "code": "PNT-1"}
    monkeypatch.setattr(condition_library, "library_pricing_for",
                        lambda tag, product="", trade="": {"item": item, "labor": labor, "waste_frac": 0.05} if tag == "PNT-9" else None)
    c = _as(client, "Lee Lead")
    r = c.post("/api/projects/p1/canvas/add-condition", json={"tag": "PNT-9", "trade": "paint", "measure_kind": "area"})
    assert r.status_code == 200 and r.json()["source"] == "library", r.text
    cond = next(x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"] if x["finish_tag"] == "PNT-9")
    refs = {x["role"]: x.get("cost_item_ref") for x in cond["buildup"]}
    assert refs == {"material": "it-pnt", "labor": "it-pnt-l"}
    assert all(x["basis"] == "wall_sf" for x in cond["buildup"])       # paint is measured on the wall


def test_a_ceiling_paint_condition_is_measured_on_the_flat_area(client, monkeypatch):
    # Trade round 2026-11-21: "Ceiling paint" took the wall basis and read "Needs quantity" on the estimate.
    import condition_library
    item = {"id": "it-clg", "name": "Fictional ceiling paint", "unit": "sf", "category": "material", "code": "PNT-3"}
    monkeypatch.setattr(condition_library, "library_pricing_for",
                        lambda tag, product="", trade="": {"item": item, "labor": None, "waste_frac": 0} if tag == "PNT-8" else None)
    c = _as(client, "Lee Lead")
    assert c.post("/api/projects/p1/canvas/add-condition", json={"tag": "PNT-8", "trade": "paint", "measure_kind": "area"}).status_code == 200
    cond = next(x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"] if x["finish_tag"] == "PNT-8")
    assert cond["buildup"][0]["basis"] == "area_sf"


def test_an_unpriced_trade_condition_names_the_trades_library_conditions(client, monkeypatch):
    # Trade round 2026-11-21: the agent's L9 / EX / GFCI came out unpriced; the reply now lists the library's electrical
    # conditions so the agent re-adds with the right product.
    import condition_library
    monkeypatch.setattr(condition_library, "library_pricing_for", lambda *a, **k: None)
    monkeypatch.setattr(condition_library, "list_entries", lambda trade=None: [{"tag": "EL-1", "name": "EL-1 Duplex receptacle"}])
    r = _as(client, "Lee Lead").post("/api/projects/p1/canvas/add-condition", json={"tag": "L9", "trade": "electrical", "measure_kind": "count"})
    assert r.status_code == 200 and r.json()["source"] == "manual"
    assert r.json()["library_conditions"] == [{"tag": "EL-1", "name": "EL-1 Duplex receptacle"}] and "unpriced" in r.json()["next"]
