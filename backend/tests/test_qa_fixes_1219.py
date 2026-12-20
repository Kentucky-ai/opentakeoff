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
