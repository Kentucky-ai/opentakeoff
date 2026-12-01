"""Stamp-library endpoint tests (workspace-global reusable annotations).

GET/PUT /api/stamp-library — the condition-plays precedent: one JSON under the
workspace, sanitized at the boundary (library.py mirrors the frontend
sanitizeStampLibrary contract), a small byte cap, auth-gated. Placed stamps
are normal markups in a project's annotations and never touch this store.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import library
import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "STAMPS_FILE", tmp_path / "stamp_library.json")
    return TestClient(main.app)


def test_empty_library_reads_clean(client):
    r = client.get("/api/stamp-library")
    assert r.status_code == 200
    assert r.json() == {"stamps": [], "sets": []}


def test_put_round_trips_unchanged(client, tmp_path):
    lib = {
        "schema": "spline.stamp_library.v1",
        "stamps": [
            {"id": "stmp-direction", "name": "Plank / tile direction",
             "elements": [{"type": "arrow", "from": [-0.05, 0], "to": [0.05, 0],
                           "color": "#1f3fc7", "weight": 1.5}]},
            {"id": "stmp-origin", "name": "Pattern origin",
             "elements": [{"type": "bubble", "at": [0, 0], "r": 0.018,
                           "text": "PO", "color": "#0d9488"}]},
        ],
        "sets": [{"id": "set-flooring", "name": "Flooring shop drawings",
                  "stampIds": ["stmp-direction", "stmp-origin"]}],
    }
    r = client.put("/api/stamp-library", json=lib)
    assert r.status_code == 200
    expected = {**lib, "rev": 1}
    assert r.json() == expected                 # valid contents survive, revision is server-owned
    assert client.get("/api/stamp-library").json() == expected
    on_disk = json.loads((tmp_path / "stamp_library.json").read_text())
    assert on_disk == expected                  # atomic write landed
    assert "schema" in on_disk                  # unknown top-level fields pass through


def test_put_sanitizes_malformed_records(client):
    r = client.put("/api/stamp-library", json={
        "stamps": [
            {"id": "a", "name": "Good", "elements": [{"type": "text", "at": [0, 0]}, "junk", 7]},
            {"id": "a", "name": "Dup — dropped"},           # first-wins dedup
            {"id": "", "name": "No id"},                    # dropped
            {"id": "b", "name": "   "},                     # blank name — dropped
            "not an object",                                # dropped
            {"id": "c", "name": "No elements"},             # kept, elements coerced
        ],
        "sets": [
            {"id": "s1", "stampIds": ["a", "", 4, "c"]},    # ids filtered, name defaulted
            {"id": "s1", "name": "dup set"},                # dropped
            {"name": "no id"},                              # dropped
        ],
    })
    assert r.status_code == 200
    out = r.json()
    assert [s["id"] for s in out["stamps"]] == ["a", "c"]
    assert out["stamps"][0]["name"] == "Good"
    assert out["stamps"][0]["elements"] == [{"type": "text", "at": [0, 0]}]
    assert out["stamps"][1]["elements"] == []
    assert len(out["sets"]) == 1
    assert out["sets"][0]["stampIds"] == ["a", "c"]
    assert out["sets"][0]["name"] == ""
    # the sanitized record is what persisted — a re-read matches
    assert client.get("/api/stamp-library").json() == out


def test_put_rejects_oversize(client):
    fat = {"stamps": [], "sets": [], "pad": "x" * (1024 * 1024)}
    r = client.put("/api/stamp-library", json=fat)
    assert r.status_code == 413
    assert "too large" in r.json()["detail"]
    # nothing was written
    assert client.get("/api/stamp-library").json() == {"stamps": [], "sets": []}


def test_put_rejects_bad_payloads(client):
    r = client.put("/api/stamp-library", content=b"{nope",
                   headers={"Content-Type": "application/json"})
    assert r.status_code == 400
    assert client.put("/api/stamp-library", json=["not", "an", "object"]).status_code == 400
    assert client.put("/api/stamp-library", json="string").status_code == 400


@pytest.mark.anonymous
def test_requires_sign_in(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "STAMPS_FILE", tmp_path / "stamp_library.json")
    monkeypatch.setattr(config, "AUTH_TOKEN", "")
    anon = TestClient(main.app)
    assert anon.get("/api/stamp-library").status_code == 401
    assert anon.put("/api/stamp-library", json={"stamps": [], "sets": []}).status_code == 401
    assert not (tmp_path / "stamp_library.json").exists()
