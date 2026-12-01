"""Add-ons — the costs a takeoff cannot produce.

Supervision, a second deployment, the charge for a job that is simply a pain to
work. Nothing measures them, so nothing derives them: the estimator types the name,
the count and the rate, and picks which half of the bid it lands in. Decision-log-backed
like every other estimator judgement, priced at the estimator's own rate, and written
onto the bid sheet as its own line.
"""
import tempfile

import openpyxl
import pytest

import bidsheet_export as bx
import pricing as pricing_mod
from modules.estimator_guide.model import EstimateAddon, WorksheetModel
from modules.estimator_guide.pipeline import _dispatch_decision


def _model(*addons):
    m = WorksheetModel(project_id="p")
    m.addons = list(addons)
    return m


# ── the decision log ─────────────────────────────────────────────────────────

def test_add_update_delete_project_by_id():
    m = WorksheetModel(project_id="p")
    _dispatch_decision(m, {"target": "addon_add", "id": "ad-1", "fields": {
        "name": "Supervision", "qty": 3, "unit": "wk", "unit_cost": 1800,
        "section": "labor", "note": "GC requires a working foreman"}})
    assert [a.name for a in m.addons] == ["Supervision"]
    # replaying the same add is idempotent — the log rebuilds the list verbatim
    _dispatch_decision(m, {"target": "addon_add", "id": "ad-1", "fields": {"name": "Supervision"}})
    assert len(m.addons) == 1
    # an update patches only what it was sent: the rate moves, the note survives
    _dispatch_decision(m, {"target": "addon_update", "id": "ad-1", "fields": {"unit_cost": 1950}})
    assert m.addons[0].unit_cost == 1950 and m.addons[0].note == "GC requires a working foreman"
    # a blanked number clears rather than crashing; a bad one is clamped away, never stored raw
    _dispatch_decision(m, {"target": "addon_update", "id": "ad-1", "fields": {"qty": ""}})
    assert m.addons[0].qty is None
    _dispatch_decision(m, {"target": "addon_update", "id": "ad-1", "fields": {"unit_cost": "abc"}})
    assert m.addons[0].unit_cost is None
    # section only ever holds the two the bid has
    _dispatch_decision(m, {"target": "addon_update", "id": "ad-1", "fields": {"section": "MATERIAL"}})
    assert m.addons[0].section == "material"
    _dispatch_decision(m, {"target": "addon_update", "id": "ad-1", "fields": {"section": "nonsense"}})
    assert m.addons[0].section == "labor"
    # patching one that is gone is a no-op, not a resurrection
    _dispatch_decision(m, {"target": "addon_update", "id": "ghost", "fields": {"name": "x"}})
    assert len(m.addons) == 1
    _dispatch_decision(m, {"target": "addon_delete", "id": "ad-1", "fields": {}})
    assert m.addons == []


# ── pricing ──────────────────────────────────────────────────────────────────

def test_priced_at_the_estimators_own_rate_and_margined_by_section():
    m = _model(
        EstimateAddon(id="a1", name="Supervision", qty=3, unit="wk", unit_cost=1800, section="labor"),
        EstimateAddon(id="a2", name="Temp protection", qty=1, unit="ls", unit_cost=500, section="material"),
    )
    out = pricing_mod.price_model(m)
    by = {l["item"]: l for l in out["lines"]}
    assert by["Supervision"]["extended"] == 5400 and by["Supervision"]["role"] == "labor"
    assert by["Temp protection"]["extended"] == 500 and by["Temp protection"]["role"] == "sundry"
    t = out["totals"]
    assert t["labor_cost"] == 5400 and t["material_cost"] == 500
    # each half takes its own margin — that is the whole reason section is a field
    assert t["labor_bid"] == pytest.approx(5400 / 0.7, abs=0.01)


def test_a_rate_not_typed_yet_is_a_question_never_a_zero():
    out = pricing_mod.price_model(_model(EstimateAddon(id="a1", name="Deployment", qty=2, unit="ea")))
    line = out["lines"][0]
    assert line["extended"] is None and line["matched_by"] == "addon_unpriced"
    assert out["totals"]["labor_cost"] == 0
    # a blank quantity counts as one — a lump sum is the common case
    out2 = pricing_mod.price_model(_model(EstimateAddon(id="a1", name="Mobilization", unit_cost=750)))
    assert out2["lines"][0]["qty"] == 1 and out2["lines"][0]["extended"] == 750


def test_an_unnamed_addon_never_reaches_the_bid():
    """A freshly minted row is blank until it is typed — it must not price as an
    anonymous line, and it must not be an error either."""
    out = pricing_mod.price_model(_model(EstimateAddon(id="a1", qty=1, unit_cost=999)))
    assert out["lines"] == [] and out["totals"]["labor_cost"] == 0


# ── the bid sheet ────────────────────────────────────────────────────────────

def _sheet_rows(model):
    """{description: [row, …]} off the built-in bid sheet's line table."""
    out = tempfile.mktemp(suffix=".xlsx")
    summary = bx.export(model, out)
    ws = openpyxl.load_workbook(out)[bx.SHEET]
    m = bx.builtin_mapping()["lines"]
    col = {k: openpyxl.utils.column_index_from_string(v) for k, v in m["columns"].items()}
    rows = {}
    for r in range(m["start_row"], m["start_row"] + summary["lines_written"]):
        name = ws.cell(row=r, column=col["description"]).value
        if name and ws.cell(row=r, column=col["kind"]).value:
            rows.setdefault(str(name), []).append(dict(
                rate=ws.cell(row=r, column=col["unit_price"]).value,
                qty=ws.cell(row=r, column=col["qty"]).value,
                unit=ws.cell(row=r, column=col["unit"]).value,
                cost_type=ws.cell(row=r, column=col["kind"]).value,
                spec=ws.cell(row=r, column=col["note"]).value))
    return rows, summary


def test_each_addon_is_its_own_bid_sheet_line_in_its_own_section():
    rows, summary = _sheet_rows(_model(
        EstimateAddon(id="a1", name="Supervision", qty=3, unit="wk", unit_cost=1800,
                      section="labor", note="GC requires a working foreman"),
        EstimateAddon(id="a2", name="Temp protection board", qty=1, unit="ls", section="material"),
    ))
    assert rows["Supervision"] == [dict(rate=1800, qty=3, unit="wk", cost_type="Labor",
                                        spec="GC requires a working foreman")]
    # no rate typed yet → the sheet ASKS for one instead of printing a zero
    assert "Temp protection board  [set price]" in rows
    assert rows["Temp protection board  [set price]"][0]["cost_type"] == "Material"
    assert rows["Temp protection board  [set price]"][0]["rate"] is None
    assert "General conditions" in summary["sections"] and not summary["overflow"]


def test_two_addons_of_one_name_are_two_lines_that_both_count():
    rows, _ = _sheet_rows(_model(
        EstimateAddon(id="a1", name="Deployment", qty=2, unit="ea", unit_cost=900, section="labor"),
        EstimateAddon(id="a2", name="Deployment", qty=1, unit="ea", unit_cost=900, section="labor"),
    ))
    assert sum(r["qty"] for r in rows["Deployment"]) == 3
