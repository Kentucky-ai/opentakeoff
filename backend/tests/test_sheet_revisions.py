"""CO-1 sheet revisions (no Claude, no network).

A re-uploaded plan whose basename collides with a PREEXISTING sheet is an
addendum re-issue: the de-collided file is linked as a revision of the chain it
collided with, and the response says whether estimator ink rides the superseded
paper ("sheet changed under your markups"). A collision WITHIN one request stays
the zip-subfolder sibling case — two different sheets sharing a basename.
"""
from pdf_fixtures import real_pdf
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "proj1").mkdir()
    (tmp_path / "proj1" / "project.json").write_text(json.dumps({"id": "proj1", "name": "P", "source_files": []}))
    return TestClient(main.app)


def _upload(client, *files):
    return client.post(
        "/api/projects/proj1/upload",
        files=[("files", (name, body, "application/pdf")) for name, body in files],
    )


def _entry(resp, name):
    return next(s for s in resp.json()["source_files"] if s["name"] == name)


def test_cross_upload_collision_links_a_revision(client, tmp_path):
    r1 = _upload(client, ("A101.pdf", real_pdf("original")))
    assert r1.status_code == 200 and r1.json()["added"] == 1
    assert r1.json()["revised"] == []          # a fresh sheet revises nothing

    r2 = _upload(client, ("A101.pdf", real_pdf("addendum-1")))
    j = r2.json()
    assert j["added"] == 1
    # the new entry is de-collided AND linked; the old tip knows its successor
    new = _entry(r2, "A101-2.pdf")
    assert new["revises"] == "A101.pdf" and new["rev"] == 2
    assert _entry(r2, "A101.pdf")["superseded_by"] == "A101-2.pdf"
    # both files exist on disk — bytes under a name never change
    assert (tmp_path / "proj1" / "source" / "A101.pdf").read_bytes() == real_pdf("original")
    assert (tmp_path / "proj1" / "source" / "A101-2.pdf").read_bytes() == real_pdf("addendum-1")
    # the response says so, and without ink the flag stays down
    assert j["revised"] == [{"name": "A101-2.pdf", "revises": "A101.pdf", "rev": 2, "marked": False}]


def test_same_batch_collision_stays_siblings(client):
    # two different sheets sharing a basename in ONE request (zip-subfolder case):
    # de-collided as before, and NOT presented as a revision
    r = _upload(client, ("A101.pdf", real_pdf("building-A")), ("A101.pdf", real_pdf("building-B")))
    j = r.json()
    assert j["added"] == 2 and j["revised"] == []
    assert "revises" not in _entry(r, "A101-2.pdf")
    assert "superseded_by" not in _entry(r, "A101.pdf")


def test_identical_bytes_stay_a_noop(client):
    _upload(client, ("A101.pdf", real_pdf("original")))
    r = _upload(client, ("A101.pdf", real_pdf("original")))
    j = r.json()
    assert j["added"] == 0 and j["revised"] == []
    assert len(j["source_files"]) == 1         # no phantom revision minted


def test_marked_when_ink_rides_the_superseded_sheet(client, tmp_path):
    _upload(client, ("A101.pdf", real_pdf("original")))
    ann_dir = tmp_path / "proj1" / "takeoff_canvas"
    ann_dir.mkdir(parents=True)
    (ann_dir / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "proj1", "rev": 1,
        "sheets": [], "conditions": [],
        # page-2 ink counts too: sheet_id is `name` for page 1, `name#page` beyond
        "shapes": [{"id": "s1", "sheet_id": "A101.pdf#2", "condition_id": "c1"}],
    }))
    r = _upload(client, ("A101.pdf", real_pdf("addendum-1")))
    assert r.json()["revised"] == [{"name": "A101-2.pdf", "revises": "A101.pdf", "rev": 2, "marked": True}]


def test_chain_walks_to_the_tip_and_ancestor_ink_still_flags(client, tmp_path):
    _upload(client, ("A101.pdf", real_pdf("original")))
    _upload(client, ("A101.pdf", real_pdf("addendum-1")))
    # ink on the ORIGINAL sheet only — two revisions later it must still flag
    ann_dir = tmp_path / "proj1" / "takeoff_canvas"
    ann_dir.mkdir(parents=True)
    (ann_dir / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "proj1", "rev": 1,
        "sheets": [], "conditions": [],
        "shapes": [{"id": "s1", "sheet_id": "A101.pdf", "condition_id": "c1"}],
    }))
    # re-uploading the ORIGINAL basename again revises the chain TIP, not the root
    r3 = _upload(client, ("A101.pdf", real_pdf("addendum-2")))
    assert r3.json()["revised"] == [{"name": "A101-3.pdf", "revises": "A101-2.pdf", "rev": 3, "marked": True}]
    assert _entry(r3, "A101-2.pdf")["superseded_by"] == "A101-3.pdf"


def test_chunked_upload_reports_revisions_too(client):
    _upload(client, ("A101.pdf", real_pdf("original")))
    r = client.post(
        "/api/projects/proj1/upload-chunk",
        data={"upload_id": "u1", "name": "A101.pdf", "index": "0", "total": "1"},
        files={"chunk": ("chunk", real_pdf("addendum-1"), "application/octet-stream")},
    )
    j = r.json()
    assert j["done"] is True
    assert j["revised"] == [{"name": "A101-2.pdf", "revises": "A101.pdf", "rev": 2, "marked": False}]


def test_canvas_sheets_carries_the_lineage(client):
    _upload(client, ("A101.pdf", real_pdf("original")))
    _upload(client, ("A101.pdf", real_pdf("addendum-1")))
    sheets = client.get("/api/projects/proj1/canvas/sheets").json()["sheets"]
    old = next(s for s in sheets if s["name"] == "A101.pdf")
    new = next(s for s in sheets if s["name"] == "A101-2.pdf")
    assert old["superseded_by"] == "A101-2.pdf"
    assert new["revises"] == "A101.pdf" and new["rev"] == 2
    # un-revised sheets stay additive-clean: no lineage keys at all
    assert "rev" not in old and "revises" not in old
