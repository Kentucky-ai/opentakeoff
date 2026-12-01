"""A tile cove base on a brand-new project: its install labor is Tile Base Labor and "waste on all tile" reaches it.

Fictional fixtures and made-up numbers only. Live 2026-11-06 (new-user run D): the assistant made every condition
itself (add_condition, base derived from the rooms), so no finish schedule row said "tile" anywhere: the floor's product
was "Nebula Vesper 12x24" (type porcelain) and the base's "Nebula Vesper cove". The base's install lines read "Vinyl
Base Labor", and "10% waste on all tile" reached FT / WT but not the tile cove bases.
"""
import main
import stated_changes
from doc_conditions_api import retarget_base_labor
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines.takeoff import run_takeoff
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel
from test_agent_approvals import env  # noqa: F401 - fixture


def _row(item, role, unit, basis):
    return BuildupComponent(item=item, role=role, unit=unit, basis=basis)


def _scope(base_class=""):
    return [
        ScopeItem(id="ft1", finish_tag="FT-1", flooring_type="porcelain", measure=Measure(area_sf=500),
                  buildup=[_row("Fictional Co - Nebula Vesper 12x24", "finish", "sf", "area_sf"),
                           _row("Tile Labor", "labor", "sf", "area_sf")]),
        ScopeItem(id="ftb1", finish_tag="FTB-1", flooring_type="base", labor_class=base_class, measure=Measure(perimeter_lf=200),
                  buildup=[_row("Fictional Co - Nebula Vesper cove 6x12", "base", "lf", "perimeter_lf"),
                           _row("Vinyl Base Labor", "labor", "lf", "perimeter_lf")]),
        ScopeItem(id="lvt1", finish_tag="LVT-1", flooring_type="lvt", measure=Measure(area_sf=300),
                  buildup=[_row("Fictional Plank Co - Harbor 7x48", "finish", "sf", "area_sf")]),
        ScopeItem(id="rb1", finish_tag="RB-1", flooring_type="base", measure=Measure(perimeter_lf=90),
                  buildup=[_row("Fictional Plank Co - Harbor cove 4in", "base", "lf", "perimeter_lf"),
                           _row("Vinyl Base Labor", "labor", "lf", "perimeter_lf")]),
    ]


def _labor(model):
    return {ln.finish_tag: ln.item for ln in model.estimate_lines if ln.role == "labor"}


def test_a_tile_base_with_no_schedule_row_installs_as_tile_base():
    labor = _labor(run_takeoff(WorksheetModel(project_id="p", scope_items=_scope())))
    assert labor["FTB-1"] == "Tile Base Labor"       # shares "nebula"/"vesper" with the porcelain floor (its type)
    assert labor["RB-1"] == "Vinyl Base Labor"       # shares "harbor" with the LVT: resilient keeps the default
    # a labor class the base has no install of its own for (a typed "cove") does not pin it to the vinyl default
    assert _labor(run_takeoff(WorksheetModel(project_id="p", scope_items=_scope("cove"))))["FTB-1"] == "Tile Base Labor"
    assert _labor(run_takeoff(WorksheetModel(project_id="p", scope_items=_scope("integral_cove"))))["FTB-1"] != "Tile Base Labor"


def test_a_new_base_condition_reads_the_floor_conditions_the_assistant_made():
    conditions = [{"id": "c1", "finish_tag": "FT-1", "flooring_type": "porcelain",
                   "buildup": [{"item": "Fictional Co - Nebula Vesper 12x24", "role": "finish"}]}]
    rows = [{"key": "a", "item": "Vinyl Base Labor", "role": "labor", "unit": "lf", "basis": "perimeter_lf", "src": "labor"},
            {"key": "b", "item": "Fictional Co - Nebula Vesper cove 6x12", "role": "base", "unit": "lf",
             "basis": "perimeter_lf", "src": "manual"}]
    assert retarget_base_labor(rows, WorksheetModel(project_id="p"), "FTB-1", "base", "", conditions) == "tile"
    assert rows[0]["item"] == "Tile Base Labor"


def test_add_condition_on_a_new_project_names_tile_base_labor(env):  # noqa: F811
    user, _agent, pid = env
    main._write_annotations(pid, {"conditions": [], "shapes": [], "sheets": []})
    for body in ({"tag": "FT-1", "flooring_type": "porcelain", "manufacturer": "Fictional Co", "product": "Nebula Vesper 12x24"},
                 {"tag": "FTB-1", "flooring_type": "base", "manufacturer": "Fictional Co", "product": "Nebula Vesper cove 6x12"}):
        r = user.post(f"/api/projects/{pid}/canvas/add-condition", json=body)
        assert r.status_code == 200, r.text
    base = next(c for c in main._read_annotations(pid)["conditions"] if c["finish_tag"] == "FTB-1")
    labor = [r["item"] for r in base["buildup"] if r.get("role") == "labor"]
    assert labor == ["Tile Base Labor"], base["buildup"]


CONDITIONS = [
    {"id": "c-ft1", "finish_tag": "FT-1", "flooring_type": "porcelain", "measure_kind": "area",
     "buildup": [{"item": "Fictional Co - Nebula Vesper 12x24", "role": "finish"}]},
    {"id": "c-wt1", "finish_tag": "WT-1", "flooring_type": "ceramic", "labor_class": "wall", "measure_kind": "area",
     "buildup": [{"item": "Fictional Co - Lumen 3x12", "role": "finish"}]},
    {"id": "c-ftb1", "finish_tag": "FTB-1", "flooring_type": "base", "measure_kind": "linear",
     "buildup": [{"item": "Fictional Co - Nebula Vesper cove 6x12", "role": "base"}]},
    {"id": "c-cpt1", "finish_tag": "CPT-1", "flooring_type": "carpet_tile", "measure_kind": "area",
     "buildup": [{"item": "Fictional Mills - Drift 24x24", "role": "finish"}]},
]


def _pencil(pid):
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="Fictional New Job"))
    main._write_annotations(pid, {"conditions": CONDITIONS, "shapes": [], "sheets": []})


def _card(agent, pid, changes):
    r = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": changes, "source": "in the chat"})
    assert r.status_code == 409, r.text
    return r.json()["detail"]["approval"]["preview"]


def test_waste_on_all_tile_reaches_the_tile_cove_base(env):  # noqa: F811
    _user, agent, pid = env
    _pencil(pid)
    preview = _card(agent, pid, [{"kind": "waste", "material_kind": "tile", "waste_pct": 10}])
    assert {i["finish_tag"] for i in preview["items"]} == {"FT-1", "WT-1", "FTB-1"}
    assert "not_included" not in preview


def test_a_waste_by_tags_that_leaves_a_tile_finish_out_says_so_on_the_card(env):  # noqa: F811
    _user, agent, pid = env
    _pencil(pid)
    preview = _card(agent, pid, [{"kind": "waste", "finish_tags": ["FT-1", "WT-1"], "waste_pct": 10}])
    assert [x["finish_tag"] for x in preview["not_included"]] == ["FTB-1"]
    assert "FTB-1 (tile base)" in preview["not_included_note"]


def test_a_waste_said_by_material_gets_the_material_on_the_request():
    args = {"changes": [{"kind": "waste", "finish_tags": ["FT-1", "FT-2", "WT-1", "WT-2"], "waste_pct": 10},
                        {"kind": "price", "target": "finish_price", "amount": 4, "unit": "sf", "finish_tags": ["FT-1"]}]}
    added = stated_changes.by_kind(stated_changes.read("FT-1 $4/SF. Use 10% waste on all tile."), args)
    assert args["changes"][0]["material_kind"] == "tile" and added
    assert "material_kind" not in args["changes"][1]
    for text, kind in (("tile waste 10%", "tile"), ("waste on tile 10%", "tile"), ("12% waste on the carpet", "carpet"),
                       ("10% waste on FT-1 and FT-2", None)):
        assert stated_changes.read(text)[0].get("material_kind") == kind, text
    untouched = {"changes": [{"kind": "waste", "finish_tags": ["FT-1"], "waste_pct": 10}]}
    assert not stated_changes.by_kind(stated_changes.read("10% waste on FT-1"), untouched)
