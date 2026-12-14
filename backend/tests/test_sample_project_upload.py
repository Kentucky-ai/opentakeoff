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


def test_a_chunked_upload_says_how_many_pages_it_added(client, monkeypatch):
    """plans_uploaded is one event per batch with the real page count (friction fix 2026-12: it always said 1 page): the
    last part's answer carries pages_added, and the manifest keeps the count so the canvas need not count again."""
    import pdf_fixtures as fitz     # the app's PDF stand-in: only the PDF boundary imports PyMuPDF
    from modules.estimator_guide import pipeline
    doc = fitz.open()
    for i in range(3):
        doc.new_page(width=200, height=300).insert_text((20, 40), f"FICTIONAL SHEET A-10{i}")
    data = doc.tobytes()
    doc.close()
    monkeypatch.setattr(pipeline, "_pdf_page_count", lambda fp, sha: 3 if fp.name == "set.pdf" else 0)
    r = client.post("/api/projects/fictional/upload-chunk", data={"upload_id": "u-pages", "name": "set.pdf", "index": "0", "total": "1"},
                    files={"chunk": ("chunk", data, "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert r.json()["done"] is True and r.json()["added"] == 1 and r.json()["pages_added"] == 3
    entry = next(s for s in store.get_project("fictional")["source_files"] if s["name"] == "set.pdf")
    assert entry["pages"] == 3


def test_a_page_count_that_fails_never_fails_the_upload(client, monkeypatch):
    from modules.estimator_guide import pipeline

    def broken(fp, sha):
        raise RuntimeError("cannot count")
    monkeypatch.setattr(pipeline, "_pdf_page_count", broken)
    r = client.post("/api/projects/fictional/upload-chunk", data={"upload_id": "u-broken", "name": "one.pdf", "index": "0", "total": "1"},
                    files={"chunk": ("chunk", real_pdf("one.pdf"), "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert r.json()["done"] is True and r.json()["added"] == 1
    entry = next(s for s in store.get_project("fictional")["source_files"] if s["name"] == "one.pdf")
    assert r.json().get("pages_added", 0) == (entry.get("pages") or 0)   # a count the upload already knew, else none



def test_a_slow_page_count_never_holds_the_upload_and_lands_on_the_manifest_later(client, monkeypatch):
    """The count runs out of process with a timeout of up to a minute per file: the upload's answer waits a short while at
    most (a count already known answers at once), and the count reaches the manifest when it finishes."""
    import threading
    import time
    from modules.estimator_guide import pipeline
    release = threading.Event()

    def slow(fp, sha):
        release.wait(10)
        return 4
    monkeypatch.setattr(pipeline, "_pdf_page_count", slow)
    monkeypatch.setattr(pipeline, "_PAGE_CACHE", {"sha-known": 7})
    entries = [{"name": "slow.pdf", "sha256": "sha-slow", "kind": "plan"}, {"name": "known.pdf", "sha256": "sha-known", "kind": "plan"},
               {"name": "had.pdf", "sha256": "sha-had", "kind": "plan", "pages": 2}]
    rec = store.get_project("fictional")
    rec["source_files"] = [dict(e) for e in entries]
    (store.PROJECTS_DIR / "fictional" / "project.json").write_text(json.dumps(rec))
    t0 = time.monotonic()
    assert main._count_new_pages("fictional", entries, wait_s=0.05) == 9      # the known ones only: the slow one is not waited for
    assert time.monotonic() - t0 < 5
    release.set()
    for _ in range(250):
        pages = {s["name"]: s.get("pages") for s in store.get_project("fictional")["source_files"]}
        if pages["slow.pdf"]:
            break
        time.sleep(0.02)
    assert pages == {"slow.pdf": 4, "known.pdf": 7, "had.pdf": 2}
