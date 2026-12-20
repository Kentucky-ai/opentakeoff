"""The one trade catalog and "nothing they didn't select" (owner 2026-10-31: "They should be able to select any and all
trades but we shouldn't show them anything they didn't select. Why do we show them flooring at all if they didn't select
flooring? This is for all trades"). Fictional projects only."""
from fastapi.testclient import TestClient

import main
import project_scope
import settings as settings_mod
import store
import suites
import trade_catalog
from suites.registry import DEFINITIONS


def _client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return TestClient(main.app)


def _suite(view, name):
    return next((s for s in view["suites"] if s["id"] == name), None)


def test_the_catalog_lists_every_trade_a_sub_or_gc_bids():
    ids = [t.id for t in trade_catalog.TRADES]
    assert len(ids) == len(set(ids))
    labels = {t.label for t in trade_catalog.TRADES}
    for label in ("Flooring", "Drywall & framing", "Paint", "Acoustical ceiling", "Wall covering", "Doors", "Windows",
                  "Casework & millwork", "Finish carpentry", "Roofing", "Waterproofing & insulation", "Concrete",
                  "Masonry", "Structural steel", "Rough carpentry & framing", "Electrical", "Low voltage", "Fire alarm",
                  "Plumbing", "Mechanical / HVAC", "Fire sprinkler", "Site & civil", "Landscaping",
                  "Glazing & storefront", "Specialties"):
        assert label in labels, label
    for t in trade_catalog.TRADES:
        assert t.measure in ("area", "linear", "count", "volume"), t
        assert t.suite is None or t.suite in DEFINITIONS, t
        project_scope.WorkPackage.model_validate({"id": t.package, "label": t.label, "trade": t.trade, "suite_id": t.suite})
    assert {t.id for t in trade_catalog.TRADES if t.suite} == {"flooring", "drywall", "doors", "windows", "doors and windows", "electrical",
                                                              "plumbing", "roofing", "siding", "glazing",
                                                              "acoustical ceiling", "insulation"}
    assert trade_catalog.GENERAL.id not in ids                      # General is always there, never a pick


# Every trade the open-source OpenTakeoff app offers in its default trade list (its backend/trade_catalog.py), in its
# order. Premium may offer more, never fewer (live test 2026-12, B54b: the default list was read as missing "Rough
# carpentry & framing" next to the public app's): each is served by GET /api/trades, offered by Setup's picker and the
# New project / Scope "Add trade" list (GET /api/company/trade-packages), and keeps its label.
OPEN_SOURCE_TRADES = (
    ("flooring", "Flooring"), ("drywall", "Drywall & framing"), ("paint", "Paint"), ("acoustical ceiling", "Acoustical ceiling"),
    ("wall covering", "Wall covering"), ("doors", "Doors"), ("windows", "Windows"), ("casework", "Casework & millwork"),
    ("wood base", "Finish carpentry"), ("roofing", "Roofing"), ("waterproofing", "Waterproofing & insulation"),
    ("insulation", "Insulation"), ("concrete", "Concrete"), ("masonry", "Masonry"), ("structural steel", "Structural steel"),
    ("carpentry", "Rough carpentry & framing"), ("electrical", "Electrical"), ("low voltage", "Low voltage"),
    ("fire alarm", "Fire alarm"), ("plumbing", "Plumbing"), ("mechanical", "Mechanical / HVAC"), ("fire sprinkler", "Fire sprinkler"),
    ("sitework", "Site & civil"), ("landscaping", "Landscaping"), ("glazing", "Glazing & storefront"),
    ("siding", "Siding, soffit & fascia"), ("specialties", "Specialties"), ("demolition", "Demolition"),
)


def test_the_default_trade_list_keeps_every_trade_the_open_source_app_offers(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    served = [(t["id"], t["label"]) for t in client.get("/api/trades").json()["trades"]]
    missing = [pair for pair in OPEN_SOURCE_TRADES if pair not in served]
    assert not missing, missing
    # the open-source app's trades keep its order (new trades may sit between them)
    assert [pair for pair in served if pair in OPEN_SOURCE_TRADES] == list(OPEN_SOURCE_TRADES)
    choices = {p["label"] for p in client.get("/api/company/trade-packages").json()["choices"]}
    assert not [label for _, label in OPEN_SOURCE_TRADES if label not in choices]
    carpentry = trade_catalog.find("carpentry")
    assert carpentry is not None and not carpentry.legacy and carpentry.label == "Rough carpentry & framing"
    assert trade_catalog.find("rough carpentry") is carpentry and trade_catalog.find("wood framing") is carpentry
    assert trade_catalog.find("Rough carpentry & framing") is carpentry


def test_saved_ids_packages_and_typed_words_resolve_to_one_trade():
    # ids companies and projects already carry keep working
    assert trade_catalog.find("doors and windows").package == "doors_windows"
    assert trade_catalog.find("doors_windows").id == "doors and windows"
    assert trade_catalog.find("Drywall").suite == "drywall" and trade_catalog.find("flooring").suite == "flooring"
    assert trade_catalog.find("wood-base").label == "Finish carpentry"
    assert trade_catalog.find("HVAC").id == "mechanical" and trade_catalog.find("fire protection").id == "fire sprinkler"
    assert trade_catalog.find("underwater basket weaving") is None
    assert trade_catalog.suites_for(["roofing", "Electrical", "doors and windows"]) == {"roofing", "electrical", "doors_windows"}
    assert trade_catalog.find("soffit and fascia").id == "siding" and trade_catalog.find("storefront").suite == "glazing"


def test_a_company_that_never_picked_its_trades_gets_general_and_no_flooring(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    assert settings_mod.get_settings()["trades_in_scope"] == []    # nothing preselected, flooring included
    body = client.get("/api/trades").json()
    assert body["company"] == {"trades": [], "set": False}
    # every trade but the legacy combined Doors & windows (understood, no longer offered)
    assert [t["id"] for t in body["trades"]] == [t.id for t in trade_catalog.TRADES if not t.legacy]
    offered = client.get("/api/company/trade-packages").json()
    assert [p["id"] for p in offered["company_packages"]] == ["general"] and offered["company_trades_set"] is False
    pid = client.post("/api/projects", json={"name": "Fictional unset company"}).json()["id"]
    rec = store.get_project(pid)
    assert [p["id"] for p in rec["work_packages"]] == ["general"]
    assert project_scope.suite_packages(rec, "flooring") == []
    view = client.get(f"/api/projects/{pid}/capabilities").json()
    assert suites.is_on("flooring")                                 # the company switch stays as it was
    for name in ("flooring", "doors_windows", "plumbing", "electrical"):
        assert not suites.is_available(name, pid), name
        row = _suite(view, name)
        assert row is None or not row["can_execute"], row
    assert project_scope.trade_label(pid) == "Construction"         # never "Division 9 flooring"


def test_roofing_and_electrical_get_exactly_those_trades_plus_general(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    settings_mod.update_settings(trades_in_scope=["roofing", "electrical"])
    assert client.get("/api/trades").json()["company"] == {"trades": ["roofing", "electrical"], "set": True}
    pid = client.post("/api/projects", json={"name": "Fictional roof and power"}).json()["id"]
    rec = store.get_project(pid)
    assert [(p["id"], p["label"], p["trade"], p["suite_id"]) for p in rec["work_packages"]] == [
        ("general", "General", "general", None), ("roofing", "Roofing", "roofing", "roofing"),
        ("electrical", "Electrical", "electrical", "electrical")]
    view = client.get(f"/api/projects/{pid}/capabilities").json()
    assert suites.is_available("electrical", pid) and _suite(view, "electrical")["can_execute"]
    assert suites.is_available("roofing", pid)
    for name in ("flooring", "plumbing", "doors_windows", "drywall", "siding", "glazing", "acoustical_ceilings"):
        assert not suites.is_available(name, pid), name
        row = _suite(view, name)
        assert row is None or not (row["enabled"] or row["can_execute"]), row
    assert "flooring" not in project_scope.trade_label(pid).lower()
    # the Scope tab offers every trade, all equal: flooring is addable, never added
    offered = client.get("/api/company/trade-packages").json()
    assert [p["id"] for p in offered["company_packages"]] == ["general", "roofing", "electrical"]
    assert "flooring" in {p["trade"] for p in offered["choices"]}


def test_a_flooring_company_still_gets_flooring(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    settings_mod.update_settings(trades_in_scope=["flooring"])
    pid = client.post("/api/projects", json={"name": "Fictional flooring job"}).json()["id"]
    assert suites.is_available("flooring", pid)
    assert _suite(client.get(f"/api/projects/{pid}/capabilities").json(), "flooring")["can_execute"]
    settings_mod.update_settings(trades_in_scope=["flooring", "paint"])
    pid = client.post("/api/projects", json={"name": "Fictional flooring and paint"}).json()["id"]
    assert [p["id"] for p in store.get_project(pid)["work_packages"]] == ["general", "flooring", "paint"]
    assert suites.is_available("flooring", pid)


def test_a_project_that_picks_flooring_gets_it_whatever_the_company_bids(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    settings_mod.update_settings(trades_in_scope=["roofing"])
    packages = [project_scope.package_for_trade_name("general"), project_scope.package_for_trade_name("flooring")]
    pid = client.post("/api/projects", json={"name": "Fictional one-off", "work_packages": packages,
                                             "active_work_package_id": "flooring"}).json()["id"]
    assert suites.is_available("flooring", pid)


def _priced_proposal(record, trade):
    import pricing
    import proposal_export
    from modules.estimator_guide.engines import takeoff
    from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel
    model = WorksheetModel(project_id="p1", scope_items=[ScopeItem(id="s", finish_tag="R-1", trade=trade,
        measure=Measure(area_sf=100), buildup=[BuildupComponent(item="Fictional membrane", unit="sf")])])
    takeoff.run_takeoff(model)
    ctx = proposal_export.build_context(model, record, settings_mod.get_settings(), pricing.price_model(model))
    return ctx, proposal_export.render_html(ctx)


def test_a_roofing_proposal_names_roofing_never_division_9_flooring():
    import proposal_export
    settings_mod.update_settings(trades_in_scope=["roofing", "electrical"])
    record = {"name": "Fictional roof", "work_packages": [project_scope.package_for_trade_name("general"),
              project_scope.package_for_trade_name("roofing")], "active_work_package_id": "roofing"}
    ctx, html = _priced_proposal(record, "roofing")
    assert ctx["trade_label"] == "Roofing" and "Roofing — " in html
    assert "Division 9" not in html and "flooring" not in html.lower()
    # an old company template copied from the flooring wording names the project's trades instead
    old = {"body": "## Trades bidding / scope of work\nDivision 9 flooring — {{scope_line}}. Quantities per the plans."}
    assert "{{trade_label}} — {{scope_line}}." in proposal_export.template_body(ctx, old)


def test_a_flooring_proposal_still_says_division_9_flooring():
    settings_mod.update_settings(trades_in_scope=["flooring"])
    ctx, html = _priced_proposal({"name": "Fictional floors"}, "")      # older than packages: a flooring job
    assert ctx["trade_label"] == "Division 9 flooring" and "Division 9 flooring — " in html


def test_the_built_in_estimate_template_names_flooring_sections_only_for_a_flooring_company():
    import company_library
    settings_mod.update_settings(trades_in_scope=["roofing"])
    names = [s["name"] for s in company_library.builtin_template("estimate")["sections"]]
    assert names[:3] == ["Materials", "Trim & accessories", "Supporting materials"]
    settings_mod.update_settings(trades_in_scope=["flooring", "paint"])
    names = [s["name"] for s in company_library.builtin_template("estimate")["sections"]]
    assert names[:3] == ["Flooring materials", "Base, trim & transitions", "Installation materials"]


def test_general_conditions_resolves_to_division_01_not_catch_all_general():
    found = trade_catalog.find("general conditions")
    assert found is not None
    assert found.id == "general conditions"
    assert found.trade == "general conditions"
    assert found.suite is None
    assert trade_catalog.find("general").id == "general"
    assert trade_catalog.find("general contractor").id == "general"
