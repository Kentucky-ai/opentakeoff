"""Sheet names and references over the stored Plan Indexer result (backend/reading/sheet_set.py)."""
from reading.sheet_set import name_sheets, sheet_references


def _cell(text, x, y):
    return {"text": text, "bbox": [x, y, x + .05, y + .01]}


INDEX = {"title": {"text": "DRAWING INDEX"}, "sheet": "cover", "rows": [
    {"key": n, "sheet": "cover", "cells": {"SHEET NUMBER": _cell(n, .1, .1 + i * .02), "DESCRIPTION": _cell(t, .3, .1 + i * .02)}}
    for i, (n, t) in enumerate([("A-101", "FLOOR PLAN"), ("A-201", "ELEVATIONS"), ("A-601", "FINISH SCHEDULE")])]}
GRAPH = {"tables": [INDEX], "callouts": []}
PAGES = [{"key": "plan", "page": {"sheet_no": "A-101", "sheet_no_bbox": [.8, .8, .9, .9],
          "items": [["SEE", .1, .1, .14, .12], ["SHEET", .15, .1, .2, .12], ["A-601", .21, .1, .3, .12]],
          "lines": [["SEE SHEET A-601", [[0, 0, 3], [1, 4, 9], [2, 10, 15]]]]}}]


def test_a_sheet_takes_its_title_from_the_printed_index_and_cites_its_number():
    named = name_sheets(GRAPH, PAGES)
    assert named["sheets"][0]["title"] == "FLOOR PLAN" and named["sheets"][0]["status"] == "read"
    assert named["sheets"][0]["number_citations"][0]["bbox"] == [.8, .8, .9, .9]


def test_a_name_column_of_a_sheet_index_titles_an_unread_sheet():
    graph = {"tables": [{"title": {"text": "SHEET INDEX"}, "sheet": "f.pdf", "rows": [{"key": "G-001", "sheet": "f.pdf",
             "cells": {"#": _cell("G-001", .7, .5), "NAME": _cell("COVER SHEET", .75, .5)}}]}]}
    named = name_sheets(graph, [{"key": "f.pdf", "page": {"sheet_no": "G-001", "items": []}}])
    assert named["sheets"][0]["title"] == "COVER SHEET" and named["sheets"][0]["title_citations"][0]["source"] == "drawing_index"


def test_a_referenced_sheet_the_set_lacks_is_missing_and_boxed_on_its_words():
    refs = sheet_references(GRAPH, PAGES)
    assert refs["missing"] == ["A-601"] and refs["absence_claimed"] is False
    assert refs["links"]["unresolved"][0]["bbox"] == [.1, .1, .3, .12]


def test_partial_coverage_never_claims_a_sheet_is_missing():
    refs = sheet_references(GRAPH, PAGES, {"complete": False, "not_searched": ["not_loaded"]})
    assert refs["missing"] == [] and refs["links"]["unresolved"][0]["reason"] == "unverifiable"


def test_a_loaded_target_links_to_its_sheet():
    refs = sheet_references(GRAPH, [*PAGES, {"key": "schedule", "page": {"sheet_no": "A-601", "items": [], "lines": []}}])
    assert refs["links"]["links"][0]["target_key"] == "schedule" and refs["missing"] == []
