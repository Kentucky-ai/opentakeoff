"""One record of the names people give sheets (sheet_names.py): the canvas document's `sheet_names`. A name given on the
canvas shows in the Documents gallery's rows and the project record's identities, and one given from the gallery shows
on the canvas (sweep-04)."""
import json

import pytest
from fastapi.testclient import TestClient
from pdf_fixtures import real_pdf

import main
import sheet_names
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    c = TestClient(main.app)
    c.pid = c.post("/api/projects", json={"name": "Names"}).json()["id"]
    r = c.post(f"/api/projects/{c.pid}/upload", files={"files": ("A101.pdf", real_pdf("a"), "application/pdf")})
    assert r.status_code == 200, r.text
    c.tmp = tmp_path
    return c


def _put(c, **body):
    return c.put(f"/api/projects/{c.pid}/canvas/sheet-name", json=body)


def _ann(c):
    return c.get(f"/api/projects/{c.pid}/canvas/annotations").json()


def test_naming_a_sheet_is_written_to_the_canvas_document_and_clearing_removes_it(client):
    r = _put(client, sheet_id="A101.pdf", name="  A-101 First Floor  ")
    assert r.status_code == 200 and r.json()["name"] == "A-101 First Floor"
    assert _ann(client)["sheet_names"] == {"A101.pdf": "A-101 First Floor"}
    assert _ann(client)["rev"] == r.json()["rev"]
    assert _put(client, sheet_id="A101.pdf", name="").status_code == 200
    assert "sheet_names" not in _ann(client)


@pytest.mark.parametrize("body,status", [({"sheet_id": "nope.pdf", "name": "x"}, 404), ({"sheet_id": "", "name": "x"}, 400),
                                         ({"sheet_id": "A101.pdf", "name": "x" * 201}, 400)])
def test_bad_requests_change_nothing(client, body, status):
    assert _put(client, **body).status_code == status
    assert "sheet_names" not in _ann(client)


def test_a_name_given_on_the_canvas_shows_in_the_gallery_rows(client):
    doc = _ann(client)
    doc["sheet_names"] = {"A101.pdf": "Lobby plan"}        # what the canvas's autosave writes
    assert client.put(f"/api/projects/{client.pid}/canvas/annotations", json={**doc, "base_rev": doc["rev"]}).status_code == 200
    rows = [{"sheet_id": "A101.pdf", "sheet_no": "A-101", "title": "FIRST FLOOR PLAN"}, {"sheet_id": "A102.pdf", "sheet_no": "A-102", "title": "X"}]
    sheet_names.apply_to_rows(client.pid, rows)
    assert rows[0]["title"] == "Lobby plan" and rows[0]["sheet_no"] == "" and rows[0]["sheet_label"] == "Lobby plan"
    assert rows[0]["sheet_no_read"] == "A-101" and rows[0]["title_read"] == "FIRST FLOOR PLAN"
    assert rows[1]["title"] == "X" and "named_by_estimator" not in rows[1]          # an unnamed sheet is untouched
    assert rows[0]["sheet_no_before_name"] == "A-101" and rows[0]["title_before_name"] == "FIRST FLOOR PLAN"


def test_a_renamed_sheet_keeps_the_number_it_showed_before_the_name(client):
    doc = _ann(client)
    doc["sheet_names"] = {"A101.pdf": "Level 1"}
    assert client.put(f"/api/projects/{client.pid}/canvas/annotations", json={**doc, "base_rev": doc["rev"]}).status_code == 200
    # the reader missed the number and the drawing index gave it (plan_index._resolved_identities): sheet_no_read is ""
    rows = [{"sheet_id": "A101.pdf", "sheet_no": "A-101", "sheet_no_read": "", "title": "FIRST FLOOR PLAN"}]
    sheet_names.apply_to_rows(client.pid, rows)
    assert rows[0]["sheet_no"] == "" and rows[0]["sheet_no_before_name"] == "A-101"
    assert rows[0]["sheet_no_read"] == "", "the read value stays what the reader read"
    sheet_names.apply_to_rows(client.pid, rows)                    # applied again: the number is not lost
    assert rows[0]["sheet_no_before_name"] == "A-101"


def test_record_identities_take_the_name_without_touching_the_cached_ones(client):
    ids = {"A101.pdf": {"number": "A-101", "title": "FIRST FLOOR PLAN", "label": "A-101 — FIRST FLOOR PLAN", "basis": "printed"},
           "A101.pdf#2": {"number": "A-102", "title": "ROOF", "label": "A-102 — ROOF"}}
    _put(client, sheet_id="A101.pdf", name="Lobby plan")
    named = sheet_names.apply_to_identities(client.pid, ids)
    assert named["A101.pdf"]["label"] == "Lobby plan" and named["A101.pdf"]["number"] == "" and named["A101.pdf"]["basis"] == "estimator"
    assert named["A101.pdf#2"] == ids["A101.pdf#2"]
    assert ids["A101.pdf"]["label"].startswith("A-101")                                  # the cached identities stay as read
    assert sheet_names.name_of({"A101.pdf": "n"}, "A101.pdf#1") == "n"                    # page 1 is the file's own key


def test_a_page_edit_keeps_the_name_with_its_page(client):
    _put(client, sheet_id="A101.pdf", name="Lobby plan")
    r = client.post(f"/api/projects/{client.pid}/canvas/page-tools", json={"op": "rotate", "file": "A101.pdf", "pages": [1], "angle": 90})
    assert r.status_code == 200, r.text
    assert _ann(client)["sheet_names"] == {r.json()["new_file"]: "Lobby plan"}
