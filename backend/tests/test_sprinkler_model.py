"""Unit & API tests for the Fire Suppression model client + toggleable NFPA 13 coverage add-on."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import config
import main
import sprinkler_model as hosted
import store
from test_agent_shapes import ws  # noqa: F401 — pytest fixture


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


def test_start_sends_canonical_platform_hazard_class(tmp_path, monkeypatch):
    import httpx

    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["params"] = dict(req.url.params)
        return httpx.Response(202, json={"id": "job_sp_1", "status": "running", "deduplicated": False})

    monkeypatch.setattr(hosted, "mode", lambda: "gateway")
    monkeypatch.setattr(hosted.floor_model, "page_pdf", lambda src, pg: b"%PDF-1.4\n%%EOF")
    import claude
    monkeypatch.setattr(claude, "hosted_url", lambda: "https://platform.example/api/ka/v1/models")
    monkeypatch.setattr(claude, "hosted_token", lambda: "tok_test")
    monkeypatch.setattr(claude, "model_slug", lambda kind, default: default)

    out = hosted.start(
        tmp_path / "SP100.pdf",
        1,
        ft_per_in=8.0,
        transport=httpx.MockTransport(handler),
        include_coverage=True,
        hazard_class="ordinary_hazard",
    )
    assert out["id"] == "job_sp_1"
    assert seen["params"]["hazard_class"] == "ordinary"
    assert seen["params"]["include_coverage"] == "true"
    assert hosted.platform_hazard_class("light_hazard") == "light"
    assert hosted.platform_hazard_class("extra_hazard") == "extra"
    assert hosted.platform_hazard_class("esfr_ec_storage") == "esfr"


def test_rows_fallback_parses_platform_pixel_items_without_sprinklers_key():
    result = {
        "frame": {"px_per_pt": 1.0, "width_px": 2592.0, "height_px": 1728.0, "basis": "page"},
        "items": [
            {
                "label": "pendent",
                "confidence": 0.91,
                "box": [0.24 * 2592, 0.49 * 1728, 0.26 * 2592, 0.51 * 1728],
                "attrs": {"scope": "new", "head_type_group": "pendent", "schedule_mark": "A", "review": False},
            },
            {
                "label": 'sprinkler_pipe_1"',
                "confidence": 0.9,
                "box": [648.0, 864.0, 1944.0, 864.0],
                "line": [[648.0, 864.0], [1944.0, 864.0]],
                "length_ft": 30.0,
                "attrs": {"role": "branch", "size_in": 1.0, "review": False},
            },
        ],
    }
    built = hosted.rows(result)
    assert len(built["markers"]) == 1
    assert built["markers"][0]["condition_name"] == "Sprinkler heads — Pendent"
    assert built["markers"][0]["center_norm"] == [pytest.approx(0.25, abs=1e-4), pytest.approx(0.5, abs=1e-4)]
    assert len(built["runs"]) == 1
    assert built["runs"][0]["condition_name"] == 'Sprinkler pipe 1"'
    assert built["runs"][0]["points_norm"] == [[0.25, 0.5], [0.75, 0.5]]


def test_propose_places_suggested_heads_and_piping_and_allows_readd_after_delete(ws, monkeypatch):
    import pdf_fixtures as fitz
    import otp_users
    from conftest import TEST_ROSTER

    _, root = ws
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    monkeypatch.setattr(hosted, "configured", lambda: True)

    pid = "p1"
    sheet_id = "plan.pdf#16"
    source = root / pid / "source"
    source.mkdir(exist_ok=True)
    doc = fitz.open()
    for _ in range(16):
        doc.new_page(width=200, height=300).draw_rect(fitz.Rect(20, 30, 80, 90))
    doc.save(source / "plan.pdf")
    doc.close()

    job_result = {
        "id": "job_sp_propose",
        "status": "done",
        "model_version": "sprinklers-rfdetr-m-v4.2-1c",
        "page_pt": [2592.0, 1728.0],
        "pt_per_ft": 9.0,
        "sprinklers": [
            {"id": "H1", "center_norm": [0.25, 0.35], "conf": 0.92, "subtype": "sprinkler_pendent", "scope": "new"},
            {"id": "H2", "center_norm": [0.40, 0.35], "conf": 0.88, "subtype": "sprinkler_pendent", "scope": "new"},
        ],
        "items": [
            {
                "kind": "linear",
                "verts_norm": [[0.25, 0.35], [0.40, 0.35]],
                "length_ft": 18.0,
                "conf": 0.9,
                "attrs": {"size_label": '1-1/4"'},
            }
        ],
        "summary": {"head_count": 2, "new_head_count": 2, "demo_head_count": 0},
        "pipe_network": {"piping_drawn": True, "total_lf": 18.0},
    }
    monkeypatch.setattr(hosted, "start", lambda *a, **kw: {"id": "job_sp_propose", "status": "running"})
    monkeypatch.setattr(hosted, "status", lambda jid, transport=None: job_result)

    c = TestClient(main.app)
    r_start = c.post(f"/api/projects/{pid}/sprinkler-model/start", json={"sheet_id": sheet_id, "hazard_class": "ordinary_hazard"})
    assert r_start.status_code == 200, r_start.text
    st0 = c.get(f"/api/projects/{pid}/sprinkler-model", params={"sheet_id": sheet_id}).json()
    assert st0["state"] == "done" and st0["head_count"] == 2 and st0["pipe_lf"] == 18.0

    r1 = c.post(f"/api/projects/{pid}/sprinkler-model/propose", json={"sheet_id": sheet_id})
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["ok"] is True, d1
    assert d1["proposed_count"] == 3, d1
    assert d1["by_condition"]["Sprinkler heads — Pendent"] == 2
    assert d1["by_condition"]['Sprinkler pipe 1-1/4"'] == 1

    st1 = c.get(f"/api/projects/{pid}/sprinkler-model", params={"sheet_id": sheet_id}).json()
    assert st1["state"] == "done" and st1["added"] is True

    # Delete all shapes on the sheet: status flips added->False and re-proposing succeeds
    ann_now = main._read_annotations(pid)
    assert len(ann_now["shapes"]) == 3
    ann_now["shapes"] = []
    main._write_annotations(pid, ann_now, server_state=True)

    st2 = c.get(f"/api/projects/{pid}/sprinkler-model", params={"sheet_id": sheet_id}).json()
    assert st2["added"] is False

    r2 = c.post(f"/api/projects/{pid}/sprinkler-model/propose", json={"sheet_id": sheet_id})
    assert r2.status_code == 200, r2.text
    assert r2.json()["proposed_count"] == 3
