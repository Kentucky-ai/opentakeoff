"""A finish code is named by the drawings' own words for it, never by a code word's expansion that contradicts them
(QA 2026-12-15, signed in with the real Plan Indexer: Fill from the scope and the proposal still wrote "Luxury vinyl tile"
for LVT, where the finish schedule tags the floor LVT and the finish legend prints LUXURY VINYL PLANK under LVP).

The fixtures are shaped like the indexer's answer: a room finish schedule whose cells only carry the code ("LVT"), a
finish schedule row whose material is the code, and a legend row "LVP" / "LUXURY VINYL PLANK". Fictional project."""
import proposal_export as px
import schedule_assemblies as sa
from modules.estimator_guide.model import (
    EstimateLine, FinishScheduleRow, FlooringType, Measure, ScopeItem, WorksheetModel,
)


def test_same_finish_is_one_code_or_one_tag_family_with_numbers_that_agree():
    assert px.same_finish("LVT", "LVP") and px.same_finish("LVT-1", "LVP-1") and px.same_finish("LVT", "LVP-2")
    assert px.same_finish("LVT-1", "LVT") and px.same_finish("CPT", "CPT-1")
    assert not px.same_finish("LVT-1", "LVP-2"), "two numbered finishes are two finishes"
    assert not px.same_finish("LVT", "VCT") and not px.same_finish("CPT-1", "CT-1") and not px.same_finish("LVT", "101")


def _trades(legend_rows, codes=("LVT",)):
    return [{"trade": "flooring", "tables": [
        {"title": "FINISH LEGEND", "items": True, "headers": ["KEY", "DESCRIPTION"],
         "rows": [{"key": k, "cells": {"KEY": k, "DESCRIPTION": d}} for k, d in legend_rows]},
        {"title": "ROOM FINISH SCHEDULE", "items": True, "kind": "room_finish", "headers": ["ROOM", "FLOOR", "BASE"],
         "rows": [{"key": "101", "codes": list(codes), "cells": {"ROOM": "101", "FLOOR": codes[0], "BASE": ""}}]}]}]


def test_a_room_finish_code_takes_the_legend_words_of_its_tag_family():
    trades = _trades([("LVP", "LUXURY VINYL PLANK")])
    sa.describe(trades)
    # the condition Yes makes from it carries these words (schedule_row.text), so it is never "luxury vinyl tile"
    assert trades[0]["tables"][1]["code_what"] == {"LVT": "Finish legend · LUXURY VINYL PLANK"}
    # its own code still comes first; two family finishes that differ are no guess
    trades = _trades([("LVT", "LUXURY VINYL TILE"), ("LVP", "LUXURY VINYL PLANK")])
    sa.describe(trades)
    assert trades[0]["tables"][1]["code_what"] == {"LVT": "Finish legend · LUXURY VINYL TILE"}
    trades = _trades([("LVP-1", "LUXURY VINYL PLANK"), ("LVP-2", "LUXURY VINYL PLANK, HERRINGBONE")])
    sa.describe(trades)
    assert "code_what" not in trades[0]["tables"][1]
    trades = _trades([("LVP-2", "LUXURY VINYL PLANK")], codes=("LVT-1",))
    sa.describe(trades)
    assert "code_what" not in trades[0]["tables"][1], "LVT-1 is not LVP-2"


def _model(rows):
    m = WorksheetModel(project_id="p9")
    m.finish_schedule = [FinishScheduleRow(id=f"FS-{t}", tag=t, type=ty, description=d, **({"material": mat} if mat else {}))
                         for t, ty, d, mat in rows]
    m.scope_items = [ScopeItem(id="s1", finish_tag="LVT", flooring_type=FlooringType.lvt, measure=Measure(area_sf=640.0))]
    m.estimate_lines = [EstimateLine(id="EL1", item="LVT", role="finish", unit="sf", qty=640.0, finish_tag="LVT",
                                     scope_item_ref="s1")]
    return m


def _scope(m):
    import pricing as pricing_mod
    ctx = px.build_context(m, {"id": "p9", "name": "Fictional clinic"}, {}, pricing_mod.price_model(m, dict(pricing_mod.STUB)))
    return {c["tag"]: c for c in ctx["conditions"]}


def test_the_proposal_names_lvt_by_the_legends_plank():
    got = _scope(_model([("LVT", "resilient", "LVT", "LVT"), ("LVP", "resilient", "LUXURY VINYL PLANK", "")]))["LVT"]
    assert got["scope_text"] == "LUXURY VINYL PLANK", got
    assert "tile" not in got["scope_text"].lower()


def test_without_a_legend_match_the_code_word_never_contradicts_the_drawings():
    # two plank finishes, neither of them plainly the schedule's LVT: no "luxury vinyl tile" guessed over them
    got = _scope(_model([("LVT", "", "LVT", "LVT"), ("LVP-1", "", "LUXURY VINYL PLANK", ""),
                         ("LVP-2", "", "LUXURY VINYL PLANK HERRINGBONE", "")]))["LVT"]
    assert "tile" not in got["scope_text"].lower() and "tile" not in (got["type"] or "").lower(), got
    # no legend at all: the code's words stand, as before (nothing on the drawings says otherwise)
    got = _scope(_model([("LVT", "", "LVT", "LVT")]))["LVT"]
    assert got["scope_text"].lower() == "luxury vinyl tile", got
