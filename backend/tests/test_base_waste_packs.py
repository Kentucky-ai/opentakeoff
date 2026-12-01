"""Waste and purchase packs reach a base's material row; a tile base's install labor is named tile base labor.

Fictional fixtures and made-up numbers only. Live 2026-11-06 (new-user run B): "put 10% waste on FTB-1 and FTB-2, buy
FTB-1 in cartons of 22 pieces and FTB-2 in cartons of 44" was refused: the tile cove bases' material was booked on a
role "base" row, and only a role "finish" row took waste or a pack. The same bases' install labor read "Vinyl Base
Labor" because their product names ("... cove") say no material; only the floor product line they share a word with
says tile.
"""
import pytest

import main
from doc_conditions_api import retarget_base_labor
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines.takeoff import kind_from_shared_word, run_takeoff
from modules.estimator_guide.model import BuildupComponent, FinishScheduleRow, Measure, ScopeItem, WorksheetModel
from test_agent_approvals import env  # noqa: F401 - fixture


def _schedule():
    return [FinishScheduleRow(id="FS-FT-1", tag="FT-1", type="tile", description="PORCELAIN FLOOR TILE",
                              manufacturer="Fictional Tile Co", product="Nebula Vesper 12x24"),
            FinishScheduleRow(id="FS-FTB-1", tag="FTB-1", type="base", description="BASE",
                              manufacturer="Fictional Tile Co", product="Nebula Vesper cove 6x12"),
            FinishScheduleRow(id="FS-FTB-2", tag="FTB-2", type="base", description="BASE",
                              manufacturer="Fictional Tile Co", product="Quarry Ember cove 6x6"),
            FinishScheduleRow(id="FS-RB-1", tag="RB-1", type="base", description="RUBBER BASE",
                              manufacturer="Fictional Rubber Co", product="Cove 4in")]


def _row(item, role, unit, basis, waste=0.0):
    return BuildupComponent(item=item, role=role, unit=unit, basis=basis, waste_pct=waste)


def _scope():
    return [
        ScopeItem(id="ft1", finish_tag="FT-1", flooring_type="porcelain", measure=Measure(area_sf=500),
                  buildup=[_row("Fictional Tile Co Nebula Vesper 12x24", "finish", "sf", "area_sf"),
                           _row("Tile Labor", "labor", "sf", "area_sf")]),
        ScopeItem(id="ftb1", finish_tag="FTB-1", flooring_type="base", measure=Measure(perimeter_lf=200),
                  buildup=[_row("Fictional Tile Co Nebula Vesper cove 6x12", "base", "lf", "perimeter_lf", 0.015),
                           _row("Vinyl Base Labor", "labor", "lf", "perimeter_lf")]),
        ScopeItem(id="ftb2", finish_tag="FTB-2", flooring_type="base", measure=Measure(perimeter_lf=100),
                  buildup=[_row("Fictional Tile Co Quarry Ember cove 6x6", "base", "lf", "perimeter_lf", 0.015),
                           _row("Vinyl Base Labor", "labor", "lf", "perimeter_lf")]),
        ScopeItem(id="rb1", finish_tag="RB-1", flooring_type="base", measure=Measure(perimeter_lf=80),
                  buildup=[_row("Fictional Rubber Co Cove 4in", "base", "lf", "perimeter_lf"),
                           _row("Vinyl Base Labor", "labor", "lf", "perimeter_lf")]),
    ]


def _project(pid):
    model = WorksheetModel(project_id=pid, project_name="Fictional Base Job", finish_schedule=_schedule(), scope_items=_scope())
    pipeline.save_model(pid, run_takeoff(model))
    main._write_annotations(pid, {"conditions": [], "shapes": [], "sheets": []})


CHANGES = [
    {"kind": "waste", "finish_tags": ["FTB-1", "FTB-2"], "waste_pct": 10},
    {"kind": "container", "finish_tag": "FTB-1", "container": "ctn", "per_container": 22, "per_container_unit": "pc",
     "pieces_per_lf": 1},
    {"kind": "container", "finish_tag": "FTB-2", "container": "ctn", "per_container": 44, "per_container_unit": "pc",
     "pieces_per_lf": 2},
    {"kind": "price", "target": "finish_price", "amount": 3.0, "unit": "pc", "finish_tags": ["FTB-1"]},
]


def test_waste_and_piece_cartons_on_base_rows_under_one_approval(env):  # noqa: F811
    user, agent, pid = env
    _project(pid)
    r = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": CHANGES, "source": "the estimator, in the chat"})
    assert r.status_code == 409, r.text
    card = r.json()["detail"]["approval"]
    summaries = " | ".join(i["summary"] for i in card["preview"]["items"])
    assert "FTB-1: 10% waste" in summaries and "FTB-2: 10% waste" in summaries
    assert "22 PC/ctn at 1 pc/LF = 22 LF/ctn" in summaries and "44 PC/ctn at 2 pc/LF = 22 LF/ctn" in summaries
    assert not card["preview"].get("problems")
    done = user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision",
                     json={"approve": True, "execute": True})
    assert done.status_code == 200 and done.json()["state"] == "committed", done.text

    model = pipeline.load_model(pid)
    assert model.waste_overrides == {"FTB-1": 0.10, "FTB-2": 0.10}
    lines = {(ln.finish_tag, ln.role): ln for ln in model.estimate_lines}
    b1, b2 = lines[("FTB-1", "base")], lines[("FTB-2", "base")]
    # 200 LF x 1.10 = 220 LF / 22 LF per carton = 10 cartons; 100 LF x 1.10 = 110 / 22 = 5 cartons
    assert (b1.unit, b1.qty, b1.waste_pct) == ("ctn", 10, pytest.approx(0.10))
    assert (b2.unit, b2.qty, b2.waste_pct) == ("ctn", 5, pytest.approx(0.10))
    # the resilient base and the floor are untouched
    assert lines[("RB-1", "base")].unit == "lf" and lines[("FT-1", "finish")].unit == "sf"
    import bid_freeze
    priced = {(l["finish_tag"], l["role"]): l for l in bid_freeze.priced_for(pid, live=True)["lines"]}
    # $3/PC x 1 PC/LF = $3/LF, carried per 22-LF carton
    assert priced[("FTB-1", "base")]["unit_price"] == pytest.approx(3.0 * 22)


def test_tile_base_labor_follows_the_base_material_not_the_vinyl_default():
    model = run_takeoff(WorksheetModel(project_id="p", finish_schedule=_schedule(), scope_items=_scope()))
    labor = {ln.finish_tag: ln.item for ln in model.estimate_lines if ln.role == "labor"}
    assert labor["FTB-1"] == "Tile Base Labor"        # "Nebula Vesper cove" shares "nebula"/"vesper" with the tile floor
    assert labor["FTB-2"] == "Tile Base Labor"        # "Quarry Ember cove" says quarry itself
    assert labor["RB-1"] == "Vinyl Base Labor"        # a resilient base keeps the resilient default


def test_shared_word_kind_needs_one_unambiguous_match():
    cands = {"FT-1": ("tile", ["Nebula Vesper 12x24"]), "LVT-1": ("resilient", ["Nebula Plank"])}
    assert kind_from_shared_word(["Vesper cove"], cands) == "tile"
    assert kind_from_shared_word(["Nebula cove"], cands) == ""       # two kinds share the word: not a guess
    assert kind_from_shared_word(["Cove base"], cands) == ""


def test_a_new_tile_base_condition_gets_tile_base_labor_rows():
    model = WorksheetModel(project_id="p", finish_schedule=_schedule())
    rows = [{"key": "a", "item": "Vinyl Base Labor", "role": "labor", "unit": "lf", "basis": "perimeter_lf", "src": "labor"},
            {"key": "b", "item": "Fictional Tile Co Nebula Vesper cove 6x12", "role": "base", "unit": "lf",
             "basis": "perimeter_lf", "src": "document"}]
    assert retarget_base_labor(rows, model, "FTB-1", "base") == "tile"
    assert rows[0]["item"] == "Tile Base Labor"
    rubber = [{**rows[0], "item": "Vinyl Base Labor"}, {**rows[1], "item": "Fictional Rubber Co Cove 4in"}]
    assert retarget_base_labor(rubber, model, "RB-1", "base") == ""
    assert rubber[0]["item"] == "Vinyl Base Labor"
    # a labor class the estimator chose is never second-guessed
    chosen = [{**rows[0], "item": "Vinyl Base Labor"}, rows[1]]
    assert retarget_base_labor(chosen, model, "FTB-1", "base", "integral_cove") == "integral_cove"
    assert chosen[0]["item"] == "Vinyl Base Labor"
