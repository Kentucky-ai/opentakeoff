"""My conditions: the company's reusable conditions, saved from jobs and made from price lists (condition_library.py).

All names, codes and prices here are fictional."""
import json

import pytest
from fastapi.testclient import TestClient

import condition_library as conditions
import config
import costbook
import main
import store
import users
from conftest import put_ann

TRADE_LIST = ('Item Code,Description,Unit,Material Cost,Labor Cost,Labor Hours,Waste %\n'
              'RF-1,Fictional laminated shingles,SQ,98.00,72.00,1.5,10\n'
              'RF-2,Fictional drip edge,LF,1.10,0.90,0.02,5\n'
              'RF-3,Fictional pipe boot,EA,14.00,22.00,0.4,0\n'
              'EL-1,Fictional duplex receptacle,EA,6.50,38.00,0.6,2\n'
              'EL-2,Fictional EMT conduit 3/4,LF,0.95,3.40,0.05,5\n'
              'SW-1,Fictional sidewalk concrete,CY,140.00,85.00,1.2,4\n'
              'DM-1,Fictional remove fixture,EA,,45,0.5,0\n')


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    for pid in ("p1", "p2"):
        folder = tmp_path / "projects" / pid
        folder.mkdir(parents=True)
        (folder / "project.json").write_text(json.dumps({"id": pid, "name": f"Fictional project {pid}"}))
    return TestClient(main.app)


def as_role(name):
    c = TestClient(main.app)
    c.cookies.set("spline_session", users.make_token(name))
    return c


def import_list(client):
    detected = costbook.preview("items", TRADE_LIST.encode(), "prices.csv")
    preview = costbook.preview("items", TRADE_LIST.encode(), "prices.csv", {**detected["mapping"], "name": "Description"})
    assert not preview["row_errors"], preview["row_errors"]
    assert costbook.commit(preview["preview_id"])["applied"]
    return preview["preview_id"]


def roofing_entry(**extra):
    return {"tag": "RF-9", "trade": "Roofing", "measure_kind": "area", "look": {"color": "#2563EB", "fill": "#2563eb", "hatch": "diag"},
            "params": {"height_ft": 0}, "pitch_rise": 6, **extra}


# ── the store ──────────────────────────────────────────────────────────────────

def test_create_dedupe_update_and_delete(client):
    made = client.post("/api/library/conditions", json=roofing_entry())
    assert made.status_code == 200, made.text
    entry = made.json()["condition"]
    assert made.json()["action"] == "created"
    assert (entry["trade"], entry["tag"], entry["measure_kind"], entry["pitch_rise"]) == ("roofing", "RF-9", "area", 6)
    assert entry["look"] == {"color": "#2563eb", "fill": "#2563eb", "hatch": "diag"} and entry["created_by"] == "Pat Manager"
    # same trade + the same tag in another spelling is the same condition: updated, never a second one
    again = client.post("/api/library/conditions", json={**roofing_entry(), "tag": "rf 9", "look": {"color": "#059669"}})
    assert again.json()["action"] == "updated" and again.json()["condition"]["id"] == entry["id"]
    assert again.json()["condition"]["look"]["color"] == "#059669"
    assert client.post("/api/library/conditions", json={**roofing_entry(), "tag": "rf 9", "look": {"color": "#059669"}}).json()["action"] == "unchanged"
    # the same tag in another trade is another condition
    assert client.post("/api/library/conditions", json={**roofing_entry(), "trade": "electrical", "measure_kind": "count"}).json()["action"] == "created"
    listed = client.get("/api/library/conditions").json()
    assert len(listed["conditions"]) == 2 and listed["trades"] == ["electrical", "roofing"] and listed["can_save"]
    assert [r["trade"] for r in client.get("/api/library/conditions", params={"trade": "roofing"}).json()["conditions"]] == ["roofing"]
    edited = client.put(f"/api/library/conditions/{entry['id']}", json={"name": "RF-9 Fictional cap sheet", "measure_kind": "linear"})
    assert edited.status_code == 200 and edited.json()["condition"]["measure_kind"] == "linear"
    clash = client.put(f"/api/library/conditions/{entry['id']}", json={"trade": "electrical"})
    assert clash.status_code == 409
    assert client.delete(f"/api/library/conditions/{entry['id']}").status_code == 200
    assert client.delete(f"/api/library/conditions/{entry['id']}").status_code == 404
    assert [r["trade"] for r in client.get("/api/library/conditions").json()["conditions"]] == ["electrical"]


@pytest.mark.parametrize("bad", [{"tag": ""}, {"trade": ""}, {"measure_kind": "weight"},
                                 {"pricing": {"kind": "list"}}, {"pricing": {"kind": "list", "item_id": "x", "waste_pct": 10}},
                                 {"pricing": {"kind": "list", "item_id": "../../etc"}}])
def test_bad_entries_are_refused(client, bad):
    assert client.post("/api/library/conditions", json={**roofing_entry(), **bad}).status_code == 422


def test_only_people_who_estimate_write_and_only_an_admin_or_the_saver_deletes(client):
    estimator, lead, owner = as_role("Sam Estimator"), as_role("Lee Lead"), as_role("Olive Owner")
    made = estimator.post("/api/library/conditions", json=roofing_entry())
    assert made.status_code == 200
    assert lead.post("/api/library/conditions", json={**roofing_entry(), "tag": "RF-10"}).status_code == 200
    assert owner.post("/api/library/conditions", json={**roofing_entry(), "tag": "RF-11"}).status_code == 403
    assert owner.get("/api/library/conditions").status_code == 200   # the read-only seat still reads
    entry_id = made.json()["condition"]["id"]
    assert lead.delete(f"/api/library/conditions/{entry_id}").status_code == 403    # not theirs, not an admin
    assert estimator.delete(f"/api/library/conditions/{entry_id}").status_code == 200
    lead_entry = [r for r in client.get("/api/library/conditions").json()["conditions"] if r["tag"] == "RF-10"][0]
    assert client.delete(f"/api/library/conditions/{lead_entry['id']}").status_code == 200   # the admin may
    # an agent token is never a writer
    import deps
    agent = TestClient(main.app)
    agent.cookies.clear()
    config.AGENT_TOKEN = "fictional-agent-token"
    try:
        r = agent.post("/api/library/conditions", json=roofing_entry(), headers={deps.AGENT_TOKEN_HEADER: "fictional-agent-token"})
        assert r.status_code == 403
    finally:
        config.AGENT_TOKEN = ""


@pytest.mark.anonymous
def test_anonymous_callers_are_refused(client):
    assert client.get("/api/library/conditions").status_code == 401
    assert client.post("/api/library/conditions", json=roofing_entry()).status_code == 401


def test_each_workspace_keeps_its_own_conditions(client, tmp_path, monkeypatch):
    client.post("/api/library/conditions", json=roofing_entry())
    assert len(conditions.list_entries()) == 1
    other = tmp_path / "other-company"
    other.mkdir()
    monkeypatch.setattr(config, "WORKSPACE_DIR", other)
    assert conditions.list_entries() == [] and client.get("/api/library/conditions").json()["conditions"] == []
    assert (tmp_path / "library" / "conditions.json").exists() and not (other / "library" / "conditions.json").exists()


# ── from a price-list import ─────────────────────────────────────────────────────

def test_import_to_conditions_maps_units_waste_labor_twins_and_names(client):
    preview_id = import_list(client)
    response = client.post("/api/library/conditions/from-items/preview", json={"preview_id": preview_id})
    assert response.status_code == 200, response.text
    rows = {s["tag"]: s for s in response.json()["suggestions"]}
    # labor twins ride with their material item; a labor-only row (a removal) is a condition of its own
    assert sorted(rows) == ["DM-1", "EL-1", "EL-2", "RF-1", "RF-2", "RF-3", "SW-1"]
    assert {t: rows[t]["measure_kind"] for t in rows} == {"RF-1": "area", "RF-2": "linear", "RF-3": "count", "EL-1": "count",
                                                          "EL-2": "linear", "SW-1": "volume", "DM-1": "count"}
    book = costbook.load()["items"]
    shingles = rows["RF-1"]
    assert shingles["name"] == "RF-1 Fictional laminated shingles" and shingles["unit"] == "sq"
    assert shingles["waste_pct"] == pytest.approx(0.10) and shingles["pricing"]["waste_pct"] == pytest.approx(0.10)   # a fraction
    assert book[shingles["item_id"]]["category"] == "material"
    assert book[shingles["labor_item_id"]]["category"] == "labor" and book[shingles["labor_item_id"]]["code"] == "RF-1"
    assert rows["DM-1"]["category"] == "labor" and rows["DM-1"]["labor_item_id"] == "" and rows["DM-1"]["waste_pct"] == 0
    assert all(s["needs_trade"] for s in rows.values())   # this list names no trade: the import step asks
    # the import's trade applies to every row; a row can still be given another trade
    picks = [{"item_id": rows[t]["item_id"]} for t in ("RF-1", "RF-2", "RF-3")] + \
            [{"item_id": rows[t]["item_id"], "trade": "electrical"} for t in ("EL-1", "EL-2")]
    made = client.post("/api/library/conditions/from-items", json={"items": picks, "trade": "roofing", "preview_id": preview_id})
    assert made.status_code == 200, made.text
    assert (made.json()["created"], made.json()["errors"]) == (5, [])
    saved = {r["tag"]: r for r in client.get("/api/library/conditions").json()["conditions"]}
    assert {t: saved[t]["trade"] for t in saved} == {"RF-1": "roofing", "RF-2": "roofing", "RF-3": "roofing", "EL-1": "electrical", "EL-2": "electrical"}
    assert saved["RF-1"]["pricing"] == {"kind": "list", "item_id": shingles["item_id"], "labor_item_id": shingles["labor_item_id"], "waste_pct": 0.1}
    assert saved["RF-1"]["source"] == "import" and saved["RF-1"]["name"] == "RF-1 Fictional laminated shingles"
    # each new one gets a look of its own within its trade (lines and counts: no hatch), so it reads the same on every job
    assert len({saved[t]["look"]["color"] for t in ("RF-1", "RF-2", "RF-3")}) == 3
    assert saved["RF-2"]["look"]["hatch"] == "solid" and saved["RF-1"]["look"]["hatch"] != "solid"
    # making them again updates nothing; a changed waste updates the one condition
    assert client.post("/api/library/conditions/from-items", json={"items": picks, "trade": "roofing"}).json()["unchanged"] == 5
    detected = costbook.preview("items", TRADE_LIST.replace(",1.5,10", ",1.5,12").encode(), "prices.csv")
    costbook.commit(costbook.preview("items", TRADE_LIST.replace(",1.5,10", ",1.5,12").encode(), "prices.csv",
                                     {**detected["mapping"], "name": "Description"})["preview_id"])
    redo = client.post("/api/library/conditions/from-items", json={"items": picks[:1], "trade": "roofing"}).json()
    assert redo["updated"] == 1 and redo["conditions"][0]["pricing"]["waste_pct"] == pytest.approx(0.12)
    assert len(client.get("/api/library/conditions").json()["conditions"]) == 5   # never a duplicate


def test_import_conditions_need_a_trade_and_never_take_a_labor_twin(client):
    import_list(client)
    book = costbook.load()["items"]
    twin = next(i for i in book.values() if i["code"] == "RF-1" and i["category"] == "labor")
    material = next(i for i in book.values() if i["code"] == "RF-2" and i["category"] == "material")
    result = client.post("/api/library/conditions/from-items", json={"items": [{"item_id": twin["id"]}, {"item_id": material["id"]}]}).json()
    assert result["created"] == 0 and len(result["errors"]) == 2
    assert "labor twin" in result["errors"][0]["message"] and "choose a trade" in result["errors"][1]["message"]
    # an uncommitted import has nothing to make conditions from yet
    detected = costbook.preview("items", TRADE_LIST.encode(), "prices.csv")
    assert client.post("/api/library/conditions/from-items/preview", json={"preview_id": detected["preview_id"]}).status_code == 409


def test_a_cost_code_names_the_trade_and_a_package_unit_asks_for_the_measure(client):
    import settings
    settings.update_settings(trades_in_scope=["electrical"])   # a company's codes are its own trades' (no fixed seed)
    codes = costbook.load()["cost_codes"]
    electrical = next(c for c in codes.values() if c["trade"] == "Electrical")
    costbook.put("items", "wire", {"name": "Fictional THHN wire", "code": "EL-9", "unit": "roll", "unit_cost": 80, "cost_code": electrical["id"]})
    suggestion = client.post("/api/library/conditions/from-items/preview", json={"item_ids": ["wire"]}).json()["suggestions"][0]
    assert suggestion["trade"] == "electrical" and not suggestion["needs_trade"]
    assert suggestion["needs_measure"] and suggestion["measure_kind"] == "count"


def test_conditions_from_assemblies(client):
    costbook.put("items", "paint", {"name": "Fictional paint", "unit": "gal", "unit_cost": 10})
    assembly = client.post("/api/library/templates/assembly", json={
        "name": "Fictional wall coating", "trade": "paint", "measure_kind": "linear", "params": {"height_ft": 9},
        "components": [{"cost_item_ref": "paint", "role": "finish", "basis": "formula", "qty_formula": "perimeter_lf * height_ft", "coverage": 100}]}).json()
    made = client.post("/api/library/conditions/from-assemblies", json={}).json()
    assert made["created"] == 1
    entry = made["conditions"][0]
    assert (entry["trade"], entry["measure_kind"], entry["params"], entry["tag"]) == ("paint", "linear", {"height_ft": 9.0}, "Fictional wall coating")
    assert entry["pricing"] == {"kind": "assembly", "assembly_id": assembly["id"], "assembly_name": "Fictional wall coating"}


# ── never do it twice: a job's condition is saved automatically ─────────────────

def job_condition(**extra):
    return {"id": "cnd-1", "finish_tag": "RF-7", "trade": "roofing", "measure_kind": "area", "created_via": "typed",
            "color": "#2563eb", "fill": "#2563eb", "hatch": "diag", "pitch_rise": 8, "params": {}, "buildup": [], **extra}


def test_a_condition_created_on_a_job_is_saved_and_its_pricing_follows(client):
    assert put_ann(client, {"conditions": [job_condition()], "shapes": []}).status_code == 200
    [entry] = client.get("/api/library/conditions").json()["conditions"]
    assert (entry["tag"], entry["trade"], entry["pitch_rise"], entry["source"]) == ("RF-7", "roofing", 8, "project")
    assert entry["origin"] == {"project_id": "p1", "condition_id": "cnd-1"} and entry["pricing"] == {"kind": "none"}
    # an unchanged save writes nothing new
    before = entry["updated_at"]
    assert put_ann(client, {"conditions": [job_condition()], "shapes": []}).status_code == 200
    assert client.get("/api/library/conditions").json()["conditions"][0]["updated_at"] == before
    # pricing it on the job (the "Price with" picker's price-list rows) updates the saved condition
    costbook.put("items", "shg", {"name": "Fictional shingles", "code": "RF-7", "unit": "sq", "unit_cost": 90, "suggested_waste": 10})
    rows = [{"key": "bu_a", "item": "Fictional shingles", "role": "finish", "unit": "sq", "basis": "area_sf", "cost_item_ref": "shg",
             "cost_category": "material", "waste_pct": 0.1, "origin": {"method": "company_assembly_v1", "reviewed": True}}]
    priced = job_condition(assembly_id="list:shg", assembly_name="RF-7 Fictional shingles", buildup=rows)
    assert put_ann(client, {"conditions": [priced], "shapes": []}).status_code == 200
    [entry] = client.get("/api/library/conditions").json()["conditions"]
    assert entry["pricing"]["kind"] == "list" and entry["pricing"]["item_id"] == "shg" and entry["pricing"]["waste_pct"] == 0.1
    assert entry["pricing"]["rows"][0]["cost_item_ref"] == "shg" and "key" not in entry["pricing"]["rows"][0]
    # the second project sees it; adding it there and saving does not duplicate it
    second = {**priced, "id": "cnd-9", "created_via": "library"}
    assert put_ann(client, {"conditions": [second], "shapes": []}, project_id="p2").status_code == 200
    assert len(client.get("/api/library/conditions").json()["conditions"]) == 1


def test_what_is_not_saved_and_opting_out(client):
    adopted = job_condition(id="cnd-2", finish_tag="LVT-1", trade="", created_via="plans", flooring_type="lvt")
    draft = job_condition(id="cnd-3", finish_tag="RF-8", origin={"reviewed": False})
    twin = job_condition(id="cnd-4", finish_tag="RF-7 2nd Floor", variant_of="cnd-1")
    mine = job_condition(id="cnd-5", finish_tag="RF-5")
    assert put_ann(client, {"conditions": [adopted, draft, twin, mine], "shapes": []}).status_code == 200
    assert [r["tag"] for r in client.get("/api/library/conditions").json()["conditions"]] == ["RF-5"]
    # "Don't save to my conditions" on the job removes the entry that condition made
    assert put_ann(client, {"conditions": [{**mine, "library_opt_out": True}], "shapes": []}).status_code == 200
    assert client.get("/api/library/conditions").json()["conditions"] == []
    # a read-only seat's save (refused anyway) and an agent never write here
    assert conditions.remember_from_save("p1", {}, {"conditions": [job_condition(id="x")]}, {"role": "agent"}) == []
    assert conditions.remember_from_save("p1", {}, {"conditions": [job_condition(id="x")]}, {"role": "owner"}) == []


def test_a_linear_flooring_condition_added_to_a_job_keeps_its_measure_in_the_library(client):
    """A flooring condition on a job carries no measure_kind (its flooring type says it). Adding the library's linear
    rubber base to a job and saving used to write measure_kind "area" back over the library entry (integration
    journey 2026-11-20: Setup made NG-RB-4 linear, "Add all" on a project turned it into SF for every later job)."""
    mgr = as_role("Pat Manager")
    made = mgr.post("/api/library/conditions", json={"tag": "RB-4", "trade": "flooring", "measure_kind": "linear"})
    assert made.status_code == 200, made.text
    job = {"id": "cnd-rb", "finish_tag": "RB-4", "trade": "", "created_via": "library", "flooring_type": "unknown",
           "color": "#0891b2", "fill": "#0891b2", "hatch": "solid", "buildup": [], "library_id": made.json()["condition"]["id"]}
    assert put_ann(client, {"conditions": [job], "shapes": []}).status_code == 200
    [entry] = client.get("/api/library/conditions", params={"trade": "flooring"}).json()["conditions"]
    assert entry["measure_kind"] == "linear"
    assert "measure_implied" not in entry
    # a job condition that states its measure (or whose flooring type is linear) still updates the entry
    assert put_ann(client, {"conditions": [{**job, "measure_kind": "area"}], "shapes": []}).status_code == 200
    assert client.get("/api/library/conditions").json()["conditions"][0]["measure_kind"] == "area"
    assert put_ann(client, {"conditions": [{**job, "flooring_type": "base"}], "shapes": []}).status_code == 200
    assert client.get("/api/library/conditions").json()["conditions"][0]["measure_kind"] == "linear"
    # a new flooring condition with no measure is saved as area, the flag never stored
    fresh = {**job, "id": "cnd-cp", "finish_tag": "CP-9", "library_id": None, "created_via": "typed", "flooring_type": "carpet"}
    assert put_ann(client, {"conditions": [fresh], "shapes": []}).status_code == 200
    cp = next(e for e in client.get("/api/library/conditions").json()["conditions"] if e["tag"] == "CP-9")
    assert cp["measure_kind"] == "area" and "measure_implied" not in cp


def test_a_flooring_condition_is_saved_under_flooring(client):
    floor = job_condition(id="cnd-6", finish_tag="CPT-2", trade="", measure_kind="area", flooring_type="carpet_tile")
    assert put_ann(client, {"conditions": [floor], "shapes": []}).status_code == 200
    [entry] = client.get("/api/library/conditions", params={"trade": "flooring"}).json()["conditions"]
    assert entry["flooring_type"] == "carpet_tile" and entry["tag"] == "CPT-2"


def test_a_condition_made_from_a_needs_price_item_never_reads_priced(client):
    """e2e P0-6: a $1 placeholder imported "as needs price" made a condition the canvas listed as "priced". The list
    now carries each condition's live price_status from the items it uses."""
    costbook.put("items", "drain", {"name": "Fictional roof drain", "code": "R-130", "unit": "ea", "unit_cost": None, "category": "material"})
    costbook.put("items", "membrane", {"name": "Fictional TPO membrane", "code": "R-100", "unit": "sf", "unit_cost": 1.85, "category": "material"})
    costbook.put("items", "membranel", {"name": "Fictional TPO membrane", "code": "R-100", "unit": "sf", "unit_cost": 1.10, "category": "labor"})
    costbook.put("items", "edge", {"name": "Fictional drip edge", "code": "R-110", "unit": "lf", "unit_cost": 1.0, "category": "material", "sample": True})
    preview = {s["tag"]: s for s in client.post("/api/library/conditions/from-items/preview",
                                                 json={"item_ids": ["drain", "membrane", "edge"]}).json()["suggestions"]}
    assert {t: preview[t]["price_status"] for t in preview} == {"R-130": "needs", "R-100": "priced", "R-110": "sample"}
    made = client.post("/api/library/conditions/from-items", json={"items": [{"item_id": i, "trade": "roofing"} for i in ("drain", "membrane", "edge")]})
    assert made.status_code == 200 and made.json()["created"] == 3
    listed = {r["tag"]: r for r in client.get("/api/library/conditions").json()["conditions"]}
    assert {t: listed[t]["price_status"] for t in listed} == {"R-130": "needs", "R-100": "priced", "R-110": "sample"}
    # the status follows the item: priced once a price is typed, "missing" once the item is gone; never stored
    costbook.put("items", "drain", {**costbook.load()["items"]["drain"], "unit_cost": 145.0})
    costbook.delete("items", "membranel")
    listed = {r["tag"]: r for r in client.get("/api/library/conditions").json()["conditions"]}
    assert listed["R-130"]["price_status"] == "priced" and listed["R-100"]["price_status"] == "missing"
    assert all("price_status" not in r for r in conditions._load())
    assert conditions.price_status({"pricing": {"kind": "none"}}, {}) == "none"


# ── rise / drop legs: first-class fields since library v2 (2026-11-20) ────────

def test_a_job_conditions_rise_and_drop_are_saved_to_the_library():
    entry = conditions.template_from_condition({"finish_tag": "E-HR", "trade": "electrical", "measure_kind": "linear",
                                                "rise_ft": 2, "drop_ft": 8, "pitch_rise": None})
    assert (entry["rise_ft"], entry["drop_ft"]) == (2, 8) and "params" not in entry
    assert "rise_ft" not in conditions.template_from_condition({"finish_tag": "E-X", "trade": "electrical", "measure_kind": "linear"})


def test_legs_sent_inside_params_are_lifted_and_negative_or_junk_legs_are_dropped():
    clean = conditions.normalize({"tag": "E-1", "trade": "electrical", "measure_kind": "linear",
                                  "params": {"rise_ft": 3, "height_ft": 9}, "drop_ft": "x"})
    assert clean["rise_ft"] == 3 and clean["params"] == {"height_ft": 9} and "drop_ft" not in clean
    assert "rise_ft" not in conditions.normalize({"tag": "E-2", "trade": "electrical", "rise_ft": -4})


def test_v1_library_migrates_legs_out_of_params_once(client):
    import company_library as lib
    v1 = {"version": 1, "conditions": [
        {"id": "a1", "tag": "E-HR", "trade": "electrical", "measure_kind": "linear", "params": {"rise_ft": 2, "drop_ft": 8}},
        {"id": "a2", "tag": "RF-1", "trade": "roofing", "measure_kind": "area", "params": {"height_ft": 1}, "pitch_rise": 6},
        {"id": "a3", "tag": "E-OK", "trade": "electrical", "measure_kind": "linear", "rise_ft": 1, "params": {"rise_ft": 5}}]}
    lib._write_json(conditions._path(), v1)
    rows = {r["tag"]: r for r in conditions.list_entries()}
    assert (rows["E-HR"]["rise_ft"], rows["E-HR"]["drop_ft"]) == (2, 8) and "params" not in rows["E-HR"]
    assert rows["RF-1"]["params"] == {"height_ft": 1} and rows["RF-1"]["pitch_rise"] == 6     # nothing else moves
    assert rows["E-OK"]["rise_ft"] == 1 and "params" not in rows["E-OK"]                       # a stored field wins
    stored = json.loads(conditions._path().read_text())
    assert stored["version"] == conditions.VERSION == 2
    assert conditions.migrate(stored) == (stored["conditions"], False)                         # idempotent


def test_legs_survive_a_save_and_an_unchanged_resave(client):
    made = as_role("Pat Manager").post("/api/library/conditions", json={"tag": "E-BR", "trade": "electrical",
                                                                          "measure_kind": "linear", "rise_ft": 2, "drop_ft": 8})
    assert made.status_code == 200, made.text
    row = next(r for r in conditions.list_entries() if r["tag"] == "E-BR")
    assert (row["rise_ft"], row["drop_ft"]) == (2, 8)
    _, action = conditions.save({"tag": "E-BR", "trade": "electrical", "measure_kind": "linear", "rise_ft": 2, "drop_ft": 8})
    assert action == "unchanged"


@pytest.mark.parametrize("field,value,words", [("pitch_rise", 60, "pitch"), ("pitch_rise", -1, "pitch"), ("pitch_rise", "steep", "pitch"),
                                               ("rise_ft", 501, "rise"), ("drop_ft", -3, "drop"), ("params", {"height_ft": -9}, "height ft"),
                                               ("params", {"depth_ft": "deep"}, "depth ft")])
def test_a_typed_number_out_of_range_is_refused_not_silently_dropped(client, field, value, words):
    """Sweep-03: a pitch of 60 saved as "flat" and the Library said saved."""
    mgr = as_role("Pat Manager")
    created = mgr.post("/api/library/conditions", json={"tag": "RF-9", "trade": "roofing", "measure_kind": "area", "pitch_rise": 6})
    assert created.status_code == 200
    refused = mgr.post("/api/library/conditions", json={"tag": "RF-8", "trade": "roofing", field: value})
    assert refused.status_code == 422 and words in refused.json()["detail"], refused.text
    edit = mgr.put(f"/api/library/conditions/{created.json()['condition']['id']}", json={field: value})
    assert edit.status_code == 422
    assert conditions.list_entries()[0]["pitch_rise"] == 6.0            # the edit changed nothing
    assert mgr.put(f"/api/library/conditions/{created.json()['condition']['id']}", json={"pitch_rise": None}).status_code == 200  # "flat" clears it
    assert "pitch_rise" not in conditions.list_entries()[0]


def test_a_labor_sheet_named_by_task_links_by_unit_and_asks_when_several_could_go(client):
    # a painter's material list names products, the labor $/unit sheet names tasks — nothing matched by code or name,
    # so every condition priced material only (trade check 2026-11-21)
    for key, item in {"egg": {"name": "Fictional interior latex eggshell", "unit": "SF", "unit_cost": 0.28},
                      "epx": {"name": "Fictional waterborne epoxy", "unit": "SF", "unit_cost": 0.85},
                      "dfp": {"name": "Fictional door and frame enamel", "unit": "EA", "unit_cost": 6},
                      "lw": {"name": "Paint walls 2 coats", "unit": "sf", "unit_cost": 0.55, "category": "labor"},
                      "le": {"name": "Epoxy walls 2 coats", "unit": "SF", "unit_cost": 0.95, "category": "labor"},
                      "ld": {"name": "Paint door and frame", "unit": "EA", "unit_cost": 48, "category": "labor"}}.items():
        costbook.put("items", key, {"category": "material", **item})
    rows = {s["item_id"]: s for s in client.post("/api/library/conditions/from-items/preview",
                                                 json={"item_ids": ["egg", "epx", "dfp"]}).json()["suggestions"]}
    # the one EA labor item is offered, never attached by itself: a twin is linked explicitly (time-to-value 2026-12-15)
    assert rows["dfp"]["labor_item_id"] == "" and [x["id"] for x in rows["dfp"]["labor_choices"]] == ["ld"]
    assert rows["egg"]["labor_item_id"] == "" and [x["id"] for x in rows["egg"]["labor_choices"]] == ["lw", "le"]
    assert [x["id"] for x in rows["epx"]["labor_choices"]] == ["le", "lw"]          # the one sharing a word first
    made = client.post("/api/library/conditions/from-items", json={"trade": "painting", "items": [
        {"item_id": "egg", "labor_item_id": "lw"}, {"item_id": "epx", "labor_item_id": "le"}, {"item_id": "dfp"}]}).json()
    assert made["created"] == 3, made
    saved = {r["pricing"]["item_id"]: r["pricing"] for r in client.get("/api/library/conditions").json()["conditions"]}
    assert (saved["egg"]["labor_item_id"], saved["epx"]["labor_item_id"], saved["dfp"].get("labor_item_id") or "") == ("lw", "le", "")
    # a pick that is not a labor item is ignored
    again = client.post("/api/library/conditions/from-items", json={"trade": "painting", "items": [{"item_id": "egg", "labor_item_id": "epx"}]}).json()
    egg = {r["pricing"]["item_id"]: r["pricing"] for r in client.get("/api/library/conditions").json()["conditions"]}["egg"]
    assert again["errors"] == [] and egg.get("labor_item_id") != "epx"
def test_doors_and_windows_conditions_file_under_the_project_trade(client):
    """Company setup's "Make conditions" files a doors price list under the company's trade name "doors and windows",
    while a project's Doors & windows package (and its Add condition list) is the trade "doors_windows": the dialog said
    "None saved for doors_windows yet" beside the seven conditions just made. Made, saved or already stored under the
    catalog name, they are listed under the project trade."""
    preview_id = import_list(client)
    rf1 = next(s for s in client.post("/api/library/conditions/from-items/preview", json={"preview_id": preview_id}).json()["suggestions"]
               if s["tag"] == "RF-3")
    made = client.post("/api/library/conditions/from-items", json={"items": [{"item_id": rf1["item_id"]}], "trade": "doors and windows"}).json()
    assert made["created"] == 1 and made["conditions"][0]["trade"] == "doors_windows"
    assert client.post("/api/library/conditions", json={"tag": "HW-9", "trade": "Doors and windows", "measure_kind": "count"}).status_code < 300
    # a library saved before the fix, under the catalog name, reads as the project trade
    path = conditions._path()
    data = json.loads(path.read_text())
    data["conditions"].append({**data["conditions"][0], "id": "old000000001", "tag": "FR-OLD", "trade": "doors and windows"})
    path.write_text(json.dumps(data))
    listed = client.get("/api/library/conditions", params={"trade": "doors_windows"}).json()["conditions"]
    assert sorted(r["tag"] for r in listed) == ["FR-OLD", "HW-9", "RF-3"]
    listing = client.get("/api/library/conditions").json()
    assert {r["trade"] for r in listing["conditions"]} == {"doors_windows"}
    assert listing["trade_labels"] == {"doors_windows": "Doors & windows"}   # never printed as "Doors_windows"


def test_a_trade_typed_as_its_label_files_under_the_project_trade():
    """Make conditions takes the trade typed: "Doors & windows" (the label every screen shows) filed under
    "doors & windows", which no project lists; "Glazing & storefront" under itself instead of "glazing"."""
    assert conditions.package_trade("Doors & windows") == "doors_windows"
    assert conditions.package_trade("Glazing & storefront") == "glazing"
    assert conditions.package_trade("doors and windows") == "doors_windows"
    assert conditions.package_trade("glazing") == "glazing"
    assert conditions.package_trade("Tile") == "tile"          # an alias is not a label: a typed trade stays itself
