"""Unit & API tests for the Fire Suppression model client + toggleable NFPA 13 coverage add-on."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import config
import main
import sprinkler_model as hosted
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    return TestClient(main.app)


def test_hazard_normalization_and_local_coverage_math():
    assert hosted.normalize_hazard_class("LH") == "light_hazard"
    assert hosted.normalize_hazard_class("OH2") == "ordinary_hazard"
    assert hosted.normalize_hazard_class("EH") == "extra_hazard"
    assert hosted.normalize_hazard_class("ESFR") == "esfr_ec_storage"

    # 1/8" = 1'-0" (9 pt/ft), 900x900 pt = 100x100 ft sheet
    # Head 0 at (10,10) ft, Head 1 at (14,10) ft (4 ft -> cold-soldering <6'),
    # Head 2 at (24,10) ft (10 ft from head 1 -> ok), Head 3 at (60,10) ft (36 ft -> over-spaced >15')
    heads_norm = [[0.10, 0.10], [0.14, 0.10], [0.24, 0.10], [0.60, 0.10]]
    qa = hosted.compute_local_coverage(heads_norm, (900.0, 900.0), pt_per_ft=9.0, hazard_class="LH")
    assert qa["hazard_class"] == "light_hazard"
    assert qa["limits"]["max_area_sf"] == 225.0
    assert qa["limits"]["max_spacing_ft"] == 15.0
    assert qa["head_count"] == 4
    assert qa["cold_soldering_lt_6ft"] == 1
    assert qa["over_spaced_count"] == 1
    assert len(qa["polygons"]) == 4
    assert qa["polygons"][0]["status"] == "cold_solder"
    assert qa["polygons"][3]["status"] == "over_spaced"
    assert len(qa["polygons"][0]["verts_norm"]) == 24


def test_rows_converts_heads_and_piping_to_candidates():
    result = {
        "sprinklers": [
            {"id": "H0001", "center_norm": [0.25, 0.35], "conf": 0.92, "subtype": "sprinkler_pendent", "scope": "new"},
            {"id": "H0002", "center_norm": [0.40, 0.35], "conf": 0.41, "subtype": "sprinkler_upright", "scope": "demo"},
        ],
        "items": [
            {
                "kind": "linear",
                "verts_norm": [[0.25, 0.35], [0.40, 0.35]],
                "length_ft": 12.5,
                "conf": 0.9,
                "attrs": {"size_label": '2"'},
            }
        ],
    }
    built = hosted.rows(result)
    assert len(built["markers"]) == 2
    assert built["markers"][0]["condition_name"] == "Sprinkler heads — Pendent"
    assert built["markers"][0]["review"] is False
    assert built["markers"][1]["condition_name"] == "Sprinkler heads — Upright (Demo)"
    assert built["markers"][1]["review"] is True
    assert len(built["runs"]) == 1
    assert built["runs"][0]["condition_name"] == 'Sprinkler pipe 2"'
    assert built["runs"][0]["length_model_ft"] == 12.5


def test_status_disabled_and_coverage_addon_endpoint(client, monkeypatch):
    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid})
    monkeypatch.setattr(hosted, "configured", lambda: False)

    r_st = client.get("/api/projects/p1/sprinkler-model", params={"sheet_id": "FP101.pdf#1"})
    assert r_st.status_code == 200
    assert r_st.json()["state"] == "disabled"

    r_cov = client.post(
        "/api/projects/p1/sprinkler-model/coverage",
        json={
            "sheet_id": "FP101.pdf#1",
            "hazard_class": "extra_hazard",
            "page_wh_pt": [900.0, 900.0],
            "pt_per_ft": 9.0,
            "heads_norm": [[0.2, 0.2], [0.3, 0.2], [0.23, 0.2]],
        },
    )
    assert r_cov.status_code == 200
    data = r_cov.json()
    assert data["ok"] is True
    assert data["source"] == "local"
    assert data["coverage_qa"]["hazard_class"] == "extra_hazard"
    assert data["coverage_qa"]["limits"]["max_area_sf"] == 100.0
    assert data["coverage_qa"]["cold_soldering_lt_6ft"] == 1
    assert len(data["coverage_qa"]["polygons"]) == 3
