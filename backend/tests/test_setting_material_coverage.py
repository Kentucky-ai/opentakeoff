"""Setting materials get a quantity from a coverage (live 2026-11-06, Coffee Shop: "Setting material (mortar)", "Grout" and
"Adhesive" read "Needs quantity" and a new user could not finish the bid).

Fictional fixtures only; every coverage figure below is a test number, not a manufacturer's. Pinned:
- a placeholder for a material the documents require but name no product for (mortar, grout, adhesive …) is measured
  on its finish's own basis; with no coverage it says exactly what is needed (SF or LF one bag covers);
- the coverage comes from the project (the person's figure, approved), else the company price list's item;
- one propose_estimate_changes card carries every line's coverage (the person's figures, a price-list item's, or a
  lookup candidate's), one approval saves them, and the lines are ordered in whole bags / pails;
- a figure per another container, or a change with no source, is refused with the reason; nothing is made up.
"""
import math

import pytest

import costbook
import coverage_lookup
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.engines.takeoff import coverage_key, run_takeoff
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel
from test_agent_approvals import env  # noqa: F401 - fixture

MORTAR = "Setting material (mortar) — not named in reviewed condition evidence"
GROUT = "Grout — not named in reviewed condition evidence"
GLUE = "Adhesive — not named in reviewed condition evidence"


def _ph(item, need, unit, **kw):
    return BuildupComponent(item=item, role="sundry", unit=unit, basis="manual", sundry=True, src="decision",
                            needs_product=True, need=need, **kw)


def _scope():
    return [
        ScopeItem(id="ft1", finish_tag="FT-1", flooring_type="porcelain", measure=Measure(area_sf=1000), buildup=[
            BuildupComponent(item="Fictional Porcelain 12x24", role="finish", unit="sf", basis="area_sf"),
            _ph(MORTAR, "mortar", "bag"), _ph(GROUT, "grout", "bag"), _ph(GLUE, "adhesive", "gal"),
            _ph("Edge trim — not named in reviewed condition evidence", "trim", "lf")]),
        ScopeItem(id="ftb1", finish_tag="FTB-1", flooring_type="base", measure=Measure(perimeter_lf=200), buildup=[
            BuildupComponent(item="Fictional Cove 6x12", role="finish", unit="lf", basis="perimeter_lf"),
            _ph(MORTAR, "mortar", "bag")]),
    ]


def _lines(model):
    return {(ln.finish_tag, ln.item.split(" — ")[0]): ln for ln in model.estimate_lines}


@pytest.fixture
def no_library(monkeypatch):
    monkeypatch.setattr(costbook, "for_project", lambda *a, **k: None)


def test_a_placeholder_rides_its_finish_measure_and_says_what_it_needs(no_library):
    lines = _lines(run_takeoff(WorksheetModel(project_id="p", scope_items=_scope())))
    mortar, glue = lines[("FT-1", "Setting material (mortar)")], lines[("FT-1", "Adhesive")]
    assert mortar.basis == "area_sf" and mortar.needs_qty and mortar.qty is None
    assert any("state how many SF one bag covers" in n for n in mortar.notes)
    assert any("state how many SF one gal covers" in n for n in glue.notes)
    base = lines[("FTB-1", "Setting material (mortar)")]
    assert base.basis == "perimeter_lf" and any("state how many LF one bag covers" in n for n in base.notes)
    trim = lines[("FT-1", "Edge trim")]                                    # not a surface consumable: still typed
    assert trim.basis == "manual" and trim.needs_qty


def test_a_project_coverage_orders_whole_bags_and_names_its_source(no_library):
    model = WorksheetModel(project_id="p", scope_items=_scope())
    model.coverage_overrides[coverage_key(MORTAR, "bag", "FT-1")] = {"coverage": 45.0, "measure": "SF",
                                                                      "by": "stated by the person: test figure"}
    mortar = _lines(run_takeoff(model))[("FT-1", "Setting material (mortar)")]
    assert not mortar.needs_qty and mortar.qty == math.ceil(1000 / 45)   # 22.2 -> 23 bags
    assert any("stated by the person" in n for n in mortar.notes)


def test_the_price_list_coverage_counts_when_the_row_names_the_item(monkeypatch):
    book = {"items": {"it-thin": {"id": "it-thin", "name": "Fictional Thinset", "category": "material", "unit": "bag",
                                  "coverage": 50.0}}}
    monkeypatch.setattr(costbook, "for_project", lambda *a, **k: book)
    scope = _scope()
    scope[0].buildup[1] = _ph(MORTAR, "mortar", "bag", cost_item_ref="it-thin")
    mortar = _lines(run_takeoff(WorksheetModel(project_id="p", scope_items=scope)))[("FT-1", "Setting material (mortar)")]
    assert mortar.qty == 20 and any("company price list: Fictional Thinset" in n for n in mortar.notes)
    # a price-list item sold in another unit never converts
    book["items"]["it-thin"]["unit"] = "pail"
    mortar = _lines(run_takeoff(WorksheetModel(project_id="p", scope_items=scope)))[("FT-1", "Setting material (mortar)")]
    assert mortar.needs_qty


# ── one card for every line ──────────────────────────────────────────────────────────────────────────────────────

def _project(pid):
    pipeline.save_model(pid, run_takeoff(WorksheetModel(project_id=pid, project_name="Fictional Cafe", scope_items=_scope())))


def test_one_approval_fills_the_mortar_grout_and_adhesive(env):  # noqa: F811
    user, agent, pid = env
    _project(pid)
    changes = [{"kind": "coverage", "item": "Setting material (mortar)", "finish_tag": "FT-1", "coverage": 45,
                "coverage_unit": "sf", "per": "bag"},
               {"kind": "coverage", "item": "Setting material (mortar)", "finish_tag": "FTB-1", "coverage": 30,
                "coverage_unit": "lf", "per": "bag"},
               {"kind": "coverage", "item": "Grout", "coverage": 110, "coverage_unit": "sf", "per": "bag"},
               {"kind": "coverage", "item": "Adhesive", "coverage": 150, "coverage_unit": "sf", "per": "gallon"}]
    r = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": changes, "source": "the estimator's data sheets"})
    assert r.status_code == 409, r.text
    card = r.json()["detail"]["approval"]
    assert len(card["preview"]["items"]) == 4
    assert not pipeline.load_model(pid).coverage_overrides               # nothing saved before the person decides
    done = user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision", json={"approve": True, "execute": True})
    assert done.status_code == 200 and done.json()["state"] == "committed", done.text
    lines = _lines(pipeline.load_model(pid))
    # one mortar on both finishes, rounded once job-wide: 1000 SF / 45 + 200 LF / 30 = 28.9 -> 29 bags
    assert lines[("FT-1", "Setting material (mortar)")].qty + lines[("FTB-1", "Setting material (mortar)")].qty == 29
    assert lines[("FT-1", "Grout")].qty == 10                            # 1000 / 110 = 9.1
    assert lines[("FT-1", "Adhesive")].qty == 7                          # 1000 / 150 = 6.7
    assert not any(ln.needs_qty for (tag, item), ln in lines.items() if item != "Edge trim")


def test_a_coverage_with_no_source_or_the_wrong_container_is_refused(env):  # noqa: F811
    user, agent, pid = env
    _project(pid)
    none = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": [{"kind": "coverage", "item": "Grout"}]})
    assert none.status_code == 422 and "exactly one source" in none.text
    pail = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": [
        {"kind": "coverage", "item": "Grout", "coverage": 300, "coverage_unit": "sf", "per": "pail"}]})
    assert pail.status_code == 422 and "sold per bag" in pail.text
    lf = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": [
        {"kind": "coverage", "item": "Grout", "coverage": 30, "coverage_unit": "lf", "per": "bag"}]})
    assert lf.status_code == 422 and "measured in SF" in lf.text
    assert not pipeline.load_model(pid).coverage_overrides


def test_a_price_list_item_and_a_lookup_candidate_are_read_back_never_typed(env, monkeypatch):  # noqa: F811
    user, agent, pid = env
    _project(pid)
    real = costbook.load_for_pricing()
    grout = {"id": "it-grout", "name": "Fictional Grout 25 lb", "category": "material", "unit": "bag", "coverage": 100.0}
    monkeypatch.setattr(costbook, "load_for_pricing", lambda: {**real, "items": {**real["items"], "it-grout": grout}})
    cand = {"id": "a1b2c3d4e5f6", "applies": True, "coverage": 40.0, "range": [40, 45], "coverage_unit": "SF",
            "per_unit": "bag", "per": "50 lb bag", "url": "https://fictional-setting.example.com/tds.pdf",
            "quote": "40-45 sq. ft. per 50 lb bag", "retrieved_at": "2026-11-06T00:00:00Z"}
    coverage_lookup.save(pid, {"lookup_id": "cov-0123456789abcdef", "manufacturer": "Fictional Setting",
                               "product": "Thinset 9", "candidates": [cand]})
    r = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": [
        {"kind": "coverage", "item": "Grout", "library_item_id": "it-grout"},
        {"kind": "coverage", "item": "Setting material (mortar)", "finish_tag": "FT-1",
         "lookup_id": "cov-0123456789abcdef", "candidate_id": "a1b2c3d4e5f6"}]})
    assert r.status_code == 409, r.text
    card = r.json()["detail"]["approval"]
    done = user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision", json={"approve": True, "execute": True})
    assert done.json()["state"] == "committed", done.text
    model = pipeline.load_model(pid)
    lines = _lines(model)
    assert lines[("FT-1", "Grout")].qty == 10 and any("Fictional Grout 25 lb" in n for n in lines[("FT-1", "Grout")].notes)
    mortar = lines[("FT-1", "Setting material (mortar)")]
    assert mortar.qty == 25 and any("fictional-setting.example.com" in n for n in mortar.notes)   # the low end, 40


def test_an_unavailable_lookup_points_at_the_one_card(monkeypatch):
    import claude
    monkeypatch.setattr(claude, "hosted_enabled", lambda: False)
    out = coverage_lookup.lookup(None, product="Thinset 9", sales_unit="bag")
    assert out["status"] == "unavailable" and "propose_estimate_changes (kind coverage)" in out["note"]
