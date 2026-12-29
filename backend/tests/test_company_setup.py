"""Company setup (owner 2026-10-18: "when someone creates a new workspace do they scope what they do company information
address etc and what work they bid and where do they input thier labor and material pricing and margins ... wouldnt that
make things more determinate"): the settings the first-run walk-through saves, the markups a NEW estimate starts with,
the proposal wording for a non-flooring trade, and the company block the assistant reads every turn."""
import costbook
import proposal_export as px
import settings as settings_mod
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel
from test_proposal_export import PRICING, _model


def test_setup_keys_round_trip_and_markups_are_capped():
    s = settings_mod.update_settings(company_license="KY-12345", service_area="Kentucky, southern Indiana",
                                     terms_text="Net 30.", setup_done="2026-10-18T22:00:00Z",
                                     default_labor_margin_pct=35, default_tax_rate_pct="6.5",
                                     default_material_margin_pct=96)          # a 96% margin is a typo, not a markup
    assert (s["company_license"], s["service_area"], s["terms_text"], s["setup_done"]) == (
        "KY-12345", "Kentucky, southern Indiana", "Net 30.", "2026-10-18T22:00:00Z")
    assert (s["default_labor_margin_pct"], s["default_tax_rate_pct"], s["default_material_margin_pct"]) == (35.0, 6.5, 30.0)


def test_a_new_estimate_starts_at_the_company_markups_and_a_saved_one_keeps_its_own():
    saved = WorksheetModel(project_id="old", tax_rate_pct=6.0).model_dump(mode="json")   # an estimate that carries its own 6%
    assert (saved["labor_margin_pct"], saved["tax_rate_pct"], saved["freight_rate_pct"]) == (30.0, 6.0, 2.0)
    settings_mod.update_settings(default_labor_margin_pct=25, default_material_margin_pct=20, default_tax_rate_pct=7,
                                 default_freight_rate_pct=0, default_overhead_pct=10, default_bond_pct=1.5)
    new = WorksheetModel(project_id="new")
    assert (new.labor_margin_pct, new.material_margin_pct, new.tax_rate_pct, new.freight_rate_pct,
            new.overhead_pct, new.contingency_pct, new.bond_pct) == (25.0, 20.0, 7.0, 0.0, 10.0, 0.0, 1.5)
    old = WorksheetModel.model_validate(saved)
    assert (old.labor_margin_pct, old.tax_rate_pct, old.overhead_pct) == (30.0, 6.0, 0.0)


def test_setup_profit_seeds_a_new_estimate_and_unset_prices_as_before():
    """UX audit #77: company setup asks for profit beside the margins. Unset it is 0, so nothing prices differently."""
    assert WorksheetModel(project_id="before").profit_pct == 0.0
    settings_mod.update_settings(default_profit_pct=8)
    assert settings_mod.get_settings()["default_profit_pct"] == 8.0
    assert WorksheetModel(project_id="after").profit_pct == 8.0
    settings_mod.update_settings(default_profit_pct=250)   # out of range: refused, the saved value stays
    assert WorksheetModel(project_id="capped").profit_pct <= 100.0


def _ctx(record, settings):
    import pricing as pricing_mod
    return px.build_context(_model(), record, settings, pricing_mod.price_model(_model(), PRICING))


def test_a_flooring_job_keeps_division_9_and_another_trade_does_not():
    s = {**settings_mod.DEFAULTS, "trades_in_scope": ["plumbing"], "terms_text": "Payment net 30 days.",
         "company_license": "M-7781"}
    floor = _ctx({"name": "T"}, s)                     # a record older than work packages is a flooring project
    assert floor["flooring_project"] is True
    assert "{{trade_label}} — {{scope_line}}." in px.template_body(floor)       # the project's trades, by merge field
    assert "Division 9 flooring" in px.render_html(floor)
    general = {"name": "T", "work_packages": [{"id": "general", "label": "General", "trade": "general"}],
               "active_work_package_id": "general"}
    ctx = _ctx(general, s)
    assert ctx["flooring_project"] is False and "Division 9 flooring" not in px.template_body(ctx)
    html = px.render_html(ctx)
    assert "Division 9" not in html
    assert "<h2>Terms and conditions</h2>" in html and "Payment net 30 days." in html
    assert "License M-7781" in html


def test_no_terms_prints_no_heading():
    html = px.render_html(_ctx({"name": "T"}, dict(settings_mod.DEFAULTS)))
    assert "Terms and conditions" not in html and "License" not in html


def test_the_assistant_drafts_company_setup_and_saves_nothing():
    """tester 2026-10-19: "they can just chat with the agent and set it all up". The tool hands the browser the fields to
    open the walk-through with; company settings stay admin-only, so nothing is written by the call."""
    import agent_tools
    before = settings_mod.get_settings()
    args = {"company_name": "Acme Electric", "trades": ["electrical"], "default_labor_margin_pct": 28,
            "prices": [{"name": "Duplex receptacle labor", "category": "labor", "unit": "ea", "unit_cost": 32.5}], "terms_text": ""}
    out = agent_tools._h_company_setup_draft(None, args, "http://x", "t", [])
    assert out["json"]["opened"] is True and "terms_text" not in out["json"]["draft"]
    assert agent_tools.ui_link("draft_company_setup", args, out, "") == {"kind": "company_setup", "draft": out["json"]["draft"]}
    assert settings_mod.get_settings() == before
    spec = agent_tools.BY_NAME["draft_company_setup"]
    assert spec["scoped"] is False and spec["kind"] == "read"


def test_a_project_made_without_packages_follows_the_company_trades(tmp_path, monkeypatch):
    """Live 2026-10-19 (tester): a project the assistant or the API creates with no packages was a legacy Flooring project
    for every company. It now follows the trades saved in company setup; nothing saved is General only, never Flooring
    (owner 2026-10-31: "Why do we show them flooring at all if they didn't select flooring?")."""
    from fastapi.testclient import TestClient
    import main
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    client = TestClient(main.app)
    first = client.post("/api/projects", json={"name": "Before setup"}).json()
    assert [p["id"] for p in store.get_project(first["id"])["work_packages"]] == ["general"]
    import suites
    assert not suites.is_available("flooring", first["id"])
    settings_mod.update_settings(trades_in_scope=["plumbing", "electrical"])
    pid = client.post("/api/projects", json={"name": "Clinic"}).json()["id"]
    rec = store.get_project(pid)
    # owner 2026-10-31: picked Plumbing and Electrical are trades of their own, not folded into General
    assert [p["trade"] for p in rec["work_packages"]] == ["general", "plumbing", "electrical"]
    # it opens on the company's trade, not General (tester 2026-12-15); General only for a company that picked none
    assert rec["active_work_package_id"] == "plumbing"
    assert store.get_project(first["id"])["active_work_package_id"] == "general"
    # the company's own trades only: no flooring for a company that did not pick it
    assert not suites.is_available("flooring", pid) and suites.is_available("plumbing", pid)
    assert suites.is_available("electrical", pid)
    settings_mod.update_settings(trades_in_scope=["flooring", "paint"])
    rec = store.get_project(client.post("/api/projects", json={"name": "Hotel"}).json()["id"])
    # one Scope (2026-10-21): every company trade not part of General is a trade of the bid, Paint included
    assert [p["trade"] for p in rec["work_packages"]] == ["general", "flooring", "paint"]


def test_a_fresh_company_new_estimate_has_no_sales_tax_until_it_types_a_rate():
    """The Markups sheet shows tax as "Not set" and says blank means no tax: a new estimate must agree (owner/coordinator
    2026-11-20: a silent 6% would put a wrong number in a real bid)."""
    assert settings_mod.saved_value("default_tax_rate_pct") is None
    assert settings_mod.get_settings()["default_tax_rate_pct"] == 0.0
    assert WorksheetModel(project_id="fresh").tax_rate_pct == 0.0
    settings_mod.update_settings(default_tax_rate_pct=7.5)
    assert WorksheetModel(project_id="typed").tax_rate_pct == 7.5


def test_company_name_address_and_email_are_bounded_and_checked():
    settings_mod.update_settings(company_name="  Harbor   Pine  Builders ", company_address="12 Harbor St", company_email="Bids@Example.test")
    s = settings_mod.get_settings()
    assert (s["company_name"], s["company_address"], s["company_email"]) == ("Harbor Pine Builders", "12 Harbor St", "Bids@Example.test")
    settings_mod.update_settings(company_name="A" * 121, company_address="B" * 301, company_email="not-an-email")
    s = settings_mod.get_settings()          # refused: the saved values stay
    assert (s["company_name"], s["company_address"], s["company_email"]) == ("Harbor Pine Builders", "12 Harbor St", "Bids@Example.test")
    settings_mod.update_settings(company_name="A" * 120, company_address="B" * 300)
    s = settings_mod.get_settings()
    assert (len(s["company_name"]), len(s["company_address"])) == (120, 300)
    for bad in ("a@b", "a b@c.test", "a@b.test, c@d.test", "@x.test", "x" * 250 + "@a.test"):
        settings_mod.update_settings(company_email=bad)
        assert settings_mod.get_settings()["company_email"] == "Bids@Example.test", bad
    settings_mod.update_settings(company_email="")   # clearing is allowed
    assert settings_mod.get_settings()["company_email"] == ""


def test_a_brand_new_company_first_estimate_prices_with_no_sales_tax(tmp_path, monkeypatch):
    """Integration 2026-11-20 (coordinator): a company that never typed a tax rate, its first project made through the API,
    its first estimate priced with one taxable material line: 0% and $0.00 tax, the bid is the material alone. Before
    sweep-01 a hidden 6% was added. Then the company types 8% and the next estimate taxes the same line 8%."""
    from fastapi.testclient import TestClient
    import costbook
    import main
    import pricing
    from modules.estimator_guide.model import EstimateLine
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    assert settings_mod.saved_value("default_tax_rate_pct") is None            # a brand-new company
    pid = TestClient(main.app).post("/api/projects", json={"name": "First job"}).json()["id"]
    costbook.put("items", "tile", {"name": "Taxable tile", "unit": "sf", "unit_cost": 10.0, "taxable": True})
    feed = {"source": "fictional feed", "stub": False, "currency": "USD", "items": {}}

    def first_estimate():
        m = WorksheetModel(project_id=pid, labor_margin_pct=0, material_margin_pct=0, freight_rate_pct=0,
                           scope_items=[{"id": "s", "finish_tag": "X"}],
                           estimate_lines=[EstimateLine(id="T", scope_item_ref="s", finish_tag="X", item="Taxable tile",
                                                        role="finish", unit="sf", qty=100)])
        return m, pricing.price_model(m, feed)["totals"]
    m, t = first_estimate()
    assert m.tax_rate_pct == 0.0 and t["tax"] == 0.0
    assert t["bid_total"] == t["hard_material_bid"] == 1000.0               # 100 sf x $10.00, nothing added
    settings_mod.update_settings(default_tax_rate_pct=8.0)
    m, t = first_estimate()
    assert m.tax_rate_pct == 8.0 and t["tax"] == 80.0 and t["bid_total"] == 1080.0


def test_ai_steps_follow_the_account_card_indexed_sets_and_model_runs(monkeypatch, tmp_path):
    import company_setup
    import ka_account
    import kentucky_ai
    import config
    import json
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(store, "list_projects", lambda: [{"id": p.name} for p in tmp_path.iterdir()])   # only this test's projects
    monkeypatch.setattr(kentucky_ai, "marketplace_open", lambda: False)
    assert not any(i["id"].startswith("ai_") for i in company_setup.checklist(company_setup.facts()))   # closed: not shown
    monkeypatch.setattr(kentucky_ai, "marketplace_open", lambda: True)
    monkeypatch.setattr(ka_account, "available", lambda: True)
    monkeypatch.setattr(ka_account, "signed_in", lambda: False)
    got = {i["id"]: i for i in company_setup.checklist(company_setup.facts())}
    assert [k for k in got if k.startswith("ai_")] == ["ai_signin", "ai_card", "ai_index", "ai_models"]
    assert not any(got[k]["done"] for k in got if k.startswith("ai_")) and got["ai_card"]["action"] == "add_card"
    assert "free" not in got["ai_card"]["detail"]   # no free pages until the platform says it has some
    monkeypatch.setattr(ka_account, "signed_in", lambda: True)
    monkeypatch.setattr(ka_account, "billing", lambda force=False: {"card_on_file": True})
    got = {i["id"]: i for i in company_setup.checklist(company_setup.facts())}
    assert got["ai_signin"]["done"] and got["ai_card"]["done"] and not got["ai_index"]["done"] and not got["ai_models"]["done"]
    # a ready set and a model read, kept in a project's index folder, tick the last two
    pdir = tmp_path / "ai-one"
    (pdir / "index" / "plan_models").mkdir(parents=True, exist_ok=True)
    (pdir / "project.json").write_text(json.dumps({"id": "ai-one", "name": "AI one"}))
    (pdir / "index" / "plan_indexer.json").write_text(json.dumps({"sets": {"k": {"state": "ready"}}}))
    (pdir / "index" / "plan_models" / "windows.json").write_text("{}")
    got = {i["id"]: i for i in company_setup.checklist(company_setup.facts())}
    assert got["ai_index"]["done"] and got["ai_models"]["done"]
