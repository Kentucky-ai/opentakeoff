"""P1-T5: supporting materials, settings and stamp saves cannot lose updates."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import config
import library
import main
import settings
import store


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(library, "STAMPS_FILE", tmp_path / "stamp_library.json")
    (store.PROJECTS_DIR / "p1").mkdir(parents=True)
    (store.PROJECTS_DIR / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    return TestClient(main.app)


def test_four_material_writers_keep_all_one_hundred_rows(ws):
    start = threading.Barrier(4)
    def add(worker):
        c = TestClient(main.app)
        start.wait(timeout=5)
        for i in range(25):
            r = c.post("/api/projects/p1/materials", json={"name": f"Item {worker}-{i}", "qty": i})
            assert r.status_code == 200, r.text
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(add, range(4)))
    materials = store.get_project("p1")["materials"]
    assert len(materials) == 100
    assert {m["name"] for m in materials} == {f"Item {w}-{i}" for w in range(4) for i in range(25)}


def test_material_patch_and_delete_preserve_unrelated_concurrent_updates(ws):
    ids = [ws.post("/api/projects/p1/materials", json={"name": f"Item {i}"}).json()["id"] for i in range(20)]
    start = threading.Barrier(4)
    def edit(worker):
        c = TestClient(main.app)
        start.wait(timeout=5)
        for i in range(worker, 20, 4):
            if i < 10:
                r = c.delete(f"/api/projects/p1/materials/{ids[i]}")
            else:
                r = c.patch(f"/api/projects/p1/materials/{ids[i]}", json={"qty": i})
            assert r.status_code == 200, r.text
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(edit, range(4)))
    materials = store.get_project("p1")["materials"]
    assert len(materials) == 10 and {m["id"] for m in materials} == set(ids[10:])
    assert {m["name"]: m["qty"] for m in materials} == {f"Item {i}": i for i in range(10, 20)}


def test_four_settings_writers_keep_all_one_hundred_productivity_keys(ws):
    start = threading.Barrier(4)
    def edit(worker):
        c = TestClient(main.app)
        start.wait(timeout=5)
        for i in range(25):
            r = c.post("/api/settings", json={"productivity_by_type": {f"Type {worker}-{i}": i + 1}})
            assert r.status_code == 200, r.text
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(edit, range(4)))
    assert settings.get_settings()["productivity_by_type"] == {f"type {w}-{i}": i + 1 for w in range(4) for i in range(25)}


def test_stamp_revision_contract_and_server_owned_counter(ws):
    path = "/api/stamp-library"
    first = ws.put(path, json={"stamps": [], "sets": [], "rev": 900})
    assert first.status_code == 200 and first.json()["rev"] == 1
    before = library.STAMPS_FILE.read_bytes()
    assert ws.put(path, json={"stamps": []}).status_code == 428
    assert ws.put(path, json={"stamps": [], "base_rev": 0}).status_code == 409
    assert library.STAMPS_FILE.read_bytes() == before
    saved = ws.put(path, json={"stamps": [], "base_rev": 1, "rev": 0})
    assert saved.status_code == 200 and saved.json()["rev"] == 2
    assert "base_rev" not in saved.json()
    assert ws.get(path).json()["rev"] == 2


def test_stamp_legacy_library_requires_a_revision_and_accepts_zero(ws):
    library.STAMPS_FILE.write_text(json.dumps({"stamps": [], "sets": []}))
    assert ws.get("/api/stamp-library").json()["rev"] == 0
    assert ws.put("/api/stamp-library", json={"stamps": []}).status_code == 428
    assert ws.put("/api/stamp-library", json={"stamps": [], "base_rev": 0}).json()["rev"] == 1


@pytest.mark.parametrize("bad", [True, "0", -1, 0.5])
def test_stamp_invalid_revision_is_not_written(ws, bad):
    assert ws.put("/api/stamp-library", json={"stamps": [], "base_rev": bad}).status_code == 400
    assert not library.STAMPS_FILE.exists()


def test_concurrent_stamp_replacements_have_one_winner(ws):
    ws.put("/api/stamp-library", json={"stamps": [], "sets": []}).raise_for_status()
    start = threading.Barrier(2)
    def save(i):
        c = TestClient(main.app)
        start.wait(timeout=5)
        return c.put("/api/stamp-library", json={"stamps": [{"id": f"s{i}", "name": f"Stamp {i}"}], "base_rev": 1})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, (0, 1)))
    assert sorted(r.status_code for r in results) == [200, 409]
    winner = next(i for i, r in enumerate(results) if r.status_code == 200)
    assert ws.get("/api/stamp-library").json()["stamps"][0]["id"] == f"s{winner}"
