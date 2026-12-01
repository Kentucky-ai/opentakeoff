""".otprofile estimator profiles <-> the company library (otprofile.py, otprofile_api.py). The parse gate is the open-source
app's (web/test/profile.test.ts); the mapping is Premium's: conditions upserted, assemblies added, nothing deleted, prices
never carried, every section that does not map named. All names here are fictional."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import condition_library as conditions
import main
import otprofile
import store
import users


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    return TestClient(main.app)


def as_role(name):
    c = TestClient(main.app)
    c.cookies.set("spline_session", users.make_token(name))
    return c


PROFILE = {
    "schema": otprofile.PROFILE_SCHEMA, "app": "opentakeoff", "name": "Jo — Fictional Floors",
    "condition_templates": [
        {"finish_tag": "CPT-1", "color": "#2563eb", "fill": "#2563eb", "hatch": "solid", "waste_pct": 10,
         "materials": [{"name": "Fictional pad", "unit": "sy", "per": 9, "basis": "area", "price": 4.5}]},
        {"finish_tag": "RF-EAVE", "color": "#c96442", "measure_kind": "linear"},
        {"finish_tag": "E-BR", "measure_kind": "linear", "rise_ft": 2, "drop_ft": 8},
        {"color": "#000000"},
    ],
    "assembly_library": [
        {"id": "a1", "name": "Fictional LVT glue-down", "items": [
            {"name": "Adhesive", "unit": "gal", "per": 200, "basis": "area", "waste_pct": 5},
            {"name": "Transition strip", "unit": "ea", "per": 0.1, "basis": "linear", "rule": "each"},
            {"name": "Broken", "unit": "ea", "per": 0, "basis": "area"}]},
        {"id": "a2", "name": "Empty", "items": []},
    ],
    "material_library": [{"id": "m1", "name": "Fictional tile", "price": 3.2}],
    "estimating_defaults": {"overhead_pct": 10},
}


SKIP_ALL = {"t0m0": {"skip": True}, "lib0": {"skip": True}}


def test_extension_and_parse_gate_match_the_open_source_app():
    assert otprofile.is_profile_file("John-ABC-Construction.otprofile") and otprofile.is_profile_file("SETUP.OTPROFILE")
    assert not otprofile.is_profile_file("takeoff.json") and not otprofile.is_profile_file("")
    assert otprofile.parse_profile(json.dumps(PROFILE))["name"] == "Jo — Fictional Floors"
    for bad, why in (("not json {", "isn't valid JSON"), ('"a string"', "not a profile file"), ("[1,2]", "not a profile file"),
                     (json.dumps({"schema": "opentakeoff.profile.v9"}), "version"), (json.dumps({"conditions": []}), "version")):
        with pytest.raises(ValueError, match=why):
            otprofile.parse_profile(bad)


def test_preview_maps_conditions_and_assemblies_and_names_what_does_not_map(client):
    out = as_role("Pat Manager").post("/api/library/otprofile/preview", json={"profile": PROFILE}).json()
    tags = {(c["tag"], c["trade"], c["measure_kind"]) for c in out["conditions"]}
    assert tags == {("CPT-1", "flooring", "area"), ("RF-EAVE", "roofing", "linear"), ("E-BR", "electrical", "linear")}
    assert next(c for c in out["conditions"] if c["tag"] == "CPT-1")["materials"] == ["t0m0"]
    assert [(m["key"], m["status"]) for m in out["materials"]] == [("t0m0", "needs_choice"), ("lib0", "needs_choice")]
    assert out["assemblies"] == [{"name": "Fictional LVT glue-down", "components": 2, "action": "create",
                                  "items_dropped": ["Broken: no quantity rule (per = 0)"]}]
    assert {s["section"] for s in out["not_mapped"]} == {"estimating_defaults"}
    assert len(out["skipped"]) == 2           # the template with no tag, the assembly with no items
    assert conditions.list_entries() == []    # a preview writes nothing


def test_import_merges_never_deletes_and_carries_no_price(client):
    mgr = as_role("Pat Manager")
    assert mgr.post("/api/library/conditions", json={"tag": "LVT-9", "trade": "flooring", "measure_kind": "area"}).status_code == 200
    refused = mgr.post("/api/library/otprofile/import", json={"profile": PROFILE})
    assert refused.status_code == 409 and "t0m0" in refused.text and "lib0" in refused.text   # never guessed
    assert conditions.list_entries()[0]["tag"] == "LVT-9" and len(conditions.list_entries()) == 1   # nothing written
    r = mgr.post("/api/library/otprofile/import", json={"profile": PROFILE, "materials": SKIP_ALL})
    assert r.status_code == 200, r.text
    applied = r.json()["applied"]
    assert applied["conditions_created"] == 3 and applied["assemblies_created"] == 1
    rows = {e["tag"]: e for e in conditions.list_entries()}
    assert set(rows) == {"LVT-9", "CPT-1", "RF-EAVE", "E-BR"}
    assert (rows["E-BR"]["rise_ft"], rows["E-BR"]["drop_ft"]) == (2, 8) and "params" not in rows["E-BR"] and rows["E-BR"]["source_ref"] == "otprofile"
    assert rows["CPT-1"]["pricing"] == {"kind": "none", "waste_pct": 0.1} and "price" not in json.dumps(rows["CPT-1"]).replace("price_status", "")
    import company_library as lib
    asm = next(t for t in lib.list_templates("assembly") if t["name"] == "Fictional LVT glue-down")
    comps = {c["item"]: c for c in asm["components"]}
    assert comps["Adhesive"]["coverage"] == 200 and comps["Adhesive"]["basis"] == "area_sf" and comps["Adhesive"]["waste_pct"] == 0.05
    assert comps["Transition strip"]["coverage"] == 10 and comps["Transition strip"]["basis"] == "perimeter_lf"
    again = mgr.post("/api/library/otprofile/import", json={"profile": PROFILE, "materials": SKIP_ALL}).json()["applied"]
    assert again["conditions_unchanged"] == 3 and again["assemblies_existing"] == 1


def test_export_round_trips_through_the_parse_gate(client):
    mgr = as_role("Pat Manager")
    mgr.post("/api/library/otprofile/import", json={"profile": PROFILE, "materials": SKIP_ALL})
    r = mgr.get("/api/library/otprofile?name=Fictional Floors")
    assert r.status_code == 200 and 'filename="Fictional-Floors.otprofile"' in r.headers["content-disposition"]
    profile = otprofile.parse_profile(r.text)
    by = {t["finish_tag"]: t for t in profile["condition_templates"]}
    assert by["E-BR"]["rise_ft"] == 2 and by["RF-EAVE"]["trade"] == "roofing" and profile["material_library"] == []
    items = {i["name"]: i for i in profile["assembly_library"][0]["items"]}
    assert items["Adhesive"] == {"name": "Adhesive", "unit": "gal", "per": 200, "basis": "area", "round": True, "note": "", "waste_pct": 5}
    plan = otprofile.plan_import(profile)
    assert {c["action"] for c in plan["conditions"]} == {"update"} and {a["action"] for a in plan["assemblies"]} == {"exists"}


def test_who_may_import(client):
    est = as_role("Sam Estimator")
    assert est.post("/api/library/otprofile/import", json={"profile": PROFILE, "materials": {
        "t0m0": {"create": {"name": "Fictional pad"}}, "lib0": {"skip": True}}}).status_code == 403   # cost items: admin
    out = est.post("/api/library/otprofile/import", json={"profile": PROFILE, "materials": SKIP_ALL})
    assert out.status_code == 200, out.text
    assert out.json()["applied"]["assemblies_not_allowed"] == 1 and out.json()["applied"]["assemblies_created"] == 0
    assert est.post("/api/library/otprofile/import", json={"profile": {"schema": "x"}}).status_code == 422


def test_material_rows_match_by_code_or_name_and_unit_and_become_priced_rows(client):
    import costbook
    PAD, PAD2, TILE = "a" * 32, "b" * 32, "c" * 32
    costbook.put("items", PAD, {"name": "Fictional Pad", "unit": "SY", "unit_cost": 4.1, "category": "material"})
    costbook.put("items", PAD2, {"name": "Fictional pad", "unit": "SF", "unit_cost": 0.5, "category": "material"})   # wrong unit
    costbook.put("items", TILE, {"name": "Porcelain 12x24", "code": "FT-1224", "unit": "SF", "category": "material"})
    profile = {**PROFILE, "material_library": [{"id": "m1", "name": "Fictional tile", "code": "ft-1224", "unit": "sf"},
                                               {"id": "m2", "name": "Fictional grout", "unit": "bag", "price": 22}]}
    mgr = as_role("Pat Manager")
    plan = mgr.post("/api/library/otprofile/preview", json={"profile": profile}).json()
    by = {m["key"]: m for m in plan["materials"]}
    assert (by["t0m0"]["status"], by["t0m0"]["item_id"]) == ("matched", PAD)       # name + unit, not the SF twin
    assert (by["lib0"]["status"], by["lib0"]["item_id"]) == ("matched", TILE)       # code
    assert by["lib1"]["status"] == "needs_choice" and by["lib1"]["price"] == 22
    assert mgr.post("/api/library/otprofile/import", json={"profile": profile}).status_code == 409
    r = mgr.post("/api/library/otprofile/import", json={"profile": profile, "materials": {
        "lib1": {"create": {"name": "Fictional grout", "unit": "bag", "unit_cost": 22}}}})
    assert r.status_code == 200, r.text
    applied = r.json()["applied"]
    assert (applied["materials_matched"], applied["materials_created"]) == (2, 1)
    cpt = next(e for e in conditions.list_entries() if e["tag"] == "CPT-1")
    assert cpt["pricing"]["kind"] == "buildup"
    row = cpt["pricing"]["rows"][0]
    assert (row["cost_item_ref"], row["unit"], row["basis"], row["coverage"]) == (PAD, "sy", "area_sf", 9)
    assert "price" not in json.dumps(cpt["pricing"])
    grout = [i for i in costbook.load()["items"].values() if i.get("name") == "Fictional grout"]
    assert len(grout) == 1 and grout[0]["unit_cost"] == 22
    # the person may override a confident match: skip the pad this time
    r = mgr.post("/api/library/otprofile/import", json={"profile": profile, "materials": {"t0m0": {"skip": True}, "lib1": {"skip": True}}})
    assert r.json()["applied"]["materials_skipped"] == 2


# ── one mapper: a profile's material rows meet the cost items the way a price list's rows do ────────────────────────────

def test_profile_material_candidates_come_from_the_cost_import_mapper(client):
    """otprofile asks costbook.match_candidates (the Library import review's item_match) for its candidates: same cost
    type, compatible unit, alias / code / most of the name. A labor item or an item in another unit is never offered."""
    import costbook
    PAD, LABOR, SF = "d" * 32, "e" * 32, "f" * 32
    costbook.put("items", PAD, {"name": "Fictional carpet pad 8 lb", "unit": "SY", "unit_cost": 4.1, "category": "material"})
    costbook.put("items", LABOR, {"name": "Fictional carpet pad install", "unit": "SY", "unit_cost": 2, "category": "labor"})
    costbook.put("items", SF, {"name": "Fictional carpet pad 8 lb", "unit": "SF", "unit_cost": 0.5, "category": "material"})
    profile = {**PROFILE, "condition_templates": [{"finish_tag": "CPT-1", "materials": [
        {"name": "Fictional pad 8 lb", "unit": "sy", "per": 9, "basis": "area"}]}], "material_library": []}
    plan = as_role("Pat Manager").post("/api/library/otprofile/preview", json={"profile": profile}).json()
    row = plan["materials"][0]
    assert row["status"] == "needs_choice" and row["item_id"] is None          # most of the name: offered, never picked
    assert [c["item_id"] for c in row["candidates"]] == [PAD] and row["candidates"][0]["why"] == "name"
    book = costbook.load()
    assert [c["id"] for c in costbook.match_candidates(book, {"name": "Fictional pad 8 lb", "unit": "sy"}, "material")] == [PAD]


def test_a_cost_import_alias_is_a_confident_profile_match_and_a_profile_pick_teaches_the_cost_import(client):
    import costbook
    PAD = "9" * 32
    costbook.put("items", PAD, {"name": "House pad", "unit": "SY", "unit_cost": 4.1, "category": "material",
                                "aliases": ["Fictional pad"]})       # the person's earlier "Use this item" in a price list
    mgr = as_role("Pat Manager")
    plan = mgr.post("/api/library/otprofile/preview", json={"profile": PROFILE}).json()
    by = {m["key"]: m for m in plan["materials"]}
    assert (by["t0m0"]["status"], by["t0m0"]["item_id"]) == ("matched", PAD)
    # a profile row the person matches by hand: its name becomes the item's alias for the next import of either kind
    TILE = "8" * 32
    costbook.put("items", TILE, {"name": "Porcelain tile 12x24", "unit": "SF", "category": "material"})
    r = mgr.post("/api/library/otprofile/import", json={"profile": PROFILE, "materials": {"lib0": {"item_id": TILE}}})
    assert r.status_code == 200, r.text
    assert costbook.load()["items"][TILE]["aliases"] == ["Fictional tile"]
    assert costbook.load()["items"][PAD]["aliases"] == ["Fictional pad"]      # a confident match teaches nothing new
    again = mgr.post("/api/library/otprofile/preview", json={"profile": PROFILE}).json()
    assert {m["key"]: m["status"] for m in again["materials"]} == {"t0m0": "matched", "lib0": "matched"}
    assert costbook.match_candidates(costbook.load(), {"name": "Fictional tile"}, "material")[0]["why"] == "alias"


def test_a_condition_template_keeps_its_waste_through_export_and_import(client):
    """The export writes each condition's waste as a percent; the import used to drop it, so a profile round trip lost
    every condition's waste (sweep-03)."""
    mgr = as_role("Pat Manager")
    assert mgr.post("/api/library/conditions", json={"tag": "RF-1", "trade": "roofing", "measure_kind": "area",
                                                     "pricing": {"kind": "none", "waste_pct": 0.12}}).status_code == 200
    assert mgr.post("/api/library/conditions", json={"tag": "WR-1", "trade": "electrical", "measure_kind": "linear",
                                                     "pricing": {"kind": "none", "waste_pct": 0.07}}).status_code == 200
    exported = mgr.get("/api/library/otprofile").text
    assert {t["finish_tag"]: t["waste_pct"] for t in json.loads(exported)["condition_templates"]} == {"RF-1": 12.0, "WR-1": 7.0}
    for e in conditions.list_entries():
        conditions.delete(e["id"])
    assert mgr.post("/api/library/otprofile/import", json={"profile": json.loads(exported)}).status_code == 200
    assert {e["tag"]: e["pricing"].get("waste_pct") for e in conditions.list_entries()} == {"RF-1": 0.12, "WR-1": 0.07}
    # an out-of-range or junk waste is never kept
    p = {"schema": otprofile.PROFILE_SCHEMA, "condition_templates": [{"finish_tag": "X-1", "trade": "roofing", "waste_pct": 500},
                                                                      {"finish_tag": "X-2", "trade": "roofing", "waste_pct": "lots"}]}
    assert mgr.post("/api/library/otprofile/import", json={"profile": p}).status_code == 200
    got = {e["tag"]: e["pricing"] for e in conditions.list_entries() if e["tag"].startswith("X-")}
    assert got == {"X-1": {"kind": "none", "waste_pct": 1.0}, "X-2": {"kind": "none"}}


def test_a_hand_edited_profile_never_crashes_the_import_and_repeats_are_named(client):
    """Sweep-03: a section that was not a list answered 500, a list or number as a tag became text, and a tag or an
    assembly name repeated in one file was previewed as two additions and then applied as one add and one update."""
    mgr = as_role("Pat Manager")
    weird = {"schema": otprofile.PROFILE_SCHEMA, "condition_templates": "nope", "assembly_library": {"a": 1}, "material_library": 7}
    for path in ("preview", "import"):
        r = mgr.post(f"/api/library/otprofile/{path}", json={"profile": weird})
        assert r.status_code == 200, r.text
    tags = {"schema": otprofile.PROFILE_SCHEMA, "condition_templates": [
        {"finish_tag": ["a"]}, {"finish_tag": {"x": 1}}, {"finish_tag": True}, {"finish_tag": 123, "trade": "roofing"},
        {"finish_tag": "D-1", "trade": "roofing", "color": "#111111"}, {"finish_tag": "d 1", "trade": "roofing", "color": "#222222"}],
        "assembly_library": [{"name": "Same", "items": [{"name": "a", "unit": "sf", "per": 1, "basis": "area"}]},
                             {"name": "same", "items": [{"name": "b", "unit": "sf", "per": 2, "basis": "area"}]}]}
    plan = mgr.post("/api/library/otprofile/preview", json={"profile": tags}).json()
    assert [(c["tag"], c["action"]) for c in plan["conditions"]] == [("123", "create"), ("D-1", "create")]
    assert [a["name"] for a in plan["assemblies"]] == ["Same"]
    whys = [(s.get("tag") or s.get("name"), s["why"]) for s in plan["skipped"]]
    assert ("d 1", "the same roofing tag as D-1 earlier in this file") in whys and ("same", "the same name as Same earlier in this file") in whys
    assert sum(1 for s in plan["skipped"] if s["why"] == "a template with no finish tag") == 3
    applied = mgr.post("/api/library/otprofile/import", json={"profile": tags}).json()["applied"]
    assert (applied["conditions_created"], applied["conditions_updated"], applied["assemblies_created"]) == (2, 0, 1)
    assert {e["tag"]: e["look"]["color"] for e in conditions.list_entries() if e["tag"] == "D-1"} == {"D-1": "#111111"}
