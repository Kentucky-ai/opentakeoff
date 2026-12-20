"""The setup sheets' one model (company_setup.py, redesign v2 §2). Every status and checklist tick comes from real data:
a letterhead is done only with a logo AND an address, labor only with a rate, prices only with the company's own (a
sample kit is its own open item with a count). Progress resumes, the first sheet makes unknown prices "unpriced", sample
prices are labeled and block client documents, and the markup example runs the estimate's own engine. Fictional
companies, items and projects only."""
from fastapi.testclient import TestClient

import company_setup
import costbook
import main
import markup
import readiness
import settings as settings_mod
import store
import users
from modules.estimator_guide.model import WorksheetModel


def _admin():
    return TestClient(main.app)   # conftest: the manager seat


def _estimator():
    c = TestClient(main.app)
    c.cookies.set("spline_session", users.make_token("Sam Estimator"))
    return c


def _item(view, item_id):
    return next(i for i in view["checklist"] if i["id"] == item_id)


def _sheet(view, sheet_id):
    return next(s for s in view["sheets"] if s["id"] == sheet_id)


def test_a_new_company_has_nothing_done_and_every_route_is_admin_only(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    v = _admin().get("/api/company/setup").json()
    # not a hosted workspace (the desktop app): every sheet but Team (hosted_workspace.py)
    assert v["hosted_workspace"] is False
    assert [s["id"] for s in v["sheets"]] == [x for x in company_setup.SHEETS if x != "team"]
    for item in ("company", "trades", "prices", "conditions", "labor", "markups", "letterhead", "first_bid"):
        assert _item(v, item)["done"] is False, item
    assert "samples" not in [i["id"] for i in v["checklist"]]
    assert v["open"] == [i["id"] for i in v["checklist"] if not i["done"]]
    est = _estimator()
    assert est.get("/api/company/setup").status_code == 403
    assert est.post("/api/company/setup/progress", json={"sheet": "company", "action": "saved"}).status_code == 403
    assert est.post("/api/company/setup/sample-kit", json={"trades": ["paint"]}).status_code == 403
    assert est.delete("/api/company/setup/sample-kit").status_code == 403
    anon = TestClient(main.app)
    anon.cookies.clear()
    assert anon.get("/api/company/setup").status_code == 401


def test_done_is_the_real_work_not_a_saved_mark(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    c = _admin()
    # going through a sheet without doing its work does not tick it (audit: labor "SAVED" with no labor rate)
    v = c.post("/api/company/setup/progress", json={"sheet": "labor", "action": "saved"}).json()
    assert _item(v, "labor")["done"] is False and _sheet(v, "labor")["saved"] is True
    # letterhead needs a logo AND an address (audit: Letterhead "Ready" with neither)
    settings_mod.update_settings(company_address="1 Example Way, Testville")
    v = c.get("/api/company/setup").json()
    assert _item(v, "letterhead")["done"] is False and _sheet(v, "proposal")["status"] == "progress"
    settings_mod.update_settings(company_logo="data:image/png;base64,iVBORw0KGgo=")
    assert _item(c.get("/api/company/setup").json(), "letterhead")["done"] is True
    costbook.put("labor_classes", "lc1", {"name": "Finisher", "base_wage": 32, "burden_pct": 30})
    settings_mod.update_settings(company_name="Ridgeline Interiors (fictional)", company_region="us", trades_in_scope=["paint"])
    v = c.get("/api/company/setup").json()
    assert _item(v, "labor")["done"] and _item(v, "company")["done"] and _item(v, "trades")["done"]


def test_progress_resumes_skips_stay_open_and_the_first_sheet_stops_placeholder_prices(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    c = _admin()
    assert settings_mod.saved_value("stub_mode") is None
    v = c.post("/api/company/setup/progress", json={"sheet": "company", "action": "visit"}).json()
    assert settings_mod.get_settings()["stub_mode"] == "unpriced"           # never a silent $1 price for a new company
    assert v["started"] and not v["finished"] and v["resume"] == "company"
    v = c.post("/api/company/setup/progress", json={"sheet": "labor", "action": "skipped"}).json()
    assert _sheet(v, "labor")["skipped"] is True and _item(v, "labor")["done"] is False
    assert c.post("/api/company/setup/progress", json={"sheet": "nope", "action": "saved"}).status_code == 422
    # a company that chose $1 placeholders keeps its choice
    settings_mod.update_settings(stub_mode="flat")
    c.post("/api/company/setup/progress", json={"sheet": "markups", "action": "saved"})
    assert settings_mod.get_settings()["stub_mode"] == "flat"
    v = c.post("/api/company/setup/progress", json={"sheet": "first_bid", "action": "saved"}).json()
    assert v["finished"] is True


def test_the_checklist_dismisses_and_the_sidebar_counts_the_same_items(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    c = _admin()
    v = c.get("/api/company/setup").json()
    assert company_setup.open_items() == v["open"]
    v = c.post("/api/company/setup/checklist", json={"dismissed": True}).json()
    assert v["dismissed"] is True and company_setup.open_items() == []
    v = c.post("/api/company/setup/checklist", json={"dismissed": False}).json()
    assert v["dismissed"] is False and company_setup.open_items() == v["open"]
    # Library › Setup is the same list (one counter, audit area 1 #1)
    lib = c.get("/api/library/estimating-setup").json()
    assert [s["id"] for s in lib["steps"]] == [i["id"] for i in v["checklist"]]
    assert [s["done"] for s in lib["steps"]] == [i["done"] for i in v["checklist"]]


def test_sample_prices_are_a_demo_setting_off_for_a_new_company(tmp_path, monkeypatch):
    """Michael 2026-12-04: a real customer imports its own prices; the sample kits are for his demo version only."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.delenv("OTP_DEMO_SAMPLE_PRICES", raising=False)
    c = _admin()
    v = c.get("/api/company/setup").json()
    assert v["demo_samples"] is False and v["kits"] == []
    r = c.post("/api/company/setup/sample-kit", json={"trades": ["paint"]})
    assert r.status_code == 403 and "import" in r.json()["detail"]
    settings_mod.update_settings(demo_sample_prices="maybe")                       # not a choice: stays off
    assert settings_mod.get_settings()["demo_sample_prices"] == "off"
    settings_mod.update_settings(demo_sample_prices="on")                          # the company setting turns it on
    v = c.get("/api/company/setup").json()
    assert v["demo_samples"] is True and "paint" in v["kits"]
    settings_mod.update_settings(demo_sample_prices="off")
    monkeypatch.setenv("OTP_DEMO_SAMPLE_PRICES", "1")                          # or the server's env flag
    assert c.get("/api/company/setup").json()["demo_samples"] is True


def test_a_sample_kit_is_labeled_counted_and_replacing_a_price_makes_it_yours(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_DEMO_SAMPLE_PRICES", "1")
    c = _admin()
    r = c.post("/api/company/setup/sample-kit", json={"trades": ["Paint", "underwater basket weaving"]}).json()
    rows = company_setup.kit_rows("paint")
    assert r["added"] == len(rows) and r["no_kit"] == ["underwater basket weaving"]
    assert c.post("/api/company/setup/sample-kit", json={"trades": ["paint"]}).json()["added"] == 0   # idempotent
    book = costbook.load()["items"]
    assert all(book[x["id"]]["sample"] is True and "Sample" in book[x["id"]]["vendor"] for x in rows)
    v = c.get("/api/company/setup").json()
    assert _item(v, "samples")["count"] == len(rows) and _item(v, "prices")["done"] is False
    assert _sheet(v, "cost_data")["status"] == "needs"
    first = rows[0]
    costbook.put("items", first["id"], {k: val for k, val in book[first["id"]].items() if k != "sample"})
    assert costbook.load()["items"][first["id"]].get("sample") is True        # an editor unaware of the flag keeps it
    costbook.put("items", first["id"], {**book[first["id"]], "unit_cost": 0.31})
    assert "sample" not in costbook.load()["items"][first["id"]]              # a typed price is the company's own
    v = c.get("/api/company/setup").json()
    assert _item(v, "samples")["count"] == len(rows) - 1 and _item(v, "prices")["done"] is True
    r = c.delete("/api/company/setup/sample-kit").json()
    assert r["removed"] == len(rows) - 1 and first["id"] in costbook.load()["items"]
    assert "samples" not in [i["id"] for i in r["setup"]["checklist"]]
    # every kit is fictional, priced, in a known unit, and its labor rides with its material (same code)
    for trade in company_setup.SAMPLE_KITS:
        for row in company_setup.kit_rows(trade):
            assert row["unit_cost"] > 0 and row["sample"] and row["unit"]


def test_a_line_priced_from_a_sample_blocks_client_documents():
    pricing = {"lines": [{"id": "l1", "item": "Wall paint, two coats", "extended": 120.0, "matched_by": "costbook",
                          "sample_price": True},
                         {"id": "l2", "item": "Ceiling paint", "extended": 50.0, "matched_by": "override", "sample_price": True}],
               "totals": {}}
    out = readiness.compute(WorksheetModel(project_id="p"), {"name": "T"}, pricing=pricing)
    check = next(c for c in out["checks"] if c["key"] == "sample_prices")
    assert check["status"] == "block" and "1 line(s)" in check["detail"] and "Wall paint" in check["detail"]


def test_the_company_minimum_margin_warns_below_it():
    settings_mod.update_settings(min_margin_pct=25)
    pricing = {"lines": [], "totals": {"lm_margin_pct": 18.0}}
    out = readiness.compute(WorksheetModel(project_id="p", labor_margin_pct=20, material_margin_pct=15), {"name": "T"}, pricing=pricing)
    check = next(c for c in out["checks"] if c["key"] == "margin")
    assert check["status"] == "warn" and "below the company minimum of 25%" in check["detail"]
    assert settings_mod.update_settings(min_margin_pct=120)["min_margin_pct"] == 25.0   # a margin of 100+ is refused


def test_the_markup_example_is_the_estimate_engine_and_rounding_seeds_new_estimates():
    values = {"default_labor_margin_pct": 30, "default_material_margin_pct": 25, "default_tax_rate_pct": 6,
              "default_freight_rate_pct": 2, "default_overhead_pct": 5, "default_profit_pct": 8, "default_bond_pct": 1,
              "default_round_to": 100}
    ex = TestClient(main.app).post("/api/company/setup/markup-example",
                                   json={"values": values, "material": 6000, "labor": 4000}).json()
    model = WorksheetModel(project_id="x", labor_margin_pct=30, material_margin_pct=25, tax_rate_pct=6, freight_rate_pct=2,
                           overhead_pct=5, profit_pct=8, bond_pct=1, round_to=100)
    want = markup.rollup(model, {"labor": 4000, "material": 6000}, {"travel_cost": 0.0}, markup.default_stack(model, {}))
    assert ex["bid_total"] == want["bid_total"] and ex["bid_total"] % 100 == 0
    assert [s["id"] for s in ex["steps"]][:1] == ["freight"] and ex["steps"][-1]["id"] == "round"
    assert ex["steps"][-1]["total"] == ex["bid_total"]
    settings_mod.update_settings(default_round_to=50)
    assert WorksheetModel(project_id="new").round_to == 50.0
    inst = TestClient(main.app).post("/api/company/setup/markup-example", json={
        "values": {"pricing_method": "installed", "installed_margin_pct": 20, "installed_tax_pct": 0, "default_round_to": 0},
        "material": 6000, "labor": 4000}).json()
    assert inst["method"] == "installed" and inst["bid_total"] == 12500.0


def test_the_trade_preview_says_what_each_trade_sets_up():
    body = TestClient(main.app).get("/api/company/setup/trade-preview").json()
    import trade_catalog
    assert set(body["trades"]) == {t.id for t in trade_catalog.TRADES}
    assert "Floor finishes, room by room" in body["trades"]["flooring"]["ai_takeoffs"]
    assert body["trades"]["flooring"]["ai_takeoffs"] != body["trades"]["electrical"]["ai_takeoffs"]
    assert body["trades"]["paint"]["sample_items"] and "area" in body["trades"]["paint"]["measures"]
    # nothing of another trade: electrical previews no floor takeoff
    assert not any("Floor" in x for x in body["trades"]["electrical"]["ai_takeoffs"])
    # the measures come from the catalog: a roofer counts drains as well as measuring the field and the edges
    assert body["trades"]["roofing"]["measures"][:3] == ["area", "linear", "count"]
    assert "count" in body["trades"]["electrical"]["measures"] and "linear" in body["trades"]["electrical"]["measures"]
    for t in trade_catalog.TRADES:
        assert t.measure in t.measures and set(t.measures) <= {"area", "linear", "count", "volume"}, t
        assert body["trades"][t.id]["measures"][:len(t.measures)] == list(t.measures)


def test_setup_settings_validate():
    s = settings_mod.update_settings(company_region="uk", trade_role="both", primary_trade="paint", setup_sheet="labor",
                                     setup_skipped=["team", "bogus"], setup_checklist="dismissed 2026-10-31T10:00:00Z")
    assert (s["company_region"], s["trade_role"], s["primary_trade"], s["setup_sheet"], s["setup_skipped"],
            s["setup_checklist"]) == ("uk", "both", "paint", "labor", ["team"], "dismissed 2026-10-31T10:00:00Z")
    s = settings_mod.update_settings(company_region="mars", trade_role="boss", setup_sheet="x", setup_checklist="<script>")
    assert (s["company_region"], s["trade_role"], s["setup_sheet"], s["setup_checklist"]) == (
        "uk", "both", "labor", "dismissed 2026-10-31T10:00:00Z")


def test_one_progress_count_and_steps_tick_only_on_real_work(tmp_path, monkeypatch):
    """e2e P1-3: the setup header, sidebar, dashboard, Library and Settings counted differently; Labor ticked after a
    price import that only had labor prices; Team ticked with nobody added."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    import config
    import hosted_workspace
    monkeypatch.setattr(hosted_workspace, "enabled", lambda: True)   # the Team sheet is a hosted workspace's
    monkeypatch.setattr(config, "ROSTER", {k: v for k, v in config.ROSTER.items() if v == "precon_manager"})   # a company of one
    c = _admin()
    v = c.get("/api/company/setup").json()
    assert v["hosted_workspace"] is True and [s["id"] for s in v["sheets"]] == list(company_setup.SHEETS)
    assert v["progress"] == {"done": sum(i["done"] for i in v["checklist"]), "total": len(v["checklist"]), "left": len(v["open"])}
    lib = c.get("/api/library/estimating-setup").json()
    assert sum(s["done"] for s in lib["steps"]) == v["progress"]["done"] and len(lib["steps"]) == v["progress"]["total"]
    # an imported list with labor prices is not a labor RATE
    costbook.put("items", "rl", {"name": "Fictional membrane labor", "code": "R-1", "unit": "sf", "unit_cost": 1.1, "category": "labor"})
    v = c.get("/api/company/setup").json()
    assert _item(v, "labor")["done"] is False and _sheet(v, "labor")["status"] == "none"
    assert "labor price" in _item(v, "labor")["detail"]
    costbook.put("labor_classes", "lc", {"name": "Roofer", "base_wage": 30})
    v = c.get("/api/company/setup").json()
    assert _item(v, "labor")["done"] is True and _sheet(v, "labor")["status"] == "done"
    # Team: passing through the sheet is not a team; "just me" or an invite request is the admin's own word
    v = c.post("/api/company/setup/progress", json={"sheet": "team", "action": "saved"}).json()
    assert _item(v, "team")["done"] is False and _sheet(v, "team")["status"] == "none"
    settings_mod.update_settings(setup_team="nonsense")
    assert settings_mod.get_settings()["setup_team"] == ""
    # the people listed on the sheet are kept (e2e4: a typed person vanished on Continue); empty rows and bad roles drop
    settings_mod.update_settings(setup_team_people=[{"name": " Pat Example ", "email": "pat@example.invalid", "role": "boss"}, {"name": "", "email": ""}])
    assert settings_mod.get_settings()["setup_team_people"] == [{"name": "Pat Example", "email": "pat@example.invalid", "role": "estimator"}]
    settings_mod.update_settings(setup_team_people="nonsense")
    assert len(settings_mod.get_settings()["setup_team_people"]) == 1
    settings_mod.update_settings(setup_team="solo")
    v = c.get("/api/company/setup").json()
    assert _item(v, "team")["done"] is True and _sheet(v, "team")["detail"] == "Just you for now"
    # every sheet ticks with its checklist item (Import with prices, Proposal with the letterhead)
    pairs = {"company": "company", "trades": "trades", "prices": "cost_data", "conditions": "conditions", "labor": "labor",
             "markups": "markups", "letterhead": "proposal", "team": "team", "first_bid": "first_bid"}
    for item, sheet in pairs.items():
        assert _item(v, item)["done"] == (_sheet(v, sheet)["status"] == "done"), item
    # the letterhead item names what is missing (e2e P2: "logo and address" after the address was typed)
    settings_mod.update_settings(company_address="1 Example Way, Testville")
    v = c.get("/api/company/setup").json()
    assert _item(v, "letterhead")["label"] == "Letterhead: add your logo"
    # markups the company saved are listed, so the Markups sheet shows an unsaved tax as blank, not the 6 % fallback
    assert "default_tax_rate_pct" not in v["saved_markups"]
    settings_mod.update_settings(default_tax_rate_pct=0)
    assert "default_tax_rate_pct" in c.get("/api/company/setup").json()["saved_markups"]


def test_outside_a_hosted_workspace_team_is_not_a_step_and_saved_team_answers_still_load(tmp_path, monkeypatch):
    """Owner 2026-12-04: the app on someone's own computer offers no Team (seats, roles, "Invite your team"); it is kept for
    hosted workspaces. The setup view leaves the Team sheet and its checklist item out and does not count them; a team
    answer saved earlier still loads and still counts once the workspace is hosted."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    import hosted_workspace
    monkeypatch.setattr(hosted_workspace, "enabled", lambda: False)
    settings_mod.update_settings(setup_team="requested", setup_sheet="team",
                                 setup_team_people=[{"name": "Pat Example", "email": "pat@example.invalid", "role": "estimator"}])
    c = _admin()
    v = c.get("/api/company/setup").json()
    assert v["hosted_workspace"] is False
    assert "team" not in [s["id"] for s in v["sheets"]] and "team" not in [i["id"] for i in v["checklist"]]
    assert "team" not in v["open"] and v["resume"] != "team"
    assert v["progress"]["total"] == len(v["checklist"])
    lib = c.get("/api/library/estimating-setup").json()
    assert "team" not in [s.get("id") for s in lib["steps"]] and len(lib["steps"]) == v["progress"]["total"]
    assert settings_mod.get_settings()["setup_team_people"][0]["email"] == "pat@example.invalid"   # kept, not dropped
    monkeypatch.setattr(hosted_workspace, "enabled", lambda: True)
    v = c.get("/api/company/setup").json()
    assert _item(v, "team")["done"] is True and _sheet(v, "team")["status"] == "done" and v["resume"] == "team"


def test_markups_never_set_say_the_defaults_that_price_every_estimate(tmp_path, monkeypatch):
    """Retest 2026-12-16: "Set markups and tax" read To do while a new company's 30% labor margin, 30% material margin and
    2% freight applied in every bid total. Until markups are saved, the check and the Markups sheet say the defaults are
    in use, with their numbers; the default values themselves are unchanged."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    c = _admin()
    v = c.get("/api/company/setup").json()
    item = _item(v, "markups")
    assert item["done"] is False and item["sheet"] == "markups"
    assert item["defaults"] == {"labor_margin_pct": 30.0, "material_margin_pct": 30.0, "freight_rate_pct": 2.0, "tax_rate_pct": 0.0}
    assert item["detail"] == "Using the default markups: 30% labor margin, 30% material margin, 2% freight, no sales tax"
    assert _sheet(v, "markups")["status"] == "progress" and _sheet(v, "markups")["detail"] == item["detail"]
    # the same numbers a new estimate starts with
    new = WorksheetModel(project_id="new")
    assert (new.labor_margin_pct, new.material_margin_pct, new.freight_rate_pct, new.tax_rate_pct) == (30.0, 30.0, 2.0, 0.0)
    # once saved, the check is done and says nothing of defaults
    settings_mod.update_settings(default_tax_rate_pct=6)
    v = c.get("/api/company/setup").json()
    assert _item(v, "markups")["done"] is True and "defaults" not in _item(v, "markups")
    assert _sheet(v, "markups")["status"] == "done"


def test_the_setup_view_says_whether_the_time_zone_was_chosen(tmp_path, monkeypatch):
    """The time zone is Eastern by default (settings.DEFAULTS); More settings preset it for a Canadian company that never chose
    one (tester W24). The view says whether the company saved one, so the sheet presets only what the region settles."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    c = _admin()
    assert c.get("/api/company/setup").json()["time_zone_saved"] is False
    settings_mod.update_settings(time_zone="America/Vancouver")
    assert c.get("/api/company/setup").json()["time_zone_saved"] is True
