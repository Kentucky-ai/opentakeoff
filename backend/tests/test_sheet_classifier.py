"""Tests for the open-source sheet type & discipline classifier (Issue #630)."""
from __future__ import annotations

import main
import sheet_classifier


def test_standard_and_nonstandard_classification():
    roof = sheet_classifier.classify_sheet(
        sheet_no="A102",
        title="OVERALL ROOF PLAN",
        text="tpo membrane roof drain scupper parapet flashing slope 1/4 per ft",
    )
    assert roof["sheet_type"] == "roof_plan"
    assert roof["discipline"] == "architectural"
    assert "roofing" in roof["trades"]

    nonstd = sheet_classifier.classify_sheet(
        sheet_no="A2.01",
        title="MAIN LEVEL FLOOR PLAN",
        text="corridor vestibule office restroom door window partition room 101",
    )
    assert nonstd["sheet_type"] == "floor_plan"
    assert nonstd["discipline"] == "architectural"

    unnumbered = sheet_classifier.classify_sheet(
        sheet_no="Sheet 9",
        title="PERMIT SET",
        text="tpo membrane roof drain overflow drain scupper parapet coping cricket ridge valley",
    )
    assert unnumbered["sheet_type"] == "roof_plan"
    assert "roofing" in unnumbered["trades"]


def test_multilabel_and_low_confidence_unknown():
    multi = sheet_classifier.classify_sheet(
        sheet_no="A601",
        title="FLOOR FINISH PLAN & FINISH SCHEDULE",
        text="cpt-1 vct-1 lvt-1 carpet tile finish schedule room number room name floor base wall ceiling",
    )
    types = {t["type"] for t in multi["sheet_types"]}
    assert "finish_plan" in types
    assert "schedule_sheet" in types

    empty = sheet_classifier.classify_sheet()
    assert empty["sheet_type"] == "unknown"
    assert empty["discipline"] == "unknown"
    assert empty["sheet_types"] == [{"type": "unknown", "confidence": 0.0}]


def test_route_sheets_for_trade():
    sheets = [
        {"sheet_no": "00", "title": "COVER", "text": "project manual"},
        {"sheet_no": "101", "title": "FIRST FLOOR PLAN", "text": "corridor office restroom door"},
        {"sheet_no": "106", "title": "PERMIT SET", "text": "tpo membrane roof drain overflow drain scupper parapet flashing cricket ridge valley"},
    ]
    top = sheet_classifier.route_sheets_for_trade(sheets, "roofing", top_k=2)
    assert top[0]["sheet_no"] == "106"


def test_page_named_sheets_enriches_rows():
    out = {
        "sheets": [
            {"sheet": "set.pdf#1", "number": "A101", "title": "FIRST FLOOR PLAN"},
            {"sheet": "set.pdf#2", "number": "A102", "title": "ROOF PLAN"},
        ]
    }
    res = main._page_named_sheets(out, offset=0, limit=10, order="sheet_number")
    assert len(res["sheets"]) == 2
    assert res["sheets"][0]["sheet_type"] == "floor_plan"
    assert res["sheets"][1]["sheet_type"] == "roof_plan"
    assert "roofing" in res["sheets"][1]["trades"]
