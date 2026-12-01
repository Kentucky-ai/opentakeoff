"""A plan file uploaded by mistake (owner decision 2026-11-21, electrical trade check: there was no way to take one out).
Remove asks first with the takeoffs drawn on it, sets the file aside, and Undo puts it back where it was, with its
revision link and its takeoffs; takeoffs are never deleted with it."""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import main
import plan_index
import store


def _pdf(pages, mark=""):
    doc = fitz.open()
    for i in range(pages):
        doc.new_page(width=1224, height=792).insert_text((72, 72), f"FICTIONAL PLAN {mark} {i + 1}", fontsize=12)
    return doc.tobytes()


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(plan_index, "schedule", lambda pid: None)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional Annex", "status": "in_review",
                                                              "source_files": []}))
    return TestClient(main.app), tmp_path


def _upload(client, name, data):
    r = client.post("/api/projects/p1/upload", files=[("files", (name, data, "application/pdf"))])
    assert r.status_code == 200, r.text


def test_a_file_uploaded_by_mistake_is_removed_with_a_warning_and_comes_back_on_undo(c):
    client, tmp = c
    _upload(client, "E101.pdf", _pdf(2, "a"))
    _upload(client, "Wrong job.pdf", _pdf(3, "b"))
    _upload(client, "E102.pdf", _pdf(1, "c"))
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps({"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "rev": 1,
        "sheets": [], "conditions": [{"id": "c1", "finish_tag": "E-DUP"}], "markups": [],
        "shapes": [{"id": f"s{i}", "sheet_id": sid, "condition_id": "c1", "measure_role": "count", "verts_norm": [[0.1, 0.1]]}
                   for i, sid in enumerate(["Wrong job.pdf", "Wrong job.pdf#3", "E101.pdf#2"])]}))
    names = lambda: [f["name"] for f in store.get_project("p1")["source_files"]]
    assert names() == ["E101.pdf", "Wrong job.pdf", "E102.pdf"]

    check = client.get("/api/projects/p1/documents/Wrong job.pdf/removal")
    assert check.status_code == 200 and check.json()["takeoffs"] == 2      # the confirm names what is drawn on it
    r = client.delete("/api/projects/p1/documents/Wrong job.pdf")
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    assert names() == ["E101.pdf", "E102.pdf"] and not (tmp / "p1" / "source" / "Wrong job.pdf").exists()
    assert len(json.loads((d / "annotations.json").read_text())["shapes"]) == 3   # takeoffs are kept, never deleted

    r = client.post("/api/projects/p1/documents/restore", json={"token": token})
    assert r.status_code == 200, r.text
    assert names() == ["E101.pdf", "Wrong job.pdf", "E102.pdf"]                  # back in its place
    assert (tmp / "p1" / "source" / "Wrong job.pdf").read_bytes() == _pdf(3, "b")
    assert client.post("/api/projects/p1/documents/restore", json={"token": token}).status_code == 404
    assert client.delete("/api/projects/p1/documents/Nope.pdf").status_code == 404


def test_removing_a_revision_makes_the_sheet_it_revised_current_until_undo(c):
    client, _ = c
    _upload(client, "E101.pdf", _pdf(1, "v1"))
    _upload(client, "E101.pdf", _pdf(1, "v2"))     # the same name again: a revision of it
    files = store.get_project("p1")["source_files"]
    old, new = files[0]["name"], files[1]["name"]
    assert files[0].get("superseded_by") == new
    token = client.delete(f"/api/projects/p1/documents/{new}").json()["token"]
    assert "superseded_by" not in store.get_project("p1")["source_files"][0]
    client.post("/api/projects/p1/documents/restore", json={"token": token})
    assert store.get_project("p1")["source_files"][0].get("superseded_by") == new and old != new
