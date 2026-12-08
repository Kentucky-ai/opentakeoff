"""Regression tests for the 2026-12-07 model, assistant, door-box, and schedule lookup fixes."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pdf_fixtures as fitz
import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


# ── 1. Plan model slug aliases & floor-model exclusion from generic PNG catalogue ─────────────────────────────
def test_plan_models_slug_aliases_and_floor_exclusion(monkeypatch):
    import kentucky_ai
    import plan_models

    tools = [
        {"slug": "kentucky-ai-window-detector", "name": "kentucky_ai_window_detector_predict", "added": True,
         "model": {"slug": "kentucky-ai-window-detector", "name": "Window & Storefront Detector"},
         "output": {"shape": "box", "classes": ["window", "storefront"]},
         "input_schema": {"properties": {"image": {"type": "string"}}}},
        {"slug": "kentucky-ai-floor-detector", "name": "kentucky_ai_floor_detector_predict", "added": True,
         "model": {"slug": "kentucky-ai-floor-detector", "name": "Floor & Room Detector"},
         "output": {"shape": "outline", "classes": ["room"]},
         "input_schema": {"properties": {"pdf_b64": {"type": "string"}}}},
        {"slug": "custom-plumbing-detector", "name": "custom_plumbing_detector_predict", "added": True,
         "model": {"slug": "custom-plumbing-detector", "name": "Plumbing Fixtures"},
         "output": {"shape": "box", "classes": ["fixture"]},
         "input_schema": {"properties": {"image": {"type": "string"}}}},
    ]
    plan_models.forget_status()
    monkeypatch.setattr(kentucky_ai, "call", lambda _feat, _m, _p, **_kw: httpx.Response(200, json={"tools": tools}))
    monkeypatch.setattr(kentucky_ai, "signed_in_now", lambda: True)

    # Window model is discovered under its kentucky-ai-* slug alias and resolves slug() to it.
    row = plan_models._catalogue_row(kentucky_ai, "windows")
    assert row is not None
    assert plan_models.slug("windows") == "kentucky-ai-window-detector"

    # Floor model (built-in / PDF-only) is NEVER exposed in catalogue_models() as a generic raster-PNG model.
    extra = plan_models.catalogue_models(fresh=True)
    assert "kentucky-ai-floor-detector" not in extra
    assert "kentucky-ai-window-detector" not in extra
    assert "custom-plumbing-detector" in extra
    plan_models.forget_status()


# ── 2. Floor model HTTP 400/405 on POST /jobs falls back to POST /predict with pdf_b64 ────────────────────────
def test_floor_model_jobs_400_falls_back_to_predict(monkeypatch, tmp_path):
    import claude
    import floor_model

    pdf_file = tmp_path / "AC102.pdf"
    doc = fitz.open()
    doc.new_page(width=200, height=300).draw_rect(fitz.Rect(20, 30, 80, 90))
    doc.save(pdf_file)

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url)))
        if request.url.path.endswith("/jobs"):
            return httpx.Response(400, json={"detail": "Bad Request: /jobs not supported on gateway"})
        if request.url.path.endswith("/predict"):
            payload = json.loads(request.content.decode("utf-8"))
            assert "inputs" in payload
            assert "pdf_b64" in payload["inputs"]
            assert payload["inputs"]["frame"] == "visual_norm"
            assert payload["inputs"]["pt_per_ft"] == pytest.approx(9.0)
            return httpx.Response(200, json={
                "type": "FeatureCollection",
                "features": [{"type": "Feature",
                              "geometry": {"type": "Polygon", "coordinates": [[[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2], [0.1, 0.1]]]},
                              "properties": {"area_sf": 250.0, "label": "LOBBY 100"}}],
            })
        raise AssertionError(f"Unexpected URL {request.url}")

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(floor_model, "mode", lambda: "gateway")
    monkeypatch.setattr(floor_model, "FLOOR_SLUG", lambda: "kentucky-ai-floor-detector")
    monkeypatch.setattr(claude, "hosted_url", lambda: "https://floor.test")
    monkeypatch.setattr(claude, "hosted_token", lambda: "test-token")

    started = floor_model.start(pdf_file, page=0, ppf=9.0, transport=transport)
    job_id = started["id"]
    assert job_id.startswith("sh_sync_")
    st = floor_model.status(job_id, transport=transport)
    assert st["status"] == "done"
    assert len(st["rooms"]["features"]) == 1
    assert any("/jobs" in u for _, u in seen)
    assert any("/predict" in u for _, u in seen)


# ── 3. Door bounding boxes attached to scheduled doors + /Rotate 270 visual coordinates ──────────────────────
def test_door_rotation_and_box_attachment():
    import door_detect
    import main

    # /Rotate 270: (u, v) -> (v, 1 - u)
    assert door_detect.turn_point_norm([0.2, 0.7], 270) == [0.7, 0.8]
    assert door_detect.turn_box_norm([0.1, 0.2, 0.3, 0.6], 270) == [0.2, 0.7, 0.6, 0.9]

    # Scheduled door shape positioned at its text tag snaps onto the nearby door model box.
    shapes = [
        {"id": "s1", "sheet_id": "AC100.pdf#1", "measure_role": "count", "label": "D03", "verts_norm": [[0.482, 0.155]]},
        {"id": "s2", "sheet_id": "AC100.pdf#1", "measure_role": "count", "label": "D04", "verts_norm": [[0.90, 0.90]]},
    ]
    model_boxes = [
        [0.470, 0.140, 0.495, 0.165],
    ]
    matched = main._attach_door_boxes(shapes, "AC100.pdf#1", model_boxes)
    assert matched == 1
    assert shapes[0]["sweep"]["box_norm"] == [0.470, 0.140, 0.495, 0.165]
    assert shapes[0]["verts_norm"] == [[0.4825, 0.1525]]
    assert "sweep" not in shapes[1]


# ── 4. Assistant whole-job, refusal false-positive, and continuation nudges ───────────────────────────────────
def test_agent_core_whole_job_refusal_and_continue_detection():
    from agent_core import loop, registry

    # Multi-clause whole-job asks and continuations
    assert registry.whole_job_ask("do the floor takeoffs on AC102 and fill all rooms") is True
    assert registry.whole_job_ask("keep going why did you stop") is True
    assert registry.whole_job_ask("finish the rest of the rooms on AC102") is True

    # "why did you stop" must NEVER trigger a user refusal!
    assert registry.refuses("keep going why did you stop") is False
    assert registry.refuses("stop") is True
    assert registry.refuses("please stop running that") is True

    # Mid-sheet handoff text must trigger asks_to_continue()
    assert loop.asks_to_continue('Still to place on AC102: 100 Lobby, 102, 103. Say "continue" and I will trace them.') is True
    assert loop.asks_to_continue("The turn ran out before any new rooms were placed.") is True
    assert loop.asks_to_continue("Only partly done on AC102 — rooms 200-210 are still not traced.") is True


# ── 5. Schedule lookup excludes sheet_index ("TECHNOLOGY DRAWING INDEX") on generic schedule queries ──────────
def test_schedule_lookup_excludes_sheet_index():
    from project_record import answers

    t1 = {"id": "t1", "kind": "schedule", "facts": {"kind": "sheet_index", "title": "TECHNOLOGY DRAWING INDEX", "sheet": "T001A", "row_count": 30}}
    t2 = {"id": "t2", "kind": "schedule", "facts": {"kind": "door", "title": "DOOR SCHEDULE", "sheet": "A-652", "row_count": 48}}
    v = answers._View({"entities": {"t1": t1, "t2": t2}})
    got, _how = answers._schedules_for(v, "what is on the door schedule?")
    assert [s["facts"]["title"] for s in got] == ["DOOR SCHEDULE"]

    # Even when no door schedule exists, a drawing index is NOT returned for a door schedule ask
    only_index = answers._View({"entities": {"t1": t1}})
    got2, _ = answers._schedules_for(only_index, "what is on the door schedule?")
    assert got2 == []

    # Explicit sheet/drawing index ask still finds it
    idx_got, _ = answers._schedules_for(only_index, "show me the drawing index")
    assert [s["facts"]["title"] for s in idx_got] == ["TECHNOLOGY DRAWING INDEX"]


# ── 6. Existing-to-remain renovation door detection (E/EX prefix vs D prefix with frame details) ──────────────
def test_renovation_prefix_existing_to_remain_doors():
    import doors_windows_takeoff as dwt
    import wall_openings as wo

    def mk(mark, head="", jamb="", hw="A"):
        cells = {"DOOR #": mark, "DESCRIPTION DOOR WIDTH": "3'-0\"", "DESCRIPTION DOOR HEIGHT": "7'-0\"",
                 "DESCRIPTION MATERIAL DOOR": "HM", "DESCRIPTION MATERIAL FRAME": "HM", "HARDWARE SET": hw}
        if head:
            cells["FRAME DETAILS HEAD"] = head
        if jamb:
            cells["FRAME DETAILS JAMB"] = jamb
        return {"key": mark, "cells": {k: {"text": v} for k, v in cells.items()}}

    graph = {"tables": [{"sheet": "A-652", "kind": "reference", "title": {"text": "DOOR SCHEDULE"}, "rows": [
        mk("E100A", hw="A"),
        mk("E100B", hw="A"),
        mk("EX112A", hw="E"),
        mk("D100C", head="H-1", jamb="J-1", hw="F"),
        mk("D102", head="H-2", jamb="J-2", hw="C"),
    ]}]}
    rows, _ = wo.schedule_rows(graph, "door")
    g = dwt.group_doors(rows)
    assert sorted(g["existing"]) == ["E100A", "E100B", "EX112A"]
    assert sorted(m for grp in g["groups"] for m in grp["marks"]) == ["D100C", "D102"]
    assert g["_existing_rows"]["E100A"]["hw_set"] == "A"
    assert g["_existing_rows"]["E100A"]["size"] == "3'-0\" x 7'-0\""
