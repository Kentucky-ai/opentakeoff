"""Takeoff canvas Phase 1 — annotation persistence + commit-to-Measure.

Verifies GET/PUT /canvas/annotations round-trip and that POST /canvas/commit sums
each condition's shapes (deductions subtract) into the matching ScopeItem.measure
by finish tag — creating the scope item when absent — then re-runs the takeoff.
No Claude, no network.
"""
import json
import copy

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


def _fixture_model() -> WorksheetModel:
    m = WorksheetModel(project_id="p1", project_name="Maple")
    m.scope_items = [
        ScopeItem(id="SI-lvt", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=10)),
    ]
    takeoff_engine.run_takeoff(m)
    return m


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    (tmp_path / "p1" / "model.json").write_text(json.dumps(_fixture_model().model_dump(by_alias=True)))
    return TestClient(main.app), tmp_path


_ANN = {
    "conditions": [
        {"id": "c1", "finish_tag": "LVT-1", "color": "#c96442"},
        {"id": "c2", "finish_tag": "NEW-1", "color": "#000000"},
    ],
    "shapes": [
        {"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 300, "perimeter_lf": 70}},
        {"id": "s2", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 200, "perimeter_lf": 60}},
        {"id": "s3", "condition_id": "c1", "measure_role": "deduct", "computed": {"area_sf": 50}},
        {"id": "s4", "condition_id": "c2", "measure_role": "floor_area", "computed": {"area_sf": 100, "perimeter_lf": 40}},
        {"id": "s5", "condition_id": "c1", "measure_role": "linear", "computed": {"perimeter_lf": 80}},
        {"id": "s6", "condition_id": "c1", "measure_role": "count", "computed": {"count": 1}},
        {"id": "s7", "condition_id": "c1", "measure_role": "count", "computed": {"count": 1}},
    ],
}


def test_commit_excludes_pending_area_without_changing_canvas(client):
    c,root=client
    ann=copy.deepcopy(_ANN)
    ann['shapes'][0]['origin']={'method':'mcp_agent_v1','reviewed':False}
    ann['shapes'][3]['origin']={'method':'mcp_agent_v1','reviewed':False}
    assert put_ann(c,ann).status_code==200
    response=c.post('/api/projects/p1/canvas/commit')
    assert response.status_code==200,response.text
    model=json.loads((root/'p1/model.json').read_text())
    lvt=next(s for s in model['scope_items'] if s['finish_tag']=='LVT-1')
    assert lvt['measure']['area_sf']==150  # accepted 200 less accepted deduct 50
    assert not any(s['finish_tag']=='NEW-1' for s in model['scope_items'])
    saved=c.get('/api/projects/p1/canvas/annotations').json()
    assert len(saved['shapes'])==7 and saved['shapes'][0]['origin']['reviewed'] is False


def test_commit_clears_stale_canvas_quantity_when_all_its_work_is_pending(client):
    c,root=client
    ann=copy.deepcopy(_ANN)
    assert put_ann(c,ann).status_code==200
    assert c.post('/api/projects/p1/canvas/commit').status_code==200
    for shape in ann['shapes']:
        if shape['condition_id']=='c1':shape['origin']={'method':'mcp_agent_v1','reviewed':False}
    assert put_ann(c,ann).status_code==200
    response=c.post('/api/projects/p1/canvas/commit',json={'fingerprints':{'c1':'accepted-empty'}})
    assert response.status_code==200,response.text
    model=json.loads((root/'p1/model.json').read_text())
    lvt=next(s for s in model['scope_items'] if s['finish_tag']=='LVT-1')
    assert lvt['measure']['area_sf'] is None and lvt['measure']['count'] is None
    assert next(s for s in model['scope_items'] if s['finish_tag']=='NEW-1')['measure']['area_sf']==100
    cleared=next(row for row in response.json()['committed'] if 'c1' in row['cond_ids'])
    assert cleared['cleared'] and cleared['count']==0
    assert c.get('/api/projects/p1/canvas/annotations').json()['conditions'][0]['committed_fp']=='accepted-empty'


@pytest.mark.parametrize('operation,included',[('add',False),('patch',True),('remove',True)])
def test_commit_uses_current_accepted_buildup_and_does_not_apply_pending_edits(client,operation,included):
    c,root=client
    ann=copy.deepcopy(_ANN)
    ann['conditions'][0]['buildup']=[
        {'key':'kept','item':'Material','role':'finish','unit':'sf','basis':'area_sf'},
        {'key':'pencil','item':'Install','role':'labor','unit':'sf','basis':'area_sf',
         'origin':{'reviewed':False,'op':operation,'patch':{'unit':'ea','basis':'count'}}}]
    assert put_ann(c,ann).status_code==200
    response=c.post('/api/projects/p1/canvas/commit')
    assert response.status_code==200,response.text
    model=json.loads((root/'p1/model.json').read_text())
    item=next(s for s in model['scope_items'] if s['finish_tag']=='LVT-1')
    assert any(row['key']=='pencil' for row in item['buildup']) is included
    if included:
        row=next(row for row in item['buildup'] if row['key']=='pencil')
        assert row['unit']=='sf' and row['basis']=='area_sf'  # proposed patch has not applied
    saved=c.get('/api/projects/p1/canvas/annotations').json()
    assert saved['conditions'][0]['buildup'][1]['origin']['reviewed'] is False


def test_annotations_round_trip(client):
    c, _ = client
    r = c.put("/api/projects/p1/canvas/annotations", json=_ANN)
    assert r.status_code == 200 and r.json()["shapes"] == 7
    got = c.get("/api/projects/p1/canvas/annotations").json()
    assert got["schema"] == "spline.takeoff_canvas.v1"
    assert got["project_id"] == "p1"
    assert len(got["shapes"]) == 7 and len(got["conditions"]) == 2


def test_annotations_default_when_absent(client):
    c, _ = client
    got = c.get("/api/projects/p1/canvas/annotations").json()
    assert got["shapes"] == [] and got["conditions"] == []


def test_deleting_last_shape_clears_canvas_measures_and_row_quantities(client):
    from conftest import put_ann
    c, tmp = client
    ann = {"conditions": [{"id": "c", "finish_tag": "NEW-1", "buildup": [
        {"item": "Material", "role": "finish", "unit": "sf", "basis": "area_sf"},
        {"item": "Glue", "role": "adhesive", "unit": "gal", "coverage": 100}]}],
        "shapes": [{"id": "s", "condition_id": "c", "measure_role": "floor_area", "computed": {"area_sf": 200}}]}
    assert put_ann(c, ann).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    assert put_ann(c, {**ann, "shapes": []}).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    model = json.loads((tmp / "p1" / "model.json").read_text())
    si = next(s for s in model["scope_items"] if s["finish_tag"] == "NEW-1")
    assert si["measure"]["area_sf"] is None and si["measure_by"] == []
    assert all(row.get("basis_qty") is None for row in si["buildup"])
    assert all(line["needs_qty"] for line in model["estimate_lines"] if line["scope_item_ref"] == si["id"])
    # The extracted item never owned a canvas shape; its original measure stays.
    assert next(s for s in model["scope_items"] if s["id"] == "SI-lvt")["measure"]["area_sf"] == 10


def test_deleting_linear_count_and_wall_shapes_clears_each_measure(client):
    from conftest import put_ann
    c, tmp = client
    ann = {"conditions": [{"id": "c", "finish_tag": "LVT-1"}], "shapes": [
        {"id": "area", "condition_id": "c", "measure_role": "floor_area", "computed": {"area_sf": 100}},
        {"id": "line", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 20}},
        {"id": "count", "condition_id": "c", "measure_role": "count", "computed": {"count": 3}},
        {"id": "wall", "condition_id": "c", "measure_role": "surface_area", "computed": {"area_sf": 40}}]}
    assert put_ann(c, ann).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    assert put_ann(c, {**ann, "shapes": ann["shapes"][:1]}).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    model = json.loads((tmp / "p1" / "model.json").read_text())
    measure = next(s for s in model["scope_items"] if s["id"] == "SI-lvt")["measure"]
    assert measure["area_sf"] == 100
    assert measure["perimeter_lf"] is None and measure["count"] is None and measure["wall_sf"] is None


def test_count_buildup_repeated_commit_keeps_measured_quantity(client):
    c, tmp = client
    ann = {
        "conditions": [{"id": "ct", "finish_tag": "TR-X", "multiplier": 3,
                        "buildup": [
                            {"item": "Tread", "role": "finish", "unit": "ea", "basis": "count"},
                            {"item": "Edge installation", "role": "labor", "unit": "lf",
                             "basis": "count", "coverage": 0.125}]}],
        "shapes": [{"id": "ct1", "condition_id": "ct", "measure_role": "count",
                    "computed": {"count": 4}}],
    }
    assert c.put("/api/projects/p1/canvas/annotations", json=ann).status_code == 200
    for _ in range(2):
        assert c.post("/api/projects/p1/canvas/commit").status_code == 200
        saved = json.loads((tmp / "p1" / "model.json").read_text())
        scope = next(s for s in saved["scope_items"] if s["finish_tag"] == "TR-X")
        assert scope["measure"]["count"] == 12
        lines = {l["item"]: l for l in saved["estimate_lines"] if l["scope_item_ref"] == scope["id"]}
        assert lines["Tread"]["qty"] == 12
        assert lines["Edge installation"]["qty"] == 96
        assert not any(l["needs_qty"] for l in lines.values())


def test_invalid_json_rejected(client):
    c, _ = client
    r = c.put("/api/projects/p1/canvas/annotations", content="{not json",
              headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_commit_sums_with_deduction(client):
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations", json=_ANN)
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200
    committed = {x["finish_tag"]: x for x in r.json()["committed"]}
    # role-aware: area 300+200-50=450 SF; LF only from the linear shape (80); count 2 EA
    assert committed["LVT-1"]["area_sf"] == 450
    assert committed["LVT-1"]["perimeter_lf"] == 80      # area shapes no longer dump perimeter into LF
    assert committed["LVT-1"]["count"] == 2
    # persisted onto the existing scope item with source=takeoff, and takeoff re-ran
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    si = next(s for s in saved["scope_items"] if s["id"] == "SI-lvt")
    assert si["measure"]["area_sf"] == 450 and si["measure"]["count"] == 2 and si["measure"]["source"] == "canvas"   # a traced job, not a Stack import — no prep/trench allowances sprout
    assert any(l["scope_item_ref"] == "SI-lvt" for l in saved["estimate_lines"])


def test_commit_reconciled_deduct_not_double_counted(client):
    """#140 — a deduct the canvas already reconciled into a real hole in its
    parent shape (cuts_shape_id set) must NOT also subtract here: the
    parent's own computed.area_sf (960) already nets the cut out. Mirrors
    lib/totals.js's shapeFloorDelta — same rule, two summers, must agree."""
    c, tmp = client
    ann = {
        "conditions": [{"id": "c1", "finish_tag": "LVT-1", "color": "#000"}],
        "shapes": [
            {"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 960}},
            {"id": "s2", "condition_id": "c1", "measure_role": "deduct", "cuts_shape_id": "s1", "computed": {"area_sf": 40}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    r = c.post("/api/projects/p1/canvas/commit")
    committed = {x["finish_tag"]: x for x in r.json()["committed"]}
    assert committed["LVT-1"]["area_sf"] == 960          # NOT 920 — the hole is already netted into s1
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    si = next(s for s in saved["scope_items"] if s["finish_tag"] == "LVT-1")
    assert si["measure"]["area_sf"] == 960


def test_commit_unreconciled_deduct_still_subtracts(client):
    """No-regression case: a deduct with no cuts_shape_id (the legacy
    independent-shape path, still the fallback for ambiguous cutouts) keeps
    subtracting exactly as it always has."""
    c, _ = client
    ann = {
        "conditions": [{"id": "c1", "finish_tag": "LVT-1", "color": "#000"}],
        "shapes": [
            {"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 1000}},
            {"id": "s2", "condition_id": "c1", "measure_role": "deduct", "computed": {"area_sf": 40}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    r = c.post("/api/projects/p1/canvas/commit")
    committed = {x["finish_tag"]: x for x in r.json()["committed"]}
    assert committed["LVT-1"]["area_sf"] == 960


def test_commit_creates_scope_for_new_tag(client):
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations", json=_ANN)
    c.post("/api/projects/p1/canvas/commit")
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    new = [s for s in saved["scope_items"] if s["finish_tag"] == "NEW-1"]
    assert len(new) == 1 and new[0]["measure"]["area_sf"] == 100
    assert new[0]["measure"]["source"] == "canvas"


def test_commit_applies_multiplier(client):
    c, _ = client
    ann = {
        "conditions": [{"id": "c1", "finish_tag": "LVT-1", "color": "#000", "multiplier": 3}],
        "shapes": [
            {"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 100}},
            {"id": "s2", "condition_id": "c1", "measure_role": "linear", "computed": {"perimeter_lf": 40}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    r = c.post("/api/projects/p1/canvas/commit")
    committed = {x["finish_tag"]: x for x in r.json()["committed"]}
    assert committed["LVT-1"]["area_sf"] == 300       # 100 × 3 identical units
    assert committed["LVT-1"]["perimeter_lf"] == 120  # linear 40 × 3


def test_commit_unknown_project_404(client):
    c, _ = client
    assert c.post("/api/projects/ghost/canvas/commit").status_code == 404


def test_commit_surface_area_wall_sf(client):
    """Wall traces (surface_area) land in area_sf AND wall_sf — and never in base LF."""
    c, tmp = client
    ann = {
        "conditions": [{"id": "c1", "finish_tag": "WT-1", "color": "#000", "height_ft": 8}],
        "shapes": [
            # 30 LF wall trace × 8 ft = 240 SF (client computes; commit sums)
            {"id": "s1", "condition_id": "c1", "measure_role": "surface_area", "height_ft": 8,
             "computed": {"area_sf": 240, "perimeter_lf": 30}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    r = c.post("/api/projects/p1/canvas/commit")
    committed = {x["finish_tag"]: x for x in r.json()["committed"]}
    assert committed["WT-1"]["area_sf"] == 240
    assert not committed["WT-1"]["perimeter_lf"]  # wall trace is NOT base LF
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    wt = next(s for s in saved["scope_items"] if s["finish_tag"] == "WT-1")
    assert wt["measure"]["area_sf"] == 240 and wt["measure"]["wall_sf"] == 240


def test_commit_linear_thickness_border_sf(client):
    """A linear run on a thickness-bearing condition commits BOTH its LF and its
    border SF (LF × T/12, computed client-side into area_sf)."""
    c, _ = client
    ann = {
        "conditions": [{"id": "c1", "finish_tag": "FS-1", "color": "#000", "thickness_in": 6}],
        "shapes": [
            # 60 LF × 6"/12 = 30 SF border
            {"id": "s1", "condition_id": "c1", "measure_role": "linear",
             "computed": {"perimeter_lf": 60, "area_sf": 30}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    r = c.post("/api/projects/p1/canvas/commit")
    committed = {x["finish_tag"]: x for x in r.json()["committed"]}
    assert committed["FS-1"]["perimeter_lf"] == 60
    assert committed["FS-1"]["area_sf"] == 30


def test_commit_surface_multiplier(client):
    c, _ = client
    ann = {
        "conditions": [{"id": "c1", "finish_tag": "WT-2", "color": "#000", "multiplier": 4, "height_ft": 10}],
        "shapes": [
            {"id": "s1", "condition_id": "c1", "measure_role": "surface_area", "height_ft": 10,
             "computed": {"area_sf": 120, "perimeter_lf": 12}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    r = c.post("/api/projects/p1/canvas/commit")
    committed = {x["finish_tag"]: x for x in r.json()["committed"]}
    assert committed["WT-2"]["area_sf"] == 480  # 120 × 4 identical units


def test_commit_keeps_sourcebook_fields_on_buildup(client):
    """Regression guard: BuildupComponent is _Tolerant (drops unknown keys), so the
    Spec fields (product_key/trowel/coverage_min/max/grout) must be REAL model fields
    or they silently vanish between the canvas and the committed model."""
    c, tmp = client
    ann = {
        "conditions": [{
            "id": "c1", "finish_tag": "CT-9", "color": "#000", "flooring_type": "porcelain",
            "buildup": [
                {"key": "b1", "item": "Keraflex SG (44 lb bag)", "role": "adhesive", "unit": "bag",
                 "basis": "area_sf", "waste_pct": 0.05, "coverage": 53,
                 "product_key": "mapei/keraflex_sg", "trowel": '1/4"x3/8"x1/4" sq',
                 "coverage_min": 53, "coverage_max": 62},
                {"key": "b2", "item": "Ultracolor Plus FA (10 lb / 25 lb bag)", "role": "sundry",
                 "unit": "bag", "basis": "area_sf", "waste_pct": 0.0, "coverage": 512,
                 "product_key": "mapei/ultracolor_plus_fa",
                 "grout": {"tile_l_in": 12, "tile_w_in": 24, "tile_t_in": 0.375,
                           "joint_in": 0.125, "bag_lbs": 25}},
                {"key": "b3", "item": "Tile labor", "role": "labor", "unit": "sf", "basis": "area_sf",
                 "waste_pct": 0.0},
            ],
        }],
        "shapes": [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
                    "computed": {"area_sf": 1000}}],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    si = next(s for s in saved["scope_items"] if s["finish_tag"] == "CT-9")
    by_key = {b["key"]: b for b in si["buildup"]}
    assert by_key["b1"]["product_key"] == "mapei/keraflex_sg"
    assert by_key["b1"]["trowel"] == '1/4"x3/8"x1/4" sq'
    assert by_key["b1"]["coverage_min"] == 53 and by_key["b1"]["coverage_max"] == 62
    assert by_key["b2"]["grout"]["joint_in"] == 0.125 and by_key["b2"]["grout"]["bag_lbs"] == 25
    lines = {l["item"]: l for l in saved["estimate_lines"] if l.get("recipe") == "_manual"}
    mortar = lines["Keraflex SG (44 lb bag)"]
    # estimator-set 5% waste applied: ceil(1000 × 1.05 / 53) = 20 bags
    assert mortar["qty"] == 20
    assert any("trowel" in n for n in mortar["notes"])
    grout = lines["Ultracolor Plus FA (10 lb / 25 lb bag)"]
    # untouched waste stays 0 — no auto-waste, ever: ceil(1000 / 512) = 2 bags
    assert grout["qty"] == 2
    assert any(n.startswith("grout:") for n in grout["notes"])


def test_commit_carries_wood_spec_and_install(client):
    c, tmp = client
    ann = {
        "conditions": [{
            "id": "c1", "finish_tag": "WD-9", "color": "#000", "flooring_type": "hardwood",
            "install": "sleeper_staple",
            "wood_spec": {"species": "white oak", "thickness_in": 0.75, "width_in": 4},
        }],
        "shapes": [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
                    "computed": {"area_sf": 800}}],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    si = next(s for s in saved["scope_items"] if s["finish_tag"] == "WD-9")
    assert si["install"] == "sleeper_staple"
    assert si["wood_spec"] == {"species": "white oak", "thickness_in": 0.75, "width_in": 4}


# ── reconciliation: same finish, different label ─────────────────────────────
# The duplicate-scope-item bug: a condition drawn as `lvt-1` (or `lvt`) used to
# miss the parsed `LVT-1` on an exact string compare and mint a SECOND scope
# item for a finish already in the model. Tag identity fixes the label-drift
# case; an explicit scope_item_id fixes the cases identity can't know.

def _ann_one(tag: str, *, cond_extra: dict | None = None, sf: float = 120) -> dict:
    return {
        "conditions": [{"id": "c1", "finish_tag": tag, "color": "#c96442", **(cond_extra or {})}],
        "shapes": [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
                    "computed": {"area_sf": sf}}],
    }


@pytest.mark.parametrize("drawn", ["lvt-1", "LVT 1", "lvt_1", "LVT1", "  LVT-1  "])
def test_commit_reconciles_label_drift_onto_existing_item(client, drawn):
    """Case/separator drift lands on the existing scope item — no twin created."""
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations", json=_ann_one(drawn))
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200
    committed = r.json()["committed"]
    assert len(committed) == 1
    # reports the SCOPE ITEM's canonical tag, not the drifted label the estimator typed
    assert committed[0]["finish_tag"] == "LVT-1"
    assert committed[0]["scope_item_id"] == "SI-lvt"
    assert committed[0]["reconciled"] is True
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert [s["finish_tag"] for s in saved["scope_items"]] == ["LVT-1"]   # still exactly one
    assert saved["scope_items"][0]["measure"]["area_sf"] == 120


def test_commit_still_creates_a_genuinely_new_finish(client):
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations", json=_ann_one("CPT-3"))
    r = c.post("/api/projects/p1/canvas/commit")
    committed = r.json()["committed"]
    assert committed[0]["finish_tag"] == "CPT-3" and committed[0]["reconciled"] is False
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert sorted(s["finish_tag"] for s in saved["scope_items"]) == ["CPT-3", "LVT-1"]


def test_explicit_link_wins_over_the_tag(client):
    """`lvt` can't be resolved by identity — the estimator's one-time pick can."""
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations",
          json=_ann_one("lvt", cond_extra={"scope_item_id": "SI-lvt"}))
    r = c.post("/api/projects/p1/canvas/commit")
    committed = r.json()["committed"]
    assert committed[0]["scope_item_id"] == "SI-lvt" and committed[0]["reconciled"] is True
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert [s["finish_tag"] for s in saved["scope_items"]] == ["LVT-1"]   # no `lvt` twin


def test_two_conditions_reconciled_onto_one_item_SUM(client):
    """Two differently-labeled conditions on one scope item must ADD, not overwrite."""
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations", json={
        "conditions": [
            {"id": "c1", "finish_tag": "LVT-1"},
            {"id": "c2", "finish_tag": "lvt", "scope_item_id": "SI-lvt"},
        ],
        "shapes": [
            {"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 100}},
            {"id": "s2", "condition_id": "c2", "measure_role": "floor_area", "computed": {"area_sf": 250}},
        ],
    })
    r = c.post("/api/projects/p1/canvas/commit")
    assert len(r.json()["committed"]) == 1
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert len(saved["scope_items"]) == 1
    assert saved["scope_items"][0]["measure"]["area_sf"] == 350


def test_two_drifted_new_conditions_share_one_new_item(client):
    """`FOO-1` and `foo1` are the same new finish — one item, summed."""
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations", json={
        "conditions": [{"id": "c1", "finish_tag": "FOO-1"}, {"id": "c2", "finish_tag": "foo1"}],
        "shapes": [
            {"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 10}},
            {"id": "s2", "condition_id": "c2", "measure_role": "floor_area", "computed": {"area_sf": 15}},
        ],
    })
    c.post("/api/projects/p1/canvas/commit")
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    foos = [s for s in saved["scope_items"] if s["finish_tag"].upper().startswith("FOO")]
    assert len(foos) == 1 and foos[0]["measure"]["area_sf"] == 25


def test_stale_scope_item_id_falls_back_to_the_tag(client):
    """A link to a deleted scope item must not swallow the takeoff."""
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations",
          json=_ann_one("LVT-1", cond_extra={"scope_item_id": "SI-deleted"}))
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.json()["committed"][0]["scope_item_id"] == "SI-lvt"
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert len(saved["scope_items"]) == 1


# ── reconcile preview (the dry run Send to Scope asks with) ──────────────────

def test_reconcile_preview_classifies_each_condition(client):
    c, _ = client
    c.put("/api/projects/p1/canvas/annotations", json={
        "conditions": [
            {"id": "c1", "finish_tag": "lvt-1"},                              # tag identity
            {"id": "c2", "finish_tag": "lvt"},                                # prefix → candidate
            {"id": "c3", "finish_tag": "CPT-9"},                              # genuinely new
            {"id": "c4", "finish_tag": "whatever", "scope_item_id": "SI-lvt"},  # already linked
        ],
        "shapes": [{"id": "s1", "condition_id": "c2", "measure_role": "floor_area",
                    "computed": {"area_sf": 10}}],
    })
    r = c.get("/api/projects/p1/canvas/reconcile")
    assert r.status_code == 200
    by = {x["condition_id"]: x for x in r.json()["resolutions"]}
    assert by["c1"]["status"] == "tag" and by["c1"]["scope_item"]["finish_tag"] == "LVT-1"
    assert by["c2"]["status"] == "new"
    assert [x["finish_tag"] for x in by["c2"]["candidates"]] == ["LVT-1"]
    assert by["c3"]["status"] == "new" and by["c3"]["candidates"] == []   # quiet when truly new
    assert by["c4"]["status"] == "linked" and by["c4"]["scope_item"]["id"] == "SI-lvt"
    # only c2 needs an answer: new + has a candidate + has shapes drawn on it
    assert r.json()["needs_review"] == 1


def test_reconcile_preview_ignores_undrawn_conditions_in_the_count(client):
    """A condition with no shapes commits nothing — never interrupt the send for it."""
    c, _ = client
    c.put("/api/projects/p1/canvas/annotations", json={
        "conditions": [{"id": "c1", "finish_tag": "lvt"}], "shapes": [],
    })
    r = c.get("/api/projects/p1/canvas/reconcile")
    assert r.json()["resolutions"][0]["status"] == "new"
    assert r.json()["needs_review"] == 0


# ── merging the duplicates a project already carries ─────────────────────────

def _dupe_model() -> WorksheetModel:
    """What the old exact-string commit left behind: one finish, two rows."""
    m = WorksheetModel(project_id="p1", project_name="Maple")
    m.scope_items = [
        ScopeItem(id="SI-lvt", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=450, perimeter_lf=80)),
        ScopeItem(id="SI-lvt-dup", finish_tag="lvt-1", status=ScopeStatus.present,
                  measure=Measure(count=3)),
        ScopeItem(id="SI-cpt", finish_tag="CPT-1", status=ScopeStatus.present,
                  measure=Measure(area_sf=10)),
    ]
    takeoff_engine.run_takeoff(m)
    return m


@pytest.fixture
def dupe_client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    (tmp_path / "p1" / "model.json").write_text(json.dumps(_dupe_model().model_dump(by_alias=True)))
    return TestClient(main.app), tmp_path


def test_duplicates_found_and_richest_kept(dupe_client):
    c, _ = dupe_client
    groups = c.get("/api/projects/p1/scope/duplicates").json()["groups"]
    assert len(groups) == 1                      # CPT-1 is unique — not reported
    g = groups[0]
    assert g["key"] == "LVT1" and g["keep_id"] == "SI-lvt"   # 2 measured fields beats 1
    assert sorted(i["finish_tag"] for i in g["items"]) == ["LVT-1", "lvt-1"]


def test_merge_fills_blanks_without_summing(dupe_client):
    """One finish counted twice — adding the rows would double the takeoff."""
    c, tmp = dupe_client
    r = c.post("/api/projects/p1/scope/merge",
               json={"keep_id": "SI-lvt", "drop_ids": ["SI-lvt-dup"]})
    assert r.status_code == 200 and r.json()["merged"] == ["SI-lvt-dup"]
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert sorted(s["finish_tag"] for s in saved["scope_items"]) == ["CPT-1", "LVT-1"]
    keep = next(s for s in saved["scope_items"] if s["id"] == "SI-lvt")
    assert keep["measure"]["area_sf"] == 450     # NOT 450+0, and not overwritten
    assert keep["measure"]["count"] == 3         # the blank field the twin carried
    assert c.get("/api/projects/p1/scope/duplicates").json()["groups"] == []


def test_merge_relinks_conditions_off_the_dropped_item(dupe_client):
    """A condition still pointing at a merged-away id would mint the dupe back."""
    c, tmp = dupe_client
    c.put("/api/projects/p1/canvas/annotations", json={
        "conditions": [{"id": "c1", "finish_tag": "whatever", "scope_item_id": "SI-lvt-dup"}],
        "shapes": [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
                    "computed": {"area_sf": 99}}],
    })
    assert c.post("/api/projects/p1/scope/merge",
                  json={"keep_id": "SI-lvt", "drop_ids": ["SI-lvt-dup"]}).json()["relinked_conditions"] == 1
    ann = c.get("/api/projects/p1/canvas/annotations").json()
    assert ann["conditions"][0]["scope_item_id"] == "SI-lvt"
    # and the proof: the next send lands on the keeper, creating nothing
    c.post("/api/projects/p1/canvas/commit")
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert sorted(s["finish_tag"] for s in saved["scope_items"]) == ["CPT-1", "LVT-1"]
    assert next(s for s in saved["scope_items"] if s["id"] == "SI-lvt")["measure"]["area_sf"] == 99


def test_a_merge_that_fails_to_record_leaves_the_conditions_linked_as_they_were(dupe_client, monkeypatch):
    # Files mode writes the relink and the merge separately; a failed merge used to keep the relink.
    from modules.estimator_guide import pipeline
    c, tmp = dupe_client
    c.put("/api/projects/p1/canvas/annotations", json={
        "conditions": [{"id": "c1", "finish_tag": "whatever", "scope_item_id": "SI-lvt-dup"}]})
    def fail(*args, **kwargs):
        raise RuntimeError("fictional decision write failure")
    monkeypatch.setattr(pipeline, "record_and_project", fail)
    with pytest.raises(RuntimeError, match="fictional decision write failure"):
        c.post("/api/projects/p1/scope/merge", json={"keep_id": "SI-lvt", "drop_ids": ["SI-lvt-dup"]})
    assert c.get("/api/projects/p1/canvas/annotations").json()["conditions"][0]["scope_item_id"] == "SI-lvt-dup"
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert sorted(s["id"] for s in saved["scope_items"]) == ["SI-cpt", "SI-lvt", "SI-lvt-dup"]


def test_merge_rejects_a_bad_request(dupe_client):
    c, _ = dupe_client
    assert c.post("/api/projects/p1/scope/merge", json={"keep_id": "SI-lvt"}).status_code == 400
    assert c.post("/api/projects/p1/scope/merge",
                  json={"keep_id": "SI-nope", "drop_ids": ["SI-lvt-dup"]}).status_code == 404
    # a keep_id that is its own drop_id is a no-op request, not a self-delete
    assert c.post("/api/projects/p1/scope/merge",
                  json={"keep_id": "SI-lvt", "drop_ids": ["SI-lvt"]}).status_code == 400


def test_commit_states_the_planset_it_traced(client):
    """A scope line minted (or filled) by the canvas commit must state which planset
    the quantity was traced on — the shapes' sheet_id ("file.pdf#page", bare name =
    page 1) is the receipt, and it used to be thrown away at mint time."""
    c, tmp = client
    ann = {
        "conditions": [{"id": "c1", "finish_tag": "NEW-1", "color": "#000"},
                       {"id": "c2", "finish_tag": "NEW-2", "color": "#111"},
                       {"id": "c3", "finish_tag": "NEW-3", "color": "#222"}],
        "shapes": [
            # one file, one page → file + page stamped
            {"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
             "sheet_id": "penske-plans.pdf#3", "computed": {"area_sf": 100}},
            {"id": "s2", "condition_id": "c1", "measure_role": "floor_area",
             "sheet_id": "penske-plans.pdf#3", "computed": {"area_sf": 50}},
            # bare sheet key = page 1 of that file
            {"id": "s3", "condition_id": "c2", "measure_role": "floor_area",
             "sheet_id": "penske-plans.pdf", "computed": {"area_sf": 40}},
            # two pages → file named, page honestly left unset
            {"id": "s4", "condition_id": "c3", "measure_role": "floor_area",
             "sheet_id": "penske-plans.pdf#2", "computed": {"area_sf": 10}},
            {"id": "s5", "condition_id": "c3", "measure_role": "floor_area",
             "sheet_id": "penske-plans.pdf#4", "computed": {"area_sf": 10}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    by_tag = {s["finish_tag"]: s for s in saved["scope_items"]}
    assert by_tag["NEW-1"]["source_file"] == "penske-plans.pdf"
    assert by_tag["NEW-1"]["source_page"] == 3
    assert by_tag["NEW-2"]["source_file"] == "penske-plans.pdf"
    assert by_tag["NEW-2"]["source_page"] == 1
    assert by_tag["NEW-3"]["source_file"] == "penske-plans.pdf"
    assert by_tag["NEW-3"]["source_page"] is None


def test_commit_keeps_the_parse_citation(client):
    """A parse-cited item (schedule sheet named) keeps its citation — the trace fills
    provenance only where the parse left silence."""
    c, tmp = client
    model = json.loads((tmp / "p1" / "model.json").read_text())
    for s in model["scope_items"]:
        if s["id"] == "SI-lvt":
            s["source_sheet"] = "A-601 Finish Schedule"
            s["source_page"] = 12
    (tmp / "p1" / "model.json").write_text(json.dumps(model))
    ann = {
        "conditions": [{"id": "c1", "finish_tag": "LVT-1", "color": "#000"}],
        "shapes": [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
                    "sheet_id": "penske-plans.pdf#3", "computed": {"area_sf": 100}}],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    si = next(s for s in saved["scope_items"] if s["id"] == "SI-lvt")
    assert si["source_sheet"] == "A-601 Finish Schedule"
    assert si["source_page"] == 12
    assert si["source_file"] == ""     # citation kept, not overwritten by the trace


# ── one scope item, several conditions: the build-ups MERGE ──────────────────────
#
# An estimator twinned the wall tile into "CT" and "CT — CT shower", put
# Mapelastic AquaDefense on the shower, and the waterproofing never reached the
# Estimates tab: both conditions carried the same scope_item_id, the commit resolved
# both onto one item, and the first non-empty build-up it met won outright.
#
# They merge now. The measures still SUM (one finish, one bid line), and a row only
# some of the conditions carry is quantified off ITS carriers — riding the summed
# wall would have ordered waterproofing for 2,657 SF to cover 757 SF of shower.

def _twin_ann(shower_extra_rows, *, shower_first=False, shower_shape=None):
    """Two ceramic conditions on ONE scope item — plain wall tile and a shower twin."""
    rows = [
        {"key": "a1", "item": "Tile labor", "role": "labor", "unit": "sf", "basis": "area_sf"},
        {"key": "a2", "item": "Ceramic Tile (wall)", "role": "finish", "unit": "sf",
         "basis": "area_sf", "waste_pct": 0.07},
    ]
    shower_rows = [dict(r, key=r["key"].replace("a", "b")) for r in rows] + shower_extra_rows
    plain = {"id": "cP", "finish_tag": "CT-7", "color": "#000", "flooring_type": "ceramic",
             "labor_class": "wall", "scope_item_id": "SI-ct7", "buildup": rows}
    shower = {"id": "cS", "finish_tag": "CT-7 — CT shower", "color": "#111",
              "flooring_type": "ceramic", "labor_class": "wall", "scope_item_id": "SI-ct7",
              "variant_label": "CT shower", "buildup": shower_rows}
    sP = {"id": "sP", "condition_id": "cP", "measure_role": "surface_area",
          "computed": {"area_sf": 1900}}
    sS = shower_shape or {"id": "sS", "condition_id": "cS", "measure_role": "surface_area",
                          "computed": {"area_sf": 757}}
    return {"conditions": [plain, shower],
            "shapes": [sS, sP] if shower_first else [sP, sS]}


_MEMBRANE = {"key": "b9", "item": "Mapelastic Aquadefense", "role": "membrane", "unit": "gal",
             "basis": "area_sf", "coverage": 60, "waste_pct": 0.07,
             "product_key": "acme/waterproofing_membrane"}


def _commit(c, tmp, ann, tag="CT-7"):
    # the scope item both conditions are linked to has to exist for `_resolve` to find it
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    if not any(s["id"] == "SI-ct7" for s in saved["scope_items"]):
        saved["scope_items"].append(
            ScopeItem(id="SI-ct7", finish_tag=tag, flooring_type=FlooringType.ceramic,
                      surface="wall", measure=Measure()).model_dump(by_alias=True))
        (tmp / "p1" / "model.json").write_text(json.dumps(saved))
    # a second PUT in one test needs the doc's current rev (#93 clobber guard)
    cur = c.get("/api/projects/p1/canvas/annotations")
    if cur.status_code == 200 and cur.json().get("rev"):
        ann = dict(ann, base_rev=cur.json()["rev"])
    assert c.put("/api/projects/p1/canvas/annotations", json=ann).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    si = next(s for s in saved["scope_items"] if s["id"] == "SI-ct7")
    return si, {b["item"]: b for b in si["buildup"]}, saved


def test_the_shower_waterproofing_reaches_the_estimate_on_its_own_measure(client):
    c, tmp = client
    si, rows, saved = _commit(c, tmp, _twin_ann([_MEMBRANE]))
    # one bid line, both conditions' wall summed onto it
    assert si["measure"]["wall_sf"] == 2657.0
    # every row survives — the union, keeper's order first
    assert [r["item"] for r in si["buildup"]] == [
        "Tile labor", "Ceramic Tile (wall)", "Mapelastic Aquadefense"]
    # the two rows BOTH conditions carry ride the scope item's own measure
    assert rows["Tile labor"].get("basis_qty") is None
    assert rows["Ceramic Tile (wall)"].get("basis_qty") is None
    # the membrane rides the SHOWER's 757 SF, and says whose it is
    assert rows["Mapelastic Aquadefense"]["basis_qty"] == 757.0
    assert rows["Mapelastic Aquadefense"]["basis_from"] == "CT-7 — CT shower"
    lines = {l["item"]: l for l in saved["estimate_lines"] if l.get("scope_item_ref") == "SI-ct7"}
    # ceil(757 × 1.07 ÷ 60) = 14 gal — NOT the 48 the summed wall would have bought
    assert lines["Mapelastic Aquadefense"]["qty"] == 14.0
    assert lines["Mapelastic Aquadefense"]["base_qty"] == 757.0
    assert lines["Wall Tile Labor"]["qty"] == 2657.0
    assert "CT-7 — CT shower" in lines["Mapelastic Aquadefense"]["rationale"]


def test_the_keeper_is_the_first_non_empty_but_the_union_is_order_free(client):
    """Which build-up is met first decides row ORDER and who wins a shared row. It
    must not decide whether a row exists at all — that was the whole bug."""
    c, tmp = client
    _, rows, saved = _commit(c, tmp, _twin_ann([_MEMBRANE], shower_first=True))
    assert rows["Mapelastic Aquadefense"]["basis_qty"] == 757.0
    lines = {l["item"]: l for l in saved["estimate_lines"] if l.get("scope_item_ref") == "SI-ct7"}
    assert lines["Mapelastic Aquadefense"]["qty"] == 14.0


def test_a_shared_row_keeps_the_keepers_numbers(client):
    """A tag is one finish: two conditions' copies of the same row cannot both price.
    The keeper's waste wins (the rail says so before the send — lib/scopeCollision.js)."""
    c, tmp = client
    ann = _twin_ann([])
    ann["conditions"][1]["buildup"][1]["waste_pct"] = 0.20     # the shower's tile at 20%
    _, rows, saved = _commit(c, tmp, ann)
    assert rows["Ceramic Tile (wall)"]["waste_pct"] == 0.07
    lines = {l["item"]: l for l in saved["estimate_lines"] if l.get("scope_item_ref") == "SI-ct7"}
    assert lines["Ceramic Tile (wall)"]["qty"] == round(2657 * 1.07, 2)


def test_a_carrier_that_measured_nothing_in_the_rows_basis_flags(client):
    """The shower traces LINEAR runs only, so a floor-area row on it has no quantity.
    Falling back to the summed wall would hand it 2,657 SF it is not entitled to, and
    a stated 0.0 would order ceil(0 ÷ 60) = 0 with nothing flagged. It flags."""
    c, tmp = client
    linear = {"id": "sS", "condition_id": "cS", "measure_role": "linear",
              "computed": {"perimeter_lf": 40}}
    _, rows, saved = _commit(c, tmp, _twin_ann([_MEMBRANE], shower_shape=linear))
    assert rows["Mapelastic Aquadefense"]["basis_qty"] == 0.0
    line = next(l for l in saved["estimate_lines"]
                if l["item"] == "Mapelastic Aquadefense" and l.get("scope_item_ref") == "SI-ct7")
    assert line["needs_qty"] is True and line["qty"] is None


def test_a_stale_basis_qty_is_rewritten_not_inherited(client):
    """basis_qty is a measure, so it is reassigned on every commit. A row that used to
    be shower-only and is now on both conditions must go back to the scope item's own
    measure, or it stays frozen at last week's shower."""
    c, tmp = client
    _, rows, _ = _commit(c, tmp, _twin_ann([_MEMBRANE]))
    assert rows["Mapelastic Aquadefense"]["basis_qty"] == 757.0
    both = _twin_ann([_MEMBRANE])
    both["conditions"][0]["buildup"].append(dict(_MEMBRANE, key="a9"))
    _, rows, saved = _commit(c, tmp, both)
    assert rows["Mapelastic Aquadefense"].get("basis_qty") is None
    line = next(l for l in saved["estimate_lines"]
                if l["item"] == "Mapelastic Aquadefense" and l.get("scope_item_ref") == "SI-ct7")
    assert line["base_qty"] == 2657.0        # ceil(2657 × 1.07 ÷ 60)
    assert line["qty"] == 48.0


# ── the estimate refreshes itself ────────────────────────────────────────────
# Estimators forget to press Commit, or press it several times. Pressing twice was never the problem — the
# commit is an ASSIGNMENT. Forgetting was, and it was only ever visible inside the
# canvas. So Estimate/Bid send for them, which needs the server to stamp
# `committed_fp` (frontend lib/dirty.js) — the canvas stamps its own client-side and
# saves the whole document after, which from another page would clobber it.

def test_pressing_send_three_times_changes_nothing_but_the_audit_log(client):
    """The reason auto-sending is safe at all. Every total is recomputed from the
    shapes and assigned, so a double-press cannot double a quantity."""
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations", json=_ANN)
    seen = []
    updated = []
    for i in range(3):
        assert c.post("/api/projects/p1/canvas/commit").status_code == 200
        saved = json.loads((tmp / "p1" / "model.json").read_text())
        assert saved.pop("rev") == i + 1
        updated.append(saved.pop("updated_at"))
        saved.pop("generated_at", None)
        saved["audit"]["decisions"] = []          # append-only by design
        seen.append(json.dumps(saved, sort_keys=True))
    assert seen[0] == seen[1] == seen[2]
    assert all(updated) and updated == sorted(updated)


def test_the_commit_stamps_the_fingerprints_it_is_handed(client):
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations", json=_ANN)
    r = c.post("/api/projects/p1/canvas/commit", json={"fingerprints": {"c1": "FP-ONE", "c2": "FP-TWO"}})
    assert r.status_code == 200
    ann = c.get("/api/projects/p1/canvas/annotations").json()
    by_id = {x["id"]: x for x in ann["conditions"]}
    assert by_id["c1"]["committed_fp"] == "FP-ONE"
    assert by_id["c2"]["committed_fp"] == "FP-TWO"
    assert by_id["c1"]["committed_at"]


def test_only_conditions_the_server_actually_committed_are_stamped(client):
    """A condition the commit skipped must keep reading unsent — stamping it would
    hide real work from the very check that exists to surface it."""
    c, tmp = client
    ann = {"conditions": [*_ANN["conditions"], {"id": "c9", "finish_tag": "GHOST", "color": "#fff"}],
           "shapes": _ANN["shapes"]}   # c9 has no shapes, so nothing commits for it
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    c.post("/api/projects/p1/canvas/commit", json={"fingerprints": {"c1": "FP-ONE", "c9": "FP-GHOST"}})
    by_id = {x["id"]: x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"]}
    assert by_id["c1"]["committed_fp"] == "FP-ONE"
    assert "committed_fp" not in by_id["c9"]


def test_a_commit_with_no_body_or_a_junk_one_still_commits(client):
    """This endpoint's job is to commit, and it did that before fingerprints existed.
    A malformed body is not a reason to refuse a takeoff."""
    c, tmp = client
    c.put("/api/projects/p1/canvas/annotations", json=_ANN)
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    assert c.post("/api/projects/p1/canvas/commit", json={"fingerprints": "not a dict"}).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit",
                  content=b"{ this is not json", headers={"content-type": "application/json"}).status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert next(s for s in saved["scope_items"] if s["finish_tag"] == "LVT-1")["measure"]["area_sf"] == 450.0


def test_commit_wall_class_region_is_wall_sf(client):
    """A REGION drawn on a wall-class condition (wall tile, thin brick) is a face on an
    elevation — it commits as wall SF, so the wall recipe (every row on wall_sf) prices
    it. One job's WT4: 124.78 SF of regions on the
    elevation sheet, filed under area_sf only, and the estimate said "draw a region"."""
    c, tmp = client
    ann = {
        "conditions": [
            {"id": "c1", "finish_tag": "WT-4", "color": "#000", "flooring_type": "stone", "labor_class": "wall"},
            {"id": "c2", "finish_tag": "TB-1", "color": "#000", "flooring_type": "ceramic", "labor_class": "thin_brick"},
            {"id": "c3", "finish_tag": "FT-1", "color": "#000", "flooring_type": "porcelain"},
        ],
        "shapes": [
            {"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
             "computed": {"area_sf": 100, "perimeter_lf": 40}},
            {"id": "s2", "condition_id": "c1", "measure_role": "deduct",
             "computed": {"area_sf": 20, "perimeter_lf": 18}},
            {"id": "s3", "condition_id": "c2", "measure_role": "floor_area",
             "computed": {"area_sf": 300, "perimeter_lf": 70}},
            {"id": "s4", "condition_id": "c3", "measure_role": "floor_area",
             "computed": {"area_sf": 500, "perimeter_lf": 90}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    by = {s["finish_tag"]: s for s in saved["scope_items"]}
    # the region (net of its deduct) is the wall face — and NOT base LF
    assert by["WT-4"]["measure"]["area_sf"] == 80 and by["WT-4"]["measure"]["wall_sf"] == 80
    assert not by["WT-4"]["measure"]["perimeter_lf"]
    assert by["WT-4"]["surface"] == "wall"
    # thin brick is a wall subgroup too
    assert by["TB-1"]["measure"]["wall_sf"] == 300 and by["TB-1"]["surface"] == "wall"
    # a floor region stays a floor
    assert by["FT-1"]["measure"]["area_sf"] == 500 and not by["FT-1"]["measure"].get("wall_sf")
    lines = {(l["finish_tag"], l["item"]): l for l in saved["estimate_lines"]}
    assert lines[("WT-4", "Stone Labor")]["qty"] == 80 and not lines[("WT-4", "Stone Labor")]["needs_qty"]
    assert lines[("TB-1", "Thin Brick Labor")]["qty"] == 300


# ── manual rows: the STATED quantity reaches the estimate (2026-09-23) ──────────
#
# Twelve build-up rows on one job sat at basis:manual — tack strip, seam tape,
# Schluter JOLLY on six conditions, sealant, DILEX corners — and every one of them
# priced at nothing, because "manual" meant "the estimator types the quantity" and
# nothing anywhere let them type it. A manual row now carries manual_qty on each
# condition; the commit sums the carriers into basis_qty and the engine prices it.

_JOLLY = {"key": "b7", "item": "Schluter JOLLY", "role": "trim", "unit": "lf", "basis": "manual",
          "coverage": 1, "manual_qty": 119}


def test_a_manual_rows_stated_quantity_reaches_the_estimate(client):
    c, tmp = client
    ann = _twin_ann([_JOLLY])
    ann["conditions"][0]["buildup"].append(dict(_JOLLY, key="a7", manual_qty=52))   # the plain wall's own edge
    si, rows, saved = _commit(c, tmp, ann)
    # both conditions carry it, each with its own stated LF — summed, and attributed
    assert rows["Schluter JOLLY"]["basis_qty"] == 171.0
    assert rows["Schluter JOLLY"]["basis_from"] == "CT-7, CT-7 — CT shower"
    lines = {l["item"]: l for l in saved["estimate_lines"] if l.get("scope_item_ref") == "SI-ct7"}
    assert lines["Schluter JOLLY"]["qty"] == 171.0
    assert not lines["Schluter JOLLY"].get("needs_qty")


def test_a_manual_row_with_nothing_stated_still_flags(client):
    c, tmp = client
    bare = {k: v for k, v in _JOLLY.items() if k != "manual_qty"}
    _, rows, saved = _commit(c, tmp, _twin_ann([bare]))
    assert rows["Schluter JOLLY"].get("basis_qty") is None
    line = next(l for l in saved["estimate_lines"]
                if l["item"] == "Schluter JOLLY" and l.get("scope_item_ref") == "SI-ct7")
    assert line["needs_qty"] is True


def test_rate_edits_do_not_replay_manual_quantities_over_newer_canvas_commit(client):
    from conftest import put_ann
    c, tmp = client
    assert c.post('/api/projects/p1/scope-measure', json={'scope_item_id': 'SI-lvt', 'area_sf': 10}).status_code == 200
    ann = {'conditions': [{'id': 'c', 'finish_tag': 'LVT-1'}], 'shapes': [
        {'id': 's', 'condition_id': 'c', 'measure_role': 'floor_area', 'computed': {'area_sf': 200}}]}
    assert put_ann(c, ann).status_code == 200
    assert c.post('/api/projects/p1/canvas/commit').status_code == 200
    response = c.post('/api/projects/p1/edit', json={'target': 'markup', 'fields': {'profit_pct': 10}})
    assert response.status_code == 200
    assert next(s for s in response.json()['scope_items'] if s['id'] == 'SI-lvt')['measure']['area_sf'] == 200
    assert put_ann(c, {**ann, 'shapes': []}).status_code == 200
    assert c.post('/api/projects/p1/canvas/commit').status_code == 200
    response = c.post('/api/projects/p1/edit', json={'target': 'markup', 'fields': {'profit_pct': 15}})
    assert next(s for s in response.json()['scope_items'] if s['id'] == 'SI-lvt')['measure']['area_sf'] is None


@pytest.mark.parametrize('accepted_also', [False, True])
def test_reconcile_does_not_interrupt_a_save_for_pending_only_shapes(client, accepted_also):
    c, _ = client
    shapes = [{'id':'pending','condition_id':'ambiguous','measure_role':'floor_area',
               'computed':{'area_sf':12},'origin':{'reviewed':False,'method':'mcp_agent_v1'}}]
    if accepted_also:
        shapes.append({'id':'human','condition_id':'ambiguous','measure_role':'floor_area','computed':{'area_sf':5}})
    main._write_annotations('p1',{'conditions':[{'id':'ambiguous','finish_tag':'lvt'}],'shapes':shapes})
    before=main._read_annotations('p1')
    response=c.get('/api/projects/p1/canvas/reconcile')
    assert response.status_code==200,response.text
    data=response.json();row=data['resolutions'][0]
    assert row['shapes']==int(accepted_also)
    assert data['needs_review']==int(accepted_also), 'pending work must not force an irrelevant merge decision'
    assert main._read_annotations('p1')==before, 'preview never accepts, links or edits a pending proposal'


def test_condition_booked_to_a_package_adopts_the_legacy_scope_item_not_a_twin(client):
    """The canvas stamps work_package_id "general" on every condition at first open; a scope item that exists before
    that (parsed from the plans, or committed earlier) has no package. The commit must land on it, not mint a second
    LVT-1 that doubles the scope on the proposal (sweep-10)."""
    c, tmp = client
    rec = json.loads((tmp / "p1" / "project.json").read_text())
    rec["work_packages"] = [{"id": "general", "label": "General", "trade": "general"}]
    (tmp / "p1" / "project.json").write_text(json.dumps(rec))
    ann = copy.deepcopy(_ANN)
    for cond in ann["conditions"]:
        cond["work_package_id"] = "general"
    assert put_ann(c, ann).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    lvt = [s for s in saved["scope_items"] if s["finish_tag"] == "LVT-1"]
    assert [s["id"] for s in lvt] == ["SI-lvt"]                     # the existing item, adopted
    assert lvt[0]["work_package_id"] == "general"
    assert lvt[0]["measure"]["area_sf"] == 450
    # a second send finds it by package now: still one
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert len([s for s in saved["scope_items"] if s["finish_tag"] == "LVT-1"]) == 1


def test_a_roof_edge_measured_only_for_the_roofing_card_stays_out_of_the_bid(client):
    """Roofing trade check 2026-11-21: RF-EAVE / RF-RAKE edges measured to feed the Roofing quantities card came into
    the estimate as unpriced lines and blocked the bid. An edge role and no build-up = measure only: excluded, said so.
    Given a build-up (or its role taken off) it comes back into the bid."""
    c, root = client
    ann = {"conditions": [{"id": "e", "finish_tag": "RF-EAVE", "trade": "roofing", "measure_kind": "linear", "edge_role": "eave"}],
           "shapes": [{"id": "s1", "condition_id": "e", "measure_role": "linear", "computed": {"perimeter_lf": 240}}]}
    assert put_ann(c, ann).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    model = json.loads((root / "p1/model.json").read_text())
    eave = next(s for s in model["scope_items"] if s["finish_tag"] == "RF-EAVE")
    assert eave["excluded"] is True and eave["exclude_reason"].startswith("measure only")
    assert eave["measure"]["perimeter_lf"] == 240
    assert not any(l["finish_tag"] == "RF-EAVE" for l in model["estimate_lines"])
    ann["conditions"][0].pop("edge_role")
    assert put_ann(c, ann).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    eave = next(s for s in json.loads((root / "p1/model.json").read_text())["scope_items"] if s["finish_tag"] == "RF-EAVE")
    assert eave["excluded"] is False and eave["exclude_reason"] == ""
    # an agent-made edge carries a document placeholder row (no price): the card marks it measure only with its role
    ann["conditions"][0].update(edge_role="eave", measure_only=True,
                                buildup=[{"item": "Eave edge", "role": "material", "unit": "lf", "basis": "perimeter_lf"}])
    assert put_ann(c, ann).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    eave = next(s for s in json.loads((root / "p1/model.json").read_text())["scope_items"] if s["finish_tag"] == "RF-EAVE")
    assert eave["excluded"] is True
    import canvas_fingerprint      # twin of lib/dirty.js: setting the role is a change owed to the estimate
    assert "|role=eave:mo|" in canvas_fingerprint.condition_fingerprint(ann["conditions"][0], ann["shapes"])
def test_deleting_a_trade_condition_takes_its_canvas_scope_out_of_the_estimate(client):
    """Doors trade check 2026-11-21: a priced hardware-set condition deleted on the canvas left its scope item measured
    at nothing, and the estimate showed "Needs quantity" lines for work no longer on the job that held the bid as
    unpriced. The item the canvas made for it leaves; scope read off the documents (SI-lvt) stays."""
    c, tmp = client
    rec = json.loads((tmp / "p1" / "project.json").read_text())
    rec["work_packages"] = [{"id": "doors_windows", "label": "Doors & windows", "trade": "doors_windows", "suite_id": "doors_windows"}]
    (tmp / "p1" / "project.json").write_text(json.dumps(rec))
    hw = {"id": "hw", "finish_tag": "TMP-1", "trade": "doors_windows", "work_package_id": "doors_windows", "measure_kind": "count",
          "buildup": [{"item": "Fictional hardware set", "role": "finish", "unit": "ea", "basis": "count"}]}
    keep = {"id": "fr", "finish_tag": "HM-FR-1", "trade": "doors_windows", "work_package_id": "doors_windows", "measure_kind": "count"}
    shapes = [{"id": "h1", "condition_id": "hw", "measure_role": "count", "computed": {"count": 2}},
              {"id": "f1", "condition_id": "fr", "measure_role": "count", "computed": {"count": 3}}]
    assert put_ann(c, {"conditions": [hw, keep], "shapes": shapes}).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    model = json.loads((tmp / "p1" / "model.json").read_text())
    assert {s["finish_tag"] for s in model["scope_items"]} == {"LVT-1", "TMP-1", "HM-FR-1"}
    # TMP-1 deleted on the canvas (its condition and its takeoffs)
    assert put_ann(c, {"conditions": [keep], "shapes": shapes[1:]}).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    model = json.loads((tmp / "p1" / "model.json").read_text())
    assert {s["finish_tag"] for s in model["scope_items"]} == {"LVT-1", "HM-FR-1"}
    assert not [l for l in model["estimate_lines"] if l["finish_tag"] == "TMP-1"]
    assert next(s for s in model["scope_items"] if s["finish_tag"] == "HM-FR-1")["measure"]["count"] == 3
    assert next(s for s in model["scope_items"] if s["id"] == "SI-lvt")["measure"]["area_sf"] == 10
    # a trade condition still on the canvas with every takeoff erased keeps its item (and its "needs takeoff" line)
    assert put_ann(c, {"conditions": [keep], "shapes": []}).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    model = json.loads((tmp / "p1" / "model.json").read_text())
    assert "HM-FR-1" in {s["finish_tag"] for s in model["scope_items"]}


def test_the_commit_receipt_shows_quantities_to_the_hundredth_and_the_measure_keeps_the_exact_sum(client):
    # the shared ruler's exact areas (an agent's 974 x 574 px room at 1/4" = 1'-0" measures 431.385802 SF): the receipt
    # reads as the canvas and the estimate line do, the measure keeps the sum unrounded so many shapes add without drift
    c, tmp = client
    ann = {"conditions": [{"id": "c1", "finish_tag": "LVT-1", "color": "#c96442"}],
           "shapes": [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
                       "computed": {"area_sf": 431.385802, "perimeter_lf": 86.004444}},
                      {"id": "s2", "condition_id": "c1", "measure_role": "linear", "computed": {"perimeter_lf": 10.004}}]}
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200
    got = {x["finish_tag"]: x for x in r.json()["committed"]}["LVT-1"]
    assert got["area_sf"] == 431.39 and got["perimeter_lf"] == 10.0
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    si = next(s for s in saved["scope_items"] if s["id"] == "SI-lvt")
    assert si["measure"]["area_sf"] == pytest.approx(431.385802)


def test_siding_openings_and_corner_runs_feed_the_card_and_stay_out_of_the_bid(client):
    """Pass 2 siding check: SD-OPEN and SD-OSC came into the estimate as lines of their own: an unpriced "SD-OPEN" line
    ("Needs quantity") and a second corner line beside the card's "Outside corner trim" row. They feed the SD-WALL card:
    measure only, said so. SD-WALL itself stays a bid line, and a priced row on a feeder brings it into the bid."""
    c, root = client
    ann = {"conditions": [{"id": "w", "finish_tag": "SD-WALL", "trade": "siding", "measure_kind": "area"},
                          {"id": "o", "finish_tag": "SD-OPEN", "trade": "siding", "measure_kind": "area"},
                          {"id": "k", "finish_tag": "SD-OSC", "trade": "siding", "measure_kind": "linear"}],
           "shapes": [{"id": "s1", "condition_id": "w", "measure_role": "floor_area", "computed": {"area_sf": 1321.6}},
                      {"id": "s2", "condition_id": "o", "measure_role": "floor_area", "computed": {"area_sf": 21.53}},
                      {"id": "s3", "condition_id": "k", "measure_role": "linear", "computed": {"perimeter_lf": 22.08}}]}
    assert put_ann(c, ann).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    items = {s["finish_tag"]: s for s in json.loads((root / "p1/model.json").read_text())["scope_items"]}
    assert items["SD-WALL"]["excluded"] is False
    assert items["SD-OPEN"]["excluded"] and items["SD-OSC"]["excluded"] and items["SD-OSC"]["exclude_reason"].startswith("measure only")
    assert items["SD-OSC"]["measure"]["perimeter_lf"] == 22.08
    ann["conditions"][2]["buildup"] = [{"item": "Outside corner post", "role": "material", "unit": "lf", "basis": "perimeter_lf", "unit_cost": 4.1}]
    assert put_ann(c, ann).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    items = {s["finish_tag"]: s for s in json.loads((root / "p1/model.json").read_text())["scope_items"]}
    assert items["SD-OSC"]["excluded"] is False


def test_sitework_section_lines_feed_the_card_and_stay_out_of_the_bid(client):
    """The Sitework card's EW-EG / EW-FG section lines (open-source PR #671 port) are measured to feed its cross sections:
    measure only, like the siding feeders; the EW-CUT condition the rows land on stays a bid line."""
    import canvas_fingerprint
    c, root = client
    ann = {"conditions": [{"id": "x", "finish_tag": "EW-CUT", "trade": "sitework", "measure_kind": "volume"},
                          {"id": "e", "finish_tag": "EW-EG", "trade": "sitework", "measure_kind": "linear"},
                          {"id": "f", "finish_tag": "EW-FG", "trade": "sitework", "measure_kind": "linear"}],
           "shapes": [{"id": "s1", "condition_id": "e", "measure_role": "linear", "computed": {"perimeter_lf": 33.4}},
                      {"id": "s2", "condition_id": "f", "measure_role": "linear", "computed": {"perimeter_lf": 33.4}}]}
    assert put_ann(c, ann).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    items = {s["finish_tag"]: s for s in json.loads((root / "p1/model.json").read_text())["scope_items"]}
    assert items["EW-EG"]["excluded"] and items["EW-FG"]["exclude_reason"].startswith("measure only")
    assert "|swfeed|" in canvas_fingerprint.condition_fingerprint(ann["conditions"][1], [])
    assert "swfeed" not in canvas_fingerprint.condition_fingerprint(ann["conditions"][0], [])


def test_a_siding_feeders_fingerprint_moves_once_so_an_old_estimate_brings_it_out_of_the_bid():
    import canvas_fingerprint
    feeder = {"id": "o", "finish_tag": "SD-OPEN", "trade": "siding"}
    assert "|sdfeed|" in canvas_fingerprint.condition_fingerprint(feeder, [])
    assert "sdfeed" not in canvas_fingerprint.condition_fingerprint({**feeder, "buildup": [{"unit_cost": 4}]}, [])
    assert "sdfeed" not in canvas_fingerprint.condition_fingerprint({"id": "w", "finish_tag": "SD-WALL", "trade": "siding"}, [])


def test_a_shape_labelled_with_a_condition_tag_is_no_room(client):
    """Review 2026-12-03: the proposal listed WB-1's scope as "- LVT-1": a base run carried its floor's tag as a label,
    and the label became the By Room bucket. A label that is only a condition's tag names no room."""
    c, tmp = client
    ann = {
        "conditions": [{"id": "c1", "finish_tag": "LVT-1", "color": "#000"},
                       {"id": "c2", "finish_tag": "WB-1", "color": "#111"}],
        "shapes": [
            {"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "label": "BATH 104",
             "computed": {"area_sf": 60, "perimeter_lf": 30}},
            {"id": "s2", "condition_id": "c2", "measure_role": "linear", "label": "LVT-1", "computed": {"perimeter_lf": 30}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    saved = {s["finish_tag"]: s for s in json.loads((tmp / "p1" / "model.json").read_text())["scope_items"]}
    assert [b["room"] for b in saved["LVT-1"]["measure_by"]] == ["BATH 104"]
    assert [b["room"] for b in saved["WB-1"]["measure_by"]] == ["Unassigned"]


def test_an_hvac_model_objects_label_is_no_room(client):
    """Tester 2026-12-15: the proposal's scope read "Flex duct: Flex (check), R1 (check), 8"Ø": each HVAC model object's
    label (its size, its tag, its review mark) became a By Room bucket. What the model read on an object names no room."""
    c, tmp = client
    ann = {
        "conditions": [{"id": "c1", "finish_tag": "Flex duct", "color": "#000", "trade": "mechanical"}],
        "shapes": [
            {"id": "s1", "condition_id": "c1", "measure_role": "linear", "label": "Flex (check)",
             "origin": {"hvac": {"confidence": 0.4, "review": True}}, "computed": {"perimeter_lf": 12}},
            {"id": "s2", "condition_id": "c1", "measure_role": "linear", "label": '8"Ø',
             "origin": {"hvac": {"confidence": 0.9, "review": False, "size": '8"Ø'}}, "computed": {"perimeter_lf": 8}},
            {"id": "s3", "condition_id": "c1", "measure_role": "linear", "label": "OFFICE 101", "computed": {"perimeter_lf": 5}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    saved = {s["finish_tag"]: s for s in json.loads((tmp / "p1" / "model.json").read_text())["scope_items"]}
    assert sorted(b["room"] for b in saved["Flex duct"]["measure_by"]) == ["OFFICE 101", "Unassigned"]


def test_hvac_estimate_requires_explicit_current_review(client):
    c, root = client
    ann = copy.deepcopy(_ANN)
    ann["shapes"][4]["origin"] = {"reviewed": True, "hvac": {"estimate_checks": ["missing_size"]}}
    assert put_ann(c, ann).status_code == 200
    path = "/api/projects/p1/canvas/commit"
    before = (root / "p1/model.json").read_bytes()
    check = c.post(path)
    assert check.status_code == 422, check.text
    detail = check.json()["detail"]
    assert detail["code"] == "hvac_review_required" and detail["reasons"] == {"missing_size": 1}
    assert c.post(path, json={"hvac_confirmation": "stale"}).status_code == 422
    assert (root / "p1/model.json").read_bytes() == before
    assert c.post(path, json={"hvac_confirmation": detail["fingerprint"]}).status_code == 200
    # Unchanged quantities stay approved across subsequent saves.
    assert c.post(path).status_code == 200
    assert "_hvac_confirmation" not in c.get("/api/projects/p1/canvas/annotations").json()
    ann["shapes"][4]["computed"]["perimeter_lf"] += 1
    assert put_ann(c, ann).status_code == 200
    assert c.post(path).status_code == 422
