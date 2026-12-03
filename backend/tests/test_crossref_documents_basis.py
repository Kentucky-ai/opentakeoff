"""Scope read from the documents WITHOUT a schedule table (a legend, a finish plan),
joined read-only to the canvas by tag.

The Scope tab used to say "No finish schedule found in the documents" whenever
`finish_schedule` was empty, listing the same tags twice: once as document-read
scope items with 0 rooms, once as "From canvas" rows. Pinned here:
- the basis says where the finishes were read (legend / documents) and on which pages;
- the canvas side joins by tag: conditions, reviewed shapes, labelled rooms — no
  quantities (the committed scope-item measure is the one number, never re-summed);
- both directions are flagged: a document tag nothing measures, a canvas tag the
  documents never name (including an item a canvas commit minted, whose only citation
  is the page it was traced on);
- a real schedule table keeps its statuses and gets no extra checks.
"""
from modules.estimator_guide.engines import crossref
from modules.estimator_guide.model import (
    FinishScheduleRow, FlooringType, Measure, ProductRef, ScopeItem, WorksheetModel,
)

PDF = "demo-arch.pdf"


def _si(i, tag, page, *, sf=None, sheet=""):
    return ScopeItem(id=i, finish_tag=tag, flooring_type=FlooringType.lvt, source_file=PDF, source_page=page,
                     source_sheet=sheet, measure=Measure(area_sf=sf, source="canvas") if sf else Measure())


def _legend_model():
    m = WorksheetModel(project_id="p")
    m.products = [ProductRef(id="P-RB", role="base", finish_tag="RB-1", name="Rubber base", source_sheet="A-102 Finish Legend")]
    m.scope_items = [
        _si("S-LVT", "LVT-1", 17, sf=3278.1),       # read off p.17, measured on the floor plan p.2
        _si("S-RB", "RB-1", 17),                    # read off the legend, nothing measured
        _si("S-CPT9", "CPT-9", 2, sf=40.0),         # minted by a canvas commit: cites the page it was traced on
    ]
    return m


def _ann():
    return {
        "conditions": [{"id": "c-lvt", "finish_tag": "LVT-1"}, {"id": "c-lvt2", "finish_tag": "LVT-1 — 2nd Floor"},
                       {"id": "c-cpt9", "finish_tag": "CPT-9"}, {"id": "c-x", "finish_tag": "X-9"}],
        "shapes": [
            {"id": "a", "condition_id": "c-lvt", "sheet_id": f"{PDF}#2", "label": "Lobby 101", "measure_role": "floor_area"},
            {"id": "b", "condition_id": "c-lvt", "sheet_id": f"{PDF}#2", "label": "Corridor 103", "measure_role": "floor_area"},
            {"id": "c", "condition_id": "c-lvt2", "sheet_id": f"{PDF}#3", "label": "Lobby 201", "measure_role": "floor_area"},
            {"id": "d", "condition_id": "c-lvt", "sheet_id": f"{PDF}#2", "label": "Lobby 101", "measure_role": "deduct"},
            {"id": "e", "condition_id": "c-lvt", "sheet_id": f"{PDF}#2", "label": "Office 102", "origin": {"reviewed": False}},
            {"id": "f", "condition_id": "c-lvt", "sheet_id": f"{PDF}#2", "label": "", "measure_role": "floor_area"},
            {"id": "g", "condition_id": "c-cpt9", "sheet_id": f"{PDF}#2", "label": "Closet", "measure_role": "floor_area"},
            {"id": "h", "condition_id": "c-x", "sheet_id": f"{PDF}#2", "label": "Storage", "measure_role": "floor_area"},
        ],
    }


def test_legend_only_basis_says_where_and_checks_both_ways():
    x = crossref.build_cross_reference(_legend_model(), _ann())
    by = {t["tag"]: t for t in x["tags"]}
    assert x["basis"] == {"kind": "legend", "pages": [f"{PDF}#17"]}
    assert x["counts"]["scheduled"] == 0
    # the statuses keep their meaning: no schedule row = scoped_not_scheduled
    assert {t["status"] for t in x["tags"]} == {"scoped_not_scheduled"}
    assert by["LVT-1"]["documented"] and by["LVT-1"]["measured"] and by["LVT-1"]["check"] == ""
    assert by["RB-1"]["check"] == "nothing_measured"
    assert not by["CPT-9"]["documented"] and by["CPT-9"]["check"] == "not_in_documents"
    assert x["canvas_only"] == [{"tag": "X-9", "condition_ids": ["c-x"], "shape_count": 1, "pencil_shape_count": 0,
                                 "rooms": ["Storage"], "check": "not_in_documents"}]


def test_canvas_join_counts_rooms_and_never_resums_quantities():
    x = crossref.build_cross_reference(_legend_model(), _ann())
    lvt = next(t for t in x["tags"] if t["tag"] == "LVT-1")
    # both conditions join (the level-split one by its base tag); the deduct and the
    # pending draft are not shapes on the canvas (the draft is counted apart: review 2026-12-03, shape_count 0 read as
    # nothing drawn); the unlabelled one counts as a shape only
    assert lvt["canvas"] == {"condition_ids": ["c-lvt", "c-lvt2"], "shape_count": 4, "pencil_shape_count": 1,
                             "rooms": ["Corridor 103", "Lobby 101", "Lobby 201"], "room_count": 3}
    assert lvt["room_count"] == 0                   # model rooms: unchanged meaning
    assert lvt["area_sf"] == 3278.1                 # the committed measure, exactly once
    assert lvt["active_item_ids"] == ["S-LVT"]


def test_without_a_legend_the_basis_is_the_documents():
    m = _legend_model()
    m.products = []
    m.scope_items[1].source_sheet = "A-101"       # a parsed sheet name still names RB-1
    x = crossref.build_cross_reference(m, _ann())
    assert x["basis"]["kind"] == "documents"


def test_nothing_from_the_documents_is_canvas_basis_with_no_alarms():
    m = WorksheetModel(project_id="p")
    m.scope_items = [_si("S-CPT9", "CPT-9", 2, sf=40.0)]
    x = crossref.build_cross_reference(m, _ann())
    assert x["basis"]["kind"] == "canvas"
    assert all(t["check"] == "" for t in x["tags"]) and all(c["check"] == "" for c in x["canvas_only"])


def test_a_real_schedule_keeps_its_statuses_and_gets_no_extra_checks():
    m = _legend_model()
    m.finish_schedule = [FinishScheduleRow(id="FS-LVT", tag="LVT-1", source_sheet="A-601", source_page=5, source_file=PDF),
                         FinishScheduleRow(id="FS-VCT", tag="VCT-1", source_sheet="A-601", source_page=5, source_file=PDF)]
    plain = crossref.build_cross_reference(m)
    joined = crossref.build_cross_reference(m, _ann())
    assert [(t["tag"], t["status"]) for t in plain["tags"]] == [(t["tag"], t["status"]) for t in joined["tags"]]
    assert plain["counts"] == joined["counts"]
    assert {t["tag"]: t["status"] for t in joined["tags"]} == {
        "CPT-9": "scoped_not_scheduled", "LVT-1": "ok", "RB-1": "scoped_not_scheduled", "VCT-1": "scheduled_not_scoped"}
    assert joined["basis"]["kind"] == "schedule"
    assert all(t["check"] == "" for t in joined["tags"]) and all(c["check"] == "" for c in joined["canvas_only"])


def test_no_canvas_read_still_answers():
    x = crossref.build_cross_reference(_legend_model())
    assert x["basis"]["kind"] == "legend" and x["canvas_only"] == []
    assert all(t["canvas"] is None for t in x["tags"])


def test_the_compact_project_model_keeps_each_tags_canvas_counts():
    # review 2026-12-03: get_project_model showed shape_count 0 for conditions holding (pencil) shapes
    import agent_tools
    big = {"tags": [{"tag": "LVT-1", "notes": "x" * 300, "canvas": {"condition_ids": ["c"], "shape_count": 0,
                                                                     "pencil_shape_count": 3, "rooms": [], "room_count": 0}}],
           "filler": ["y" * 200] * 400}
    out = agent_tools._view_project_model(big, {})
    assert out["tags"][0]["canvas"] == {"shape_count": 0, "pencil_shape_count": 3, "room_count": 0}


def test_a_condition_named_undefined_is_flagged_never_deleted():
    # review 2026-12-03: a condition literally named "undefined" (an earlier client bug) sat among the real tags
    import agent_tools
    assert "invalid_tag" in agent_tools._compact_condition({"id": "cnd-8b6bbc25", "finish_tag": "undefined"})
    assert "invalid_tag" not in agent_tools._compact_condition({"id": "c1", "finish_tag": "LVT-1"})
