"""Mint-time scope hygiene.

Three misses from one evening of takeoffs, all in the "never flooring scope / never
twice" class:

- ACP-1 ("2x2 Lay In Ceiling Panel and Grid System", category `other`) reached the
  Scope tab unexcluded — the ACP prefix wasn't in the vocabulary and the
  panel-and-grid wording matched no keyword (a flooring contractor never does
  ceiling tile).
- WB-1 ("White Oak Wood Base", category `base`) sailed past the wood-base
  auto-exclusion because it keyed on the TAG's spelling and nothing in "WB-1"
  says wood base — the schedule row does.
- A job booked base twice: the tile recipes' default "Tile base" rows landed on
  SPT-1/WC-3 while the schedule put RB-1 rubber base in the same rooms.

Plus the grout-color rule: the legend states the grout color, so the grout ROW
carries it from birth — not a pencil round-trip after the fact.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import pipeline, trade
from modules.estimator_guide.model import FinishScheduleRow, ScopeItem, WorksheetModel


# ── trade vocabulary ──────────────────────────────────────────────────────────


def _row(tag, type_, desc, product=""):
    return FinishScheduleRow(id=f"FS-{tag}", tag=tag, type=type_, description=desc, product=product)


def test_acp_prefix_reads_as_acoustical_ceiling():
    assert trade.exclusion_hit("ACP-1") == "acoustical ceiling"


def test_panel_and_grid_wording_reads_as_acoustical_ceiling():
    # category `other` — the keyword has to carry it (a live schedule row)
    r = _row("XX-1", "other", "2x2 Lay In Ceiling Panel and Grid System")
    assert trade.row_trade(r) == "acoustical ceiling"


def test_wood_base_row_is_div6_even_when_categorized_base():
    # live schedule rows verbatim — category `base` used to outrank
    assert trade.row_trade(_row("WB-1", "base", "White Oak Wood Base")) == trade.WOOD_BASE_TRADE
    assert trade.row_trade(_row("WB-1", "base", "Profiled Paint Grade Solid Wood Base",
                                "BA212")) == trade.WOOD_BASE_TRADE


def test_rubber_base_stays_ours():
    assert trade.row_trade(_row("RB-1", "base", "Rubber Wall Base", "A540 COVED RUBBER WALL BASE")) == ""


def test_woodgrain_rubber_base_is_not_caught():
    assert trade.row_trade(_row("RB-2", "base", "Rubber base, wood grain finish")) == ""
    assert not trade.is_wood_base("vinyl base — woodgrain")


def test_hardwood_flooring_is_not_caught():
    # wood word without a base word — interior hardwood FLOORING is flooring scope
    assert not trade.is_wood_base("White Oak hardwood flooring, 5 inch plank")


def test_estimator_verdict_still_outranks():
    r = _row("WB-9", "base", "White Oak Wood Base")
    r.scope = trade.SCOPE_FLOORING
    assert trade.row_scope(r) == trade.SCOPE_FLOORING


# ── pipeline wood-base exclusion keys off the schedule row ───────────────────


def test_wb_tag_scope_item_excluded_via_schedule_material():
    m = WorksheetModel(project_id="p")
    m.finish_schedule = [_row("WB-1", "base", "White Oak Wood Base")]
    m.scope_items = [ScopeItem(id="s1", finish_tag="WB-1")]
    pipeline._exclude_wood_base(m)
    assert m.scope_items[0].excluded
    assert "wood base" in m.scope_items[0].exclude_reason


def test_rubber_base_scope_item_not_excluded():
    m = WorksheetModel(project_id="p")
    m.finish_schedule = [_row("RB-1", "base", "Rubber Wall Base")]
    m.scope_items = [ScopeItem(id="s1", finish_tag="RB-1")]
    pipeline._exclude_wood_base(m)
    assert not m.scope_items[0].excluded


def test_literal_wood_base_tag_still_excluded_without_a_row():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="WOOD-BASE")]
    pipeline._exclude_wood_base(m)
    assert m.scope_items[0].excluded


# ── add-condition: grout seeding + recipe base-row skip ──────────────────────


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    return TestClient(main.app)


def _model_with_base_row():
    m = WorksheetModel(project_id="p1")
    m.finish_schedule = [
        FinishScheduleRow(id="FS-RB-1", tag="RB-1", type="base", description="Rubber Base"),
        FinishScheduleRow(id="FS-SPT-1", tag="SPT-1", type="tile", description="Mosaic"),
    ]
    return m


def test_grout_color_seeds_the_grout_row(client):
    r = client.post("/api/projects/p1/canvas/add-condition", json={
        "tag": "SPT-1", "flooring_type": "porcelain", "manufacturer": "Daltile",
        "product": "Keystones", "color": "Black and White",
        "remarks": 'Style: 6mm Mosaic Hex; Grout: Mapei "Frost" #77'})
    assert r.status_code == 200, r.text
    conds = client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    grout_rows = [row for row in conds[0]["buildup"] if "grout" in row["item"].lower()]
    assert grout_rows, "the grout NEED carries a placeholder row"
    assert 'Mapei "Frost" #77' in grout_rows[0]["spec"]
    assert grout_rows[0]["spec"].startswith("grout color:")


def test_no_grout_remark_leaves_the_row_spec_empty(client):
    client.post("/api/projects/p1/canvas/add-condition", json={
        "tag": "SPT-2", "flooring_type": "porcelain", "remarks": "Mat finish"})
    conds = client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    grout_rows = [row for row in conds[0]["buildup"] if "grout" in row["item"].lower()]
    assert grout_rows and grout_rows[0]["spec"] == ""


def test_recipe_base_rows_skipped_when_schedule_assigns_base(client):
    """A job once booked its base twice from a floor recipe's default base rows. Conditions
    are built from the documents now, so a FLOOR condition never carries base rows — with
    or without a scheduled base tag; the base books on its own condition."""
    pipeline.save_model("p1", _model_with_base_row())
    r = client.post("/api/projects/p1/canvas/add-condition", json={
        "tag": "SPT-1", "flooring_type": "porcelain"})
    assert r.status_code == 200, r.text
    conds = client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    assert not any(row["role"] == "base" for row in conds[0]["buildup"])
    assert not conds[0].get("material_groups")          # no recipe groups to keep consistent


def test_lvt_base_and_its_adhesive_both_skip(client):
    pipeline.save_model("p1", _model_with_base_row())
    client.post("/api/projects/p1/canvas/add-condition", json={
        "tag": "LVT-1", "flooring_type": "lvt"})
    conds = client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    items = [row["item"].lower() for row in conds[0]["buildup"]]
    assert not any("roppe" in i or "base adhesive" in i for i in items)
    # the floor's own adhesive is a NEED the documents do not answer: a placeholder, not ECO 399
    assert not any("eco 399" in i for i in items)
    assert any(row.get("need") == "adhesive" for row in conds[0]["buildup"])


def test_recipe_base_rows_kept_when_no_schedule_base(client):
    """The old rule kept the recipe's base rows when no base was scheduled. Retired with
    the recipe material rows: a base the documents do not assign is not guessed onto a floor."""
    r = client.post("/api/projects/p1/canvas/add-condition", json={
        "tag": "SPT-1", "flooring_type": "porcelain"})
    assert "note" not in r.json()
    conds = client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    assert not any(row["role"] == "base" for row in conds[0]["buildup"])


def test_a_base_condition_itself_is_never_stripped(client):
    pipeline.save_model("p1", _model_with_base_row())
    client.post("/api/projects/p1/canvas/add-condition", json={
        "tag": "RB-1", "flooring_type": "base", "schedule_type": "base"})
    conds = client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    assert any(row["role"] == "base" for row in conds[0]["buildup"])
