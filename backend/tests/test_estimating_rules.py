"""Forward-only estimating rules.

A rule change never re-prices an existing estimate: existing projects are snapshotted and
left as they are, and the new rule applies moving forward.

  * RECIPE PRICING RETIRED for new projects: a scope item with no build-up prices nothing and
    reads "needs takeoff" — it is never priced from an assemblies/*.yaml template. A project that
    existed before the rule reads `recipes` (a read writes nothing) and prices exactly as it did;
    the first backend start stamps it so after snapshotting its estimate.
  * PATTERN WASTE as a Decision for new projects: order accurately (never a blanket 3x), add 10%
    waste on top, and leave the estimator the decision to take it off. A patterned carpet orders
    the cut plan + 10% (carried A, on the cut plan), B leaves it off, C takes it on the net. A
    project that existed before is stamped `off` and orders its cut plan as figured.
  * The estimator may switch one rule on purpose for an open bid; the record says who and when.
"""
import json
import math

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import FlooringType, Measure, ScopeItem, WorksheetModel, question_id


# ── the record: new projects get the new rules, old ones are stamped with the old ─────────────────

@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return tmp_path


def _old_project(ws, pid="p1", model=None, **rec):
    (ws / pid).mkdir(parents=True, exist_ok=True)
    (ws / pid / "project.json").write_text(json.dumps({"id": pid, "name": "Old bid", **rec}))
    if model is not None:
        pipeline.save_model(pid, model)


def test_a_new_project_is_created_under_the_new_rules(ws):
    rec = store.create_project("New bid")
    assert rec["estimating_rules"]["recipe_pricing"] == "retired"
    assert rec["estimating_rules"]["pattern_waste"] == "decision"
    assert pipeline.estimating_rules(rec["id"]) == {"recipe_pricing": "retired", "pattern_waste": "decision", "transition_sticks": "pooled"}
    assert not (ws / rec["id"] / "snapshots").exists(), "a new project has nothing to snapshot"


def test_an_existing_project_reads_the_old_rules_and_a_read_writes_nothing(ws):
    """A record without `estimating_rules` predates them: it READS as the old behavior, and the read
    leaves project.json byte-identical (a submitted bid's record is never written by a read)."""
    m = WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id="SI-1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, measure=Measure(area_sf=1000))])
    takeoff_engine.run_takeoff(m)
    _old_project(ws, model=m, status="submitted", submitted_at="2026-09-14")
    before = {n: (ws / "p1" / n).read_bytes() for n in ("project.json", "model.json")}
    assert pipeline.estimating_rules("p1") == {"recipe_pricing": "recipes", "pattern_waste": "off", "transition_sticks": "pooled"}
    got = pipeline.load_model("p1")
    assert (got.recipe_pricing, got.pattern_waste) == ("recipes", "off")
    c = TestClient(main.app)
    assert c.get("/api/projects/p1/model").status_code == 200
    assert c.get("/api/projects/p1/estimating-rules").json()["modes"] == {"recipe_pricing": "recipes", "pattern_waste": "off", "transition_sticks": "pooled"}
    # (the container-rounding stamp of #365 still writes project.json on a read in this base; #372
    # stops that — so the check here is the rules' own write: none)
    assert "estimating_rules" not in store.get_project("p1")
    assert (ws / "p1" / "model.json").read_bytes() == before["model.json"]
    assert not (ws / "p1" / "snapshots").exists()
    assert not (ws / "p1" / "takeoff_canvas" / "revisions").exists()


def test_the_startup_stamp_snapshots_then_stamps_every_old_project_once(ws):
    m = WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id="SI-1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, measure=Measure(area_sf=1000))])
    takeoff_engine.run_takeoff(m)
    _old_project(ws, model=m, status="submitted")
    _old_project(ws, pid="p2")                                  # no model yet: stamped, nothing to bank
    new = store.create_project("Made today")["id"]
    before = (ws / "p1" / "model.json").read_text()
    assert pipeline.stamp_existing_projects() == {"stamped": 2, "skipped": 1, "failed": 0}
    rec = store.get_project("p1")["estimating_rules"]
    assert rec["recipe_pricing"] == "recipes" and rec["pattern_waste"] == "off" and "existed before" in rec["why"]
    snap = ws / "p1" / rec["snapshot"]["model_snapshot"]
    assert snap.name.startswith("before-recipe-retirement-")
    banked = json.loads(snap.read_text())
    assert banked["name"].startswith("Before recipe retirement — ")
    assert json.dumps(banked["model"], indent=2) == before, "the estimate as it stood, verbatim"
    assert (ws / "p1" / "model.json").read_text() == before, "the stamp moves nothing"
    assert "snapshot" not in store.get_project("p2")["estimating_rules"]
    assert store.get_project(new)["estimating_rules"]["recipe_pricing"] == "retired", "a new project keeps its rules"
    # once: a second start stamps nothing and banks nothing
    stamp = json.dumps(store.get_project("p1")["estimating_rules"], sort_keys=True)
    snap.write_text("{}")
    assert pipeline.stamp_existing_projects() == {"stamped": 0, "skipped": 3, "failed": 0}
    assert json.dumps(store.get_project("p1")["estimating_rules"], sort_keys=True) == stamp
    assert snap.read_text() == "{}"


def test_the_snapshot_lands_in_the_canvas_revisions_when_there_is_a_takeoff(ws):
    _old_project(ws, model=WorksheetModel(project_id="p1"))
    c = TestClient(main.app)
    assert put_ann(c, {"conditions": [{"id": "c1", "finish_tag": "LVT-1"}], "shapes": []}).status_code == 200
    pipeline.stamp_existing_projects()
    revs = c.get("/api/projects/p1/canvas/revisions").json()["revisions"]
    assert [r["name"][:26] for r in revs] == ["Before recipe retirement —"]
    assert revs[0]["auto"] == "before_rule_change"
    assert store.get_project("p1")["estimating_rules"]["snapshot"]["takeoff_revision"] == revs[0]["id"]


def test_no_record_means_the_old_behavior_and_nothing_written(ws):
    assert pipeline.estimating_rules("nope") == {"recipe_pricing": "recipes", "pattern_waste": "off", "transition_sticks": "pooled"}
    m = pipeline.apply_estimating_rules(WorksheetModel(project_id="nope"))
    assert (m.recipe_pricing, m.pattern_waste) == ("recipes", "off")


def test_the_estimators_switch_is_one_rule_on_purpose(ws):
    _old_project(ws, model=WorksheetModel(project_id="p1"))
    c = TestClient(main.app)
    r = c.post("/api/projects/p1/estimating-rules", json={"rule": "pattern_waste", "mode": "decision"})
    assert r.status_code == 200, r.text
    assert r.json()["rules"]["modes"] == {"recipe_pricing": "recipes", "pattern_waste": "decision", "transition_sticks": "pooled"}
    assert store.get_project("p1")["estimating_rules"]["snapshot"]["model_snapshot"], "an unstamped bid banks its estimate before a switch"
    ch = store.get_project("p1")["estimating_rules"]["changes"]
    assert [(x["rule"], x["mode"]) for x in ch] == [("pattern_waste", "decision")]
    assert c.post("/api/projects/p1/estimating-rules", json={"rule": "pattern_waste", "mode": "maybe"}).status_code == 422
    assert c.post("/api/projects/p1/estimating-rules", json={"rule": "waste", "mode": "off"}).status_code == 422
    assert c.get("/api/projects/p1/estimating-rules").json()["modes"]["pattern_waste"] == "decision"


# ── recipe pricing retired ─────────────────────────────────────────────────────────────────────

def _parsed_only():
    """A project parsed but never taken to the canvas: scope items, quantities from the schedule,
    no build-ups — the case that used to price off the assemblies/*.yaml recipes."""
    m = WorksheetModel(project_id="t")
    m.scope_items = [
        ScopeItem(id="SI-1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, measure=Measure(area_sf=1200)),
        ScopeItem(id="SI-2", finish_tag="CT-1", flooring_type=FlooringType.porcelain, measure=Measure()),
        ScopeItem(id="SI-3", finish_tag="RB-1", flooring_type=FlooringType.base, measure=Measure(perimeter_lf=300),
                  buildup=[{"item": "Rubber base 4\"", "role": "base", "unit": "lf", "basis": "perimeter_lf", "waste_pct": 0.05}]),
    ]
    return m


def test_recipes_still_price_an_old_project_byte_for_byte():
    legacy, stamped = _parsed_only(), _parsed_only()
    stamped.recipe_pricing = "recipes"
    takeoff_engine.run_takeoff(legacy)
    takeoff_engine.run_takeoff(stamped)
    assert [l.model_dump() for l in legacy.estimate_lines] == [l.model_dump() for l in stamped.estimate_lines]
    assert any(l.recipe not in ("_manual",) for l in legacy.estimate_lines if l.scope_item_ref == "SI-1"), \
        "the old project's parsed-only LVT still prices off its recipe"


def test_a_new_project_never_prices_a_recipe():
    m = _parsed_only()
    m.recipe_pricing = "retired"
    takeoff_engine.run_takeoff(m)
    by = {}
    for l in m.estimate_lines:
        by.setdefault(l.scope_item_ref, []).append(l)
    for sid in ("SI-1", "SI-2"):
        [ln] = by[sid]
        assert ln.recipe == "_needs_takeoff" and ln.needs_qty and ln.qty is None and ln.base_qty is None
        assert "Recipe pricing is retired" in ln.rationale
    assert "no build-up" in by["SI-1"][0].notes[0], "measured but unbuilt says so"
    assert "no takeoff yet" in by["SI-2"][0].notes[0]
    # a scope item WITH a build-up prices exactly as before
    assert [l.recipe for l in by["SI-3"]] == ["_manual"] and by["SI-3"][0].qty == pytest.approx(315.0)
    # no substrate add-ons ride a retired recipe either
    assert not any(l.recipe not in ("_needs_takeoff", "_manual") for l in m.estimate_lines)


# ── pattern waste: cut plan + 10%, a Decision ──────────────────────────────────────────────────

def _carpet(cut_sf=1652.22 * 9, net_sf=1191.3 * 9, tags=("CPT-3",)):
    m = WorksheetModel(project_id="t")
    m.scope_items = [ScopeItem(
        id="SI-c", finish_tag="CPT-3", flooring_type=FlooringType.carpet,
        measure=Measure(area_sf=net_sf, roll_plan="figured", roll_order_sf=cut_sf, roll_order_lf=cut_sf / 12,
                        roll_net_sf=net_sf, roll_pattern_tags=list(tags) if tags else None),
        buildup=[{"item": "Broadloom CPT-3", "role": "finish", "unit": "sy", "basis": "area_sf", "waste_pct": 0.0},
                 {"item": "Broadloom Carpet Labor", "role": "labor", "unit": "sy", "basis": "area_sf"}])]
    return m


def _finish(m):
    return next(l for l in m.estimate_lines if l.role == "finish")


def test_off_orders_the_cut_plan_as_figured():
    for mode in ("", "off"):
        m = _carpet()
        m.pattern_waste = mode
        takeoff_engine.run_takeoff(m)
        assert _finish(m).qty == 1652.22
        assert not any("pattern waste" in n for n in _finish(m).notes)


def test_decision_carries_A_ten_percent_on_the_cut_plan_before_anyone_answers():
    m = _carpet()
    m.pattern_waste = "decision"
    takeoff_engine.run_takeoff(m)
    ln = _finish(m)
    assert ln.qty == round(1652.22 * 1.10, 2) == 1817.44
    assert ln.base_qty == pytest.approx(1191.3), "the net stays the base (attic stock reads it)"
    assert ln.waste_pct == 0.0, "no other % on top"
    assert ln.qty_note.startswith("roll cut plan: ") and "(1652.22 sy) + 10% pattern waste on the cut plan (165.22 sy) = 1817.44 sy" in ln.qty_note
    assert any("carried — Decision not raised yet" in n for n in ln.notes)
    labor = next(l for l in m.estimate_lines if l.role == "labor")
    assert labor.qty == pytest.approx(1191.3), "labor installs the net"


def _answered(m, choice):
    from modules.estimator_guide import questions as Q
    title = takeoff_engine.pattern_waste_title("CPT-3")
    Q.apply(m, "question_raise", question_id(title), {"title": title, "options": [
        {"key": "A", "label": "keep"}, {"key": "B", "label": "off"}, {"key": "C", "label": "net"}],
        "citations": [{"ref": "cut plan"}], "carried": "A", "recommended": "A", "source": "engine:pattern_waste"})
    if choice:
        Q.apply(m, "question_answer", question_id(title), {"choice": choice, "by": "Pat Manager"})
    return m


@pytest.mark.parametrize("choice,qty", [("", 1817.44), ("A", 1817.44), ("B", 1652.22), ("C", round(1652.22 + 119.13, 2))])
def test_the_answer_moves_the_number(choice, qty):
    m = _answered(_carpet(), choice)
    m.pattern_waste = "decision"
    takeoff_engine.run_takeoff(m)
    assert _finish(m).qty == pytest.approx(qty, abs=0.011)
    if choice == "B":
        assert "LEFT OFF" in _finish(m).rationale
    if choice == "":
        assert any("carried — Decision open" in n for n in _finish(m).notes)


def test_a_plain_carpet_takes_no_pattern_waste():
    m = _carpet(tags=None)
    m.pattern_waste = "decision"
    takeoff_engine.run_takeoff(m)
    assert _finish(m).qty == 1652.22


# ── through the commit: the Decision is raised from the cut plan, idempotently ─────────────────

RS = {"roll_width_ft": 12, "roll_length_ft": 0, "seam_allowance_in": 2, "wall_overage_in": 1.5,
      "doorway_overage_in": 1, "direction": "auto", "price_unit": "sy",
      "pattern_repeat_length_in": 140.6, "pattern_repeat_width_in": 72, "pattern_match": "straight",
      "pattern_match_scope": "centered"}
_NET = 1000.0
_PLAN = {"key": "solo:c3|12|0|sy", "cond_ids": ["c3"], "roll_width_ft": 12, "price_unit": "sy",
         "order_lf": 120.0, "order_sf": 1440.0, "order_qty": 160.0, "plain_lf": 100.0, "net_sf": _NET,
         "net_qty": round(_NET / 9, 2), "rooms": 1, "units": 1, "cuts": 10, "seamed_rooms": 0, "rolls": 1,
         "runs": {"ns": 1}, "setups": {"c3": dict(RS)}}


def _doc():
    return {"conditions": [{"id": "c3", "finish_tag": "CPT-3", "flooring_type": "carpet", "roll_setup": dict(RS),
                            "buildup": [{"key": "f", "item": "Broadloom CPT-3", "role": "finish", "unit": "sy", "basis": "area_sf"}]}],
            "shapes": [{"id": "s1", "condition_id": "c3", "sheet_id": "A.pdf#3", "measure_role": "floor_area",
                        "verts_norm": [[0.1, 0.2], [0.4, 0.2], [0.4, 0.5], [0.1, 0.5]],
                        "computed": {"area_sf": _NET, "perimeter_lf": 130}}],
            "roll_plans": [dict(_PLAN)]}


@pytest.fixture
def carpet_project(ws):
    rec = store.create_project("New patterned bid")     # created under the new rules
    pipeline.save_model(rec["id"], WorksheetModel(project_id=rec["id"], scope_items=[
        ScopeItem(id="SI-c3", finish_tag="CPT-3", flooring_type=FlooringType("carpet"), measure=Measure())]))
    return rec["id"], TestClient(main.app)


def _commit(c, pid):
    import pdfdoc
    source = store.PROJECTS_DIR / pid / 'source'
    source.mkdir(exist_ok=True)
    with pdfdoc.open() as pdf:
        for _ in range(3):
            pdf.new_page(width=250, height=400)
        pdf.save(source / 'A.pdf')
    doc = _doc()
    doc['sheets'] = [{'sheet_id':'A.pdf#3','units_per_px':1/6}]
    # The drawn rectangle measures 25 ft by 40 ft: 1000 SF and 130 LF.
    # Keep the cut-plan arithmetic fixture while satisfying the real source ruler.
    assert put_ann(c, doc, project_id=pid).status_code == 200
    r = c.post(f"/api/projects/{pid}/canvas/commit")
    assert r.status_code == 200, r.text
    return r.json(), c.get(f"/api/projects/{pid}/model").json()


def test_the_commit_raises_one_cited_decision_and_carries_A(carpet_project):
    pid, c = carpet_project
    out, m = _commit(c, pid)
    qid = question_id("Keep the 10% pattern waste on CPT-3?")
    assert out["pattern_decisions"] == [qid]
    [q] = [q for q in m["questions"] if q["id"] == qid]
    assert q["source"] == "engine:pattern_waste" and q["carried"] == "A" and q["recommended"] == "A"
    assert [o["key"] for o in q["options"]] == ["A", "B", "C"]
    assert "160.0 SY ordered against 111.1 SY net" in q["context"], "cites the cut plan's own numbers"
    assert "72\" W × 140.6\" L" in q["context"]
    assert "taken on the CUT PLAN by default" in q["context"] and "C takes it on the net" in q["context"]
    assert q["options"][0]["label"] == "Keep the 10% on the cut plan — order 176.0 SY"
    assert q["citations"][0]["sheet_id"] == "A.pdf#3" and q["citations"][0]["bbox_norm"] == [0.1, 0.2, 0.4, 0.5]
    si = next(s for s in m["scope_items"] if s["finish_tag"] == "CPT-3")
    assert si["measure"]["roll_pattern_tags"] == ["CPT-3"]
    fin = next(l for l in m["estimate_lines"] if l["role"] == "finish")
    assert fin["qty"] == 176.0, "160 SY cut plan + 10%"
    # a second commit with the same plan asks nothing new (the answer and its number stand)
    decisions_before = len(pipeline.load_decisions(pid))
    out2, _ = _commit(c, pid)
    assert "pattern_decisions" not in out2 and len(pipeline.load_decisions(pid)) == decisions_before
    # he leaves it off: the answer re-projects the estimate
    r = c.patch(f"/api/projects/{pid}/questions/{qid}", json={"choice": "B"})
    assert r.status_code == 200, r.text
    fin = next(l for l in c.get(f"/api/projects/{pid}/model").json()["estimate_lines"] if l["role"] == "finish")
    assert fin["qty"] == 160.0
    view = c.get(f"/api/projects/{pid}/estimating-rules").json()
    assert view["pattern"][0]["choice"] == "B" and view["pattern"][0]["base"] is None


def test_an_old_project_commits_its_cut_plan_and_asks_nothing(ws):
    _old_project(ws, pid="old", model=WorksheetModel(project_id="old", scope_items=[
        ScopeItem(id="SI-c3", finish_tag="CPT-3", flooring_type=FlooringType("carpet"), measure=Measure())]))
    c = TestClient(main.app)
    out, m = _commit(c, "old")
    assert "pattern_decisions" not in out and not m["questions"]
    assert next(l for l in m["estimate_lines"] if l["role"] == "finish")["qty"] == 160.0
    # the estimator moves this open bid onto the rule on purpose: the committed plan is patterned
    # (read off the takeoff), the Decision is raised, and the estimate carries A
    r = c.post("/api/projects/old/estimating-rules", json={"rule": "pattern_waste", "mode": "decision"})
    assert r.status_code == 200 and r.json()["pattern_decisions"]
    assert next(l for l in r.json()["model"]["estimate_lines"] if l["role"] == "finish")["qty"] == 176.0


# ── membrane profile: the splice rule is validated like every other field ────────────────────────

def test_roll_profile_splice_rule_and_min_piece_are_validated():
    base = {"rolls": [{"width_in": 39, "length_ft": 23}]}
    assert main._roll_profile_error({**base, "splice_rule": "full_pieces", "min_piece_in": 39}) is None
    assert main._roll_profile_error({**base, "splice_rule": "least_sf"}) is None
    assert "splice_rule" in main._roll_profile_error({**base, "splice_rule": "cheapest"})
    assert "min_piece_in" in main._roll_profile_error({**base, "min_piece_in": -1})
    assert "min_piece_in" in main._roll_profile_error({**base, "min_piece_in": True})


def test_a_full_piece_membrane_plan_says_what_the_splice_saved():
    m = WorksheetModel(project_id="t")
    m.scope_items = [ScopeItem(id="SI-w", finish_tag="WT-1", flooring_type=FlooringType.porcelain,
                               measure=Measure(area_sf=352.52, membrane_plans=[{
                                   "role": "membrane", "item": "KERDI", "state": "figured",
                                   "rolls": [{"code": "KERDI200", "width_in": 39, "length_ft": 98.4167, "sf": 323, "label": "3'3\" × 98'5\"", "count": 1},
                                             {"code": "KERDI200/7M", "width_in": 39, "length_ft": 23, "sf": 75, "label": "3'3\" × 23'", "count": 1}],
                                   "order_sf": 398, "net_sf": 352.52, "splices": 1, "splice_lf": 3.25, "splice_treatment": "lap",
                                   "splice_rule": "full_pieces", "full_piece": {"order_sf": 419, "roll_count": 4}, "short_pieces": 1}]),
                               buildup=[{"item": "KERDI", "role": "membrane", "unit": "roll", "basis": "area_sf", "coverage": 323,
                                         "roll_profile": {"rolls": [{"width_in": 39, "length_ft": 98.4167}], "splice_rule": "full_pieces"}}])]
    takeoff_engine.run_takeoff(m)
    lines = [l for l in m.estimate_lines if l.role == "membrane"]
    assert [l.qty for l in lines] == [1.0, 1.0]
    assert "saves 2 rolls over full pieces (4 rolls, 419 SF), 1 short piece" in lines[0].qty_note
    assert "only where that takes a roll off the order" in lines[0].rationale


def test_a_protection_row_reads_as_protection():
    m = WorksheetModel(project_id="t")
    m.scope_items = [ScopeItem(id="SI-l", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                               measure=Measure(area_sf=600, membrane_plans=[{
                                   "role": "protection", "item": "Traxx ProTexx HD", "state": "figured",
                                   "rolls": [{"code": "TRAPSP-4238", "width_in": 38, "length_ft": 100, "sf": 316.7, "label": "38\" × 100'", "count": 2}],
                                   "order_sf": 633.4, "net_sf": 600, "splices": 0, "splice_rule": "full_pieces",
                                   "full_piece": {"order_sf": 633.4, "roll_count": 2}}]),
                               buildup=[{"item": "Traxx ProTexx HD", "role": "protection", "unit": "roll", "basis": "area_sf",
                                         "coverage": 316.7, "waste_pct": 0.1,
                                         "roll_profile": {"rolls": [{"width_in": 38, "length_ft": 100, "sf": 316.7}], "splice_rule": "full_pieces"}}])]
    takeoff_engine.run_takeoff(m)
    [ln] = [l for l in m.estimate_lines if l.role == "protection"]
    assert ln.qty == 2.0 and ln.item == "Traxx ProTexx HD" and ln.waste_pct == 0.0
    assert ln.rationale.startswith("Floor protection for LVT-1") and "full pieces: no splice takes a roll off the order" in ln.qty_note
    assert math.isclose(ln.base_qty, 633.4)
