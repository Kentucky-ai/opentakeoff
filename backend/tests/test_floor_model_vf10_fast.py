"""Verify Phase 2 vf10 fast path: skip legacy raster cleanup, forward live stage/progress, no-schedule keep-rooms."""
from __future__ import annotations

import asyncio
from unittest.mock import patch


def test_floor_model_rows_preserves_closed_by():
    import floor_model

    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2], [0.1, 0.1]]],
                },
                "properties": {"index": 0, "source": "room", "area_sf": 120.0, "closed_by": "env"},
            }
        ],
    }
    rows = floor_model.rows(fc)
    assert len(rows) == 1
    assert rows[0]["closed_by"] == "env"


def test_floor_model_start_points_assistant_to_floor_takeoff():
    import agent_tools

    desc = agent_tools.BY_NAME["floor_model_start"]["description"]
    assert "floor_takeoff" in desc


def test_floor_job_progress_forwards_stage_and_pct(monkeypatch):
    import floor_model_api
    import floor_model as hosted

    monkeypatch.setattr(floor_model_api, "annotations", lambda pid: {hosted.JOBS_KEY: {"sh_abc123": {"sheet_id": "A101::0", "created": 100.0}}})
    monkeypatch.setattr(hosted, "configured", lambda: True)
    monkeypatch.setattr(
        hosted,
        "status",
        lambda jid: {
            "id": jid,
            "status": "running",
            "stage": "r15_walls",
            "stage_label": "Tracing CAD walls & columns",
            "progress_pct": 62,
            "created": 100.0,
        },
    )
    out = floor_model_api.job_progress("proj1", "sh_abc123", user={"name": "tester"})
    assert out["status"] == "running"
    assert out["stage"] == "r15_walls"
    assert out["stage_label"] == "Tracing CAD walls & columns"
    assert out["progress_pct"] == 62


def test_vf10_finish_bypasses_legacy_raster_cleanup(monkeypatch):
    import main
    import floor_model

    called = {"cleanup": 0}

    async def _boom(*a, **k):
        called["cleanup"] += 1
        raise AssertionError("_floor_rows_cleanup must NOT run for vf10 CAD-snapped models")

    monkeypatch.setattr(main, "_floor_rows_cleanup", _boom)
    monkeypatch.setattr(main, "_drop_stray_faces", lambda rows, *a: rows)
    monkeypatch.setattr(main, "_floor_model_publish_as", lambda *a, **k: {"analysis_id": "a1", "rooms": []})

    async def _no_open(out, *a, **k):
        return out

    monkeypatch.setattr(main, "_with_open_areas", _no_open)
    monkeypatch.setattr(main, "_read_annotations", lambda pid: {floor_model.JOBS_KEY: {"sh_1": {"sheet_id": "A1::0"}}})
    monkeypatch.setattr(main, "_write_annotations", lambda *a, **k: None)

    import floor_model_check
    monkeypatch.setattr(floor_model_check, "check", lambda *a, **k: None)

    fc = {
        "type": "FeatureCollection",
        "properties": {"model": "vf10-r15-f16-2026-12-06", "total_sf": 120.0},
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2], [0.1, 0.1]]],
                },
                "properties": {"index": 0, "source": "room", "area_sf": 120.0, "closed_by": "walls"},
            }
        ],
    }
    res = asyncio.run(
        main._floor_model_finish("p1", "sh_1", {"sheet_id": "A1::0", "before": {}}, {"rooms": fc, "model": "vf10-r15-f16-2026-12-06"}, "owner1")
    )
    assert called["cleanup"] == 0
    assert res["status"] == "done"
    assert res["model"] == "vf10-r15-f16-2026-12-06"
