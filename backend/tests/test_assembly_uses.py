"""Editing a Library assembly reaches the projects that use it (live test 2026-12, #73).

A stud factor changed 0.10 -> 0.12 was saved with only a "saved" toast: no project moved until each condition's Apply
assembly was clicked again. The save now says where the assembly is used, and Update re-applies it to every linked
condition through the condition panel's own assemblyPatch (engine_cli assembly-patch), skipping a submitted bid.
"""
import json

import pytest
from fastapi.testclient import TestClient

import company_library as library
import config
import costbook
import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


def _project(root, pid, **rec):
    d = root / "projects" / pid
    d.mkdir(parents=True)
    (d / "project.json").write_text(json.dumps({"id": pid, "name": f"Fictional {pid}", **rec}))
    pipeline.save_model(pid, WorksheetModel(project_id=pid, labor_margin_pct=0, material_margin_pct=0,
                                            tax_rate_pct=0, freight_rate_pct=0))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    for pid in ("p1", "p2", "sent"):
        _project(tmp_path, pid)
    costbook.put("items", "stud", {"name": "Fictional stud", "unit": "ea", "unit_cost": 5})
    return TestClient(main.app)


def studs(factor):
    return {"name": "Fictional stud wall", "trade": "drywall", "measure_kind": "linear", "params": {},
            "components": [{"cost_item_ref": "stud", "role": "finish", "unit": "ea", "basis": "formula",
                            "qty_formula": f"perimeter_lf * {factor}", "coverage": 1}]}


def _priced_with(client, template, pid, tag="W-1"):
    """What the condition panel's Apply assembly saves: assemblyPatch's fields on the canvas condition."""
    cond = {"id": "w", "finish_tag": tag, "trade": template["trade"], "measure_kind": "linear", "params": {},
            "assembly_id": template["id"], "assembly_name": template["name"], "assembly_rev": template["revision"],
            "buildup": [{**c, "key": f"k{i}", "origin": {"method": "company_assembly_v1", "assembly_id": template["id"]}}
                        for i, c in enumerate(template["components"])]}
    ann = {"conditions": [cond], "shapes": [{"id": "s", "condition_id": "w", "measure_role": "linear", "computed": {"perimeter_lf": 100}}]}
    assert put_ann(client, ann, project_id=pid).status_code == 200
    assert client.post(f"/api/projects/{pid}/canvas/commit").status_code == 200


def _qty(pid):
    return pipeline.load_model(pid).estimate_lines[0].qty


def test_saving_an_edited_assembly_counts_its_uses_and_update_moves_every_open_project(client):
    template = client.post("/api/library/templates/assembly", json=studs("0.10")).json()
    assert template["revision"] == 1
    for pid in ("p1", "p2", "sent"):
        _priced_with(client, template, pid)
    store.update_project("sent", status="submitted", submitted_at="2026-12-01")   # this bid went out at its total
    assert _qty("p1") == _qty("p2") == _qty("sent") == 10

    saved = client.put(f"/api/library/templates/assembly/{template['id']}", json=studs("0.12"))
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["revision"] == 2
    uses = body["uses"]
    assert (uses["projects"], uses["conditions"], uses["stale"], uses["locked_projects"]) == (3, 3, 3, 1)
    # saving alone changes no project (the conditions carry their own copy until they are updated)
    assert _qty("p1") == 10
    # an unchanged save does not move the version
    assert client.put(f"/api/library/templates/assembly/{template['id']}", json=studs("0.12")).json()["revision"] == 2

    out = client.post(f"/api/library/templates/assembly/{template['id']}/update-uses")
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["updated_projects"] == 2 and out["updated_conditions"] == 2 and not out["failed"]
    assert [s["project_id"] for s in out["skipped"]] == ["sent"] and out["skipped"][0]["reason"] == "bid_locked"
    assert all(u["estimate_refreshed"] for u in out["updated"])
    # the estimate follows on the open projects; the submitted bid keeps what went out
    assert _qty("p1") == _qty("p2") == 12
    assert _qty("sent") == 10
    for pid in ("p1", "p2"):
        cond = main._read_annotations(pid)["conditions"][0]
        assert cond["assembly_rev"] == 2 and cond["buildup"][0]["qty_formula"] == "perimeter_lf * 0.12"
        assert cond["buildup"][0]["origin"]["method"] == "company_assembly_v1"
    sent = main._read_annotations("sent")["conditions"][0]
    assert sent["assembly_rev"] == 1 and sent["buildup"][0]["qty_formula"] == "perimeter_lf * 0.10"
    after = client.get(f"/api/library/templates/assembly/{template['id']}/uses").json()
    assert (after["conditions"], after["stale"]) == (3, 1)


def test_an_assembly_nobody_uses_says_so_and_a_new_one_starts_at_version_one(client):
    template = client.post("/api/library/templates/assembly", json=studs("0.10")).json()
    saved = client.put(f"/api/library/templates/assembly/{template['id']}", json=studs("0.2")).json()
    assert saved["uses"]["projects"] == 0 and saved["uses"]["conditions"] == 0
    dup = client.post("/api/library/templates/assembly", json={"from": template["id"]}).json()
    assert dup["revision"] == 1
    assert library.get_template("assembly", template["id"])["revision"] == 2



def test_a_changed_component_waste_reaches_the_estimate_line_on_update(client):
    """QA walk 2026-12-15: a component's Waste % changed 0 -> 12 in the Library, Update said "Updated 1 condition", and the
    estimate line stayed at its measured 621.76 SF. Apply stamps the assembly's own waste "condition" (the company default
    leaves it); the update took that stamp for a waste typed on the condition and kept 0."""
    costbook.put("items", "tile", {"name": "Fictional tile", "unit": "sf", "unit_cost": 3.85})

    def tile(waste):
        return {"name": "Fictional tile floor", "trade": "flooring", "measure_kind": "area", "params": {},
                "components": [{"item": "Fictional tile", "cost_item_ref": "tile", "role": "finish", "unit": "sf",
                                "basis": "area_sf", "cost_category": "material", "waste_pct": waste}]}

    template = client.post("/api/library/templates/assembly", json=tile(0)).json()
    # the first Apply, as the condition panel saves it (engine_cli assembly-patch: the same assemblyPatch)
    [first] = main_patches([({"id": "f", "finish_tag": "FT-1", "measure_kind": "area", "params": {}}, template)])
    assert first["buildup"][0]["waste_src"] == "condition"
    cond = {"id": "f", "finish_tag": "FT-1", "measure_kind": "area", "params": {}, **first}
    ann = {"conditions": [cond], "shapes": [{"id": "s", "condition_id": "f", "measure_role": "floor_area", "computed": {"area_sf": 621.76}}]}
    r = put_ann(client, ann, project_id="p1")
    assert r.status_code == 200, r.text
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    assert _qty("p1") == pytest.approx(621.76, abs=0.01)

    assert client.put(f"/api/library/templates/assembly/{template['id']}", json=tile(0.12)).status_code == 200
    out = client.post(f"/api/library/templates/assembly/{template['id']}/update-uses").json()
    assert out["updated_conditions"] == 1
    row = main._read_annotations("p1")["conditions"][0]["buildup"][0]
    assert row["waste_pct"] == 0.12 and row["origin"]["waste_pct"] == 0.12
    line = pipeline.load_model("p1").estimate_lines[0]
    assert line.qty == pytest.approx(621.76 * 1.12, abs=0.01) and line.waste_pct == pytest.approx(0.12)


def main_patches(pairs):
    import assembly_uses
    return [r["patch"] for r in assembly_uses.patches(pairs)]
