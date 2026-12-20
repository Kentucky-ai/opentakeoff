"""Customer assembly templates store quantities/references, never a second takeoff engine."""
import copy
import json

import pytest
from fastapi.testclient import TestClient

import company_library as library
import config
import costbook
import main
import store
import users
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    project = tmp_path / "projects/p1"
    project.mkdir(parents=True)
    (project / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional assembly project"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0,
                                            tax_rate_pct=0, freight_rate_pct=0))
    costbook.put("items", "paint", {"name": "Fictional paint", "unit": "gal", "unit_cost": 10})
    return TestClient(main.app)


def sample():
    return {"name": "Fictional wall coating", "trade": "paint", "measure_kind": "linear", "params": {"height_ft": 8},
            "components": [{"cost_item_ref": "paint", "role": "finish", "basis": "formula",
                            "qty_formula": "perimeter_lf * height_ft", "coverage": 100, "cost_code": "Painting"}]}


def test_assembly_crud_and_apply_through_existing_canvas_commit(client):
    response = client.post("/api/library/templates/assembly", json=sample())
    assert response.status_code == 200, response.text
    template = response.json()
    assert template["components"][0]["item"] == "Fictional paint" and template["components"][0]["unit"] == "gal"
    assert "unit_cost" not in template["components"][0]
    listed = client.get("/api/library").json()["templates"]["assembly"]
    assert {row["id"] for row in listed} == {library.BUILTIN, template["id"]}
    assert not any(row["default"] for row in listed)
    # This is the condition-rail apply payload: template fields go into the existing build-up.
    ann = {"conditions": [{"id": "c", "finish_tag": "P-1", "trade": template["trade"],
                           "measure_kind": template["measure_kind"], "params": template["params"], "buildup": template["components"]}],
           "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 20}}]}
    assert put_ann(client, ann).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    price = client.post("/api/projects/p1/priced-estimate").json()
    assert pipeline.load_model("p1").estimate_lines[0].base_qty == 160 and price["lines"][0]["qty"] == 2
    assert price["totals"]["bid_total"] == 20
    changed = client.put("/api/library/templates/assembly/" + template["id"], json={**sample(), "name": "Revised fictional coating"})
    assert changed.status_code == 200 and changed.json()["name"] == "Revised fictional coating"
    assert client.delete("/api/library/templates/assembly/" + template["id"]).status_code == 200
    assert client.get("/api/library/templates/assembly").json()["templates"][0]["components"] == []
    assert client.put("/api/library/templates/assembly/builtin", json=sample()).status_code == 409


@pytest.mark.parametrize("patch", [{"measure_kind": "unknown"}, {"params": {"height_ft": -1}},
                                   {"params": {"area_sf": 2}}, {"components": [{}]},
                                   {"components": [sample()["components"][0]] * 101}])
def test_invalid_assembly_is_not_persisted(client, patch):
    assert client.post("/api/library/templates/assembly", json={**sample(), **patch}).status_code == 422
    assert len(library.list_templates("assembly")) == 1


@pytest.mark.parametrize("patch", [{"cost_item_ref": "missing"}, {"productivity_ref": "missing"},
                                   {"coverage": 0}, {"waste_pct": "NaN"}, {"basis": "unknown"},
                                   {"qty_formula": "__import__('os')"}, {"qty_formula": "perimeter_lf * undefined_height"},
                                   {"qty_formula": "1/0"}, {"manual_qty": -1}, {"hours": "NaN"}, {"seam_factor": "Infinity"}])
def test_bad_component_ref_or_formula_is_rejected(client, patch):
    template = copy.deepcopy(sample())
    template["components"][0].update(patch)
    assert client.post("/api/library/templates/assembly", json=template).status_code == 422


def test_assembly_writes_admin_only_and_reads_authenticated(client):
    client.cookies.set("spline_session", users.make_token("Sam Estimator"))
    assert client.post("/api/library/templates/assembly", json=sample()).status_code == 403
    assert client.get("/api/library/templates/assembly").status_code == 200
    client.cookies.clear()
    assert client.get("/api/library/templates/assembly").status_code == 401


def test_saved_assembly_never_reuses_carrier_quantities_or_row_keys(client):
    template = sample()
    template["components"][0].update(key="old-row", basis_qty=999, basis_from="Old condition",
                                     formula_inputs=[{"measure": {"perimeter_lf": 999}, "multiplier": 1}], unit_cost=999)
    value = library.save_template("assembly", template)
    row = value["components"][0]
    assert row["key"] == "" and row["formula_inputs"] == [] and row["basis_from"] == ""
    assert "basis_qty" not in row and "unit_cost" not in row


def test_equipment_and_subcontract_sections_and_default_lines(client):
    template = library.save_template("estimate", {"name": "Fictional equipment and subcontracts",
        "sections": [{"name": "Equipment", "roles": ["equipment"]}, {"name": "Subcontracts", "roles": ["subcontract"]}],
        "items": [{"name": "Fictional lift", "cost_section": "equipment", "qty": 2, "unit": "day", "unit_cost": 10},
                  {"name": "Fictional package", "cost_section": "subcontract", "qty": 1, "unit_cost": 50}]})
    assert client.post("/api/projects/p1/estimate-template/apply", json={"template_id": template["id"]}).status_code == 200
    model = pipeline.load_model("p1")
    assert [addon.section for addon in model.addons] == ["equipment", "subcontract"]
    totals = client.post("/api/projects/p1/priced-estimate").json()["totals"]
    assert totals["by_category"]["equipment"] == 20 and totals["by_category"]["subcontract"] == 50
    assert sum(totals["by_category"].values()) == totals["bid_total"] == 70


def test_blank_trade_assembly_is_flooring_only_so_it_needs_a_trade_when_that_suite_is_off(client):
    import suites
    blank = {**sample(), "trade": ""}
    assert client.post("/api/library/templates/assembly", json=blank).status_code == 200   # suite on: blank = flooring
    suites.set_enabled(set())
    response = client.post("/api/library/templates/assembly", json=blank)
    assert response.status_code == 422 and "trade" in response.json()["detail"]
    assert client.post("/api/library/templates/assembly", json={**blank, "trade": "paint"}).status_code == 200


def test_versioned_starters_clone_without_rewriting_company_templates_or_inventing_costs(client):
    before = library.list_templates("assembly")
    catalog = client.get("/api/library/assembly-starters")
    assert catalog.status_code == 200
    starters = catalog.json()["starters"]
    assert {row["trade"] for row in starters} == {"paint", "drywall", "concrete", "electrical", "flooring"}
    assert all(row["version"] == "1" for row in starters)
    assert library.list_templates("assembly") == before
    created = client.post("/api/library/templates/assembly", json={"starter_id": "drywall_board_layers"})
    assert created.status_code == 200, created.text
    template = created.json()
    assert template["starter_ref"] == "drywall_board_layers" and template["starter_version"] == "1"
    assert template["params"] == {} and template["parameter_definitions"]["layers"]["required"]
    assert template["components"][0]["formula_unit"] == "ft2"
    assert not template["components"][0].get("cost_item_ref")
    condition = {"id": "board", "finish_tag": "A-1", "trade": "drywall", "measure_kind": "area",
        "params": {"sides": 2, "layers": 2}, "parameter_metadata": {
            key: {"dimension": "scalar", "unit": "1", "origin": "user"} for key in ("sides", "layers")},
        "buildup": template["components"]}
    ann = {"conditions": [condition], "shapes": [{"id": "wall", "condition_id": "board", "measure_role": "surface_area", "computed": {"area_sf": 160, "perimeter_lf": 20}}]}
    assert put_ann(client, ann).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    model = pipeline.load_model("p1")
    assert model.scope_items[0].measure.wall_sf == 160
    assert model.estimate_lines[0].qty == 640
    priced = client.post("/api/projects/p1/priced-estimate").json()
    assert priced["lines"][0]["unit_price"] is None and priced["lines"][0]["extended"] is None
    # Bind a fictional company cost; geometry and source metadata do not change.
    costbook.put("items", "boardarea", {"name": "Fictional board area", "unit": "sf", "unit_cost": 3})
    ann["conditions"][0]["buildup"][0]["cost_item_ref"] = "boardarea"
    assert put_ann(client, ann).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    repriced = client.post("/api/projects/p1/priced-estimate").json()
    assert repriced["lines"][0]["qty"] == 640 and repriced["totals"]["bid_total"] == 1920
    assert pipeline.load_model("p1").scope_items[0].measure.wall_sf == 160
    ann["conditions"][0]["params"].pop("layers")
    ann["conditions"][0]["parameter_metadata"].pop("layers")
    assert put_ann(client, ann).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    assert pipeline.load_model("p1").estimate_lines[0].needs_qty


def test_typed_assembly_keeps_parameter_provenance_and_rejects_dimension_errors(client):
    definition = {"label": "Height", "dimension": "length", "unit": "ft", "required": True}
    body = {**sample(), "parameter_definitions": {"height_ft": definition},
        "parameter_metadata": {"height_ft": {"dimension": "length", "unit": "ft", "origin": "user"}}}
    response = client.post("/api/library/templates/assembly", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["parameter_metadata"]["height_ft"]["origin"] == "user"
    body["components"][0]["qty_formula"] = "perimeter_lf + height_ft * height_ft"
    body["components"][0]["formula_dimension"] = "area"
    assert client.post("/api/library/templates/assembly", json=body).status_code == 422


def test_malformed_parameter_definitions_refuse_without_a_library_write(client):
    assert client.post("/api/library/templates/assembly", json={**sample(), "parameter_definitions": ["height"]}).status_code == 422
    assert len(library.list_templates("assembly")) == 1


def test_full_description_survives_storage_and_agent_component_read(client):
    description='Measure the accepted wall surface and use the supplied purchase dimensions. '+ 'Do not include studs, fasteners, labor or a guessed waste factor.'
    assert 80<len(description)<200
    response=client.post('/api/library/templates/assembly',json={**sample(),'description':description})
    assert response.status_code==200,response.text
    assert response.json()['description']==description
    tid=response.json()['id']
    read=client.get('/api/library/costbook/records',params={'kind':'assembly_components','template_id':tid}).json()
    assert read['template_metadata']['description']==description
    changed=client.put('/api/library/templates/assembly/'+tid,json={**sample(),'description':'x'*201})
    assert changed.status_code==422
    assert library.get_template('assembly',tid)['description']==description


def test_description_limit_is_explicit_and_does_not_create_partial_template(client):
    before=library.list_templates('assembly')
    assert client.post('/api/library/templates/assembly',json={**sample(),'description':'x'*201}).status_code==422
    assert library.list_templates('assembly')==before
    accepted=client.post('/api/library/templates/assembly',json={**sample(),'description':'x'*200})
    assert accepted.status_code==200 and len(accepted.json()['description'])==200


def test_description_line_breaks_preserve_word_boundaries(client):
    response=client.post('/api/library/templates/assembly',json={**sample(),'description':'Do not\ninclude labor.\tKeep material separate.'})
    assert response.status_code==200
    assert response.json()['description']=='Do not include labor. Keep material separate.'


def test_an_input_the_estimate_would_refuse_cannot_be_saved_and_the_spacing_form_prices(client):
    """Sweep-03: the editor's Spacing form made a length input in inches; the estimate refuses inches ("needs an explicit
    conversion"), so every condition that used the assembly read "needs quantity". The form now asks for a plain number
    of inches, and a length input in another unit is refused where the assembly is saved."""
    costbook.put("items", "stud", {"name": "Fictional stud", "unit": "ea", "unit_cost": 2})
    row = {"cost_item_ref": "stud", "role": "finish", "unit": "ea", "basis": "formula", "coverage": 1}
    inches = {"name": "Studs by inches", "trade": "framing", "measure_kind": "linear",
              "parameter_definitions": {"spacing_in": {"label": "Spacing", "dimension": "length", "unit": "in", "required": True}},
              "components": [{**row, "qty_formula": "perimeter_lf * 12 / spacing_in"}]}
    refused = client.post("/api/library/templates/assembly", json=inches)
    assert refused.status_code == 422 and "state it in ft" in refused.json()["detail"]
    plain = {"name": "Studs by spacing", "trade": "framing", "measure_kind": "linear",
             "parameter_definitions": {"spacing": {"label": "Spacing (inches)", "dimension": "scalar", "unit": "1", "required": True}},
             "components": [{**row, "qty_formula": "perimeter_lf * 12 / spacing"}]}
    assert client.post("/api/library/templates/assembly", json=plain).status_code == 200
    ann = {"conditions": [{"id": "w1", "finish_tag": "W-1", "trade": "framing", "measure_kind": "linear",
                           "params": {"spacing": 16}, "parameter_metadata": {"spacing": {"dimension": "scalar", "unit": "1", "origin": "user"}},
                           "buildup": [{**row, "item": "Stud", "key": "r1", "qty_formula": "perimeter_lf * 12 / spacing", "cost_category": "material"}]}],
           "shapes": [{"id": "l1", "condition_id": "w1", "measure_role": "linear", "computed": {"perimeter_lf": 40.8}}]}
    assert put_ann(client, ann).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    line = next(l for l in client.post("/api/projects/p1/priced-estimate").json()["lines"] if l["item"] == "Stud")
    assert (line["qty"], line["extended"]) == (31, 62), line      # 40.8 LF at 16 in o.c. = 30.6, bought as 31 studs at $2.00


def test_a_flooring_company_has_recipes_of_its_trade(client):
    """Retest 16: a Flooring company read "No recipes for your trades yet". Its recipes are quantity only (no price, no
    productivity) and clone like the others."""
    starters = client.get("/api/library/assembly-starters").json()["starters"]
    floor = {row["id"]: row for row in starters if row["trade"] == "flooring"}
    assert set(floor) == {"flooring_floor_area", "flooring_wall_base"}
    for row in floor.values():
        assert all(c.get("cost_item_ref") is None and c.get("unit_cost") is None and not c.get("productivity_ref") for c in row["components"])
    made = client.post("/api/library/templates/assembly", json={"starter_id": "flooring_wall_base"})
    assert made.status_code == 200, made.text
    assert made.json()["measure_kind"] == "linear" and made.json()["components"][0]["basis"] == "perimeter_lf"
