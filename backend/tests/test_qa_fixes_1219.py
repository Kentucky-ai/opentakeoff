"""Regression tests for the 2026-12-19 desktop QA fixes:

1. _unit_finish_plans() pre-filters pages with the local page_texts cache so multi-sheet sets do not fire
   one remote served_reading.native_words() HTTP round-trip per page (~80 s on a 65-page set).
2. Upgraded demo-tour workspaces whose source PDF does not match the bundled sample index mark the ledger
   set as "error" instead of "ready", and jobs._run_index() breaks out if a pass makes zero progress.
3. Browser PUT /annotations saves preserve _hvac_model_jobs alongside _floor_model_jobs.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def test_unit_finish_plans_prefilters_with_local_page_texts(tmp_path, monkeypatch):
    import floor_model_check
    import main
    import plan_index
    import store
    from modules.estimator_guide import doc_locate

    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    main._UNIT_PLANS.clear()

    pid = "test-65p-proj"
    pdir = tmp_path / pid
    (pdir / "source").mkdir(parents=True)
    pdf = pdir / "source" / "plans.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")

    # Write a local 65-page page_texts cache where only pages 12 and 14 mention "FINISH"
    texts = ["MECHANICAL PLAN" for _ in range(65)]
    texts[11] = "ENLARGED UNIT A FINISH PLAN"
    texts[13] = "INTERIOR FINISH SCHEDULE"
    tcache = doc_locate._texts_cache(pdf)
    tcache.parent.mkdir(parents=True, exist_ok=True)
    tcache.write_text(json.dumps(texts))

    class _FakeDoc:
        def __len__(self):
            return 65

        def close(self):
            pass

    called_sheets: list[str] = []

    def _fake_native_words(_source_dir, sid):
        called_sheets.append(sid)
        return []

    monkeypatch.setattr(store, "get_project", lambda _pid: {"id": pid, "source_files": [{"name": "plans.pdf", "kind": "plan"}]})
    monkeypatch.setattr(plan_index, "plan_files", lambda _pdir, _rec: [{"name": "plans.pdf", "sha256": "a" * 64}])
    monkeypatch.setattr(floor_model_check, "native_words", _fake_native_words)
    with patch("pdfdoc.open_pdf", return_value=_FakeDoc()):
        plans = main._unit_finish_plans(pid)

    assert plans == []
    # Only the 2 pages whose local text contained "FINISH" should have been fetched, never all 65 pages
    assert called_sheets == ["plans.pdf#12", "plans.pdf#14"]
    main._UNIT_PLANS.clear()


def test_sample_job_mismatch_records_error_instead_of_ready(tmp_path, monkeypatch):
    import plan_indexer_client
    from modules import demo_tour

    pdir = tmp_path / "demo-tour"
    (pdir / "index").mkdir(parents=True)
    graph_path = pdir / "index" / "graph.json.gz"
    live = [{"name": "OLD-SAMPLE.pdf", "sha256": "1" * 64}]
    led = {"files": {}, "sets": {}}

    monkeypatch.setattr(demo_tour, "index_result", lambda: {"schema": plan_indexer_client.RESULT_SCHEMA, "drawings": {}})
    monkeypatch.setattr(plan_indexer_client, "store_result", lambda *a, **kw: {"graph": 1})
    monkeypatch.setattr(plan_indexer_client, "_pages_stored", lambda _pdir, _sha: False)

    out = plan_indexer_client._sample_job("demo-tour", pdir, live, led, "k1", graph_path, 1)
    assert out is None
    assert led["sets"]["k1"]["state"] == "error"


def test_run_index_breaks_when_stale_signature_repeats(tmp_path, monkeypatch):
    import jobs
    import plan_index
    import plan_indexer_client
    import store

    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "demo-tour").mkdir(parents=True)

    calls = 0

    def _fake_build(_pid):
        nonlocal calls
        calls += 1
        return {"state": "ready", "graph_key": "gk1"}

    monkeypatch.setattr(store, "get_project", lambda _pid: {"id": "demo-tour", "source_files": []})
    monkeypatch.setattr(plan_index, "build", _fake_build)
    monkeypatch.setattr(plan_index, "is_stale", lambda _pdir, _rec: True)
    monkeypatch.setattr(plan_index, "plan_files", lambda _pdir, _rec: [{"name": "old.pdf", "sha256": "2" * 64}])
    monkeypatch.setattr(plan_indexer_client, "status", lambda _pdir, _files: {"state": "ready"})

    jobs._run_index("demo-tour")
    # Must terminate cleanly once it detects zero progress instead of looping forever
    assert calls == 2


def test_write_annotations_preserves_hvac_jobs(tmp_path, monkeypatch):
    import hvac_model
    import main
    import store

    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    pid = "test-hvac-preserve"
    (tmp_path / pid / "takeoff_canvas").mkdir(parents=True)

    # Server stores an active HVAC job
    doc = {"sheets": [], "conditions": [], "shapes": [], hvac_model.JOBS_KEY: {"job_123": {"sheet_id": "M1.01", "created": 1.0}}}
    main._write_annotations(pid, doc, server_state=True)

    # Browser auto-save arrives without _hvac_model_jobs
    main._write_annotations(pid, {"sheets": [], "conditions": [], "shapes": []}, server_state=False)

    saved = main._read_annotations(pid)
    assert "job_123" in (saved.get(hvac_model.JOBS_KEY) or {})


def test_openai_compatible_max_output_tokens_supports_reasoning():
    from agent_runtime.openai_compatible_provider import OpenAICompatibleClient

    assert OpenAICompatibleClient.max_output_tokens >= 16384


def test_extract_sheet_vectors_filters_min_width_before_cap(tmp_path, monkeypatch):
    import sheet_image

    # 200 thin carpet-dot hatch segments (0.2pt) + 12 thick wall segments (0.8pt), with max_segs=50
    segs, flags, widths, layers, drawings = [], [], [], [], []
    for k in range(200):
        x = 0.1 + (k % 20) * 0.01
        y = 0.1 + (k // 20) * 0.01
        segs.extend((x, y, x + 0.002, y))
        flags.append(0)
        widths.append(0.2)
        layers.append(-1)
        drawings.append(0)
    for k in range(12):
        y = 0.2 + k * 0.05
        segs.extend((0.1, y, 0.9, y))
        flags.append(0)
        widths.append(0.8)
        layers.append(-1)
        drawings.append(1)

    pv = {
        "page": 1, "pages": 1, "W": 2592.0, "H": 1728.0, "rotation": 0,
        "image_frac": 0.0, "walked": False, "layer_names": [], "drawing_layer": None,
        "segs": segs, "flags": flags, "widths": widths, "seg_layers": layers, "seg_drawing": drawings,
    }
    monkeypatch.setattr(sheet_image, "_page_vectors", lambda *_a, **_k: pv)

    out_unfiltered = sheet_image.extract_sheet_vectors(tmp_path, "A601.pdf", crop=(0, 0, 1, 1), max_segs=50)
    assert out_unfiltered["truncated"] is True

    out_filtered = sheet_image.extract_sheet_vectors(tmp_path, "A601.pdf", crop=(0, 0, 1, 1), max_segs=50, min_width_pt=0.5)
    assert out_filtered["truncated"] is False
    assert out_filtered["seg_count"] == 12
    assert all(w >= 0.5 for w in out_filtered["widths"])


def test_door_takeoff_for_panel_scopes_to_one_sheet_doors_only(tmp_path, monkeypatch):
    import doors_windows_takeoff as dwt
    import main
    import plan_index
    import store

    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    pid = "test-door-panel-fast"
    (tmp_path / pid).mkdir(parents=True)
    monkeypatch.setattr(plan_index, "graph", lambda _pdir: {"tables": [{"title": "DOOR SCHEDULE"}]})
    monkeypatch.setattr(dwt, "located_swing_boxes", lambda *_a, **_k: {})

    calls: list[tuple] = []
    monkeypatch.setattr(main, "_cached_doors_windows_analysis", lambda *_a, **_k: None)

    def _fake_analysis(project_id, sheet_id="", one_sheet=False, doors_only=False):
        calls.append((project_id, sheet_id, one_sheet, doors_only))
        return {
            "doors": {"groups": [], "existing": [], "hands": {"of": {}}},
            "_located": {"doors": {}},
            "_existing_rows": {},
            "needs_you": [],
        }

    monkeypatch.setattr(main, "doors_windows_analysis", _fake_analysis)
    out = main._door_takeoff_for_panel(pid, ("plan.pdf", 3))
    assert out is not None
    assert calls == [(pid, "plan.pdf#4", True, True)]


def test_door_takeoff_for_panel_reuses_full_set_cache_when_present(tmp_path, monkeypatch):
    import doors_windows_takeoff as dwt
    import main
    import plan_index
    import store

    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    pid = "test-door-panel-cached"
    (tmp_path / pid).mkdir(parents=True)
    monkeypatch.setattr(plan_index, "graph", lambda _pdir: {"tables": [{"title": "DOOR SCHEDULE"}]})
    monkeypatch.setattr(dwt, "located_swing_boxes", lambda *_a, **_k: {})

    cached = {
        "doors": {"groups": [], "existing": ["D01"], "hands": {"of": {}}},
        "_located": {"doors": {"D01": ("plan.pdf#4", [[0.2, 0.3]])}},
        "_existing_rows": {},
        "needs_you": [],
    }
    monkeypatch.setattr(main, "_cached_doors_windows_analysis", lambda *_a, **_k: cached)
    monkeypatch.setattr(main, "doors_windows_analysis", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("should not recompute")))

    out = main._door_takeoff_for_panel(pid, ("plan.pdf", 3))
    assert out is not None
    assert out["existing"] == ["D01"]
    assert "D01" in out["located"]


def test_sheet_candidates_prefilters_with_local_page_texts(tmp_path, monkeypatch):
    import doors_windows_takeoff as dwt
    import plan_index
    import sheet_image
    from modules.estimator_guide import doc_locate

    pdir = tmp_path / "proj"
    (pdir / "source").mkdir(parents=True)
    pdf = pdir / "source" / "set.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")

    # 20 pages: only page 4 contains D01/D02, page 9 is empty (scanned, must NOT be skipped)
    texts = ["GENERAL NOTES AND DETAILS" for _ in range(20)]
    texts[3] = "2ND FLOOR PLAN D01 D02"
    texts[8] = ""
    tcache = doc_locate._texts_cache(pdf)
    tcache.parent.mkdir(parents=True, exist_ok=True)
    tcache.write_text(json.dumps(texts))

    class _FakeDoc:
        page_count = 20

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    probed: list[str] = []

    def _fake_find_tags(_source, key, marks, **_kw):
        probed.append(key)
        return {"marks": {m: [] for m in marks}}

    monkeypatch.setattr(plan_index, "plan_pdf_names", lambda _pdir: {"set.pdf"})
    monkeypatch.setattr(sheet_image, "find_tags", _fake_find_tags)
    with patch("pdfdoc.open_pdf", return_value=_FakeDoc()):
        dwt.sheet_candidates(pdir, {}, ["D01", "D02"], {}, [])

    assert probed == ["set.pdf#4", "set.pdf#9"]


def test_plan_views_ignores_key_plan_and_does_not_double_rotate():
    import pdfdoc
    import plan_views

    # 1. A sheet with ONLY a KEY PLAN and one PROPOSED PLAN must NOT clip the floor plan
    views = [
        {"title": "KEY PLAN", "kind": "plan", "scale": None, "schematic": False, "enlarged": False,
         "area": "KEY", "y": 0.18, "lo": 0.0, "hi": 1.0, "tx0": 0.10, "tx1": 0.14},
        {"title": "PROPOSED PLAN", "kind": "plan", "scale": 0.25, "schematic": False, "enlarged": False,
         "area": "PROPOSED", "y": 0.96, "lo": 0.0, "hi": 1.0, "tx0": 0.47, "tx1": 0.54},
    ]
    assert plan_views.main_plan_boxes(views) == []

    # 2. A sheet with a real competing drawing (PROPOSED PLAN + FINISH PLAN) still isolates the main plan
    multi = views + [
        {"title": "FINISH PLAN", "kind": "plan", "scale": 0.25, "schematic": False, "enlarged": False,
         "area": "FINISH", "y": 0.45, "lo": 0.0, "hi": 1.0, "tx0": 0.47, "tx1": 0.54},
    ]
    boxes = plan_views.main_plan_boxes(multi)
    assert len(boxes) == 1
    assert boxes[0]["title"] == "PROPOSED PLAN"
    assert boxes[0]["box"][3] >= 0.96

    # 3. On a 90-degree rotated page, local_views normalizes against visual page.rect (2592x1728),
    #    never double-multiplying page.rect by rotation_matrix (which previously squashed y=0.96 -> 0.64).
    class _RotPage:
        rotation = 90
        rect = pdfdoc.Rect(0, 0, 2592.0, 1728.0)
        # Rotation 90° CW from unrotated portrait (1728x2592) -> visual landscape (2592x1728):
        # visual_x = unrot_y, visual_y = 1728 - unrot_x (or equivalent affine matrix)
        rotation_matrix = pdfdoc.Matrix(0, 1, -1, 0, 2592.0, 0)

        def get_text(self, mode="words"):
            assert mode == "words"
            # Unrotated words that map via rotation_matrix (x'=2592-y, y'=x) to:
            # line 1: "PROPOSED PLAN" at visual x=0.47..0.52, y=0.960
            # line 2: "1/4\" = 1'-0\"" at visual x=0.47..0.52, y=0.972
            return [
                (1656.0, 1300.0, 1670.0, 1370.0, "PROPOSED", 0, 0, 0),
                (1656.0, 1250.0, 1670.0, 1295.0, "PLAN", 0, 0, 1),
                (1676.0, 1320.0, 1686.0, 1350.0, "1/4\"", 0, 1, 0),
                (1676.0, 1305.0, 1686.0, 1315.0, "=", 0, 1, 1),
                (1676.0, 1265.0, 1686.0, 1300.0, "1'-0\"", 0, 1, 2),
            ]

    class _FakeDoc:
        def __getitem__(self, _i):
            return _RotPage()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    with patch("pdfdoc.open_pdf", return_value=_FakeDoc()):
        got = plan_views.local_views("dummy.pdf", 0)
    assert len(got) == 1
    assert got[0]["title"] == "PROPOSED PLAN"
    assert got[0]["y"] > 0.90, f"expected y near bottom (>0.90), got {got[0]['y']}"
    assert 0.0 <= got[0]["tx0"] <= 1.0 and 0.0 <= got[0]["tx1"] <= 1.0
