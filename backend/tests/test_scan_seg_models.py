from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main  # noqa: E402
import store  # noqa: E402


def test_scan_seg_manifest_and_model_route(monkeypatch):
    client = TestClient(main.app)
    r = client.get("/models/scan-seg/manifest.json")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["tileSize"] == 512
    assert data["channels"] == ["wall", "opening", "room"]
    assert len(data["files"]) == 1
    entry = data["files"][0]
    assert entry["url"] == "/models/scan-seg/model.onnx"
    assert entry["bytes"] > 10_000
    assert len(entry["sha256"]) == 64

    m = client.get("/models/scan-seg/model.onnx")
    assert m.status_code == 200
    assert len(m.content) == entry["bytes"]

    monkeypatch.setenv("OTP_SCAN_SEG", "off")
    off = client.get("/models/scan-seg/manifest.json")
    assert off.status_code == 404


def test_scan_seg_corrections_logged(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    p = store.create_project("Scan Seg Test")
    pid = p["id"]

    client = TestClient(main.app)
    res = client.post(
        f"/api/projects/{pid}/scan-seg/corrections",
        json={
            "action": "corrected",
            "sheet_id": "A1.01.pdf#1",
            "shape_id": "shp_1",
            "source": "model-proposed",
            "model": "scan_seg_unet_v1",
            "vertices_moved": 2,
            "proposed_verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4], [0.1, 0.4]],
            "corrected_verts_norm": [[0.1, 0.1], [0.42, 0.1], [0.42, 0.4], [0.1, 0.4]],
        },
    )
    assert res.status_code == 200
    assert res.json()["logged"] == 1

    listed = client.get(f"/api/projects/{pid}/scan-seg/corrections")
    assert listed.status_code == 200
    rows = listed.json()["corrections"]
    assert len(rows) == 1
    assert rows[0]["action"] == "corrected"
    assert rows[0]["vertices_moved"] == 2
    assert rows[0]["source"] == "model-proposed"
