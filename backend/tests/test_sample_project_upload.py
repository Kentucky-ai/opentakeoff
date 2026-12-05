"""Plans uploaded while the sample project is open used to be listed in it and never read: the sample's index is the one
it ships with, so the new file's sheets never joined the set and the Assistant said the upload was not in it (field report
2026-12-05). The app now starts a project of their own (frontend api.uploadDocuments); a direct upload to the sample is
refused in words, and an upload to any other project is read with the rest of its set. Fictional files only."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import TEST_ROSTER
from pdf_fixtures import real_pdf


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    monkeypatch.setenv("OTP_MULTI_REPLICA", "0")
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr("otp_users.roster", lambda: dict(TEST_ROSTER))
    scheduled = []
    monkeypatch.setattr(main.plan_index, "schedule", lambda pid, *a, **k: scheduled.append(pid))
    for pid in ("demo-tour", "fictional"):
        d = store.PROJECTS_DIR / pid
        d.mkdir(parents=True)
        (d / "project.json").write_text(json.dumps({"id": pid, "name": pid, "source_files": []}))
    c = TestClient(main.app)
    c.scheduled = scheduled
    return c


def test_upload_to_the_sample_is_refused_in_words(client):
    r = client.post("/api/projects/demo-tour/upload", files={"files": ("plans.pdf", real_pdf(), "application/pdf")})
    assert r.status_code == 409 and "sample project keeps its own plan set" in r.json()["detail"]
    r = client.post("/api/projects/demo-tour/upload-chunk", data={"upload_id": "u1", "name": "plans.pdf", "index": "0",
                                                                  "total": "1"},
                    files={"chunk": ("chunk", real_pdf(), "application/octet-stream")})
    assert r.status_code == 409
    assert json.loads((store.PROJECTS_DIR / "demo-tour" / "project.json").read_text())["source_files"] == []
    assert client.scheduled == []


def test_a_second_plan_file_joins_an_ordinary_project(client):
    for name in ("first.pdf", "second.pdf"):
        r = client.post("/api/projects/fictional/upload", files={"files": (name, real_pdf(name), "application/pdf")})
        assert r.status_code == 200, r.text
    rec = store.get_project("fictional")
    import plan_index
    files = plan_index.plan_files(store.PROJECTS_DIR / "fictional", rec)
    assert sorted(f["name"] for f in files) == ["first.pdf", "second.pdf"]
    assert client.scheduled == ["fictional", "fictional"]
