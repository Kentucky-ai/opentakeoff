"""Actual company-cost pricing and orders keep package responsibility and identity."""
import copy
import pytest
import costbook
import po
import bidsheet_export
import proposal_export
import estimate_diff
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import ScopeItem, Measure, EstimateLine, BuildupComponent, BidAlternate
from test_assembly_library import client


def setup(client, ownership="contractor"):
    client.put("/api/projects/p1/work-packages",json={"base_version":0,"active_work_package_id":"paint",
        "work_packages":[{"id":"paint","label":"Paint","trade":"paint","scope_ownership":ownership},
                         {"id":"floor","label":"Floor","trade":"flooring"}]}).raise_for_status()
    model = pipeline.load_model("p1")
    model.scope_items = [ScopeItem(id="paint-scope",finish_tag="A1",trade="paint",work_package_id="paint",measure=Measure(area_sf=139)),
                        ScopeItem(id="floor-scope",finish_tag="A1",trade="flooring",work_package_id="floor",measure=Measure(count=1))]
    model.estimate_lines = []
    for identity, role, category, unit, qty, rate, scope in [("board","finish","material","sheet",20,10,"paint-scope"),
        ("crew","labor","labor","hr",4,25,"paint-scope"),("lift","equipment","equipment","day",1,50,"paint-scope"),
        ("floor","finish","material","each",1,7,"floor-scope")]:
        costbook.put("items",identity,{"name":"Fictional "+identity,"category":category,"unit":unit,"unit_cost":rate})
        model.estimate_lines.append(EstimateLine(id=identity,scope_item_ref=scope,finish_tag="A1",role=role,
            item="Fictional "+identity,unit=unit,qty=qty,cost_item_ref=identity))
    pipeline.save_model("p1",model)
    return pipeline.model_bytes("p1")


def price(client):
    response = client.post("/api/projects/p1/priced-estimate")
    response.raise_for_status()
    return response.json()


def responsibility(client, value):
    packages = client.get("/api/projects/p1/capabilities").json()
    packages["work_packages"][0]["scope_ownership"] = value
    client.put("/api/projects/p1/work-packages",json={"base_version":packages["version"],
        "active_work_package_id":"paint","work_packages":packages["work_packages"]}).raise_for_status()


@pytest.mark.parametrize("ownership, expected, owner, others, pending",[
    ("contractor",[200,100,50,7],False,False,False),
    ("owner_furnished",[None,100,50,7],True,False,False),
    ("by_others",[None,None,None,7],False,True,False),
    ("unresolved",[None,None,None,7],False,False,True)])
def test_responsibility_changes_costs_and_orders_without_changing_saved_quantities(client,ownership,expected,owner,others,pending):
    before = setup(client,ownership)
    result = price(client)
    lines = {row["id"]:row for row in result["lines"]}
    assert [lines[key]["extended"] for key in ("board","crew","lift","floor")] == expected
    assert lines["board"]["qty"] == 20 and lines["board"]["unit"] == "sheet"
    assert lines["board"]["by_owner"] == owner
    assert lines["board"].get("by_others",False) == others
    assert lines["board"].get("responsibility_pending",False) == pending
    assert pipeline.model_bytes("p1") == before
    assert result["totals"]["unpriced"] == (3 if pending else 0)
    orders = po.build_pos("p1",priced=result)
    items = {row["item"] for order in orders["orders"] for row in order["lines"]}
    expected_items = {"Fictional floor"} if others or pending else {"Fictional floor","Fictional lift"} if owner else {"Fictional board","Fictional lift","Fictional floor"}
    assert items == expected_items
    rows = bidsheet_export.build_rows(pipeline.load_model("p1"), result, None)
    board_row = next(row for row in rows if row.get("description", "").startswith("Fictional board"))
    if others:
        assert "[by others]" in board_row["description"]
    if pending:
        assert "[resolve responsibility]" in board_row["description"]
    context = proposal_export.build_context(pipeline.load_model("p1"), {"name":"Fictional project"}, {}, result)
    assert any("unresolved responsibility" in warning for warning in context["warnings"]) == pending
    if others:
        assert [row["id"] for row in context["material_lines"]] == ["floor"]
        assert context["labor_lines"] == []


def test_scope_reference_cannot_borrow_a_same_tag_contractors_package(client):
    setup(client,"owner_furnished")
    model = pipeline.load_model("p1")
    model.estimate_lines[0].scope_item_ref = "missing-scope"
    pipeline.save_model("p1",model)
    line = next(row for row in price(client)["lines"] if row["id"] == "board")
    assert line["unit_price"] is None and line["responsibility_pending"]
    assert line["scope_ownership"] == "unresolved" and line["work_package_id"] == ""


def test_project_costs_do_not_inherit_active_by_others_package(client):
    setup(client,"by_others")
    model = pipeline.load_model("p1")
    model.estimate_lines[0].scope_item_ref = ""
    pipeline.save_model("p1",model)
    assert next(row for row in price(client)["lines"] if row["id"] == "board")["extended"] == 200


def test_submitted_bid_retains_captured_policy_until_explicit_live_comparison(client):
    setup(client,"owner_furnished")
    before = price(client)
    client.post("/api/projects/p1/status",json={"status":"submitted"}).raise_for_status()
    frozen = price(client)
    response = client.get("/api/projects/p1/capabilities")
    response.raise_for_status()
    packages = response.json()
    packages["work_packages"][0]["scope_ownership"] = "contractor"
    client.put("/api/projects/p1/work-packages",json={"base_version":packages["version"],
        "active_work_package_id":"paint","work_packages":packages["work_packages"]}).raise_for_status()
    assert price(client)["lines"] == frozen["lines"] == before["lines"]
    live = client.get("/api/projects/p1/priced-estimate?live=1").json()
    assert next(row for row in live["lines"] if row["id"] == "board")["extended"] == 200


@pytest.mark.parametrize("bad_link", ["missing_package", "wrong_trade"])
def test_invalid_package_binding_stays_unpriced_even_with_an_explicit_quote(client,bad_link):
    setup(client)
    model = pipeline.load_model("p1")
    if bad_link == "missing_package":
        model.scope_items[0].work_package_id = "missing"
    else:
        model.scope_items[0].trade = "electrical"
    model.finish_price_overrides = {"fictional board": 999}
    model.estimate_lines[0].owner_furnished = True
    pipeline.save_model("p1",model)
    result = price(client)
    line = next(row for row in result["lines"] if row["id"] == "board")
    assert line["extended"] is None and line["responsibility_pending"] and not line["by_owner"]
    assert result["totals"]["unpriced"] == 3


def test_frozen_contractor_bid_does_not_adopt_live_by_others_policy(client):
    setup(client)
    client.post("/api/projects/p1/status",json={"status":"submitted"}).raise_for_status()
    frozen = price(client)
    packages = client.get("/api/projects/p1/capabilities").json()
    packages["work_packages"][0]["scope_ownership"] = "by_others"
    client.put("/api/projects/p1/work-packages",json={"base_version":packages["version"],
        "active_work_package_id":"paint","work_packages":packages["work_packages"]}).raise_for_status()
    assert price(client)["lines"] == frozen["lines"]
    board = next(row for row in frozen["lines"] if row["id"] == "board")
    assert board["scope_ownership"] == "contractor" and board["extended"] == 200
    assert {row["item"] for order in po.build_pos("p1",priced=frozen)["orders"] for row in order["lines"]} == {"Fictional board","Fictional lift","Fictional floor"}


@pytest.mark.parametrize("ownership, expected",[("contractor", {"Fictional board","Fictional crew"}),
    ("owner_furnished", {"Fictional crew"}), ("by_others", set())])
def test_automatic_change_order_uses_captured_contractor_responsibility_and_rates(client,ownership,expected):
    setup(client,ownership)
    client.post("/api/projects/p1/status",json={"status":"submitted"}).raise_for_status()
    model = pipeline.load_model("p1")
    model.estimate_lines[0].qty += 2
    model.estimate_lines[1].qty += 2
    pipeline.save_model("p1",model)
    costbook.put("items","board",{"name":"Fictional board","category":"material","unit":"sheet","unit_cost":999})
    response = client.post("/api/projects/p1/change-orders",json={"from_takeoff":True})
    if not expected:
        # all of it by others: nothing to bill, so no (empty) order is written (research plan 0.1, B58)
        assert response.status_code == 409 and response.json()["detail"]["code"] == "nothing_changed"
        assert client.get("/api/projects/p1/change-orders").json()["orders"] == []
        return
    response.raise_for_status()
    rows = response.json()["lines"]
    assert {row["description"] for row in rows} == expected
    assert all(float(row["unit_cost"]) == (10 if row["description"] == "Fictional board" else 25) for row in rows)


@pytest.mark.parametrize("before, after",[("contractor","owner_furnished"), ("owner_furnished","by_others"),
    ("by_others","owner_furnished"), ("by_others","unresolved")])
def test_responsibility_transfer_is_visible_even_when_costs_are_equal_and_refuses_automatic_order(client,before,after):
    setup(client,before)
    client.post("/api/projects/p1/status",json={"status":"submitted"}).raise_for_status()
    responsibility(client,after)
    diff = client.get("/api/projects/p1/estimate-diff").json()
    assert any(row.get("responsibility_changed") for row in diff["lines"])
    response = client.post("/api/projects/p1/change-orders",json={"from_takeoff":True})
    assert response.status_code == 409 and "responsibility changed" in response.text
    assert client.get("/api/projects/p1/change-orders").json()["orders"] == []


def test_unresolved_submitted_responsibility_refuses_automatic_orders(client):
    setup(client,"unresolved")
    client.post("/api/projects/p1/status",json={"status":"submitted"}).raise_for_status()
    model = pipeline.load_model("p1")
    model.estimate_lines[0].qty += 2
    pipeline.save_model("p1",model)
    response = client.post("/api/projects/p1/change-orders",json={"from_takeoff":True})
    assert response.status_code == 409 and "unresolved package responsibility" in response.text


def test_resolving_a_material_selection_is_not_a_scope_transfer_or_a_new_frozen_rate(client):
    setup(client)
    model = pipeline.load_model("p1")
    model.estimate_lines[0].item = "Unselected authored material"
    model.estimate_lines[0].cost_item_ref = ""
    model.estimate_lines[0].price_tbd = True
    pipeline.save_model("p1",model)
    client.post("/api/projects/p1/status",json={"status":"submitted"}).raise_for_status()
    model.estimate_lines[0].qty += 2
    model.finish_price_overrides = {"unselected authored material": 999}
    pipeline.save_model("p1",model)
    response = client.post("/api/projects/p1/change-orders",json={"from_takeoff":True})
    response.raise_for_status()
    row = next(row for row in response.json()["lines"] if row["description"] == "Unselected authored material")
    assert row["unit_cost"] is None


@pytest.mark.parametrize("ownership, amount, unpriced",[("contractor",70,0),("owner_furnished",50,0),
    ("by_others",0,0),("unresolved",0,2)])
def test_alternate_costs_and_missing_price_counts_reuse_package_policy(client,ownership,amount,unpriced):
    setup(client,ownership)
    model = pipeline.load_model("p1")
    model.alternates = [BidAlternate(id="add",label="Authored extra scope")]
    model.scope_items[0].buildup = [BuildupComponent(key="material",item="Fictional board",role="finish",
        basis="count",unit="sheet",coverage=1,cost_item_ref="board"),
        BuildupComponent(key="labor",item="Fictional crew",role="labor",basis="count",unit="hr",coverage=1,cost_item_ref="crew")]
    model.scope_items[0].measure = Measure(count=2)
    from modules.estimator_guide.model import AlternateMeasure
    model.scope_items[0].alternate_measures = [AlternateMeasure(alternate="add",count=4)]
    pipeline.save_model("p1",model)
    original = pipeline.model_bytes("p1")
    alternate = price(client)["alternates"][0]
    assert alternate["total"] == amount and alternate["unpriced"] == unpriced
    assert {row["scope_item_ref"] for row in alternate["lines"]} == {"paint-scope"}
    assert all(row["scope_ownership"] == ownership for row in alternate["lines"])
    assert pipeline.model_bytes("p1") == original


@pytest.mark.parametrize("ownership", ["owner_furnished","by_others","unresolved"])
def test_exclusion_does_not_erase_unresolved_material_selection(client,ownership):
    setup(client,ownership)
    model = pipeline.load_model("p1")
    model.estimate_lines[0].item = "Unselected authored material"
    model.estimate_lines[0].cost_item_ref = ""
    model.estimate_lines[0].price_tbd = True
    pipeline.save_model("p1",model)
    line = next(row for row in price(client)["lines"] if row["id"] == "board")
    assert line["price_tbd"] and line["extended"] is None and line["qty"] == 20


def test_labor_only_by_others_scope_is_not_promised_as_a_default_proposal_inclusion(client):
    setup(client,"by_others")
    model = pipeline.load_model("p1")
    model.estimate_lines = [row for row in model.estimate_lines if row.role == "labor" or row.id == "floor"]
    pipeline.save_model("p1",model)
    context = proposal_export.build_context(model, {"name":"Fictional project"}, {}, price(client))
    condition = next(row for row in context["conditions"] if row["scope_item_ref"] == "paint-scope")
    assert condition["allowance"] == "Work by others — excluded from contractor costs"
    assert not any("paint" in row.lower() for row in context["inclusions"])


def test_legacy_empty_trade_is_flooring_but_never_adopts_a_foreign_package(client):
    setup(client)
    model=pipeline.load_model('p1')
    for scope in model.scope_items:
        scope.trade=''
    pipeline.save_model('p1',model)
    rows={line['id']:line for line in price(client)['lines']}
    assert rows['floor']['extended']==7
    assert not rows['floor']['responsibility_pending']
    assert rows['board']['extended'] is None and rows['board']['responsibility_pending']
    assert rows['crew']['extended'] is None and rows['crew']['responsibility_pending']


# Trade check 2026-10-30: every trade condition drawn while the Flooring suite was active was booked to Flooring, and
# every one of its lines read "Who supplies this is not set" at $0 with no way to move it.
PACKAGES = {"flooring": {"id": "flooring", "label": "Flooring", "trade": "flooring", "suite_id": "flooring", "scope_ownership": "contractor"},
            "acoustical-ceiling": {"id": "acoustical-ceiling", "label": "Acoustical ceiling", "trade": "acoustical ceiling", "scope_ownership": "by_others"},
            "doors_windows": {"id": "doors_windows", "label": "Doors & Windows", "trade": "doors_windows", "suite_id": "doors_windows", "scope_ownership": "contractor"}}


def _policy(trade, booked, packages=PACKAGES):
    import package_cost_policy
    scope = ScopeItem(id="s", finish_tag="X-1", trade=trade, work_package_id=booked, measure=Measure(area_sf=10))
    line = EstimateLine(id="EL-1", scope_item_ref="s", item="Fictional item", role="finish", unit="sf", qty=10)
    return package_cost_policy.for_line(line, {"s": scope}, packages, "material")


def test_a_trade_condition_booked_to_another_trades_package_takes_its_own_trades_package():
    policy = _policy("acoustical ceiling", "flooring")
    assert policy["work_package_id"] == "acoustical-ceiling" and policy["by_others"] and not policy["responsibility_pending"]
    # the company trade "doors and windows" is the Doors & Windows package, booked there or not
    assert _policy("doors and windows", "doors_windows")["scope_ownership"] == "contractor"
    assert _policy("doors and windows", "flooring")["work_package_id"] == "doors_windows"


def test_general_owns_a_trade_with_no_package_of_its_own_and_nothing_else_is_guessed():
    general = {**PACKAGES, "general": {"id": "general", "label": "General", "trade": "general", "scope_ownership": "contractor"}}
    assert _policy("roofing", "general", general)["work_package_id"] == "general"
    assert _policy("roofing", "flooring", general)["work_package_id"] == "general"
    assert _policy("roofing", "flooring")["responsibility_pending"]            # no roofing package and no General
    assert _policy("roofing", "missing", general)["responsibility_pending"]    # a missing package is never guessed
