"""Owned authored geometry through actual commit, library, pricing and evidence."""
import copy
import hashlib
import json

import pytest

from test_assembly_library import client
import config
import costbook
import main
import store
import suites
from modules.estimator_guide import pipeline
from pdf_fixtures import Document


def authored(client, *, priced=False, general_package=False):
    suites.set_enabled({"flooring", "drywall"})
    root = store.PROJECTS_DIR / "p1"
    source = root / "source"
    source.mkdir()
    pdf = Document(); pdf.new_page().insert_text((50, 50), "OWNED WALL FIXTURE")
    pdf.save(source / "A101.pdf")
    sha = hashlib.sha256((source / "A101.pdf").read_bytes()).hexdigest()
    record = json.loads((root / "project.json").read_text())
    record.update(source_files=[{"name": "A101.pdf", "kind": "plan", "sha256": sha}],
        work_packages=[{"id": "walls", "label": "Authored walls", "trade": "drywall", "suite_id": "drywall"}],
        active_work_package_id="walls")
    (root / "project.json").write_text(json.dumps(record))
    if general_package:
        suites.set_enabled(set())
        record['work_packages'][0].update(trade='general', suite_id=None, label='General takeoff')
        (root / 'project.json').write_text(json.dumps(record))
        assert client.put('/api/projects/p1/suites/drywall', json={'open': True}).status_code == 200
    response = client.post("/api/library/templates/assembly", json={"starter_id": "drywall_board_purchase"})
    assert response.status_code == 200, response.text
    template = response.json()
    row = {"key": "board", **template["components"][0], "waste_pct": .1}
    if priced:
        costbook.put("items", "ownedboard", {"name": "Fictional board", "unit": "sheet", "unit_cost": 10})
        row.update(cost_item_ref="ownedboard", item="Fictional board")
    params = {"sides": 2, "layers": 2, "sheet_width_ft": 4, "sheet_length_ft": 8, "insulation_layers": 1}
    spec = {"schema_version": "opentakeoff.assisted_drywall.v1", "wall_type": "Authored test wall",
        **params, "opening_min_sf": 0, "waste_pct": .1}
    metadata = {name: {"dimension": "length" if name.endswith("_ft") else "scalar",
        "unit": "ft" if name.endswith("_ft") else "1", "origin": "user"} for name in params}
    ann = {"sheets": [{"sheet_id": "A101.pdf", "units_per_px": .025, "scale_origin": {"confirmed": True}}],
        "conditions": [{"id": "wall", "finish_tag": "A-1", "trade": "drywall", "measure_kind": "area",
            "work_package_id": "walls", "height_ft": 8, "drywall": spec, "params": params,
            "parameter_metadata": metadata, "buildup": [row]}],
        "shapes": [{"id": "owned-run", "condition_id": "wall", "sheet_id": "A101.pdf", "measure_role": "surface_area",
            "height_ft": 8, "verts_norm": [[100/1224,100/1584], [900/1224,100/1584]],
            "origin": {"reviewed": True, "source_hash": sha},
            "drywall_openings": [{"id": "door", "start_ft": 2, "width_ft": 3, "sill_ft": 0, "head_ft": 7}],
            "computed": {"area_sf": 999, "perimeter_lf": 999}}]}
    response = client.put("/api/projects/p1/canvas/annotations", json=ann)
    assert response.status_code == 200, response.text
    return ann


def test_authored_wall_commit_recomputes_basis_and_prices_without_flooring_data(client):
    ann = authored(client, priced=True)
    response = client.post("/api/projects/p1/canvas/commit")
    assert response.status_code == 200, response.text
    model = pipeline.load_model("p1")
    scope = model.scope_items[0]
    assert scope.trade == "drywall" and scope.work_package_id == "walls"
    assert scope.measure.area_sf == scope.measure.wall_sf == 139
    assert scope.measure.perimeter_lf == 20
    details = scope.measure.wall_measurements[0]
    assert (details.gross_sf, details.deduction_sf, details.net_sf, details.installed_board_sf) == (160, 21, 139, 556)
    assert details.fractional_sheets == 17.375 and details.insulation_sf == 139
    assert model.estimate_lines[0].qty == 20
    saved = client.get("/api/projects/p1/canvas/annotations").json()
    assert saved["shapes"][0]["computed"]["area_sf"] == 139  # ignores caller's forged 999
    priced = client.post("/api/projects/p1/priced-estimate").json()
    assert priced["lines"][0]["unit_price"] == 10
    check = client.get("/api/projects/p1/canvas/quantity-check")
    assert check.status_code == 200, check.text
    assert check.json()["status"] == "passed" and check.json()["completion_allowed"] is False
    before = scope.measure.model_dump()
    costbook.put("items", "ownedboard", {"name": "Fictional board", "unit": "sheet", "unit_cost": 20})
    assert client.post("/api/projects/p1/priced-estimate").json()["lines"][0]["unit_price"] == 20
    assert pipeline.load_model("p1").scope_items[0].measure.model_dump() == before


def test_missing_company_rate_stays_unpriced_and_off_suite_preserves_saved_method(client):
    authored(client)
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    assert client.post("/api/projects/p1/priced-estimate").json()["lines"][0]["unit_price"] is None
    suites.set_enabled({"flooring"})
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    response = client.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann["rev"]})
    assert response.status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    ann["conditions"][0]["drywall"]["layers"] = 3
    response = client.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann["rev"]})
    assert response.status_code == 409
    assert pipeline.load_model("p1").scope_items[0].measure.wall_sf == 139


def test_conflicting_types_or_missing_inputs_cannot_publish_guessed_quantities(client):
    authored(client)
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    ann["conditions"][0]["params"]["layers"] = 3  # inconsistent with explicitly authored method
    response = client.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann["rev"]})
    assert response.status_code == 200
    before = pipeline.model_bytes("p1")
    assert client.post("/api/projects/p1/canvas/commit").status_code == 422
    assert pipeline.model_bytes("p1") == before
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    ann["conditions"][0]["params"]["layers"] = 2
    other = copy.deepcopy(ann["conditions"][0]); other["id"] = "other-wall"
    other["drywall"]["wall_type"] = "Conflicting construction"
    other_shape = copy.deepcopy(ann["shapes"][0]); other_shape.update(id="other-run", condition_id="other-wall")
    ann["conditions"].append(other); ann["shapes"].append(other_shape)
    response = client.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann["rev"]})
    assert response.status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 409
    assert pipeline.model_bytes("p1") == before


def test_repeated_wall_applies_multiplier_waste_and_purchase_rounding_once(client):
    authored(client)
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    ann["conditions"][0]["multiplier"] = 2
    response = client.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann["rev"]})
    assert response.status_code == 200
    response = client.post("/api/projects/p1/canvas/commit")
    assert response.status_code == 200, response.text
    model = pipeline.load_model("p1")
    assert model.scope_items[0].measure.wall_sf == 278
    # Two walls need 1112 board SF; 10% waste is 1223.2 SF, or 38.225
    # 4x8 sheets. Job rounding yields 39, rather than 20 per wall = 40.
    assert model.estimate_lines[0].qty == 39
    row = model.scope_items[0].measure.wall_measurements[0]
    assert row.installed_board_sf == 556 and row.multiplier == 2


def test_authored_inputs_round_trip_archive_report_and_durable_replay(client, tmp_path):
    authored(client)
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    model = pipeline.load_model("p1")
    from modules.estimator_guide.model import WorksheetModel
    replay = pipeline._apply_decisions(WorksheetModel(project_id="p1"), pipeline.load_decisions("p1"))
    assert replay.scope_items[0].work_package_id == "walls"
    assert replay.scope_items[0].phase == "installation"
    assert replay.scope_items[0].method.id == "drywall.authored_wall"
    assert replay.scope_items[0].measure.wall_measurements == model.scope_items[0].measure.wall_measurements
    archive = client.get("/api/projects/p1/archive")
    assert archive.status_code == 200
    restored = client.post("/api/projects/import-archive", files={"file": ("owned.otk", archive.content, "application/zip")})
    assert restored.status_code == 200, restored.text
    pid = restored.json()["project"]["id"]
    doc = client.get(f"/api/projects/{pid}/canvas/annotations").json()
    assert doc["conditions"][0]["drywall"]["layers"] == 2
    assert doc["shapes"][0]["drywall_openings"][0]["width_ft"] == 3
    assert client.post(f"/api/projects/{pid}/canvas/commit").status_code == 200
    assert pipeline.load_model(pid).estimate_lines[0].qty == 20
    import condition_report
    from openpyxl import load_workbook
    location = tmp_path / "owned-report.xlsx"
    condition_report.export(model, str(location))
    wb = load_workbook(location)
    assert "Wall measurements" in wb.sheetnames
    row = next(row for row in wb["Wall measurements"].values if row[0] == model.scope_items[0].id)
    assert row[7:11] == (160, 21, 139, 556)


@pytest.mark.parametrize("change", ["reverse", "trim"])
def test_editing_run_requires_removing_and_reauthoring_opening_offsets(client, change):
    authored(client)
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    before = client.get("/api/projects/p1/canvas/annotations").json()
    edited = copy.deepcopy(before)
    points = edited["shapes"][0]["verts_norm"]
    if change == "reverse":
        points.reverse()  # Same arithmetic, a different physical opening location.
    else:
        points[1][0] -= 100/1224
    response = client.put("/api/projects/p1/canvas/annotations", json={**edited, "base_rev": before["rev"]})
    assert response.status_code == 409 and "opening" in response.text
    assert client.get("/api/projects/p1/canvas/annotations").json() == before
    assert pipeline.load_model("p1").scope_items[0].measure.wall_sf == 139
    # Explicitly removing the openings permits core geometry editing. A second
    # attributed edit establishes their offsets on the new run.
    edited["shapes"][0]["drywall_openings"] = []
    assert client.put("/api/projects/p1/canvas/annotations", json={**edited, "base_rev": before["rev"]}).status_code == 200
    reviewed = client.get("/api/projects/p1/canvas/annotations").json()
    reviewed["shapes"][0]["drywall_openings"] = before["shapes"][0]["drywall_openings"]
    assert client.put("/api/projects/p1/canvas/annotations", json={**reviewed, "base_rev": reviewed["rev"]}).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    assert pipeline.load_model("p1").scope_items[0].measure.wall_sf == (139 if change == "reverse" else 119)


def test_distinct_board_sizes_cannot_aggregate_under_one_company_purchase_item(client):
    authored(client, priced=True)
    client.post("/api/projects/p1/canvas/commit").raise_for_status()
    original = pipeline.model_bytes("p1")
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    other = copy.deepcopy(ann["conditions"][0])
    other.update(id="different-board", finish_tag="A-2")
    other["drywall"].update(sheet_width_ft=3, sheet_length_ft=12)
    other["params"].update(sheet_width_ft=3, sheet_length_ft=12)
    run = copy.deepcopy(ann["shapes"][0])
    run.update(id="different-board-run", condition_id=other["id"])
    ann["conditions"].append(other); ann["shapes"].append(run)
    client.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann["rev"]}).raise_for_status()
    response = client.post("/api/projects/p1/canvas/commit")
    assert response.status_code == 409 and "board sizes" in response.text
    assert pipeline.model_bytes("p1") == original
    costbook.put("items", "differentboard", {"name": "Fictional different board", "unit": "sheet", "unit_cost": 12})
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    ann["conditions"][1]["buildup"][0]["cost_item_ref"] = "differentboard"
    client.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann["rev"]}).raise_for_status()
    client.post("/api/projects/p1/canvas/commit").raise_for_status()
    assert sorted(line.qty for line in pipeline.load_model("p1").estimate_lines) == [17, 20]


def test_suite_off_cannot_add_a_run_through_an_existing_assisted_condition(client):
    authored(client)
    client.post("/api/projects/p1/canvas/commit").raise_for_status()
    suites.set_enabled({"flooring"})
    before = client.get("/api/projects/p1/canvas/annotations").json()
    added = copy.deepcopy(before)
    run = copy.deepcopy(added["shapes"][0]); run["id"] = "new-run"
    run.pop("drywall_openings")  # Existing inputs cannot bypass suite-off.
    added["shapes"].append(run)
    response = client.put("/api/projects/p1/canvas/annotations", json={**added, "base_rev": before["rev"]})
    assert response.status_code == 409
    assert client.get("/api/projects/p1/canvas/annotations").json() == before


def test_opened_drywall_runs_on_general_package_and_saved_quantities_survive_close(client):
    authored(client, priced=True, general_package=True)
    assert not suites.is_on('drywall')
    assert client.post('/api/projects/p1/canvas/commit').status_code == 200
    model = pipeline.load_model('p1')
    assert model.scope_items[0].measure.wall_sf == 139
    assert model.estimate_lines[0].qty == 20
    assert store.get_project('p1')['work_packages'][0]['trade'] == 'general'
    assert client.put('/api/projects/p1/suites/drywall', json={'open': False}).status_code == 200
    assert client.post('/api/projects/p1/canvas/commit').status_code == 200
    ann = client.get('/api/projects/p1/canvas/annotations').json()
    ann['conditions'][0]['drywall']['layers'] = 3
    assert client.put('/api/projects/p1/canvas/annotations', json={**ann, 'base_rev': ann['rev']}).status_code == 409
