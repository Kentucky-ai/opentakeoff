"""Generic canvas quantities reach the existing takeoff/pricing engines and survive replay."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import costbook
import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    path = tmp_path / "projects/p1"
    path.mkdir(parents=True)
    (path / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional generic project", "status": "in_review"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0,
                                            freight_rate_pct=0, tax_rate_pct=0))
    return TestClient(main.app)


def paint_rows():
    return [
        {"item": "Fictional coating", "role": "finish", "unit": "gal", "basis": "formula",
         "qty_formula": "perimeter_lf * height_ft", "coverage": 100, "cost_item_ref": "paint", "cost_code": "Painting"},
        {"item": "Fictional primer", "role": "primer", "unit": "gal", "basis": "formula",
         "qty_formula": "perimeter_lf * height_ft", "coverage": 200, "cost_item_ref": "primer", "cost_code": "Painting"},
        {"item": "Fictional painting", "role": "labor", "unit": "sf", "basis": "formula",
         "qty_formula": "perimeter_lf * height_ft", "productivity_ref": "coat", "cost_code": "Painting"},
    ]


def commit(client, ann):
    assert put_ann(client, ann).status_code == 200
    response = client.post("/api/projects/p1/canvas/commit")
    assert response.status_code == 200, response.text
    return pipeline.load_model("p1")


def test_same_trade_and_tag_are_separate_in_two_work_packages(client):
    packages = [{"id": "level-one", "label": "Level one", "trade": "paint"},
                {"id": "level-two", "label": "Level two", "trade": "paint"}]
    store.update_project("p1", work_packages=packages, active_work_package_id="level-one", work_package_version=1)
    ann = {"conditions": [{"id": "c1", "finish_tag": "A-1", "trade": "paint", "work_package_id": "level-one",
                           "measure_kind": "area", "buildup": []},
                          {"id": "c2", "finish_tag": "A-1", "trade": "paint", "work_package_id": "level-two",
                           "measure_kind": "area", "buildup": []}],
           "shapes": [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 100}},
                      {"id": "s2", "condition_id": "c2", "measure_role": "floor_area", "computed": {"area_sf": 200}}]}
    value = commit(client, ann)
    assert len(value.scope_items) == 2
    assert {scope.work_package_id: scope.measure.area_sf for scope in value.scope_items} == {"level-one": 100, "level-two": 200}
    before = {scope.id for scope in value.scope_items}
    replay = commit(client, ann)
    assert {scope.id for scope in replay.scope_items} == before
    preview = client.get('/api/projects/p1/canvas/reconcile').json()
    assert len({row['scope_item']['id'] for row in preview['resolutions']}) == 2
    assert client.get('/api/projects/p1/scope/duplicates').json()['groups'] == []
    refs = [scope.id for scope in replay.scope_items]
    assert client.post('/api/projects/p1/scope/merge', json={'keep_id': refs[0], 'drop_ids': refs[1:]}).status_code == 400
    assert len(pipeline.load_model('p1').scope_items) == 2


def test_unknown_condition_package_refuses_without_changing_model(client):
    before = pipeline.model_path('p1').read_bytes()
    assert put_ann(client, {"conditions": [{"id": "c1", "finish_tag": "A-1", "trade": "paint",
        "work_package_id": "foreign-package"}], "shapes": []}).status_code == 200
    assert client.post('/api/projects/p1/canvas/commit').status_code == 422
    assert pipeline.model_path('p1').read_bytes() == before


@pytest.mark.parametrize('metadata', [{'dimension': 'length', 'unit': 'm', 'origin': 'user'},
    {'dimension': 'length', 'unit': 'ft', 'origin': 'user', 'state': 'stale'},
    {'dimension': 'length', 'unit': 'ft', 'origin': 'inferred', 'state': 'candidate'}])
def test_typed_depth_cannot_be_reinterpreted_as_feet_or_partially_priced(client, metadata):
    row = {'item': 'Fictional fill', 'role': 'finish', 'unit': 'cy', 'basis': 'volume_cy'}
    ann = {'conditions': [{'id': 'a', 'finish_tag': 'FILL', 'trade': 'concrete', 'measure_kind': 'volume',
            'params': {'depth_ft': .5}, 'parameter_metadata': {'depth_ft': metadata}, 'buildup': [row]},
        {'id': 'b', 'finish_tag': 'FILL', 'trade': 'concrete', 'measure_kind': 'volume',
            'params': {'depth_ft': 1}, 'buildup': [row]}],
        'shapes': [{'id': 's1', 'condition_id': 'a', 'measure_role': 'floor_area', 'computed': {'area_sf': 100}},
                   {'id': 's2', 'condition_id': 'b', 'measure_role': 'floor_area', 'computed': {'area_sf': 200}}]}
    value = commit(client, ann)
    assert value.scope_items[0].measure.volume_cy is None
    assert value.estimate_lines[0].needs_qty and value.estimate_lines[0].qty is None


def test_linear_two_heights_costbook_and_productivity_share_one_engine(client):
    costbook.put("items", "paint", {"name": "Fictional coating", "unit": "gal", "unit_cost": 10})
    costbook.put("items", "primer", {"name": "Fictional primer", "unit": "gal", "unit_cost": 5})
    costbook.put("labor_classes", "worker", {"name": "Fictional worker", "base_wage": 20})
    costbook.put("crews", "crew", {"name": "Two workers", "members": [{"labor_class_id": "worker", "count": 2}]})
    costbook.put("productivity", "coat", {"name": "Fictional coating rate", "labor_label": "Unrelated lookup label",
                                          "crew_id": "crew", "units_per_hour": 100})
    ann = {"conditions": [
        {"id": "c1", "finish_tag": "P-1", "trade": "paint", "measure_kind": "linear", "params": {"height_ft": 8}, "buildup": paint_rows()},
        {"id": "c2", "finish_tag": "P-1", "trade": "paint", "measure_kind": "linear", "params": {"height_ft": 10}, "buildup": paint_rows()}],
        "shapes": [
            {"id": "a", "condition_id": "c1", "measure_role": "linear", "computed": {"perimeter_lf": 20}},
            {"id": "b", "condition_id": "c2", "measure_role": "linear", "computed": {"perimeter_lf": 30}}]}
    model = commit(client, ann)
    assert len(model.scope_items) == 1 and model.scope_items[0].trade == "paint"
    assert model.scope_items[0].measure.perimeter_lf == 50 and model.scope_items[0].measure.params == {}
    assert [line.base_qty for line in model.estimate_lines] == [460, 460, 460]
    assert [line.qty for line in model.estimate_lines] == [5, 3, 460]
    price = client.post("/api/projects/p1/priced-estimate").json()
    assert price["totals"]["bid_total"] == 249 and price["totals"]["labor_hours"] == 4.6 and price["stub_lines"] == 0
    fresh = WorksheetModel(project_id="p1")
    pipeline._apply_decisions(fresh, pipeline.load_decisions("p1"))
    assert fresh.scope_items[0].trade == "paint" and fresh.scope_items[0].buildup[0].formula_inputs
    assert fresh.estimate_lines[0].base_qty == 460
    assert commit(client, ann).estimate_lines[0].qty == 5
    model = commit(client, {**ann, "shapes": ann["shapes"][:1]})
    assert model.estimate_lines[0].base_qty == 160 and model.estimate_lines[0].qty == 2
    model = commit(client, {**ann, "shapes": []})
    assert model.scope_items[0].measure.perimeter_lf is None
    assert all(line.needs_qty and line.qty is None for line in model.estimate_lines)


def test_volume_uses_net_area_each_depth_and_multiplier(client):
    row = {"item": "Fictional fill", "role": "finish", "unit": "cy", "basis": "volume_cy"}
    ann = {"conditions": [
        {"id": "a", "finish_tag": "FILL", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": .5}, "multiplier": 2, "buildup": [row]},
        {"id": "b", "finish_tag": "FILL", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": 1}, "buildup": [row]}],
        "shapes": [
            {"id": "s1", "condition_id": "a", "measure_role": "floor_area", "computed": {"area_sf": 270}},
            {"id": "d1", "condition_id": "a", "measure_role": "deduct", "computed": {"area_sf": 27}},
            {"id": "s2", "condition_id": "b", "measure_role": "floor_area", "computed": {"area_sf": 54}}]}
    model = commit(client, ann)
    # (270-27)*.5*2/27 +54*1/27 = 11 CY, with no guessed common depth.
    assert model.scope_items[0].measure.volume_cy == 11 and model.estimate_lines[0].qty == 11
    assert sum(bucket.volume_cy or 0 for bucket in model.scope_items[0].measure_by) == 11
    model = commit(client, {**ann, "shapes": []})
    assert model.scope_items[0].measure.volume_cy is None and model.scope_items[0].measure.params == {}


def test_formula_rounds_each_repeated_condition_before_multiplier(client):
    model = commit(client, {"conditions": [{"id": "c", "finish_tag": "FRAMING", "trade": "framing", "multiplier": 2,
        "params": {"spacing_ft": 2}, "buildup": [{"item": "Fictional studs", "role": "finish", "unit": "ea",
        "basis": "formula", "qty_formula": "ceil(perimeter_lf / spacing_ft)"}]}],
        "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 5}}]})
    assert model.scope_items[0].measure.perimeter_lf == 10
    assert model.estimate_lines[0].qty == 6  # 2 × ceil(5/2), not ceil(10/2)


def test_manual_params_volume_count_replay_and_bad_values_do_not_write(client):
    model = commit(client, {"conditions": [{"id": "c", "finish_tag": "P-1", "trade": "paint", "params": {"height_ft": 8},
        "buildup": paint_rows()}], "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 20}}]})
    sid = model.scope_items[0].id
    response = client.post("/api/projects/p1/scope-measure", json={"scope_item_id": sid, "perimeter_lf": 5,
                           "volume_cy": 2, "count": 3, "params": {"height_ft": 6}})
    assert response.status_code == 200, response.text
    model = pipeline.load_model("p1")
    assert model.scope_items[0].measure.volume_cy == 2 and model.scope_items[0].measure.count == 3
    assert model.estimate_lines[0].base_qty == 30 and model.scope_items[0].buildup[0].formula_inputs == []
    before = pipeline.model_path("p1").read_bytes()
    decisions = pipeline.load_decisions("p1")
    for patch in [{"volume_cy": -1}, {"params": {"height_ft": "NaN"}}, {"params": {"area_sf": 2}}]:
        assert client.post("/api/projects/p1/scope-measure", json={"scope_item_id": sid, **patch}).status_code == 400
    assert pipeline.model_path("p1").read_bytes() == before and pipeline.load_decisions("p1") == decisions
    fresh = WorksheetModel(project_id="p1")
    pipeline._apply_decisions(fresh, decisions)
    assert fresh.scope_items[0].measure.params == {"height_ft": 6} and fresh.estimate_lines[0].base_qty == 30


@pytest.mark.parametrize("change", [{"params": {"height_ft": -1}}, {"params": {"height_ft": "NaN"}},
                                   {"multiplier": -1}, {"measure_kind": "imaginary"}])
def test_bad_generic_commit_is_atomic(client, change):
    before = pipeline.model_path("p1").read_bytes()
    ann = {"conditions": [{"id": "c", "finish_tag": "X", "trade": "paint", **change}],
           "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 10}}]}
    assert put_ann(client, ann).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 400
    assert pipeline.model_path("p1").read_bytes() == before


def test_same_tag_different_trades_do_not_reconcile_or_merge(client):
    ann = {"conditions": [{"id": "floor", "finish_tag": "X", "buildup": [{"item": "Flooring", "unit": "sf", "role": "finish"}]},
                           {"id": "paint", "finish_tag": "X", "trade": "paint", "buildup": [{"item": "Coating", "unit": "sf", "role": "finish"}]}],
           "shapes": [{"id": "f", "condition_id": "floor", "computed": {"area_sf": 100}},
                      {"id": "p", "condition_id": "paint", "computed": {"area_sf": 40}}]}
    model = commit(client, ann)
    assert len(model.scope_items) == 2
    values = {scope.trade: scope for scope in model.scope_items}
    assert values[""].measure.area_sf == 100 and values["paint"].measure.area_sf == 40
    preview = client.get("/api/projects/p1/canvas/reconcile").json()
    for row in preview["resolutions"]:
        assert row["scope_item"]["id"] == values["paint" if row["condition_id"] == "paint" else ""].id
    assert client.get("/api/projects/p1/scope/duplicates").json()["groups"] == []
    before = pipeline.model_path("p1").read_bytes()
    assert client.post("/api/projects/p1/scope/merge", json={"keep_id": values[""].id,
                       "drop_ids": [values["paint"].id]}).status_code == 400
    assert pipeline.model_path("p1").read_bytes() == before


def test_same_named_different_cost_items_never_pool_purchase_containers(client):
    rows = [{"item": "Fictional coating", "role": "finish", "unit": "gal", "coverage": 100, "cost_item_ref": ref}
            for ref in ["first", "second"]]
    model = commit(client, {"conditions": [{"id": "c", "finish_tag": "P-1", "trade": "paint", "buildup": rows}],
                           "shapes": [{"id": "s", "condition_id": "c", "computed": {"area_sf": 40}}]})
    assert len(model.estimate_lines) == 2 and [line.qty for line in model.estimate_lines] == [1, 1]


def test_generic_level_variant_preview_and_commit_reconcile_to_the_same_scope(client):
    ann = {"conditions": [{"id": "c", "finish_tag": "P-1", "trade": "paint", "params": {"height_ft": 8}, "buildup": paint_rows()}],
           "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 20}}]}
    first = commit(client, ann)
    sid = first.scope_items[0].id
    ann["conditions"].append({**ann["conditions"][0], "id": "twin", "finish_tag": "P-1 — 2nd Floor"})
    ann["shapes"].append({"id": "t", "condition_id": "twin", "measure_role": "linear", "computed": {"perimeter_lf": 10}})
    assert put_ann(client, ann).status_code == 200
    row = next(row for row in client.get("/api/projects/p1/canvas/reconcile").json()["resolutions"] if row["condition_id"] == "twin")
    assert row["scope_item"]["id"] == sid
    model = commit(client, ann)
    assert len(model.scope_items) == 1 and model.scope_items[0].id == sid and model.scope_items[0].measure.perimeter_lf == 30


def test_overdeducted_volume_remains_loadable_and_needs_quantity(client):
    model = commit(client, {"conditions": [{"id": "c", "finish_tag": "FILL", "trade": "concrete", "measure_kind": "volume",
        "params": {"depth_ft": 1}, "buildup": [{"item": "Fictional fill", "role": "finish", "unit": "cy", "basis": "volume_cy"}]}],
        "shapes": [{"id": "s", "condition_id": "c", "computed": {"area_sf": 10}},
                   {"id": "d", "condition_id": "c", "measure_role": "deduct", "computed": {"area_sf": 20}}]})
    assert model.scope_items[0].measure.volume_cy is None
    assert model.estimate_lines[0].needs_qty and model.estimate_lines[0].qty is None


def test_derived_measure_overflow_does_not_write_model(client):
    before = pipeline.model_path("p1").read_bytes()
    assert put_ann(client, {"conditions": [{"id": "c", "finish_tag": "FILL", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": 1e308}}],
                           "shapes": [{"id": "s", "condition_id": "c", "computed": {"area_sf": 1000}}]}).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 400
    assert pipeline.model_path("p1").read_bytes() == before


def test_generic_add_is_typed_idempotent_and_isolated_by_trade(client):
    body = {"tag": "X-1", "trade": "Paint", "measure_kind": "linear", "params": {"height_ft": 8}}
    first = client.post("/api/projects/p1/canvas/add-condition", json=body)
    assert first.status_code == 200, first.text
    repeated = client.post("/api/projects/p1/canvas/add-condition", json={**body, "tag": "x 1", "params": {"height_ft": 20}})
    assert repeated.json()["already"] and repeated.json()["condition_id"] == first.json()["condition_id"]
    second = client.post("/api/projects/p1/canvas/add-condition", json={**body, "trade": "drywall"})
    assert second.status_code == 200 and second.json()["condition_id"] != first.json()["condition_id"]
    conds = client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    assert len(conds) == 2 and conds[0]["params"] == {"height_ft": 8}
    assert conds[0]["flooring_type"] == "unknown" and conds[0]["buildup"] == []
    assert first.json()["decisions"] == []
    removed = client.post("/api/projects/p1/canvas/remove-condition", json={"tag": "X-1", "trade": "paint"})
    assert removed.json()["removed"] == 1
    assert client.get("/api/projects/p1/canvas/annotations").json()["conditions"][0]["trade"] == "drywall"


@pytest.mark.parametrize("patch", [{"trade": "x" * 81}, {"tag": " "}, {"measure_kind": "guess"},
                                  {"params": {"area_sf": 20}}, {"params": {"height_ft": -1}},
                                  {"params": {"height_ft": "NaN"}}, {"params": {"bad-name": 3}}])
def test_generic_add_invalid_inputs_leave_annotations_unchanged(client, patch):
    response = client.post("/api/projects/p1/canvas/add-condition", json={"tag": "P-1", "trade": "paint", **patch})
    assert response.status_code == 422
    assert not client.get("/api/projects/p1/canvas/annotations").json().get("conditions")


def test_generic_commit_and_costbook_price_work_with_flooring_suite_off(client):
    import suites
    suites.set_enabled([])
    costbook.put("items", "paint", {"name": "Fictional coating", "unit": "gal", "unit_cost": 10})
    ann = {"conditions": [{"id": "c", "finish_tag": "P-1", "trade": "paint", "measure_kind": "linear",
                           "params": {"height_ft": 8}, "buildup": paint_rows()[:1]}],
           "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 20}}]}
    value = commit(client, ann)
    assert value.scope_items[0].trade == "paint" and value.estimate_lines[0].qty == 2
    result = client.post("/api/projects/p1/priced-estimate").json()
    assert result["totals"]["bid_total"] == 20 and result["stub_lines"] == 0


def test_add_condition_rejects_a_named_wrong_package_before_writing(client):
    store.update_project('p1', work_packages=[{'id':'floor', 'label':'Flooring', 'trade':'flooring'}],
                         active_work_package_id='floor', work_package_version=1)
    before = main._read_annotations('p1')
    response = client.post('/api/projects/p1/canvas/add-condition',
                           json={'tag':'GENERAL-AREA', 'trade':'general', 'measure_kind':'area', 'work_package_id':'floor'})
    assert response.status_code == 422 and 'matching work package' in response.json()['detail']
    assert main._read_annotations('p1') == before


def test_another_trade_joins_its_own_package_and_the_active_one_stays(client):
    """Live 2026-10-17: an electrical takeoff on a Flooring-package project was refused three times ("Condition trade
    does not match the selected work package") and the assistant told the person to add a package in settings."""
    store.update_project('p1', work_packages=[{'id':'floor', 'label':'Flooring', 'trade':'flooring'},
                                              {'id':'general', 'label':'General', 'trade':'general'}],
                         active_work_package_id='floor', work_package_version=1)
    post = lambda tag, trade: client.post('/api/projects/p1/canvas/add-condition',
                                          json={'tag': tag, 'trade': trade, 'measure_kind': 'count'})
    assert post('GEN-1', 'general').status_code == 200            # the project's General package
    assert post('LF-A', 'electrical').status_code == 200          # no Electrical package yet: one is added
    assert post('LF-B', 'electrical').status_code == 200          # ...once
    record = store.get_project('p1')
    assert [p['id'] for p in record['work_packages']] == ['floor', 'general', 'electrical']
    assert record['work_packages'][2]['trade'] == 'electrical' and record['work_packages'][2]['label'] == 'Electrical'
    assert record['active_work_package_id'] == 'floor' and record['work_package_version'] == 2
    by_tag = {c['finish_tag']: c['work_package_id'] for c in main._read_annotations('p1')['conditions']}
    assert by_tag == {'GEN-1': 'general', 'LF-A': 'electrical', 'LF-B': 'electrical'}


def test_add_condition_uses_matching_general_package_without_flooring_gate(client):
    store.update_project('p1', work_packages=[{'id':'general', 'label':'General', 'trade':'general'}],
                         active_work_package_id='general', work_package_version=1)
    response = client.post('/api/projects/p1/canvas/add-condition',
                           json={'tag':'GENERAL-COUNT', 'trade':'general', 'measure_kind':'count'})
    assert response.status_code == 200, response.text
    saved = main._read_annotations('p1')['conditions'][0]
    assert saved['work_package_id'] == 'general' and saved['trade'] == 'general'


def test_explicit_ceiling_area_keeps_its_surface_through_commit_and_estimate(client):
    ann={'conditions':[{'id':'ceiling','finish_tag':'C-TEST','trade':'ceiling','measure_kind':'area',
          'buildup':[{'item':'Fictional ceiling labor','role':'labor','unit':'sf','basis':'area_sf'}]}],
         'shapes':[{'id':'ceil-a','condition_id':'ceiling','measure_role':'floor_area',
                    'computed':{'area_sf':120}}]}
    value=commit(client,ann)
    scope=value.scope_items[0]
    assert scope.surface=='ceiling' and scope.measure.area_sf==120
    assert value.estimate_lines[0].qty==120
    assert 'ceiling area' in value.estimate_lines[0].rationale
    replay=commit(client,ann)
    assert replay.scope_items[0].surface=='ceiling'
    assert replay.estimate_lines[0].qty==120


@pytest.mark.parametrize("metadata, wall_sf", [
    ({"dimension": "length", "unit": "ft", "origin": "user"}, 450.0),
    ({"dimension": "length", "unit": "ft", "origin": "inferred"}, None)])
def test_a_linear_trade_run_with_a_wall_height_measures_its_wall_surface(client, metadata, wall_sf):
    # trade check 2026-10-30: a wallcovering run drawn Linear at Height 9 priced its wall_sf rows at "needs quantity"
    rows = [{"item": "Fictional wallcovering", "role": "finish", "unit": "sy", "basis": "wall_sf", "waste_pct": 0.1},
            {"item": "Fictional hanging labor", "role": "labor", "unit": "sy", "basis": "wall_sf"}]
    ann = {"conditions": [{"id": "wc", "finish_tag": "WC-1", "trade": "wall covering", "measure_kind": "linear",
                           "height_ft": 9, "params": {}, "parameter_metadata": {"height_ft": metadata}, "buildup": rows}],
           "shapes": [{"id": "run", "condition_id": "wc", "measure_role": "linear", "computed": {"perimeter_lf": 50}}]}
    model = commit(client, ann)
    assert model.scope_items[0].measure.perimeter_lf == 50 and model.scope_items[0].measure.wall_sf == wall_sf
    if wall_sf:
        assert [(line.base_qty, line.qty) for line in model.estimate_lines] == [(50, 55), (50, 50)]   # 450 SF = 50 SY
    else:
        assert all(line.qty is None for line in model.estimate_lines)


@pytest.mark.parametrize("cond, height", [
    # Linear tool check 2026-12-16: the parameter box wrote params.height_ft = 7 alone; the rail's H box showed 7, the
    # commit's formulas read 7, and the Estimate's wall surface kept reading height_ft = 9 (390.48 LF x 9 = 3,514.35 SF)
    ({"trade": "wall covering", "height_ft": 9, "params": {"height_ft": 7}}, 7),
    ({"trade": "wall covering", "height_ft": 9, "params": {"height_ft": 9}}, 9),
    ({"trade": "wall covering", "height_ft": 9, "params": {}}, 9),
    ({"trade": "wall covering", "params": {"height_ft": 7}}, 7)])
def test_a_linear_trade_runs_wall_surface_reads_the_one_condition_height(client, cond, height):
    from condition_height import condition_height_ft
    import revision_quantity
    rows = [{"item": "Fictional wallcovering", "role": "finish", "unit": "sf", "basis": "wall_sf"}]
    full = {"id": "wc", "finish_tag": "WC-1", "measure_kind": "linear",
            "parameter_metadata": {"height_ft": {"dimension": "length", "unit": "ft", "origin": "user"}}, "buildup": rows, **cond}
    run = {"id": "run", "condition_id": "wc", "measure_role": "linear", "computed": {"perimeter_lf": 390.48}}
    assert condition_height_ft(full) == height
    model = commit(client, {"conditions": [full], "shapes": [run]})
    assert model.scope_items[0].measure.wall_sf == pytest.approx(390.48 * height)
    assert model.estimate_lines[0].base_qty == pytest.approx(390.48 * height, abs=0.01)
    assert revision_quantity.priced_quantity(run, full) == (pytest.approx(390.48 * height), "SF")


def test_condition_height_ft_reads_height_ft_on_a_condition_of_no_other_trade():
    from condition_height import condition_height_ft
    assert condition_height_ft({"height_ft": 9, "params": {"height_ft": 7}}) == 9
    assert condition_height_ft({"params": {"height_ft": 7}}) == 7
    assert condition_height_ft({"height_ft": None, "params": {}}) is None
    assert condition_height_ft({"trade": "paint", "height_ft": "x", "params": {"height_ft": True}}) is None


def _rename(cond, new_tag):
    """What the Conditions panel does: the tag changes and the edit is recorded on the condition."""
    return {**cond, "finish_tag": new_tag,
            "edits": [*(cond.get("edits") or []), {"field": "finish_tag", "from": cond["finish_tag"], "to": new_tag, "ts": "2026-11-20T13:07:00.552Z"}]}


def test_renaming_a_committed_condition_renames_its_estimate_line_instead_of_orphaning_it(client):
    """Sweep-03: the rename left the old tag's scope item behind with no quantity, and the estimate kept a blocking
    "needs quantity" line under the old name beside the renamed one."""
    store.update_project("p1", work_packages=[{"id": "walls", "label": "Walls", "trade": "paint"}], active_work_package_id="walls", work_package_version=1)
    cond = {"id": "c1", "finish_tag": "P-1", "trade": "paint", "work_package_id": "walls", "measure_kind": "area", "buildup": [
        {"key": "r1", "item": "Fictional coating", "role": "finish", "unit": "sf", "basis": "area_sf", "cost_item_ref": "paint"}]}
    shape = {"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 100}}
    first = commit(client, {"conditions": [cond], "shapes": [shape]})
    (scope,) = first.scope_items
    renamed = commit(client, {"conditions": [_rename(cond, "P-9")], "shapes": [shape]})
    assert [(s.id, s.finish_tag, s.measure.area_sf) for s in renamed.scope_items] == [(scope.id, "P-9", 100)]
    assert {l.finish_tag for l in renamed.estimate_lines} == {"P-9"}
    # a second condition that already holds the new tag is never merged into: the old scope item stays untouched
    other = {"id": "c2", "finish_tag": "P-2", "trade": "paint", "work_package_id": "walls", "measure_kind": "area", "buildup": []}
    shape2 = {"id": "s2", "condition_id": "c2", "measure_role": "floor_area", "computed": {"area_sf": 40}}
    both = commit(client, {"conditions": [_rename(cond, "P-9"), other], "shapes": [shape, shape2]})
    assert sorted((s.finish_tag, s.measure.area_sf) for s in both.scope_items) == [("P-2", 40), ("P-9", 100)]
    clash = commit(client, {"conditions": [_rename(cond, "P-2")  | {"edits": [{"field": "finish_tag", "from": "P-9", "to": "P-2"}]}, other], "shapes": [shape, shape2]})
    assert len(clash.scope_items) == 2


def test_renaming_a_committed_flooring_condition_keeps_one_estimate_line(client):
    cond = {"id": "f1", "finish_tag": "LVT-1", "flooring_type": "lvt", "buildup": []}
    shape = {"id": "s1", "condition_id": "f1", "measure_role": "floor_area", "computed": {"area_sf": 100}}
    first = commit(client, {"conditions": [cond], "shapes": [shape]})
    renamed = commit(client, {"conditions": [_rename(cond, "LVT-9")], "shapes": [shape]})
    assert [(s.id, s.finish_tag, s.measure.area_sf) for s in renamed.scope_items] == [(first.scope_items[0].id, "LVT-9", 100.0)]
    assert {l.finish_tag for l in renamed.estimate_lines} == {"LVT-9"}


def test_a_trade_ceiling_area_prices_its_wall_angle_on_the_room_perimeter(client):
    # drywall trade check 2026-11-21: an ACT assembly's wall-angle row (perimeter_lf) on an area condition read
    # "needs quantity" for every ceiling
    rows = [{"item": "Fictional ceiling tile", "role": "finish", "unit": "sf", "basis": "area_sf"},
            {"item": "Fictional wall angle", "role": "finish", "unit": "lf", "basis": "formula", "qty_formula": "perimeter_lf"}]
    ann = {"conditions": [{"id": "act", "finish_tag": "ACT-1", "trade": "acoustical ceiling", "measure_kind": "area",
                           "params": {}, "buildup": rows}],
           "shapes": [{"id": "r1", "condition_id": "act", "measure_role": "floor_area", "computed": {"area_sf": 200, "perimeter_lf": 60}},
                      {"id": "r2", "condition_id": "act", "measure_role": "floor_area", "computed": {"area_sf": 100, "perimeter_lf": 40}}]}
    model = commit(client, ann)
    assert model.scope_items[0].measure.area_sf == 300 and model.scope_items[0].measure.perimeter_lf == 100
    assert [line.qty for line in model.estimate_lines] == [300, 100]


def test_a_general_trade_area_with_no_build_up_keeps_its_square_feet(client):
    # review 2026-12-03: LVT-1 booked to General reached build_estimate with qty null ("needs quantity") although
    # send_takeoff_to_estimate carried 8,077.7 SF: the commit's outline LF made the area two measures
    ann = {"conditions": [{"id": "lvt", "finish_tag": "LVT-1", "trade": "general", "measure_kind": "area", "params": {},
                           "buildup": []}],
           "shapes": [{"id": "r1", "condition_id": "lvt", "measure_role": "floor_area",
                       "computed": {"area_sf": 8077.7, "perimeter_lf": 612.4}}]}
    model = commit(client, ann)
    [line] = model.estimate_lines
    assert (line.qty, line.unit, line.recipe, line.needs_qty) == (8077.7, "sf", "_measured", False)


def test_a_condition_moved_to_another_trade_keeps_one_estimate_line(client):
    # drywall trade check 2026-11-21: ACT-1's assembly re-filed it under Acoustical ceiling; the old drywall scope item
    # stayed behind with "needs quantity" lines beside the new ones
    rows = [{"item": "Fictional ceiling tile", "role": "finish", "unit": "sf", "basis": "area_sf"}]
    cond = {"id": "act", "finish_tag": "ACT-1", "trade": "drywall", "measure_kind": "area", "params": {}, "buildup": rows}
    shape = {"id": "r1", "condition_id": "act", "measure_role": "floor_area", "computed": {"area_sf": 200, "perimeter_lf": 60}}
    first = commit(client, {"conditions": [cond], "shapes": [shape]})
    moved = commit(client, {"conditions": [{**cond, "trade": "acoustical ceiling"}], "shapes": [shape]})
    assert [(s.id, s.measure.area_sf) for s in moved.scope_items] == [(first.scope_items[0].id, 200)]
    assert [line.qty for line in moved.estimate_lines] == [200]


def test_waste_applies_to_the_measured_length_before_it_is_rounded(client):
    # drywall trade check 2026-11-21: 107.976046 LF of wall angle was rounded to 107.98 and then given 10 % waste
    # (118.78); waste on the measured length, rounded once at the line, is 118.77
    rows = [{"item": "Fictional wall angle", "role": "finish", "unit": "lf", "basis": "perimeter_lf", "waste_pct": 0.1}]
    ann = {"conditions": [{"id": "wa", "finish_tag": "WA-1", "trade": "acoustical ceiling", "measure_kind": "linear",
                           "params": {}, "buildup": rows}],
           "shapes": [{"id": "r", "condition_id": "wa", "measure_role": "linear", "computed": {"perimeter_lf": 107.976046}}]}
    model = commit(client, ann)
    assert model.estimate_lines[0].qty == 118.77


def test_a_sheet_scaled_by_hand_says_so_where_no_scale_was_read(tmp_path):
    # drywall trade check 2026-11-21: Documents said "Scale not read" for a sheet scaled and checked by hand
    import json as _json
    import plan_index
    LABEL = "3/32 in = 1 ft"
    (tmp_path / "takeoff_canvas").mkdir()
    (tmp_path / "takeoff_canvas" / "annotations.json").write_text(_json.dumps({"sheets": [
        {"sheet_id": "A-102.pdf", "units_per_px": 0.074, "scale_origin": {"selected_label": LABEL, "via": "standard_select"}}]}))
    rows = [{"sheet_id": "A-102.pdf", "scale": None}, {"sheet_id": "A-103.pdf", "scale": None},
            {"sheet_id": "A-104.pdf", "scale": {"label": "1/8 in = 1 ft"}}]
    # one reader of the scales set on the canvas (plan_index._hand_scales, concrete's; the Documents rows' scale_by_hand
    # comes from main._hand_scales, test_documents_scale_by_hand): drywall's own copy was the same fix
    hand = plan_index._hand_scales(tmp_path)
    assert hand == {"A-102.pdf": {"label": LABEL, "set_by": "hand"}}
    assert [r["sheet_id"] for r in rows if r["sheet_id"] in hand] == ["A-102.pdf"]


def test_a_not_priced_condition_is_drawn_but_never_reaches_the_estimate(client):
    """The walls takeoff's "Existing to remain" (owner option A 2026-12-04): shown on the plan, kept out of the estimate."""
    made = client.post("/api/projects/p1/canvas/add-condition", json={"tag": "Existing to remain", "trade": "framing",
                                                                       "measure_kind": "linear", "not_priced": True})
    assert made.status_code == 200, made.text
    cond = next(c for c in client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
                if c["id"] == made.json()["condition_id"])
    assert cond["not_priced"] is True
    ann = {"conditions": [cond, {"id": "new", "finish_tag": "W-1", "trade": "framing", "measure_kind": "linear",
                                 "buildup": paint_rows()}],
           "shapes": [{"id": "a", "condition_id": cond["id"], "measure_role": "linear", "computed": {"perimeter_lf": 14}},
                      {"id": "b", "condition_id": "new", "measure_role": "linear", "computed": {"perimeter_lf": 20}}]}
    model = commit(client, ann)
    assert [(s.finish_tag, s.measure.perimeter_lf) for s in model.scope_items] == [("W-1", 20)]
    assert client.post("/api/projects/p1/canvas/add-condition", json={"tag": "Plain", "trade": "framing"}).status_code == 200
    plain = next(c for c in client.get("/api/projects/p1/canvas/annotations").json()["conditions"] if c["finish_tag"] == "Plain")
    assert "not_priced" not in plain
