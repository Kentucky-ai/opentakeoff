"""Scope-tab "Add / Remove as condition" toggle.

Verifies POST /canvas/add-condition is IDEMPOTENT (a reload / double-click / re-add
never mints a second condition for the same finish tag, even across tag-separator
variants like CPT-1 vs CPT 1) and that POST /canvas/remove-condition is its undo,
dropping the condition plus any shapes traced against it. No Claude, no network.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    return TestClient(main.app), tmp_path


def _conds(c):
    return c.get("/api/projects/p1/canvas/annotations").json().get("conditions", [])


def test_add_creates_one_condition(client):
    c, _ = client
    r = c.post("/api/projects/p1/canvas/add-condition",
               json={"tag": "CPT-1", "flooring_type": "carpet_tile", "product": "Shaw", "color": "Ash"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] and body["conditions"] == 1 and not body.get("already")
    conds = _conds(c)
    assert len(conds) == 1 and conds[0]["finish_tag"] == "CPT-1"
    # MATCH FOR MATCH: the scheduled product NAMES the material supplied (item is what
    # reaches the bid sheet and the PO); the ordering detail rides in spec. It used to
    # all go into spec, leaving the supplied item as the recipe's generic placeholder.
    finish = [row for row in conds[0]["buildup"] if row["role"] == "finish"]
    assert finish and finish[0]["item"] == "Shaw"
    assert finish[0]["spec"] == "Ash"


def test_manufacturer_and_product_both_land_on_the_supplied_item(client):
    c, _ = client
    c.post("/api/projects/p1/canvas/add-condition", json={
        "tag": "LVT-1", "flooring_type": "lvt", "manufacturer": "Shaw Contract",
        "product": "Vibe", "color": "Ash", "size": "12x24", "remarks": "OFCI",
    })
    finish = [r for r in _conds(c)[0]["buildup"] if r["role"] == "finish"][0]
    assert finish["item"] == "Shaw Contract - Vibe"
    assert finish["spec"] == "Ash · 12x24 · OFCI"


def test_no_spec_leaves_the_recipe_placeholder_alone(client):
    """No schedule row and no product named: the finish line is never blank (an unnamed
    material vanishes from the bid sheet) — it carries the TAG and says no document
    names it. The LVT still needs an adhesive, so that is a placeholder + a Decision,
    never the recipe's ECO 399 (conditions from the documents, 2026-09-27)."""
    c, _ = client
    r = c.post("/api/projects/p1/canvas/add-condition", json={"tag": "LVT-9", "flooring_type": "lvt"})
    bu = _conds(c)[0]["buildup"]
    finish = [r for r in bu if r["role"] == "finish"][0]
    assert finish["item"] == "LVT-9"
    assert not finish.get("spec")
    assert finish["source"]["kind"] == "none"
    glue = [r for r in bu if r.get("need") == "adhesive"]
    assert glue and glue[0]["needs_product"] and glue[0]["basis"] == "manual"
    assert not any("eco 399" in (x["item"] or "").lower() for x in bu)
    assert [d["kind"] for d in r.json()["decisions"]] == ["missing"]


def test_base_spec_lands_on_the_base_material_not_a_phantom_finish_row(client):
    """base assemblies own no `role: finish` line — their principal material IS the
    specified product. The spec used to be written to a finish row that doesn't exist
    there, so the row actually ordered from kept its generic name."""
    c, _ = client
    c.post("/api/projects/p1/canvas/add-condition", json={
        "tag": "RB-1", "flooring_type": "base", "manufacturer": "Roppe",
        "product": "700 Series", "color": "Black Brown", "size": "4in",
    })
    bu = _conds(c)[0]["buildup"]
    assert not [r for r in bu if r["role"] == "finish"]          # none invented
    base = [r for r in bu if r["role"] == "base"]
    assert base[0]["item"] == "Roppe - 700 Series"
    assert base[0]["spec"] == "Black Brown · 4in"
    # and it's LINEAR — a base line measured in SF is the UOM bug
    assert base[0]["unit"] == "lf" and base[0]["basis"] == "perimeter_lf"
    # only ONE base row is seeded; the pre-formed-corners line keeps its own identity
    assert len([r for r in bu if r["role"] == "base" and r["spec"]]) == 1


def test_schedule_category_types_a_condition_whose_tag_has_no_keyword(client):
    """"RB-1" carries no keyword to infer from, but its schedule row's category says
    base. Without this the row fell through to the generic SF assembly."""
    c, _ = client
    c.post("/api/projects/p1/canvas/add-condition",
           json={"tag": "RB-1", "schedule_type": "base", "product": "Roppe 700"})
    cond = _conds(c)[0]
    assert cond["flooring_type"] == "base"
    assert [r for r in cond["buildup"] if r["role"] == "base"][0]["unit"] == "lf"


def test_explicit_flooring_type_beats_the_schedule_category(client):
    """The client's type (an estimator's manual pick, or the parser's own scope
    classification) is the more specific signal and must win."""
    c, _ = client
    c.post("/api/projects/p1/canvas/add-condition",
           json={"tag": "X-1", "flooring_type": "carpet", "schedule_type": "tile"})
    assert _conds(c)[0]["flooring_type"] == "carpet"


def test_carpet_finish_line_is_square_yards(client):
    """Broadloom sells by the yard. The recipe already said so; this pins that the
    add-from-schedule path doesn't flatten it to SF."""
    c, _ = client
    c.post("/api/projects/p1/canvas/add-condition", json={"tag": "CPT-B", "flooring_type": "carpet"})
    finish = [r for r in _conds(c)[0]["buildup"] if r["role"] == "finish"][0]
    assert finish["unit"] == "sy" and finish["basis"] == "area_sf"


def test_re_add_is_idempotent(client):
    c, _ = client
    c.post("/api/projects/p1/canvas/add-condition", json={"tag": "CPT-1", "flooring_type": "carpet_tile"})
    r = c.post("/api/projects/p1/canvas/add-condition", json={"tag": "CPT-1", "flooring_type": "carpet_tile"})
    assert r.json()["already"] is True and r.json()["conditions"] == 1
    assert len(_conds(c)) == 1


def test_re_add_normalizes_tag_variants(client):
    c, _ = client
    c.post("/api/projects/p1/canvas/add-condition", json={"tag": "CPT-1", "flooring_type": "carpet_tile"})
    # separator/case variant of the same finish must not create a duplicate
    r = c.post("/api/projects/p1/canvas/add-condition", json={"tag": "cpt 1", "flooring_type": "carpet_tile"})
    assert r.json()["already"] is True
    assert len(_conds(c)) == 1


def test_remove_deletes_condition_and_its_shapes(client):
    c, _ = client
    add = c.post("/api/projects/p1/canvas/add-condition",
                 json={"tag": "CPT-1", "flooring_type": "carpet_tile"}).json()
    cid = add["condition_id"]
    # trace a shape against the condition, plus an unrelated shape
    ann = c.get("/api/projects/p1/canvas/annotations").json()
    ann["shapes"] = [
        {"id": "s1", "condition_id": cid, "computed": {"area_sf": 100}},
        {"id": "s2", "condition_id": "other", "computed": {"area_sf": 50}},
    ]
    put_ann(c, ann)

    r = c.post("/api/projects/p1/canvas/remove-condition", json={"tag": "cpt-1"})   # variant tag ok
    assert r.status_code == 200
    body = r.json()
    assert body["removed"] == 1 and body["shapes_removed"] == 1 and body["conditions"] == 0
    left = c.get("/api/projects/p1/canvas/annotations").json()
    assert left["conditions"] == []
    assert [s["id"] for s in left["shapes"]] == ["s2"]   # unrelated shape survives


def test_remove_missing_is_noop(client):
    c, _ = client
    r = c.post("/api/projects/p1/canvas/remove-condition", json={"tag": "NOPE-9"})
    assert r.status_code == 200 and r.json()["removed"] == 0


def test_add_remove_add_round_trip(client):
    c, _ = client
    c.post("/api/projects/p1/canvas/add-condition", json={"tag": "LVT-1", "flooring_type": "lvt"})
    c.post("/api/projects/p1/canvas/remove-condition", json={"tag": "LVT-1"})
    assert len(_conds(c)) == 0
    r = c.post("/api/projects/p1/canvas/add-condition", json={"tag": "LVT-1", "flooring_type": "lvt"})
    assert not r.json().get("already") and len(_conds(c)) == 1


# #91 — labor_class settable at add_condition time, so a fresh carpet condition is
# born stretch-in-only OR glue-down-only, never both methods baked into one buildup.
def test_carpet_default_is_stretch_in_only(client):
    """Broadloom with nothing in the documents about how it goes down: no template
    cushion/tack AND no template adhesive — one INSTALL placeholder and a Decision
    (glue-down or stretch-in is the documents' call, or the estimator's)."""
    c, _ = client
    c.post("/api/projects/p1/canvas/add-condition", json={"tag": "CPT-1", "flooring_type": "carpet"})
    cond = _conds(c)[0]
    items = {r["item"] for r in cond["buildup"]}
    assert "Carpenter carpet cushion (rebond)" not in items and "Traxx tack strip" not in items
    assert "NuBroadlok Broadloom Adhesive" not in items
    assert [r["need"] for r in cond["buildup"] if r.get("needs_product")] == ["install"]
    assert "Broadloom Carpet Labor" in items                  # labor: the rate-table reference
    assert not cond.get("labor_class")


def test_carpet_glue_down_labor_class_swaps_the_buildup(client):
    c, _ = client
    r = c.post("/api/projects/p1/canvas/add-condition", json={
        "tag": "CPT-1", "flooring_type": "carpet", "labor_class": "glue_down"})
    assert r.status_code == 200
    cond = _conds(c)[0]
    assert cond["labor_class"] == "glue_down"
    items = {row["item"] for row in cond["buildup"]}
    # the labor class answers the install method: the need is an ADHESIVE, not named by any
    # document, so a placeholder — never the recipe's NuBroadlok, cushion, tack or cove base
    assert [r["need"] for r in cond["buildup"] if r.get("needs_product")] == ["adhesive"]
    assert "NuBroadlok Broadloom Adhesive" not in items and "Roppe vinyl cove base" not in items
    assert "Carpenter carpet cushion (rebond)" not in items and "Traxx tack strip" not in items
    assert "Broadloom Carpet Labor" in items


def test_carpet_glue_down_labor_line_relabeled_in_pricing(client):
    """The commit path threads cond.labor_class -> si.labor_class -> the
    _LABOR_CLASS_LABEL join, same mechanism as base's tile variant (#124)."""
    from modules.estimator_guide.engines import takeoff

    assert takeoff._LABOR_CLASS_LABEL[("carpet", "glue_down")] == "Glue-Down Broadloom Labor"


def test_without_flooring_a_tradeless_condition_is_general(client):
    """Owner, 2026-10-14: suites add depth, they never gate the general platform. A project with the
    Flooring suite closed still adds a condition; it is a general one, not a refusal."""
    c, tmp = client
    (tmp / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple", "closed_suites": ["flooring"]}))
    r = c.post("/api/projects/p1/canvas/add-condition", json={"tag": "PT-1", "measure_kind": "area"})
    assert r.status_code == 200, r.text
    conds = _conds(c)
    assert len(conds) == 1 and conds[0]["trade"] == "general" and conds[0]["finish_tag"] == "PT-1"


def test_an_agents_flooring_tag_alone_books_the_flooring_trade(client, monkeypatch):
    # review 2026-12-03: an agent's add_condition LVT-1 / WB-1 (no flooring_type, no trade) landed in General
    c, _ = client
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    c.cookies.clear()
    for tag, kind in (("LVT-1", "area"), ("WB-1", "linear")):
        r = c.post("/api/projects/p1/canvas/add-condition", json={"tag": tag, "measure_kind": kind},
                   headers={"X-Spline-Agent-Token": "test-agent-token"})
        assert r.status_code == 200, r.text
    got = c.get("/api/projects/p1/canvas/annotations", headers={"X-Spline-Agent-Token": "test-agent-token"}).json()
    by_tag = {x["finish_tag"]: x for x in got.get("conditions", [])}
    assert by_tag["LVT-1"].get("trade", "") in ("", "flooring") and by_tag["LVT-1"]["flooring_type"] == "lvt"
    assert by_tag["WB-1"].get("trade", "") in ("", "flooring") and by_tag["WB-1"]["flooring_type"] == "base"


@pytest.mark.parametrize('measure_kind',['linear','count','volume'])
def test_nonflooring_dimensions_never_receive_floor_area_default_lines(client,measure_kind):
    c,_=client
    response=c.post('/api/projects/p1/canvas/add-condition',json={
        'tag':'Fictional measured work','measure_kind':measure_kind,'flooring_type':'unknown'})
    assert response.status_code==200,response.text
    condition=_conds(c)[0]
    assert condition['measure_kind']==measure_kind and condition['trade']=='general'
    assert condition['buildup']==[]


def test_each_new_condition_wears_its_own_color_and_unassigned_is_gray():
    # Office Building 2026-10-27: eleven conditions on a ten-color cycle put CPT-2 and PTB-1 in the same red
    import main
    conds = []
    for i in range(20):
        conds.append({"finish_tag": f"CPT-{i}", "color": main._cond_color(conds, f"CPT-{i}")})
    assert len({c["color"] for c in conds}) == 20
    assert main._cond_color(conds[:3], "UNASSIGNED FLOOR") == main._UNASSIGNED_COLOR
    assert main._cond_color([c for c in conds if c["finish_tag"] != "CPT-4"], "LVT-1") == conds[4]["color"]   # a freed color is reused


def test_a_takeoffs_own_condition_named_by_a_flooring_tag_books_flooring(client):
    # review 2026-12-03: the add_condition route typed an agent's LVT-1 / WB-1, but a takeoff's own conditions
    # (_add_condition_for: derive_base's target, a trace's tag) still booked General
    c, _ = client
    agent = {"name": "agent:mcp", "role": "agent"}
    for tag, kind in (("LVT-7", "area"), ("WB-7", "linear")):
        main._add_condition_for("p1", main.AddConditionBody(tag=tag, measure_kind=kind), agent)
    by_tag = {x["finish_tag"]: x for x in _conds(c)}
    assert by_tag["LVT-7"].get("trade", "") in ("", "flooring") and by_tag["LVT-7"]["flooring_type"] == "lvt"
    assert by_tag["WB-7"].get("trade", "") in ("", "flooring") and by_tag["WB-7"]["flooring_type"] == "base"
    # a person's condition is typed by the canvas, as before
    main._add_condition_for("p1", main.AddConditionBody(tag="LVT-8", measure_kind="area"), {"name": "Pat", "role": "estimator"})
    assert {x["finish_tag"]: x for x in _conds(c)}["LVT-8"].get("flooring_type") in (None, "", "unknown")
