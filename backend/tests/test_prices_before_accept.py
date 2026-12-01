"""Prices, packs and waste stated before any shape is accepted are kept on the conditions (live 2026-11-06).

Fictional fixtures and made-up numbers only. What broke on the hosted app: a new user finished the takeoff (every shape
still pencil) and typed fifteen prices, packs and a waste in one message. The assistant answered "Nothing was priced
... All fifteen of your numbers are held; they land as soon as the takeoff is accepted". Nothing held them:
propose_estimate_changes needed estimate lines, so the numbers were lost and the reply was a false claim.
"""
import pytest

import main
import turn_ledger
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines.takeoff import run_takeoff
from modules.estimator_guide.model import BuildupComponent, FinishScheduleRow, Measure, ScopeItem, WorksheetModel
from test_agent_approvals import env  # noqa: F401 - fixture

MESSAGE = ("FT-1 $2.40/SF, 13.5 SF per carton. FT-2 $1.20/SF. Labor: floor tile $4.00/SF, tile base $2.00/LF, "
           "wall tile $5.50/SF. 10% waste on tile")


def _schedule():
    return [FinishScheduleRow(id="FS-FT-1", tag="FT-1", type="tile", description="PORCELAIN FLOOR TILE",
                              manufacturer="Fictional Tile Co", product="Field 12x24"),
            FinishScheduleRow(id="FS-FT-2", tag="FT-2", type="tile", description="QUARRY TILE",
                              manufacturer="Fictional Tile Co", product="Red 6x6"),
            FinishScheduleRow(id="FS-FTB-1", tag="FTB-1", type="base", description="FLOOR TILE BASE",
                              manufacturer="Fictional Tile Co", product="Cove 6x12"),
            FinishScheduleRow(id="FS-WT-1", tag="WT-1", type="tile", description="CERAMIC WALL TILE",
                              manufacturer="Fictional Tile Co", product="Subway 3x6")]


CONDITIONS = [
    {"id": "c-ft1", "finish_tag": "FT-1", "name": "Porcelain floor tile", "flooring_type": "porcelain", "measure_kind": "area"},
    {"id": "c-ft2", "finish_tag": "FT-2", "name": "Quarry tile", "flooring_type": "ceramic", "measure_kind": "area"},
    {"id": "c-ftb1", "finish_tag": "FTB-1", "name": "Tile base", "flooring_type": "base", "measure_kind": "linear"},
    {"id": "c-wt1", "finish_tag": "WT-1", "name": "Wall tile", "flooring_type": "ceramic", "labor_class": "wall",
     "measure_kind": "area"},
]


def _row(item, role, unit, basis):
    return BuildupComponent(item=item, role=role, unit=unit, basis=basis)


def _accepted_scope():
    """The scope the estimate builds once the person accepts the shapes."""
    return [
        ScopeItem(id="ft1", finish_tag="FT-1", flooring_type="porcelain", measure=Measure(area_sf=540),
                  buildup=[_row("Fictional Porcelain 12x24", "finish", "sf", "area_sf"), _row("Tile Labor", "labor", "sf", "area_sf")]),
        ScopeItem(id="ft2", finish_tag="FT-2", flooring_type="ceramic", measure=Measure(area_sf=120),
                  buildup=[_row("Fictional Quarry 6x6", "finish", "sf", "area_sf"), _row("Tile Labor", "labor", "sf", "area_sf")]),
        ScopeItem(id="ftb1", finish_tag="FTB-1", flooring_type="base", measure=Measure(perimeter_lf=210),
                  buildup=[_row("Fictional Cove 6x12", "finish", "lf", "perimeter_lf"), _row("Base Labor", "labor", "lf", "perimeter_lf")]),
        ScopeItem(id="wt1", finish_tag="WT-1", flooring_type="ceramic", surface="wall", labor_class="wall",
                  measure=Measure(area_sf=300),
                  buildup=[_row("Fictional Subway 3x6", "finish", "sf", "area_sf"), _row("Tile Labor", "labor", "sf", "area_sf")]),
    ]


def _pencil_project(pid):
    """Every shape still pencil: the conditions exist, the estimate has no lines."""
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="Fictional Tile Job", finish_schedule=_schedule()))
    main._write_annotations(pid, {"conditions": CONDITIONS, "shapes": [], "sheets": []})


CHANGES = [
    {"kind": "price", "target": "finish_price", "amount": 2.40, "unit": "sf", "finish_tags": ["FT-1"]},
    {"kind": "container", "finish_tag": "FT-1", "per_container": 13.5, "per_container_unit": "sf"},
    {"kind": "price", "target": "finish_price", "amount": 1.20, "unit": "sf", "finish_tags": ["FT2"]},
    {"kind": "price", "target": "labor_override", "amount": 4.00, "unit": "sf", "material_kind": "tile", "surface": "floor"},
    {"kind": "price", "target": "labor_override", "amount": 2.00, "unit": "lf", "material_kind": "tile", "surface": "base"},
    {"kind": "price", "target": "labor_override", "amount": 5.50, "unit": "sf", "material_kind": "tile", "surface": "wall"},
    {"kind": "waste", "material_kind": "tile", "waste_pct": 10},
]


def test_prices_stated_before_accept_are_kept_on_the_conditions_and_price_the_lines_later(env):  # noqa: F811
    user, agent, pid = env
    _pencil_project(pid)
    r = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": CHANGES, "source": "the estimator, in the chat"})
    assert r.status_code == 409, r.text
    card = r.json()["detail"]["approval"]
    preview = card["preview"]
    assert set(preview["on_conditions"]) == {"FT-1", "FT-2", "FTB-1", "WT-1"}
    assert "saved on the condition" in preview["note"]
    summaries = " | ".join(i["summary"] for i in preview["items"])
    # labor by kind went to the matching conditions only: floor tile is FT-1 (FT-2 is quarry), base FTB-1, wall WT-1
    assert "FT-1 (floor tile) labor: $4/SF" in summaries
    assert "FTB-1 (base tile) labor" in summaries and "WT-1 (wall tile) labor" in summaries
    assert "FT-2 (floor tile)" not in summaries
    assert not pipeline.load_model(pid).finish_price_overrides         # nothing saved before the person decides
    done = user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision", json={"approve": True, "execute": True})
    assert done.status_code == 200 and done.json()["state"] == "committed", done.text

    # the person accepts the shapes: the estimate builds from the conditions and prices from what they stated
    model = pipeline.load_model(pid)
    # "10% waste on tile" is every tile finish, the quarry floor included (its labor rate is its own; its waste is not)
    assert model.waste_overrides == {"FT-1": 0.10, "FT-2": 0.10, "FTB-1": 0.10, "WT-1": 0.10}
    model.scope_items = _accepted_scope()
    pipeline.save_model(pid, run_takeoff(model))
    import bid_freeze
    priced = {(l["finish_tag"], l["role"]): l for l in bid_freeze.priced_for(pid, live=True)["lines"]}
    ft1 = priced[("FT-1", "finish")]
    assert ft1["unit"] == "ctn" and ft1["qty"] == 44                    # 540 x 1.10 = 594 SF / 13.5 = 44 cartons
    assert ft1["unit_price"] == pytest.approx(2.40 * 13.5)
    assert priced[("FT-2", "finish")]["unit_price"] == pytest.approx(1.20)
    assert priced[("FT-1", "labor")]["unit_price"] == pytest.approx(4.00)
    assert priced[("FTB-1", "labor")]["unit_price"] == pytest.approx(2.00)
    assert priced[("WT-1", "labor")]["unit_price"] == pytest.approx(5.50)
    # the quarry floor was not "floor tile": it never takes the porcelain floor's rate
    assert priced[("FT-2", "labor")]["unit_price"] != pytest.approx(4.00)


def test_a_price_for_no_finish_on_the_project_is_refused_with_the_reason(env):  # noqa: F811
    user, agent, pid = env
    _pencil_project(pid)
    r = agent.post(f"/api/projects/{pid}/estimate-changes", json={"changes": [
        {"kind": "price", "target": "finish_price", "amount": 3.0, "unit": "sf", "finish_tags": ["CPT-9"]},
        {"kind": "price", "target": "labor_override", "amount": 1.0, "unit": "sf", "material_kind": "carpet", "surface": "floor"}]})
    assert r.status_code == 422, r.text
    message = r.json()["detail"]["message"]
    assert "no such finish CPT-9" in message and "no floor carpet finish" in message
    assert not pipeline.load_model(pid).finish_price_overrides


# ── the reply never claims numbers are held when no tool stored them ───────────────────────────────────────────────

def test_the_reply_says_plainly_when_stated_prices_were_not_stored():
    before = after = {"quantities": {}, "shape_ids": [], "estimate": None}
    claim = ("Nothing was priced. All fifteen of your numbers are held; they land as soon as the takeoff is accepted.")
    reply, ledger = turn_ledger.finish(before, after, MESSAGE, claim, [])
    assert "not stored" in reply.lower() and "nothing is holding them" in reply.lower()
    assert "held" in reply and ledger["added_to_reply"]
    # one price alone is covered too
    reply, _ = turn_ledger.finish(before, after, "FT-1 is $2.40/SF", "Got it, I'll hold that.", [])
    assert "nothing is holding" in reply.lower()


def test_a_card_that_carries_the_prices_is_not_contradicted():
    before = after = {"quantities": {}, "shape_ids": [], "estimate": None}
    import stated_changes
    carried = [x["text"] for x in stated_changes.read(MESSAGE)]
    actions = [{"tool": "propose_estimate_changes", "summary": "awaiting", "carried": carried,
                "link": {"kind": "approval", "approval_id": "a1"}}]
    reply, _ = turn_ledger.finish(before, after, MESSAGE, "All of them are on one card for your approval.", actions)
    assert "nothing is holding" not in reply.lower()
    # the request ran (approved) and saved them on the conditions: stored, not contradicted
    stored = [{"tool": "propose_estimate_changes", "summary": "applied", "stored": carried}]
    reply, _ = turn_ledger.finish(before, after, MESSAGE, "Saved on the conditions.", stored)
    assert "nothing is holding" not in reply.lower() and "not done" not in reply.lower()
