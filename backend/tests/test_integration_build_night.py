"""Cross-feature checks for the 2026-09-27 build-night integration (16 PRs merged together).

Each PR was tested on its own branch; these pin the seams between them that no single
branch could see:

  (a) #368 conditions-from-documents × #365 waste ladder — a server-minted condition gets
      the documents' rows AND the caller's waste stamp on its primary (schedule) row; the
      placeholder rows a Decision holds stay at 0 waste; no recipe `material_groups`.
  (b) #361 alternates × #365 job-wide container rounding — an alternate's delta is the
      change in what the JOB buys (each scenario is its own engine run, rounded once),
      and a per-line (submitted) project keeps per-line rounding inside its scenarios too.
  (e) #363/#364 membrane cut plans × #365 container rounding — stock-roll lines figured
      off a cut plan are a LAYOUT and never re-rounded; the KERDI-BAND coverage row is a
      consumable and pools job-wide like any other container.
  (f) the "container_rounding vanished after a canvas save" report — the canvas save
      (PUT annotations) never touches model.json, and every commit re-derives the list,
      including on a model.json written by code that never knew the field.
"""
import json
import math

import pytest
from fastapi.testclient import TestClient

import config
import library
import main
import pricing as pricing_mod
import store
import users
from conftest import put_ann
from modules.estimator_guide import alternates as alt_mod
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (BidAlternate, BuildupComponent, FinishScheduleRow, FlooringType,
                                           Measure, ScopeItem, WorksheetModel)

import test_membrane_plan as MP


def _fs(tag, type_, mfr="", product="", color=""):
    return FinishScheduleRow(id=f"FS-{tag}", tag=tag, type=type_, manufacturer=mfr, product=product, color=color,
                             source_sheet="A601", source_page=3, source_file="plans.pdf")


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(library, "PLAYS_FILE", tmp_path / "plays.json")
    (tmp_path / "projects" / "p1").mkdir(parents=True)
    (tmp_path / "projects" / "p1" / "project.json").write_text(
        json.dumps({"id": "p1", "name": "Integration", "owner": "Sam Estimator"}))
    return TestClient(main.app), tmp_path / "projects" / "p1"


def _as(c, name):
    c.cookies.set("spline_session", users.make_token(name))
    return c


# ── (a) conditions from the documents × the waste ladder ────────────────────

def test_a_server_minted_condition_has_document_rows_and_the_callers_waste_stamp(ws):
    c, _ = ws
    pipeline.save_model("p1", WorksheetModel(project_id="p1", finish_schedule=[
        _fs("LVT-1", "resilient", "Patcraft", "Rematerial", "Willow"),
        _fs("CPT-1", "carpet", "Mohawk", "Wild Dyer GT353", "979 Days")]))
    c = _as(c, "Sam Estimator")
    assert c.post("/api/me/prefs", json={"default_waste_pct": 10}).status_code == 200
    r = c.post("/api/projects/p1/canvas/add-condition", json={"tag": "LVT-1", "flooring_type": "lvt"}).json()
    assert r["ok"] and r["source"] == "documents" and r["decisions"]           # #368 contract intact
    c.post("/api/projects/p1/canvas/add-condition", json={"tag": "CPT-1", "flooring_type": "carpet"})
    conds = {x["finish_tag"]: x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"]}
    lvt, cpt = conds["LVT-1"], conds["CPT-1"]

    # #365: the condition remembers the default it was minted under …
    assert lvt["waste_default"] == {"pct": 0.1, "source": "estimator", "by": "Sam Estimator"}
    # … and its primary row — the SCHEDULE row #368 put there, cited — takes it
    prim = next(x for x in lvt["buildup"] if x["role"] == "finish")
    assert prim["src"] == "document" and prim["source"]["kind"] == "schedule"
    assert "Patcraft" in prim["item"]
    assert (prim["waste_pct"], prim["waste_src"], prim["waste_by"]) == (0.1, "estimator", "Sam Estimator")
    # the placeholder a Decision holds is not a primary row: it keeps 0 and waits
    ph = [x for x in lvt["buildup"] if x.get("needs_product")]
    assert ph and all(x.get("waste_pct", 0) == 0 and not x.get("waste_src") for x in ph)
    # the labor line is the recipe's (Q3) and takes no waste
    assert any(x["role"] == "labor" and x["src"] == "labor" for x in lvt["buildup"])
    # #368: a doc-built condition carries no recipe material groups
    assert "material_groups" not in lvt
    # roll goods: the documents' carpet row sits on the LAYOUT rung at 0
    cprim = next(x for x in cpt["buildup"] if x["role"] == "finish")
    assert cprim["src"] == "document" and (cprim["waste_pct"], cprim["waste_src"]) == (0.0, "layout")
    # the Decision the placeholder waits on is on the Decisions tab, naming the condition
    qs = c.get("/api/projects/p1/questions").json()["questions"]
    assert any(lvt["id"] in (q.get("relates_to") or {}).get("conditions", []) for q in qs)


def test_a_rebuild_patch_on_the_primary_row_never_carries_waste(ws):
    """Accepting (Keeping, #366) a documents rebuild patch must not clear the #365 stamp:
    rebuild_plan's primary patch never names waste_pct."""
    from modules.estimator_guide import doc_conditions as D
    m = WorksheetModel(project_id="p1", finish_schedule=[_fs("LVT-1", "resilient", "Patcraft", "Rematerial")])
    cond = {"id": "c1", "finish_tag": "LVT-1", "flooring_type": "lvt",
            "waste_default": {"pct": 0.08, "source": "estimator", "by": "Pat Manager"},
            "buildup": [{"key": "k-fin", "item": "LVT field material", "role": "finish", "unit": "sf",
                         "basis": "area_sf", "src": "recipe", "waste_pct": 0.08, "waste_src": "estimator",
                         "waste_by": "Pat Manager"}]}
    plan = D.rebuild_plan(cond, D.build(m, "LVT-1", "lvt"))
    prim = [p for p in plan["patch"] if p["key"] == "k-fin"]
    assert prim and "waste_pct" not in prim[0]["fields"] and "waste_src" not in prim[0]["fields"]


# ── (b) alternates × job-wide container rounding ────────────────────────────

ECO = "Ultrabond ECO 399 (4-gal pail)"
# A multifamily job's LVP scope items (the quantities test_container_rounding pins):
# ECO 399 needs 76.45 / 23.06 / 3.03 / 0.18 pails → per line 77+24+4+1 = 106, job 103.
_LVP = (("s1", "LVP-01", 69496.31), ("s2", "LVP-02", 20959.52), ("s3", "LVP-03", 2752.15),
        ("s4", "LVP-03 Chevron — 1st Floor", 165.76))


def _lvp_with_alt(mode):
    items = []
    for sid, tag, sf in _LVP:
        ded = ["alt-1"] if sid == "s2" else []           # ALT 1 deducts all of LVP-02
        items.append(ScopeItem(id=sid, finish_tag=tag, flooring_type=FlooringType.lvt, measure=Measure(area_sf=sf),
                               buildup=[
            BuildupComponent(key=f"{sid}f", item=tag, role="finish", unit="sf", waste_pct=0.10, deduct_alternates=ded),
            BuildupComponent(key=f"{sid}a", item=ECO, role="adhesive", unit="pail", coverage=1000, waste_pct=0.10,
                             deduct_alternates=ded),
            BuildupComponent(key=f"{sid}l", item="LVT labor", role="labor", unit="sf", deduct_alternates=ded)]))
    m = WorksheetModel(project_id="lvp-job", scope_items=items, container_rounding_mode=mode,
                       alternates=[BidAlternate(id="alt-1", label="ALT 1", kind="deduct", description="omit LVP-02")])
    takeoff_engine.run_takeoff(m)
    return m


def _eco_delta(m):
    (a,) = alt_mod.price_alternates(m, dict(pricing_mod.STUB))
    return a, sum(l["delta_qty"] for l in a["lines"] if l["item"] == ECO)


def test_b_alternate_delta_is_the_change_in_what_the_job_buys():
    m = _lvp_with_alt("job")
    assert sum(l.qty for l in m.estimate_lines if l.item == ECO) == 103.0       # base: rounded once
    a, d = _eco_delta(m)
    # without LVP-02 the job needs 76.45 + 3.03 + 0.18 = 79.66 → 80 pails, bought once
    assert d == 80 - 103 == -23
    assert a["sign"] == "deduct" and a["total"] < 0
    # the old per-line arithmetic would have credited 24 (77+4+1 = 82 vs 106): the job never owned that pail
    assert d != (77 + 4 + 1) - 106


def test_b_a_per_line_project_keeps_per_line_rounding_inside_its_scenarios():
    m = _lvp_with_alt("per_line")
    assert sum(l.qty for l in m.estimate_lines if l.item == ECO) == 106.0       # submitted bid: untouched
    assert m.container_rounding and all(cr.job < cr.per_line for cr in m.container_rounding)   # preview only
    _, d = _eco_delta(m)
    assert d == (77 + 4 + 1) - 106 == -24


# ── (e) membrane cut plans × container rounding ──────────────────────────────

def _membrane_scope_measure(tmp_path, monkeypatch):
    """One real committed PAN-K membrane measure (the #363 fixture's what-if)."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "membranes"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id="SI-pan", finish_tag="PAN-K", flooring_type=FlooringType("ceramic"), measure=Measure())]))
    si, _ = MP._commit(TestClient(main.app), MP._doc())
    return si


def test_e_membrane_stock_rolls_are_never_re_rounded_but_the_band_pools(tmp_path, monkeypatch):
    si = _membrane_scope_measure(tmp_path, monkeypatch)
    rows = [BuildupComponent(**r) for r in (MP.LABOR, MP.KERDI, MP.BAND)]
    # two scope items that each carry the same committed plan (two unit types sharing one KERDI spec)
    m = WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id=f"SI-{n}", finish_tag=f"PAN-{n}", flooring_type=FlooringType("ceramic"),
                  measure=Measure.model_validate(si["measure"]), buildup=[r.model_copy(deep=True) for r in rows])
        for n in ("K", "KS")])
    takeoff_engine.run_takeoff(m)
    kerdi = [l for l in m.estimate_lines if l.role == "membrane" and "KERDI 200" in l.item]
    band = [l for l in m.estimate_lines if "KERDI-BAND" in l.item]
    # the cut plan: 3 × 66' + 1 × 33' per scope item, exactly as figured — never re-rounded
    by_size = {}
    for l in kerdi:
        by_size[(l.scope_item_ref, l.item)] = l.qty
    assert sorted(by_size.values()) == [1.0, 1.0, 3.0, 3.0]
    rounded_ids = {i for cr in m.container_rounding for i in cr.lines}
    assert not rounded_ids & {l.id for l in kerdi}
    # the band is a coverage row: 641.83 LF × 1.10 ÷ 98.417 = 7.17 rolls per scope item —
    # per line 8 + 8 = 16, job-wide ceil(14.35) = 15
    assert len(band) == 2 and {l.id for l in band} <= rounded_ids
    assert sum(l.qty for l in band) == math.ceil(2 * 641.83 * 1.10 / 98.417 - 1e-9) == 15


# ── (f) the canvas save path and model.container_rounding ───────────────────

def _eco_canvas_doc():
    conds, shapes = [], []
    for sid, tag, sf in _LVP[:3]:
        conds.append({"id": f"c-{sid}", "finish_tag": tag, "flooring_type": "lvt", "buildup": [
            {"key": f"{sid}f", "item": tag, "role": "finish", "unit": "sf", "basis": "area_sf", "waste_pct": 0.10},
            {"key": f"{sid}a", "item": ECO, "role": "adhesive", "unit": "pail", "basis": "area_sf",
             "coverage": 1000, "waste_pct": 0.10}]})
        shapes.append({"id": f"sh-{sid}", "condition_id": f"c-{sid}", "sheet_id": "A.pdf#2",
                       "measure_role": "floor_area", "computed": {"area_sf": sf, "perimeter_lf": 100}})
    return {"sheets": [], "conditions": conds, "shapes": shapes}


def _cr(path):
    return json.loads((path / "model.json").read_text()).get("container_rounding")


def test_f_container_rounding_survives_a_canvas_save_and_every_commit_rederives_it(ws):
    c, pdir = ws
    pipeline.save_model("p1", WorksheetModel(project_id="p1"))
    assert put_ann(c, _eco_canvas_doc()).status_code == 200
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    first = _cr(pdir)
    assert first and first[0]["item"] == ECO and (first[0]["per_line"], first[0]["job"]) == (105.0, 103.0)
    model_bytes = (pdir / "model.json").read_bytes()

    # a canvas save is a whole-doc PUT of the ANNOTATIONS — model.json is not touched
    doc = c.get("/api/projects/p1/canvas/annotations").json()
    doc["shapes"][0]["label"] = "Unit 101"
    assert put_ann(c, {k: v for k, v in doc.items() if k != "rev"}).status_code == 200
    assert (pdir / "model.json").read_bytes() == model_bytes

    # the auto-send that follows re-runs the takeoff: same list, same numbers
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    assert _cr(pdir) == first


def test_f_a_model_saved_without_the_field_gets_it_back_on_the_next_commit(ws):
    """The loss #365's agent saw is the one way the list can vanish: a model.json written by
    a server whose WorksheetModel does not declare `container_rounding` (pydantic drops the
    unknown key on load → save — e.g. an origin/main server over the same scratch copy, or a
    rollback). The list is DERIVED, so the next commit on this code re-derives it."""
    c, pdir = ws
    pipeline.save_model("p1", WorksheetModel(project_id="p1"))
    assert put_ann(c, _eco_canvas_doc()).status_code == 200
    c.post("/api/projects/p1/canvas/commit")
    want = _cr(pdir)
    raw = json.loads((pdir / "model.json").read_text())
    raw.pop("container_rounding")
    raw.pop("container_rounding_mode", None)
    (pdir / "model.json").write_text(json.dumps(raw))
    assert "container_rounding" not in json.loads((pdir / "model.json").read_text())
    c.post("/api/projects/p1/canvas/commit")
    assert _cr(pdir) == want


def test_f_unknown_model_keys_are_dropped_on_save_which_is_why_the_list_must_stay_derived():
    """Pins the mechanism: WorksheetModel ignores keys it does not declare. Every field the
    16 PRs added to model.json is either re-derived by the commit / run_takeoff
    (container_rounding, estimate lines, alternate_measures, membrane_plans, band_lf) or
    replayed from the decision log (alternates, questions) — so a mixed-version save loses
    nothing that is not re-created."""
    m = WorksheetModel.model_validate({"project_id": "x", "some_future_field": [1]})
    assert "some_future_field" not in m.model_dump()
    declared = set(WorksheetModel.model_fields)
    assert {"container_rounding", "container_rounding_mode", "alternates", "questions"} <= declared
