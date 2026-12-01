"""One key per page at the agent boundary (HVAC demo 2026-11-21 item 7): "file.pdf#1" and "file.pdf" are the same page."""
import agent_tools
import main


def _doc(monkeypatch, doc):
    monkeypatch.setattr(main, "_read_annotations", lambda pid: doc)


def test_a_hash_one_key_takes_the_spelling_that_holds_the_scale(monkeypatch):
    _doc(monkeypatch, {"sheets": [{"sheet_id": "080 H1.1 NEW WORK PLAN.PDF", "units_per_px": 0.0556}], "shapes": []})
    args = {"sheet_id": "080 H1.1 NEW WORK PLAN.PDF#1",
            "shapes": [{"sheet_id": "080 H1.1 NEW WORK PLAN.PDF#1", "verts_norm": [[0, 0], [1, 1]]}]}
    agent_tools._canvas_sheet_keys("p1", args)
    assert args["sheet_id"] == "080 H1.1 NEW WORK PLAN.PDF"
    assert args["shapes"][0]["sheet_id"] == "080 H1.1 NEW WORK PLAN.PDF"


def test_the_scaled_row_wins_over_another_spelling_and_other_pages_stay(monkeypatch):
    _doc(monkeypatch, {"sheets": [{"sheet_id": "a.pdf"}, {"sheet_id": "a.pdf#1", "units_per_px": 0.05}], "shapes": []})
    args = {"sheet_id": "a.pdf", "sheet_ids": ["a.pdf#1", "a.pdf#2"]}
    agent_tools._canvas_sheet_keys("p1", args)
    assert args["sheet_id"] == "a.pdf#1" and args["sheet_ids"] == ["a.pdf#1", "a.pdf#2"]


def test_a_page_the_canvas_does_not_know_takes_the_canvas_spelling(monkeypatch):
    _doc(monkeypatch, {"sheets": [], "shapes": []})
    args = {"sheet_id": "new.pdf#1", "sheet": "new.pdf#3"}
    agent_tools._canvas_sheet_keys("p1", args)
    assert args == {"sheet_id": "new.pdf", "sheet": "new.pdf#3"}
