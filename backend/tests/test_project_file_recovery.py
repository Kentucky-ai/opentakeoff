"""Pass 2 (crash and recovery): a damaged project.json never loses the project silently.

The file is replaced atomically, so a crash cannot truncate it; a disk fault, a cloud-sync conflict or a hand edit can. The
previous save (project.json.bak, a hard link made before each replace) restores it; with no usable previous save the
person gets a plain-words 409 and a notice, and nothing is deleted or rewritten."""
import errno
import json
import os

import pytest
from fastapi.testclient import TestClient

import announcements
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(announcements, "_PATH", tmp_path.parent / f"{tmp_path.name}-announcements.json")
    monkeypatch.setattr(store, "_TOLD", set())
    return TestClient(main.app, raise_server_exceptions=False)


def _make(client, name="Fictional Recovery Job"):
    return client.post("/api/projects", json={"name": name}).json()["id"]


def _notes():
    return [a["title"] for a in announcements.list_for("")]


def test_a_truncated_project_file_is_restored_from_the_previous_save(client, tmp_path):
    pid = _make(client)
    assert client.post(f"/api/projects/{pid}/bid-date", json={"bid_due_date": "2026-12-01"}).status_code == 200
    assert client.post(f"/api/projects/{pid}/bid-date", json={"bid_due_date": "2026-12-02"}).status_code == 200
    path = tmp_path / pid / "project.json"
    good = path.read_bytes()
    path.write_bytes(good[:60])                       # a torn file
    opened = client.get(f"/api/projects/{pid}")
    assert opened.status_code == 200, opened.text
    assert opened.json()["bid_due_date"] == "2026-12-01"          # the save before the last one: the last change is lost, said so
    assert json.loads(path.read_text())["bid_due_date"] == "2026-12-01"
    assert list(tmp_path.joinpath(pid).glob("project.json.damaged-*"))[0].read_bytes() == good[:60]
    assert "A project file was repaired" in _notes()
    assert [p["id"] for p in client.get("/api/projects").json()] == [pid]
    assert client.post(f"/api/projects/{pid}/bid-date", json={"bid_due_date": "2026-12-03"}).status_code == 200


def test_the_list_repairs_too_and_a_project_with_no_previous_save_is_named_not_dropped(client, tmp_path):
    ok, bad = _make(client, "Fictional Fine Job"), _make(client, "Fictional Broken Job")
    (tmp_path / bad / "project.json").write_text("{not json")
    (tmp_path / bad / "project.json.bak").unlink(missing_ok=True)
    assert [p["id"] for p in client.get("/api/projects").json()] == [ok]
    assert "A project file cannot be read" in _notes()
    body = (tmp_path.parent / f"{tmp_path.name}-announcements.json").read_text()
    assert bad in body and str(tmp_path / bad) in body
    opened = client.get(f"/api/projects/{bad}")
    assert opened.status_code == 409
    detail = opened.json()["detail"]
    assert detail["code"] == "project_unreadable" and "Nothing was changed or deleted" in detail["message"]
    assert (tmp_path / bad / "project.json").read_text() == "{not json"          # left exactly as found
    assert client.post(f"/api/projects/{bad}/bid-date", json={"bid_due_date": "2026-12-01"}).status_code == 409
    client.get("/api/projects")
    assert body.count("project-file-unreadable") == 1 or _notes().count("A project file cannot be read") == 1   # once, not per list


def test_a_project_record_that_is_not_an_object_is_damaged_too(client, tmp_path):
    pid = _make(client)
    client.post(f"/api/projects/{pid}/bid-date", json={"bid_due_date": "2026-12-01"})
    (tmp_path / pid / "project.json").write_text("[1, 2, 3]")
    assert client.get(f"/api/projects/{pid}").status_code == 200


def test_the_previous_save_costs_no_extra_disk_and_follows_every_save(client, tmp_path):
    pid = _make(client)
    path = tmp_path / pid / "project.json"
    first = path.read_bytes()
    client.post(f"/api/projects/{pid}/bid-date", json={"bid_due_date": "2026-12-01"})
    assert (tmp_path / pid / "project.json.bak").read_bytes() == first
    assert os.stat(tmp_path / pid / "project.json.bak").st_ino != os.stat(path).st_ino


def test_a_first_write_that_fails_leaves_no_empty_project_folder(client, tmp_path, monkeypatch):
    def full(fd):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    monkeypatch.setattr(os, "fsync", full)
    r = client.post("/api/projects", json={"name": "Fictional Full Disk Job"})
    monkeypatch.undo()
    assert r.status_code == 507
    assert [p.name for p in tmp_path.iterdir()] == []


def _annotations(client, pid, shape_ids):
    url = f"/api/projects/{pid}/canvas/annotations"
    rev = client.get(url).json().get("rev", 0)
    shapes = [{"id": i, "type": "line", "points": [[0, 0], [10, 0]]} for i in shape_ids]
    r = client.put(url, json={"shapes": shapes, "base_rev": rev})
    assert r.status_code == 200, r.text


def test_a_damaged_takeoff_file_is_restored_from_the_previous_save(client, tmp_path):
    """The takeoff (every measurement) is the work that matters most: a torn annotations.json answered 503 "restore the
    document" with no earlier copy anywhere to restore."""
    pid = _make(client)
    _annotations(client, pid, ["a"])
    _annotations(client, pid, ["a", "b"])
    path = tmp_path / pid / "takeoff_canvas" / "annotations.json"
    path.write_bytes(path.read_bytes()[:40])
    got = client.get(f"/api/projects/{pid}/canvas/annotations")
    assert got.status_code == 200, got.text
    assert [s["id"] for s in got.json()["shapes"]] == ["a"]              # the save before the last: said so in a notice
    assert "A project file was repaired" in _notes()
    assert list(path.parent.glob("annotations.json.damaged-*"))
    _annotations(client, pid, ["a", "b", "c"])                            # and the person can carry on


def test_a_damaged_takeoff_file_with_no_earlier_save_is_left_as_found_and_says_so(client, tmp_path):
    pid = _make(client)
    _annotations(client, pid, ["a"])
    path = tmp_path / pid / "takeoff_canvas" / "annotations.json"
    assert not (path.parent / "annotations.json.bak").exists()   # one save so far: nothing before it
    path.write_text("{broken")
    got = client.get(f"/api/projects/{pid}/canvas/annotations")
    assert got.status_code == 503 and "no earlier save" in got.json()["detail"]
    assert path.read_text() == "{broken"
    assert "A project file cannot be read" in _notes()


def test_damaged_company_settings_are_restored_not_silently_reset_to_defaults(client, tmp_path):
    """A zero-length or torn company_settings.json (the shape a power cut leaves) used to read as the defaults without a
    word, so the next bid was priced on a different margin and tax, and the next save wrote the defaults over it."""
    import config
    import settings
    config.WORKSPACE_DIR = tmp_path.parent / f"{tmp_path.name}-ws"
    config.WORKSPACE_DIR.mkdir()
    settings.update_settings(default_tax_rate_pct=7.25)
    settings.update_settings(default_labor_margin_pct=31)
    path = settings._path()
    path.write_bytes(path.read_bytes()[:25])
    got = settings.get_settings()
    assert got["default_tax_rate_pct"] == 7.25                      # restored from the save before the last one
    assert any("repaired" in note for note in _notes())
    assert list(path.parent.glob("company_settings.json.damaged-*"))


def test_settings_damaged_with_no_earlier_save_are_named_and_the_damaged_file_survives_the_next_save(client, tmp_path):
    import config
    import settings
    config.WORKSPACE_DIR = tmp_path.parent / f"{tmp_path.name}-ws2"
    config.WORKSPACE_DIR.mkdir()
    path = settings._path()
    path.write_text('{"default_tax_rate_pct": 7.25, "default_labor_marg')       # torn, and nothing before it
    assert settings.get_settings()["default_tax_rate_pct"] == settings.DEFAULTS["default_tax_rate_pct"]
    assert any("cannot be read" in note for note in _notes())
    settings.update_settings(default_labor_margin_pct=31)
    kept = list(path.parent.glob("company_settings.json.damaged-*"))
    assert kept and kept[0].read_text().startswith('{"default_tax_rate_pct": 7.25')   # the person can still recover the figures


def test_a_damaged_company_library_file_is_restored(client, tmp_path):
    import company_library
    import config
    config.WORKSPACE_DIR = tmp_path.parent / f"{tmp_path.name}-ws3"
    p = config.WORKSPACE_DIR / "library" / "templates.json"
    company_library._write_json(p, {"assemblies": [{"id": "a1"}]})
    company_library._write_json(p, {"assemblies": [{"id": "a1"}, {"id": "a2"}]})
    p.write_bytes(b"")
    assert company_library._read_json(p, {}) == {"assemblies": [{"id": "a1"}]}
    assert any("repaired" in note for note in _notes())


def test_a_damaged_teams_sync_state_keeps_the_edits_not_yet_sent(client, tmp_path):
    """A fresh state after damage dropped the edits waiting to go to teammates and re-read the team's history from number
    one. The save before it is restored instead (and the person told)."""
    import teams_sync
    state_dir = tmp_path.parent / f"{tmp_path.name}-teams" / "proj1"
    project = teams_sync.Project("proj1", state_dir, {})
    project.state["last_seq"] = 41
    project.state["pending"] = [{"op": "put", "id": "r1"}]
    project._save()
    project.state["last_seq"] = 42
    project._save()
    (state_dir / "state.json").write_bytes(b'{"last_seq": 4')
    again = teams_sync.Project("proj1", state_dir, {})
    assert again.state["last_seq"] == 41 and again.state["pending"] == [{"op": "put", "id": "r1"}]
    assert any("repaired" in note for note in _notes())


# ── follow-ups the coordinator asked for ─────────────────────────────────────────────────────────────────────────────

def _pipeline_project(client, name="Fictional Estimate Job"):
    return _make(client, name)


def test_a_damaged_estimate_and_decision_log_are_restored_from_the_previous_save(client, tmp_path):
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import WorksheetModel
    pid = _pipeline_project(client)
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="Fictional Estimate Job"), by="test")
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="Fictional Estimate Job"), by="test")
    model_file = pipeline.model_path(pid)
    model_file.write_bytes(model_file.read_bytes()[:50])
    assert pipeline.load_model(pid) is not None and pipeline.model_revision(pid)["rev"] == 1
    assert list(model_file.parent.glob("model.json.damaged-*"))
    pipeline.save_decisions(pid, [{"id": "d1", "ts": "2026-01-01T00:00:00Z"}])
    pipeline.save_decisions(pid, [{"id": "d1", "ts": "2026-01-01T00:00:00Z"}, {"id": "d2", "ts": "2026-01-02T00:00:00Z"}])
    path = pipeline.decisions_path(pid)
    path.write_text('[{"id": "d1", "ts": "20')
    assert [d["id"] for d in pipeline.load_decisions(pid)] == ["d1"]


def test_the_unreadable_projects_are_listed_with_their_names_and_the_file_can_be_shown(client, tmp_path, monkeypatch):
    ok, bad = _make(client, "Fictional Fine Job"), _make(client, "Fictional Broken Job")
    (tmp_path / bad / "project.json.bak").unlink(missing_ok=True)
    text = (tmp_path / bad / "project.json").read_text()
    (tmp_path / bad / "project.json").write_text(text[: len(text) // 2])          # torn after the name
    rows = client.get("/api/projects/unreadable").json()
    assert [r["id"] for r in rows] == [bad] and rows[0]["name"] == "Fictional Broken Job" and rows[0]["folder"].endswith(bad)
    assert [p["id"] for p in client.get("/api/projects").json()] == [ok]
    opened = []
    import subprocess
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: opened.append(cmd))
    monkeypatch.delenv("OTP_LOCAL", raising=False)
    assert client.post("/api/local/show-project-file", json={"project_id": bad}).status_code == 404
    monkeypatch.setenv("OTP_LOCAL", "1")
    shown = client.post("/api/local/show-project-file", json={"project_id": bad})
    assert shown.status_code == 200 and shown.json()["folder"].endswith(bad) and opened
    assert client.post("/api/local/show-project-file", json={"project_id": "../x"}).status_code in (403, 404)


def test_a_database_damaged_while_the_app_runs_is_set_aside_without_a_restart(client):
    import config
    import contacts
    import sqlite_guard
    sqlite_guard.forget()
    contacts.connection().close()                       # opened and checked once: it is sound
    path = contacts._path()
    path.write_bytes(b"x" * 8192)                       # damaged under the running app
    try:
        contacts.connection().execute("SELECT count(*) FROM companies")
    except Exception as error:  # noqa: BLE001
        assert sqlite_guard.handle(error) is True
    assert list(config.WORKSPACE_DIR.glob("contacts.sqlite3.damaged-*"))
    conn = contacts.connection()                        # the next use opens a fresh one
    assert conn.execute("SELECT count(*) FROM companies").fetchone()[0] == 0


def test_a_request_that_meets_a_damaged_database_sets_it_aside_and_says_so(client, monkeypatch):
    import contacts
    import sqlite3
    import sqlite_guard
    sqlite_guard.forget()
    contacts.connection().close()
    contacts._path().write_bytes(b"x" * 8192)
    r = client.get("/api/contacts")
    assert r.status_code in (200, 503), r.text
    if r.status_code == 503:
        assert r.json()["detail"]["code"] == "workspace_database_repaired"
    assert client.get("/api/contacts").status_code == 200
    assert "The contacts database was damaged" in _notes()


def test_the_durable_rename_flushes_the_new_bytes_before_the_rename(tmp_path, monkeypatch):
    import durable
    order = []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (order.append("fsync"), real_fsync(fd))[1])
    monkeypatch.setattr(os, "replace", lambda a, b: (order.append("replace"), real_replace(a, b))[1])
    (tmp_path / "a.tmp").write_text("new")
    durable.replace(tmp_path / "a.tmp", tmp_path / "a")
    assert order[0] == "fsync" and order[1] == "replace" and (tmp_path / "a").read_text() == "new"


def test_an_upload_orphan_older_than_an_hour_is_set_aside_never_deleted(client, tmp_path):
    import time
    pid = _make(client)
    source = tmp_path / pid / "source"
    (source / "kept.pdf").write_bytes(b"%PDF-1")
    store.update_project(pid, source_files=[{"name": "kept.pdf", "kind": "plan"}])
    (source / "orphan.pdf").write_bytes(b"%PDF-2")
    (source / "fresh.pdf").write_bytes(b"%PDF-3")
    (source / ".chunks").mkdir()
    (source / ".chunks" / "keep").write_bytes(b"x")
    old = time.time() - 7200
    for name in ("kept.pdf", "orphan.pdf"):
        os.utime(source / name, (old, old))
    moved = store.sweep_unreferenced_sources()
    assert moved == [(pid, "orphan.pdf")]
    assert (source / "_unreferenced" / "orphan.pdf").read_bytes() == b"%PDF-2"
    assert (source / "kept.pdf").exists() and (source / "fresh.pdf").exists() and (source / ".chunks" / "keep").exists()
    assert store.sweep_unreferenced_sources() == []
