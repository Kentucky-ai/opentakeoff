"""A sheet whose title the Plan Indexer could not read: it publishes resolved.title "" with title_note "title not read
(...)" when the only candidate is a string every title block repeats (the agency or project name) or a generic label
("GENERAL NOTES", "DETAILS"). The app names the sheet by its number and offers "Add a title" (saved in the project's
own sheet names, editable); never "undefined", the dropped text, or a blank row.

With the flooring trade's fix beside it (a title the record corrected decides on its own title_basis)."""
import pytest

import plan_index
import sheet_names
from project_record import api

NOTE = "title not read (the title block repeats “FICTIONAL COUNTY FACILITIES” on every sheet)"
UNTITLED = {"number": "A-101", "title": "", "title_note": NOTE, "basis": "printed", "title_basis": "",
            "discipline": "architectural", "label": "A-101 — FICTIONAL COUNTY FACILITIES"}
CORRECTED = {"number": "A-102", "title": "LEVEL 2 - FLOOR PLAN", "basis": "printed", "title_basis": "view title",
             "discipline": "architectural", "label": "A-102 — LEVEL 2 - FLOOR PLAN"}


def _rows():
    return [{"sheet_id": "set.pdf#1", "page": 1, "sheet_no": "A-101", "title": "FICTIONAL COUNTY FACILITIES"},
            {"sheet_id": "set.pdf#2", "page": 2, "sheet_no": "A-102", "title": "FICTIONAL COUNTY FACILITIES"}]


@pytest.fixture
def ids(monkeypatch):
    monkeypatch.setattr(api, "sheet_identities", lambda pid, project_dir=None, **kw: {"set.pdf#1": UNTITLED, "set.pdf#2": CORRECTED})
    monkeypatch.setattr(sheet_names, "read", lambda pid: {})


def test_an_untitled_sheet_reads_its_number_and_never_the_dropped_text(ids):
    rows = _rows()
    plan_index._resolved_identities("p", rows)
    untitled, corrected = rows
    assert untitled["title"] == "" and untitled["title_note"] == NOTE
    assert untitled["title_read"] == "FICTIONAL COUNTY FACILITIES"           # kept, never shown as the title
    assert untitled["sheet_label"] == "A-101" and untitled["sheet_no"] == "A-101"
    assert "undefined" not in str(untitled) and "FACILITIES" not in untitled["sheet_label"]
    # flooring's fix beside it: the view title the record resolved names A-102, its printed number notwithstanding
    assert corrected["title"] == "LEVEL 2 - FLOOR PLAN" and corrected["title_read"] == "FICTIONAL COUNTY FACILITIES"
    assert "title_note" not in corrected


def test_a_title_added_by_hand_keeps_the_number_and_can_be_changed(ids, monkeypatch):
    names = {"set.pdf#1": "Lobby floor plan"}
    monkeypatch.setattr(sheet_names, "read", lambda pid: names)
    rows = _rows()
    plan_index._resolved_identities("p", rows)
    sheet_names.apply_to_rows("p", rows)
    assert rows[0]["sheet_no"] == "A-101" and rows[0]["title"] == "Lobby floor plan"
    assert rows[0]["sheet_label"] == "A-101 — Lobby floor plan" and rows[0]["title_added"] is True
    assert rows[0]["named_by_estimator"] is True
    names["set.pdf#1"] = "Lobby and vestibule plan"                          # edited
    rows = _rows()
    plan_index._resolved_identities("p", rows)
    sheet_names.apply_to_rows("p", rows)
    assert rows[0]["title"] == "Lobby and vestibule plan" and rows[0]["sheet_no"] == "A-101"
    # the identities the Assistant, proposals and exports read say the same
    out = sheet_names.apply_to_identities("p", {"set.pdf#1": UNTITLED})
    assert out["set.pdf#1"]["number"] == "A-101" and out["set.pdf#1"]["label"] == "A-101 — Lobby and vestibule plan"


def test_a_rename_of_a_titled_sheet_is_unchanged(ids, monkeypatch):
    monkeypatch.setattr(sheet_names, "read", lambda pid: {"set.pdf#2": "Second floor"})
    rows = _rows()
    plan_index._resolved_identities("p", rows)
    sheet_names.apply_to_rows("p", rows)
    assert rows[1]["title"] == "Second floor" and rows[1]["sheet_no"] == "" and "title_added" not in rows[1]


def test_the_records_identity_of_an_untitled_sheet_is_its_number(tmp_path, monkeypatch):
    record = {"entities": {"s1": {"kind": "sheet", "key": "set.pdf#1", "facts": {"resolved": UNTITLED}}}}
    monkeypatch.setattr(api.storage, "load", lambda d: record)
    monkeypatch.setattr(api, "_dir", lambda pid, project_dir=None: tmp_path)
    monkeypatch.setattr(sheet_names, "read", lambda pid: {})
    api._IDENTITIES.clear()
    got = api.sheet_identities("p")["set.pdf#1"]
    assert got["title"] == "" and got["label"] == "A-101" and got["title_note"] == NOTE


def test_a_numbered_sheet_with_no_title_read_by_the_app_takes_an_added_title_beside_its_number(monkeypatch):
    """Without the Plan Indexer's note (the app's own read found a number and no title) "Add a title" works the same."""
    monkeypatch.setattr(sheet_names, "read", lambda pid: {"set.pdf#3": "Roof plan"})
    rows = [{"sheet_id": "set.pdf#3", "page": 3, "sheet_no": "A-301", "title": ""}]
    sheet_names.apply_to_rows("p", rows)
    assert rows[0]["sheet_no"] == "A-301" and rows[0]["title"] == "Roof plan" and rows[0]["sheet_label"] == "A-301 — Roof plan"


# A renamed sheet keeps what the Documents tab showed before the name: the number and title the record resolved, not
# the reader's raw values and not the name. Read through the real record (sheet_identities) so the name is laid over
# the rows exactly as the app lays it.
def _record(tmp_path, monkeypatch, resolved, names):
    record = {"entities": {f"s{i}": {"kind": "sheet", "key": k, "facts": {"resolved": v}} for i, (k, v) in enumerate(resolved.items())}}
    monkeypatch.setattr(api.storage, "load", lambda d: record)
    monkeypatch.setattr(api, "_dir", lambda pid, project_dir=None: tmp_path)
    monkeypatch.setattr(sheet_names, "read", lambda pid: names)
    api._IDENTITIES.clear()


def _named_rows(rows):
    plan_index._resolved_identities("p", rows)
    sheet_names.apply_to_rows("p", rows)
    return rows


def test_a_renamed_sheet_keeps_the_number_the_drawing_index_gave_it(tmp_path, monkeypatch):
    ident = {"number": "A101", "title": "LEVEL 1 PLAN", "basis": "drawing index", "title_basis": "drawing index",
             "note": "number from the drawing index", "discipline": "architectural", "label": "A101 — LEVEL 1 PLAN"}
    _record(tmp_path, monkeypatch, {"set.pdf#3": ident}, {"set.pdf#3": "Penthouse"})
    row = _named_rows([{"sheet_id": "set.pdf#3", "page": 3, "sheet_no": "", "title": "set p.3"}])[0]
    assert row["sheet_no"] == "" and row["title"] == "Penthouse" and row["sheet_label"] == "Penthouse"
    assert row["sheet_no_before_name"] == "A101" and row["title_before_name"] == "LEVEL 1 PLAN"
    assert row["sheet_no_read"] == "" and row["title_read"] == "set p.3", "the read values stay what the reader read"
    assert row["identity"]["basis"] == "estimator" and "note" not in row["identity"], "the name is the person's"
    # the Assistant, proposals and exports still read the named identity
    assert api.sheet_identities("p")["set.pdf#3"]["title"] == "Penthouse"


def test_a_renamed_sheet_keeps_the_title_the_record_corrected(tmp_path, monkeypatch):
    ident = {"number": "R1.01", "title": "ROOF PLAN", "basis": "printed", "title_basis": "view title",
             "discipline": "architectural", "label": "R1.01 — ROOF PLAN"}
    _record(tmp_path, monkeypatch, {"set.pdf#9": ident}, {"set.pdf#9": "Penthouse"})
    row = _named_rows([{"sheet_id": "set.pdf#9", "page": 9, "sheet_no": "R1.01", "title": "FICTIONAL ARCHITECTS"}])[0]
    assert row["sheet_no_before_name"] == "R1.01" and row["title_before_name"] == "ROOF PLAN"
    assert row["title_read"] == "FICTIONAL ARCHITECTS", "title_read stays the raw read title"


def test_a_renamed_sheet_with_a_printed_title_keeps_the_readers_title(tmp_path, monkeypatch):
    ident = {"number": "A-102", "title": "X", "basis": "printed", "title_basis": "printed", "discipline": "architectural"}
    _record(tmp_path, monkeypatch, {"set.pdf#2": ident}, {"set.pdf#2": "Second floor"})
    row = _named_rows([{"sheet_id": "set.pdf#2", "page": 2, "sheet_no": "A-102", "title": "FLOOR PLAN"}])[0]
    assert row["title_before_name"] == "FLOOR PLAN" and row["sheet_no_before_name"] == "A-102"
