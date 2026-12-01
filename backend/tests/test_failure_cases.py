"""Sweep 19: a failing disk or a hostile name never loses work, and the person is told what happened."""
import errno
import json
import os

import pytest
from fastapi.testclient import TestClient

import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return TestClient(main.app, raise_server_exceptions=False)


def _project(client):
    return client.post("/api/projects", json={"name": "Fictional Failure Case"}).json()["id"]


@pytest.mark.parametrize("route", ["attachments", "canvas/source", "takeoff-plans"])
def test_a_name_no_file_can_have_is_not_found_not_a_crash(client, route):
    pid = _project(client)
    r = client.get(f"/api/projects/{pid}/{route}/{'a' * 5000}.pdf")
    assert r.status_code == 404


@pytest.mark.parametrize("code, status, kind", [
    (errno.ENOSPC, 507, "disk_full"),
    (errno.EROFS, 503, "workspace_read_only"),
    (errno.EACCES, 503, "workspace_no_permission"),
])
def test_a_save_on_a_failing_disk_keeps_the_old_work_and_says_why(client, monkeypatch, tmp_path, code, status, kind):
    pid = _project(client)
    url = f"/api/projects/{pid}/canvas/annotations"
    first = client.put(url, json={"shapes": [{"id": "s1", "type": "line", "points": [[0, 0], [10, 0]]}],
                                  "base_rev": client.get(url).json().get("rev", 0)})
    assert first.status_code == 200, first.text
    before = (tmp_path / pid / "takeoffs").rglob("*") if (tmp_path / pid / "takeoffs").exists() else []
    snapshot = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    real = os.fsync

    def failing(fd):
        raise OSError(code, os.strerror(code))
    monkeypatch.setattr(os, "fsync", failing)
    rev = client.get(url).json().get("rev", 0)
    r = client.put(url, json={"shapes": [], "base_rev": rev})
    monkeypatch.setattr(os, "fsync", real)
    assert r.status_code == status, r.text
    detail = r.json()["detail"]
    assert detail["code"] == kind and "untouched" in detail["message"]
    # nothing half-written: every file that existed is byte-identical, and no temp file is left behind
    after = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert after == snapshot
    again = client.get(url).json()
    assert [s["id"] for s in again["shapes"]] == ["s1"]


def test_an_import_killed_midway_leaves_nothing_behind_after_restart(client, tmp_path, monkeypatch):
    """The app dying (not an exception: no cleanup runs) in the middle of an archive import used to leave a project
    that looked like a finished, empty import. It is marked while importing; the next start removes it and says so."""
    import io
    import json as _json
    import zipfile

    from pdf_fixtures import Document

    import announcements
    import upload_limits
    monkeypatch.setattr(announcements, "_PATH", tmp_path / "announcements.json")
    pdfs = []
    for i in range(3):
        doc = Document()
        doc.new_page().insert_text((50, 50), f"Fictional sheet {i}")
        pdfs.append((f"A10{i}.pdf", doc.tobytes()))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("opentakeoff.project.json", _json.dumps({
            "schema": "opentakeoff.project_archive.v1", "project": {"name": "Fictional Kill Import"},
            "takeoff": {"shapes": []}, "plans": [{"name": n} for n, _ in pdfs]}))
        for n, b in pdfs:
            z.writestr("plans/" + n, b)

    class Killed(BaseException):   # what a power cut is to the code: nothing after it runs, not even `except`
        pass
    real, seen = upload_limits.extract_archive, []

    def dying(*a, **k):
        size = real(*a, **k)
        seen.append(1)
        if len(seen) == 2:
            raise Killed
        return size
    monkeypatch.setattr(upload_limits, "extract_archive", dying)
    # the half-made project is only removed by the route's own cleanup; a kill skips it
    monkeypatch.setattr(store, "delete_project", lambda pid: False)
    died = client.post("/api/projects/import-archive", files={"file": ("in.otk", buf.getvalue(), "application/zip")})
    assert len(seen) == 2 and died.status_code >= 500   # it stopped after the second plan, before the end
    monkeypatch.undo()
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(announcements, "_PATH", tmp_path / "announcements.json")
    left = store.list_projects()
    assert len(left) == 1 and left[0][store.IMPORTING]
    assert store.sweep_interrupted_imports() == ["Fictional Kill Import"]
    assert store.list_projects() == []
    announcements.add(title="t", body="b")   # the notice path is the same call the startup sweep makes


def test_a_finished_import_is_not_swept(client, tmp_path):
    import io
    import json as _json
    import zipfile

    from pdf_fixtures import Document
    doc = Document()
    doc.new_page()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("opentakeoff.project.json", _json.dumps({
            "schema": "opentakeoff.project_archive.v1", "project": {"name": "Fictional Whole Import"},
            "takeoff": {"shapes": []}, "plans": [{"name": "A100.pdf"}]}))
        z.writestr("plans/A100.pdf", doc.tobytes())
    r = client.post("/api/projects/import-archive", files={"file": ("in.otk", buf.getvalue(), "application/zip")})
    assert r.status_code == 200, r.text
    assert store.IMPORTING not in r.json()["project"]
    assert store.sweep_interrupted_imports() == []
    assert len(store.list_projects()) == 1


def test_a_missing_sheet_is_asked_about_once_not_once_per_shape(monkeypatch):
    """20,000 shapes on a sheet whose file is gone used to cost 20,000 disk reads on every save."""
    import canvas_metrics
    from agent_runtime import candidates
    calls = []

    def refuse(project_id, sheet, annotations):
        calls.append(sheet)
        raise main.HTTPException(409, "candidate source unavailable; refresh the source sheet")
    monkeypatch.setattr(candidates, "snapshot", refuse)
    doc = {"conditions": [{"id": "c1"}], "sheets": [{"sheet_id": "A1.pdf", "units_per_px": 0.05}],
           "shapes": [{"id": f"s{i}", "sheet_id": "A1.pdf", "condition_id": "c1", "measure_role": "floor_area",
                       "verts_norm": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]]} for i in range(500)]}
    canvas_metrics.recompute("p1", doc)
    assert calls == ["A1.pdf"]
    assert all(s["quantity_status"]["state"] == "unavailable" for s in doc["shapes"])


@pytest.mark.parametrize("sent", ["..\\..\\evil.pdf", "../../evil.pdf", "C:\\Users\\x\\evil.pdf", "/etc/evil.pdf", "a" * 400 + ".pdf",
                                  "e\x00vil.pdf"])
def test_an_uploaded_name_is_a_plain_short_file_name(client, tmp_path, sent):
    from pdf_fixtures import Document
    pid = _project(client)
    doc = Document()
    doc.new_page().insert_text((50, 50), sent[:8])
    r = client.post(f"/api/projects/{pid}/upload", files={"files": (sent, doc.tobytes(), "application/pdf")})
    assert r.status_code == 200, r.text
    names = [p.name for p in (tmp_path / pid / "source").iterdir() if p.is_file()]
    assert len(names) == 1 and "\\" not in names[0] and "/" not in names[0] and "\x00" not in names[0] and len(names[0]) <= 200
    assert {p for p in tmp_path.rglob("*.pdf")} == {tmp_path / pid / "source" / names[0]}   # nothing outside the sources folder
    assert r.json()["source_files"][0]["name"] == names[0]


def test_a_planset_zip_cannot_write_outside_the_sources_folder(client, tmp_path):
    import io
    import zipfile

    from pdf_fixtures import Document
    pid = _project(client)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, member in enumerate(["../../zipslip.pdf", "/abs.pdf", "..\\..\\win.pdf", "ok/inner.pdf"]):
            doc = Document()
            doc.new_page().insert_text((50, 50), f"m{i}")
            z.writestr(member, doc.tobytes())
    r = client.post(f"/api/projects/{pid}/upload", files={"files": ("set.zip", buf.getvalue(), "application/zip")})
    assert r.status_code == 200, r.text
    stored = sorted(p.name for p in (tmp_path / pid / "source").iterdir() if p.is_file())
    assert stored == ["abs.pdf", "inner.pdf", "win.pdf", "zipslip.pdf"]
    assert {p.parent for p in tmp_path.rglob("*.pdf")} == {tmp_path / pid / "source"}


def test_a_platform_answer_that_is_not_json_is_a_retry_later_not_a_crash(monkeypatch):
    import httpx

    import kentucky_ai
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {"signed_in": True, "account": {}, "teams": None,
                        "features": {k: True for k in kentucky_ai.FEATURES}, "error": None})
    monkeypatch.setattr(kentucky_ai, "access_token", lambda: "fictional-token")
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(200, content=b"<html>proxy page</html>"))
    reply = kentucky_ai.call("hosted_models", "POST", "/v1/chat/completions", json_body={})
    with pytest.raises(kentucky_ai.PaidServiceError) as raised:
        reply.json()
    assert isinstance(raised.value, ValueError)   # callers that already guard ValueError still do
    assert "fictional-token" not in str(raised.value)


def test_the_platform_failing_in_every_way_is_a_503_that_names_the_service(client, monkeypatch):
    import httpx

    import kentucky_ai
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {"signed_in": True, "account": {}, "teams": None,
                        "features": {k: True for k in kentucky_ai.FEATURES}, "error": None})
    monkeypatch.setattr(kentucky_ai, "access_token", lambda: "fictional-token")
    for failure in [httpx.ReadTimeout("slow"), httpx.ConnectError("offline"), httpx.RemoteProtocolError("reset")]:
        def boom(*a, _failure=failure, **k):
            raise _failure
        monkeypatch.setattr(httpx, "request", boom)
        with pytest.raises(kentucky_ai.PaidServiceError, match="could not be reached"):
            kentucky_ai.call("hosted_models", "POST", "/v1/chat/completions", json_body={})


def test_a_clock_set_back_never_sinks_the_project_the_person_is_working_on(client, monkeypatch):
    """Two projects; the computer's clock jumps back a day; the one edited now must still head the list."""
    import datetime as _dt
    a = _project(client)
    b = client.post("/api/projects", json={"name": "Fictional Other"}).json()["id"]
    real = _dt.datetime

    class Back(real):
        @classmethod
        def now(cls, tz=None):
            return real.now(tz) - _dt.timedelta(days=1)
    monkeypatch.setattr(store, "datetime", Back)
    monkeypatch.setattr(store, "_LAST_STAMP", None)
    store.update_project(a, gc="Fictional GC")   # edited last, while the clock reads a day ago
    listed = [p["id"] for p in store.list_projects()]
    assert listed[0] == a and set(listed) == {a, b}
    stamps = [store.get_project(a)["updated_at"], store.get_project(a)["updated_at"]]
    store.update_project(a, gc="Fictional GC 2")
    assert store.get_project(a)["updated_at"] > stamps[0]   # and it keeps moving forward, never back


def test_start_removes_the_staging_an_upload_killed_midway_left_behind(client, tmp_path):
    pid = _project(client)
    dead = tmp_path / pid / "source" / ".chunks" / "stage-deadbeef" / "0123456789ab"
    dead.mkdir(parents=True)
    (dead / "A101.pdf").write_bytes(b"%PDF-converted but never committed")
    resumable = tmp_path / pid / "source" / ".chunks" / "my-upload-id"   # a chunked upload waiting for its next part
    resumable.mkdir()
    (resumable / "0.part").write_bytes(b"part")
    assert main._sweep_dead_upload_stages() == 1
    assert not dead.exists() and (resumable / "0.part").exists()


@pytest.mark.parametrize("body", ['{"a": 1e999}', '{"a": NaN}', "[" * 3000 + "]" * 3000, '{"a":' * 2000 + "1" + "}" * 2000])
def test_a_malformed_body_is_a_422_that_names_the_field_not_a_500(client, body):
    """FastAPI echoed the bad value into its 422: infinity could not be encoded and deep nesting overflowed the stack."""
    pid = _project(client)
    r = client.post(f"/api/projects/{pid}/status", content=body.encode("latin1"), headers={"content-type": "application/json"})
    assert r.status_code == 422, r.text[:200]
    detail = r.json()["detail"]
    assert detail and all(set(e) == {"type", "loc", "msg"} for e in detail)
    assert len(r.content) < 2000   # never the value back


def test_a_body_that_is_not_text_is_a_client_error(client):
    pid = _project(client)
    r = client.post(f"/api/projects/{pid}/status", content=b"\xff\xfe\x00", headers={"content-type": "application/json"})
    assert r.status_code in (400, 422)


def test_a_body_nested_thousands_deep_is_refused_cleanly_on_a_route_that_walks_it(client):
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import WorksheetModel
    pid = _project(client)
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="Fictional"))
    r = client.post(f"/api/projects/{pid}/general", content=('{"a":' * 2000 + "1" + "}" * 2000).encode(),
                    headers={"content-type": "application/json"})
    assert r.status_code in (200, 422), r.text[:200]   # never a 500 / a stack overflow


def test_a_workspace_that_cannot_be_written_does_not_flood_the_log_with_tracebacks(monkeypatch, caplog):
    """Read-only or full workspace: the durable job loop failed every second per lane, each time with a full traceback."""
    import asyncio
    import logging

    import background_jobs
    polls = []

    def refused(owner, lane):
        polls.append(lane)
        raise PermissionError(13, "Permission denied", "/ws/.background_worker.lock")
    monkeypatch.setattr(background_jobs, "claim", refused)
    monkeypatch.setattr(background_jobs, "LANES", ("pdf",))
    waits, held = [], []
    real_wait_for = asyncio.wait_for

    async def fast(awaitable, timeout):   # record the back-off, do not actually wait
        waits.append(timeout)
        if len(waits) >= 8:
            held[0].set()
        return await real_wait_for(awaitable, 0.001)

    async def run():
        stop = asyncio.Event()
        held.append(stop)
        monkeypatch.setattr(asyncio, "wait_for", fast)
        with caplog.at_level(logging.INFO):
            await background_jobs.scheduler(stop)
    asyncio.run(run())
    tracebacks = [r for r in caplog.records if r.exc_info]
    assert len(tracebacks) == 1, "the same failure is shown in full once"
    assert waits[:6] == [2, 4, 8, 16, 32, 60]   # and asked less and less often


@pytest.mark.parametrize("said, status, kind", [
    ("unable to open database file", 503, "workspace_no_permission"),
    ("attempt to write a readonly database", 503, "workspace_read_only"),
    ("database or disk is full", 507, "disk_full"),
    ("database is locked", 503, "workspace_busy"),
])
def test_the_workspace_databases_name_a_disk_problem_too(client, monkeypatch, said, status, kind):
    import sqlite3

    import contacts

    def fail(*a, **k):
        raise sqlite3.OperationalError(said)
    monkeypatch.setattr(contacts, "directory", fail)
    r = client.get("/api/contacts")
    assert r.status_code == status and r.json()["detail"]["code"] == kind, r.text
