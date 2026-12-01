"""Real-set check 2026-11-21: asked for a sheet by its own id ("plans.pdf#22", the id the canvas and every citation
use), sheet_facts answered another sheet found by title words. Fictional record, made here."""
from project_record import answers


def _sheet(key, title, number=""):
    return {"id": f"sheet:{key}", "kind": "sheet", "key": key, "label": title,
            "facts": {"title": title, "sheet_number": number, "discipline": "structural", "plan_types": ["floor plan"]}}


def _note(sid, key, text):
    return {"id": f"note:{sid}:{key}", "kind": "note", "key": f"{sid}:{key}", "label": f"Note {key}", "sheet_ids": [sid],
            "facts": {"text": text, "key": key, "kind": "general"}}


RECORD = {"state": "ready", "links": {}, "entities": {e["id"]: e for e in (
    _note("plans.pdf#22", "2", "2. FICTIONAL: COORDINATE EDGE OF SLAB WITH THE WALLS."),
    _note("plans.pdf#22", "1", "1. FICTIONAL: CORE DIMENSIONS ARE CONSTANT."),
    _note("plans.pdf#22", "A", "A. FICTIONAL GENERAL NOTES"),
    _sheet("plans.pdf", "DRAWING INDEX", "G001"),
    _sheet("plans.pdf#12", "TYPICAL PLANS HEIGHTS - ELEVATION", "A200"),
    _sheet("plans.pdf#22", "GROUND LEVEL FOUNDATION PLAN"),
    _sheet("plans.pdf#23", "FIRST INTERMEDIATE LEVEL FRAMING PLAN"))}}


def test_a_sheet_asked_for_by_its_id_is_that_sheet(monkeypatch):
    monkeypatch.setattr(answers, "_record", lambda pid, d=None: RECORD)
    for q, want in (("plans.pdf#22", "plans.pdf#22"), ("plans#23", "plans.pdf#23"), ("PLANS.PDF#22", "plans.pdf#22"),
                    ("plans.pdf", "plans.pdf")):
        got = answers.sheet_facts("p", q)
        assert [s["sheet_id"] for s in got["sheets"]] == [want], (q, got["sheets"])
    # a phrase is never taken for an id: it searches as before
    sheets = [e for e in RECORD["entities"].values()]
    assert answers._exact_sheet("ground level foundation plan", sheets) is None
    assert answers._exact_sheet("plans.pdf#99", sheets) is None


def test_a_sheet_asked_for_by_id_gives_its_notes_verbatim(monkeypatch):
    """The count alone ("9 notes") made the Assistant say 8 of them were not captured; their text is in the record."""
    monkeypatch.setattr(answers, "_record", lambda pid, d=None: RECORD)
    got = answers.sheet_facts("p", "plans.pdf#22")["sheets"][0]
    assert [n["number"] for n in got["notes"]] == ["1", "2", "A"]
    assert got["notes"][1]["text"] == "2. FICTIONAL: COORDINATE EDGE OF SLAB WITH THE WALLS." and got["notes"][1]["quote_verbatim"]
    assert got["contents"]["notes"] == 3
