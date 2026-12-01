"""P1-T1: concurrent estimate writers must keep every acknowledged edit."""
import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

import config
import jobs
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import Measure, ScopeItem, WorksheetModel, rfi_id
from project_lock import project_write_lock


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1"))
    return TestClient(main.app)


def test_threaded_edits_and_rfis_keep_every_record(ws):
    start = threading.Barrier(10)

    def write(worker):
        client = TestClient(main.app)
        start.wait(timeout=10)
        for i in range(50):
            if worker < 8:
                response = client.post("/api/projects/p1/edit", json={
                    "target": "addon_add", "id": f"ad-{worker}-{i}",
                    "fields": {"name": f"Allowance {worker}-{i}", "qty": 1, "unit": "ls"},
                })
            else:
                response = client.post("/api/projects/p1/rfi", json={"title": f"Clarification {worker}-{i}"})
            assert response.status_code == 200, response.text

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(write, range(10)))

    decisions = pipeline.load_decisions("p1")
    assert len(decisions) == 8 * 50 + 2 * 50
    assert sum(d["target"] == "addon_add" for d in decisions) == 400
    assert sum(d["target"] == "rfi_create" for d in decisions) == 100
    response = ws.get("/api/projects/p1/model")
    assert response.status_code == 200
    model = response.json()
    assert {a["id"] for a in model["addons"]} == {f"ad-{w}-{i}" for w in range(8) for i in range(50)}
    assert {r["id"] for r in model["rfis"]} == {rfi_id(f"Clarification {w}-{i}") for w in (8, 9) for i in range(50)}


def test_project_locks_are_reentrant_and_independent():
    lock = project_write_lock("p1")
    assert project_write_lock("p1") is lock
    assert project_write_lock("p2") is not lock
    with lock, project_write_lock("p1"):
        def other_project():
            with project_write_lock("p2"):
                return True
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(other_project).result(timeout=5)


def test_concurrent_manual_measures_keep_distinct_fields(ws):
    pipeline.save_model("p1", WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id="si-1", finish_tag="LVT-1", measure=Measure()),
    ]))
    start = threading.Barrier(2)

    def write(field, value):
        client = TestClient(main.app)
        start.wait(timeout=10)
        for _ in range(20):
            r = client.post("/api/projects/p1/scope-measure", json={"scope_item_id": "si-1", field: value})
            assert r.status_code == 200, r.text

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write, "area_sf", 120), pool.submit(write, "perimeter_lf", 44)]
        for future in futures:
            future.result(timeout=20)
    measure = pipeline.load_model("p1").scope_items[0].measure
    assert measure.area_sf == 120 and measure.perimeter_lf == 44


@pytest.mark.parametrize("job,stage", [
    ("parse", "extract"), ("ingest", "extract"),
    ("parse", "derive"), ("ingest", "derive"), ("reassess", "derive"),
])
def test_background_job_replays_edits_made_during_ai_work(ws, monkeypatch, job, stage):
    from modules.estimator_guide.engines import compliance
    started, resume = threading.Event(), threading.Event()

    def slow_ai(*args, **kwargs):
        started.set()
        assert resume.wait(timeout=10), "AI stub was not released"
        return {}

    monkeypatch.setattr(config, "RISK_ENGINE", False)
    monkeypatch.setattr(jobs.notify, "send", lambda *args: None)
    monkeypatch.setattr(compliance, "run_compliance", lambda model: model)
    monkeypatch.setattr(pipeline, "_extract_raw", lambda *args, **kwargs: {})
    monkeypatch.setattr(pipeline, "_source_pdfs", lambda *args, **kwargs: [
        {"name": "plan.pdf", "kind": "plan", "sha256": "synthetic"},
    ])
    if stage == "derive":
        monkeypatch.setattr(compliance, "run_compliance", slow_ai)
    else:
        monkeypatch.setattr(pipeline, "_extract_raw", slow_ai)
    if job == "reassess":
        run = lambda: jobs._run_reassess("p1")
    else:
        run = lambda: jobs._run("p1", False) if job == "parse" else jobs._run_ingest("p1", "synthetic")
    monkeypatch.setattr(jobs, "JOBS", {"p1": {"state": "running", "started": "test"}})

    with ThreadPoolExecutor(max_workers=2) as pool:
        result = pool.submit(run)
        try:
            assert started.wait(timeout=5)
            # The edit must complete BEFORE the AI stub is released: holding the
            # project lock across AI work would make this time out.
            def edit():
                return TestClient(main.app).post("/api/projects/p1/edit", json={
                    "target": "addon_add", "id": "ad-during-ai", "fields": {"name": "Site allowance"},
                })
            response = pool.submit(edit).result(timeout=5)
            assert response.status_code == 200, response.text
        finally:
            resume.set()
        result.result(timeout=10)
    assert jobs.JOBS["p1"]["state"] == "done", jobs.JOBS["p1"]
    assert [a.id for a in pipeline.load_model("p1").addons] == ["ad-during-ai"]
    assert [d["id"] for d in pipeline.load_decisions("p1")] == ["ad-during-ai"]


@pytest.mark.parametrize("path,body", [
    ("canvas/commit", {}),
    ("scope/merge", {"keep_id": "si-keep", "drop_ids": ["si-drop"]}),
])
def test_async_estimate_writes_wait_off_the_event_loop(ws, monkeypatch, path, body):
    pipeline.save_model("p1", WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id="si-keep", finish_tag="LVT-1"),
        ScopeItem(id="si-drop", finish_tag="LVT-2"),
    ]))
    held, release, waiting = threading.Event(), threading.Event(), threading.Event()
    lock = project_write_lock("p1")
    wait_threads = []

    class ObservedLock:
        def __enter__(self):
            wait_threads.append(threading.get_ident())
            waiting.set()
            lock.acquire()

        def __exit__(self, *args):
            lock.release()

    monkeypatch.setattr(main, "project_write_lock", lambda project_id: ObservedLock())

    def hold_lock():
        with lock:
            held.set()
            assert release.wait(timeout=10), "request blocked the event loop"

    async def exercise():
        loop_thread = threading.get_ident()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
            import users
            client.cookies.set("spline_session", users.make_token("Pat Manager"))
            write = asyncio.create_task(client.post(f"/api/projects/p1/{path}", json=body))
            try:
                assert await asyncio.to_thread(waiting.wait, 5)
                assert wait_threads[0] != loop_thread
                assert not write.done()
                health = await asyncio.wait_for(client.get("/api/health"), timeout=2)
                assert health.status_code == 200
            finally:
                release.set()
                response = await asyncio.wait_for(write, timeout=5)
            assert response.status_code == 200, response.text

    with ThreadPoolExecutor(max_workers=1) as pool:
        holder = pool.submit(hold_lock)
        try:
            assert held.wait(timeout=5)
            asyncio.run(exercise())
        finally:
            release.set()
        holder.result(timeout=5)
