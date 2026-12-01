"""Files-mode store and workspace writes survive failures and races (no network)."""
import json
import os
import threading

import pytest

import store
from collab import workspace
from project_lock import project_write_lock


# The file, then its directory. Windows has no directory handles to fsync (no os.O_DIRECTORY): file only.
SYNCS_PER_WRITE = 2 if hasattr(os, "O_DIRECTORY") else 1


@pytest.fixture
def projects(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return tmp_path


@pytest.mark.parametrize("write", [
    lambda path: workspace.write_bytes(path, b"new bytes"),
    lambda path: workspace.write_json(path, {"new": True}),
])
def test_a_failed_write_keeps_the_old_file_whole_and_leaves_no_temp(tmp_path, monkeypatch, write):
    # write_bytes used to write the destination in place: a failure mid-write truncated it
    path = tmp_path / "doc.json"
    path.write_bytes(b'{"old": true}')
    monkeypatch.setattr(os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("fictional disk failure")))
    with pytest.raises(OSError, match="fictional disk failure"):
        write(path)
    assert path.read_bytes() == b'{"old": true}'
    assert [p.name for p in tmp_path.iterdir()] == ["doc.json"]


def test_writes_reach_the_disk_before_the_rename(tmp_path, monkeypatch):
    synced, real = [], os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(fd), real(fd))[1])
    workspace.write_bytes(tmp_path / "plan.pdf", b"%PDF-fictional")
    assert (tmp_path / "plan.pdf").read_bytes() == b"%PDF-fictional"
    assert len(synced) == SYNCS_PER_WRITE   # the file, then its directory (the rename)


def test_project_record_writes_are_durable(projects, monkeypatch):
    rec = store.create_project("Fictional durable")
    synced, real = [], os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(fd), real(fd))[1])
    store.update_project(rec["id"], gc="Fictional GC")
    assert synced and store.get_project(rec["id"])["gc"] == "Fictional GC"


def test_takeoff_model_and_decision_writes_are_durable(projects, monkeypatch):
    import main
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import WorksheetModel
    rec = store.create_project("Fictional durable docs")
    synced, real = [], os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(fd), real(fd))[1])
    with main._ANN_LOCK:
        main._write_annotations(rec["id"], {"shapes": []})
    assert len(synced) == SYNCS_PER_WRITE   # the takeoff doc, then its folder
    pipeline.save_model(rec["id"], WorksheetModel(project_id=rec["id"], project_name="Fictional"))
    assert len(synced) >= 2 * SYNCS_PER_WRITE
    before = len(synced)
    pipeline._atomic_write_json(projects / rec["id"] / "decisions.json", [])
    assert len(synced) == before + SYNCS_PER_WRITE


def test_delete_waits_for_a_writer_and_a_later_write_cannot_resurrect_it(projects):
    rec = store.create_project("Fictional delete race")
    pid = rec["id"]
    writing, release, deleted = threading.Event(), threading.Event(), []
    def writer():
        with project_write_lock(pid):
            writing.set()
            release.wait(5)
            store.update_project(pid, gc="still here")
    thread = threading.Thread(target=writer)
    thread.start()
    writing.wait(5)
    deleter = threading.Thread(target=lambda: deleted.append(store.delete_project(pid)))
    deleter.start()
    deleter.join(0.2)
    assert deleter.is_alive() and (projects / pid).exists()   # waits for the in-flight writer
    release.set()
    thread.join(5)
    deleter.join(5)
    assert deleted == [True] and not (projects / pid).exists()
    assert store.update_project(pid, gc="late writer") is None
    with pytest.raises(FileNotFoundError):
        store._write(pid, {"id": pid})          # a racing write fails instead of re-creating it
    assert not (projects / pid).exists()


def test_reads_tolerate_a_project_deleted_mid_listing(projects, monkeypatch):
    kept = store.create_project("Fictional kept")
    gone = store.create_project("Fictional gone")
    real_read = type(projects).read_text
    def read_text(self, *args, **kwargs):
        if self.parent.name == gone["id"]:
            raise FileNotFoundError(str(self))   # deleted between the listing and the read
        return real_read(self, *args, **kwargs)
    monkeypatch.setattr(type(projects), "read_text", read_text)
    assert [r["id"] for r in store.list_projects()] == [kept["id"]]
    assert store.get_project(gone["id"]) is None


def test_trial_and_imported_bytes_reach_the_shared_object_store(tmp_path, monkeypatch):
    # Trial writes and .otk imports wrote only the local disk of one replica.
    import config
    import upload_limits
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    published = []
    monkeypatch.setattr(workspace, "enabled", lambda: True)
    monkeypatch.setattr(workspace, "write_bytes", lambda path, data, **kw: published.append((path.name, data)))
    target = tmp_path / "projects" / "p1" / "source" / "A101.pdf"
    upload_limits.write(target, b"%PDF-fictional trial")
    class Archive:
        def extract(self, info, path, before_write=None):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"%PDF-fictional import")
            return 21
    class Info:
        file_size = 21
    for plan in ("paid", "trial"):
        upload_limits.extract_archive(Archive(), Info(), tmp_path / "projects" / "p1" / "source" / f"{plan}.pdf")
    assert published == [("A101.pdf", b"%PDF-fictional trial"), ("paid.pdf", b"%PDF-fictional import"),
                         ("trial.pdf", b"%PDF-fictional import")]


def test_create_project_is_one_write_and_a_keyed_retry_returns_the_first(projects, monkeypatch):
    from fastapi.testclient import TestClient
    import main
    writes, real = [], store._write
    monkeypatch.setattr(store, "_write", lambda pid, rec, **kw: (writes.append(pid), real(pid, rec, **kw))[1])
    client = TestClient(main.app)
    body = {"name": "Fictional Clinic", "takeoff_mode": "quick"}
    first = client.post("/api/projects", json=body, headers={"Idempotency-Key": "fictional-retry-1"})
    assert first.status_code == 200, first.text
    # owner and takeoff mode land in the first write: no half-made project between writes
    assert len(writes) == 1 and first.json()["takeoff_mode"] == "quick" and first.json()["owner"]
    retry = client.post("/api/projects", json=body, headers={"Idempotency-Key": "fictional-retry-1"})
    assert retry.json()["id"] == first.json()["id"] and len(store.list_projects()) == 1
    other = client.post("/api/projects", json=body, headers={"Idempotency-Key": "fictional-retry-2"})
    assert other.json()["id"] != first.json()["id"] and len(store.list_projects()) == 2
    assert client.post("/api/projects", json=body).json()["id"] not in {first.json()["id"], other.json()["id"]}
    assert client.post("/api/projects", json=body, headers={"Idempotency-Key": "x"}).status_code == 400


def test_project_name_length_is_capped(projects):
    from fastapi.testclient import TestClient
    import main
    response = TestClient(main.app).post("/api/projects", json={"name": "N" * (main._MAX_PROJECT_NAME + 1)})
    assert response.status_code == 400
    assert store.list_projects() == []


def test_project_locks_are_shared_while_held_and_released_after():
    # one lock per project id ever named was kept for the life of the process
    import project_lock
    names = [f"fictional-lock-{i}" for i in range(500)]
    for name in names:
        with project_write_lock(name):
            pass
    assert not any(name in project_lock._LOCKS for name in names)
    held, other = threading.Event(), []
    release = threading.Event()
    def holder():
        with project_write_lock("fictional-held"):
            held.set()
            release.wait(5)
    thread = threading.Thread(target=holder)
    thread.start()
    held.wait(5)
    waiter = threading.Thread(target=lambda: other.append(project_write_lock("fictional-held").acquire(timeout=0.2)))
    waiter.start(); waiter.join()
    assert other == [False]          # the second caller got the SAME lock, still held
    release.set(); thread.join(5)
    assert "fictional-held" not in project_lock._LOCKS


def test_a_read_modify_write_writes_the_file_it_read(tmp_path, monkeypatch):
    """A background pass read one project's record, lost the CPU while the projects folder moved, and wrote that record
    over ANOTHER project of the same id (the tests point PROJECTS_DIR at a new folder per test, and nearly every test
    calls its project "p1"): the next test's uploads de-collided against files it never had ("ADD1-2.pdf"). The folder
    is resolved once per read-modify-write. This moves it between the read and the write."""
    import json
    import store
    old, new = tmp_path / "old", tmp_path / "new"
    for root, files in ((old, ["Bid Set.pdf", "ADD1.pdf"]), (new, [])):
        (root / "p1").mkdir(parents=True)
        (root / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple", "source_files": [{"name": n} for n in files]}))
    monkeypatch.setattr(store, "PROJECTS_DIR", old)

    def stamp_then_move(record):
        record["stamped"] = True
        monkeypatch.setattr(store, "PROJECTS_DIR", new)     # the next test starts here

    store.mutate_project("p1", stamp_then_move, touch=False)
    assert json.loads((new / "p1" / "project.json").read_text())["source_files"] == []          # untouched
    assert json.loads((old / "p1" / "project.json").read_text())["stamped"] is True            # written where it was read
    monkeypatch.setattr(store, "PROJECTS_DIR", old)
    real_get = store.get_project

    def get_then_move(project_id, **kw):
        record = real_get(project_id, **kw)
        monkeypatch.setattr(store, "PROJECTS_DIR", new)
        return record
    monkeypatch.setattr(store, "get_project", get_then_move)
    store.update_project("p1", touch=False, status="in_review")
    assert "status" not in json.loads((new / "p1" / "project.json").read_text())
    assert json.loads((old / "p1" / "project.json").read_text())["status"] == "in_review"


def test_deleting_a_project_while_its_index_renames_a_file_away_succeeds(tmp_path, monkeypatch):
    """The plan indexer writes index/state.json.tmp and renames it to state.json. A delete whose rmtree listed the temp file
    then found it gone raised FileNotFoundError and answered 500 (e2e/cloud-backup.mjs). A file that vanished is deleted."""
    import os
    import store
    proj = tmp_path / "p1"
    (proj / "index").mkdir(parents=True)
    (proj / "project.json").write_text("{}")
    (proj / "index" / "state.json.tmp").write_text("{}")
    real_unlink = os.unlink

    def renamed_first(name, *a, **k):
        if str(name).endswith("state.json.tmp"):
            real_unlink(name, *a, **k)            # the indexer's rename took it first ...
            raise FileNotFoundError(2, "No such file or directory", "state.json.tmp")   # ... so rmtree finds nothing
        return real_unlink(name, *a, **k)
    monkeypatch.setattr(os, "unlink", renamed_first)
    store._rmtree_settling(proj)
    assert not proj.exists()
