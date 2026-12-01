"""Sheet titles shown from drawings.sheet_index are the project record's resolved titles (by title_basis, the
flooring trade's 1c5eddef), and a sheet whose title was not read says its number with "Add a title". A fictional set
whose title blocks print "Administration" on every sheet: the reader's sheet_index says "Administration" on every row
and stays that raw output; the Documents list and the plan search's sheet rows say the record's titles. The rules live
in plan_index._resolved_identities and sheet_names only."""
import copy

import pytest

import plan_index
import plan_search
import sheet_names
from project_record import api, storage

NOTE = "title not read (“Administration” is repeated in every title block)"
RESOLVED = {
    "set.pdf": {"number": "G-001", "title": "COVER SHEET", "basis": "printed", "title_basis": "drawing index",
                "label": "G-001 — COVER SHEET"},
    "set.pdf#2": {"number": "A-101", "title": "LEVEL 1 - FLOOR PLAN", "basis": "printed", "title_basis": "view title",
                  "label": "A-101 — LEVEL 1 - FLOOR PLAN"},
    "set.pdf#3": {"number": "A-501", "title": "", "title_note": NOTE, "basis": "printed", "title_basis": "",
                  "label": "A-501 — Administration"},
}
# the reader's own sheet_index rows: the repeated title-block string on every page
SHEET_INDEX = [{"page": 1, "sheet_no": "G-001", "title": "Administration"},
               {"page": 2, "sheet_no": "A-101", "title": "Administration"},
               {"page": 3, "sheet_no": "A-501", "title": "Administration"}]


@pytest.fixture
def record(tmp_path, monkeypatch):
    d = tmp_path / "p1"
    (d / "index").mkdir(parents=True)
    entities = {f"sheet:{k}": {"id": f"sheet:{k}", "kind": "sheet", "key": k, "label": v["label"],
                               "facts": {"number": v["number"], "title": "Administration", "resolved": v}}
                for k, v in RESOLVED.items()}
    storage._write(d, {"schema": storage.SCHEMA, "key": {"version": "fictional"}, "state": "ready",
                       "entities": entities, "links": {}, "conflicts": [], "unresolved": []})
    monkeypatch.setattr(api, "_dir", lambda pid, project_dir=None: project_dir or d)
    monkeypatch.setattr(sheet_names, "read", lambda pid: {})
    api._IDENTITIES.clear()
    return d


def _rows():
    raw = copy.deepcopy(SHEET_INDEX)
    key = lambda p: "set.pdf" if p == 1 else f"set.pdf#{p}"   # noqa: E731
    return raw, [{"sheet_id": key(r["page"]), "file": "set.pdf", "page": r["page"], "sheet_no": r["sheet_no"],
                  "title": r["title"]} for r in raw]


def _check(rows):
    by = {r["sheet_no"]: r for r in rows}
    assert by["G-001"]["title"] == "COVER SHEET"
    assert by["A-101"]["title"] == "LEVEL 1 - FLOOR PLAN"                     # flooring's title_basis rule
    assert by["A-501"]["title"] == "" and by["A-501"]["title_note"] == NOTE     # the number with "Add a title"
    assert by["A-501"]["sheet_label"] == "A-501"
    assert not [r for r in rows if r["title"] == "Administration" or "Administration" in r.get("sheet_label", "")]


def test_the_documents_list_says_the_records_titles(record):
    raw, rows = _rows()
    plan_index._resolved_identities("p1", rows)
    sheet_names.apply_to_rows("p1", rows)
    _check(rows)
    assert raw == SHEET_INDEX                                                    # sheet_index stays raw reader output


def test_the_plan_searchs_sheet_rows_say_the_same(record):
    raw, rows = _rows()
    plan_search.named_sheets("p1", rows)
    _check(rows)
    assert raw == SHEET_INDEX


def test_a_title_added_to_the_untitled_sheet_shows_in_search_too(record, monkeypatch):
    monkeypatch.setattr(sheet_names, "read", lambda pid: {"set.pdf#3": "Wall sections"})
    _, rows = _rows()
    plan_search.named_sheets("p1", rows)
    a501 = next(r for r in rows if r["sheet_id"] == "set.pdf#3")
    assert a501["sheet_no"] == "A-501" and a501["title"] == "Wall sections"


def test_no_title_rules_are_copied_into_the_search():
    import inspect
    src = inspect.getsource(plan_search.named_sheets)
    assert "title_basis" not in src.split('"""')[-1] and "name_rows" in src


def test_the_addenda_panel_says_the_records_titles_and_keeps_the_printed_numbers(record, monkeypatch):
    import addenda
    import main
    stored = [{"id": "add1", "files": ["add1.pdf"], "pages": [
        {"sheet_id": "set.pdf#2", "sheet_no": "A-101", "title": "Administration", "status": "linked",
         "candidates": [{"sheet_id": "set.pdf#3", "sheet_no": "A-501", "title": "Administration"}]}]}]
    raw = copy.deepcopy(stored)
    monkeypatch.setattr(addenda, "records", lambda rec: stored)
    monkeypatch.setattr(addenda, "owner_of", lambda rec: {})
    monkeypatch.setattr(addenda, "lineage", lambda rec: {})
    monkeypatch.setattr(addenda, "summarize", lambda pages: {})
    monkeypatch.setattr(addenda, "prior_pool", lambda *a: [{"sheet_id": "set.pdf", "sheet_no": "G-001", "title": "Administration"}])
    out = main._addenda_payload("p1", {"source_files": []})["addenda"][0]
    page = out["pages"][0]
    assert (page["sheet_no"], page["title"]) == ("A-101", "LEVEL 1 - FLOOR PLAN")
    assert (page["candidates"][0]["sheet_no"], page["candidates"][0]["title"]) == ("A-501", "")
    assert out["link_targets"][0]["title"] == "COVER SHEET"
    assert stored == raw                                                        # the stored addendum rows are untouched
