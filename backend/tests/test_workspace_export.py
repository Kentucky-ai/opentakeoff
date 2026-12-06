"""Whole-workspace export (workspace_export.py, GET /api/workspace/export) and its import.

Seeded files-mode workspaces, a Postgres-mode one and a replica-mode one (Postgres + disposable
R2 bytes): exclusions, every file hash against the source, a consistent snapshot under concurrent
writes, access control, and the round trip through scripts/workspace_import.py.
"""
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
import users
import workspace_export
from test_db import database  # noqa: F401  (Postgres schema fixture)

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
PDF = b"%PDF-1.7\n" + bytes(range(256)) * 4096 + b"\n%%EOF\n"   # ~1 MiB, spans several stream chunks


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(root: Path, relative: str, data) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
    return path


KEPT = {
    "projects/p1/project.json": {"id": "p1", "name": "Maple Clinic", "owner": "Pat Manager"},
    "projects/p1/model.json": {"project_id": "p1", "rev": 3, "scope_items": [{"id": "s1"}]},
    "projects/p1/decisions.json": [{"target": "scope_item"}],
    "projects/p1/takeoff_canvas/annotations.json": {"project_id": "p1", "rev": 2, "shapes": []},
    "projects/p1/takeoff_canvas/revisions/0001.json": {"rev": 1},
    "projects/p1/source/A101 Floor Plan.pdf": PDF,
    "projects/p1/versions/v1/model.json": {"rev": 1},
    "projects/p1/bids/bid.json": {"total": 1200},
    "projects/p1/change_orders/co-1.json": {"id": "co-1"},
    "projects/p1/purchase_orders/po-1.json": {"id": "po-1"},
    "projects/p1/assistant_chats/c1.json": {"messages": [{"role": "user", "text": "count doors"}]},
    "projects/p1/index/sheets.json": {"sheets": ["A101"]},
    "projects/p2-archived/project.json": {"id": "p2-archived", "name": "Elm School"},
    "library/costbook.json": {"items": [{"id": "lvt", "unit_cost": 3.1}]},
    "library/conditions.json": {"conditions": []},
    "library/bidsheets/standard.json": {"rows": []},
    "library/templates/default.json": {"name": "Default"},
    "company_settings.json": {"company_name": "Fictional Floors"},
    "inbox/attachments/a1/spec.pdf": PDF[:4096],
    "feedback.jsonl": b'{"n": 1}\n{"n": 2}\n',
    "purchase_orders/counter.json": {"next": 7},
}
SECRET = b"sk-test-NOT-A-REAL-KEY-0000"
EXCLUDED = {
    "secrets/anthropic_key.enc": SECRET,
    "secrets/mailboxes/m1.enc": SECRET,
    "agent_tokens.json": {"tokens": [SECRET.decode()]},
    "revoked_sessions.json": {"jti": 1},
    "ai_calls.jsonl": b'{"cost": 1}\n',
    ".r2-cache/" + "0" * 64: b"cached",
    ".git/config": b"[core]",
    ".git/objects/ab/cdef": SECRET,
    "projects/p1/.build.lock": b"",
    "projects/p1/source/upload.pdf.tmp": b"partial",
    ".backup_status.json": {"last_ok": True},
    ".postgres-backup.dump": b"PGDMP",
    ".env": b"ANTHROPIC_API_KEY=" + SECRET,
    "sandbox.sqlite3": b"",
}


def _sqlite(path: Path, rows: int, *, keep_open=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("pragma journal_mode=wal")
    conn.execute("pragma wal_autocheckpoint=0")
    conn.execute("create table people (name text)")
    conn.executemany("insert into people values (?)", [(f"Person {i}",) for i in range(rows)])
    conn.commit()
    if keep_open:
        return conn
    conn.close()


@pytest.fixture
def ws(monkeypatch):
    root = Path(config.WORKSPACE_DIR)
    monkeypatch.setattr(store, "PROJECTS_DIR", root / "projects")
    for relative, data in {**KEPT, **EXCLUDED}.items():
        _write(root, relative, data)
    _write(root, "otp_users.json", [{"email": "pat@example.invalid", "name": "Pat Manager", "role": "precon_manager",
                                     "pw": "scrypt$c2FsdA==$aGFzaA==", "terms_version": "1"}])
    billing = sqlite3.connect(root / "billing.sqlite3")
    billing.execute("create table customers (stripe_id text)")
    billing.commit()
    billing.close()
    return root


def _download(client=None, **kw):
    response = (client or TestClient(main.app)).get("/api/workspace/export", **kw)
    return response


def _open(content: bytes):
    archive = zipfile.ZipFile(io.BytesIO(content))
    return archive, json.loads(archive.read("manifest.json"))


def _assert_hashes(archive, manifest):
    names = {n for n in archive.namelist() if n.startswith("workspace/")}
    assert names == {"workspace/" + f["path"] for f in manifest["files"]}
    for item in manifest["files"]:
        data = archive.read("workspace/" + item["path"])
        assert len(data) == item["bytes"] and _sha(data) == item["sha256"], item["path"]
    assert manifest["file_count"] == len(manifest["files"])
    assert manifest["byte_count"] == sum(f["bytes"] for f in manifest["files"])


def test_files_mode_export_keeps_everything_and_excludes_secrets(ws):
    contacts = _sqlite(ws / "contacts.sqlite3", 50)
    inbox = _sqlite(ws / "inbox" / "inbox.sqlite3", 3, keep_open=True)   # rows still only in the WAL
    try:
        response = _download()
    finally:
        inbox.close()
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"].startswith('attachment; filename="opentakeoff-workspace-')
    assert int(response.headers["x-otp-export-files"]) > len(KEPT)
    archive, manifest = _open(response.content)
    assert manifest["schema"] == "opentakeoff.workspace_export.v1"
    assert manifest["project_count"] == 2
    assert manifest["storage_mode"] == "files" and manifest["created"].endswith("Z")
    assert "app_commit" in manifest
    _assert_hashes(archive, manifest)
    exported = {f["path"]: f for f in manifest["files"]}
    # every kept file, byte for byte as it is in the workspace
    for relative in KEPT:
        assert exported[relative]["sha256"] == _sha((ws / relative).read_bytes()), relative
    # nothing secret, by path or by content
    for relative in EXCLUDED:
        assert relative not in exported
    assert "billing.sqlite3" not in exported
    for name in archive.namelist():
        assert SECRET not in archive.read(name), name
    excluded = {item["path"]: item["reason"] for item in manifest["excluded"]}
    for path in ("secrets/", ".r2-cache/", ".git/", "agent_tokens.json", "revoked_sessions.json", "billing.sqlite3",
                 "ai_calls.jsonl", ".env", "projects/p1/.build.lock", "projects/p1/source/upload.pdf.tmp"):
        assert path in excluded, path
    # seat password hashes removed, the seat itself kept
    seats = json.loads(archive.read("workspace/otp_users.json"))
    assert seats == [{"email": "pat@example.invalid", "name": "Pat Manager", "role": "precon_manager", "terms_version": "1"}]
    assert manifest["redacted"] == [{"path": "otp_users.json", "removed_fields": ["pw"], "reason": "password hash"}]
    # SQLite databases are whole, including rows still in the write-ahead log
    for relative, rows in (("contacts.sqlite3", 50), ("inbox/inbox.sqlite3", 3)):
        copy = ws.parent / ("check-" + relative.replace("/", "-"))
        copy.write_bytes(archive.read("workspace/" + relative))
        assert sqlite3.connect(copy).execute("select count(*) from people").fetchone()[0] == rows
        assert relative + "-wal" not in exported
    # the staging folder is gone and nothing in the workspace changed
    assert not (ws / workspace_export.STAGING_DIR).exists()
    assert json.loads((ws / "otp_users.json").read_text())[0]["pw"].startswith("scrypt$")
    assert contacts is None


def test_round_trip_import_reproduces_the_workspace(ws, tmp_path):
    response = _download()
    export = tmp_path / "export.zip"
    export.write_bytes(response.content)
    destination = tmp_path / "opened"
    result = subprocess.run([sys.executable, str(SCRIPTS / "workspace_import.py"), str(export), str(destination)],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    assert "set a new one for each seat" in result.stdout
    _, manifest = _open(response.content)
    for item in manifest["files"]:
        if item["path"] == "otp_users.json":
            continue
        assert (destination / item["path"]).read_bytes() == (ws / item["path"]).read_bytes(), item["path"]
    imported = sorted(p.relative_to(destination).as_posix() for p in destination.rglob("*") if p.is_file())
    assert imported == sorted([f["path"] for f in manifest["files"]] + [".workspace_import.json"])
    # seats come back with an unusable password: sign-in refuses cleanly until a new one is set
    seats = json.loads((destination / "otp_users.json").read_text())
    assert seats[0]["pw"].startswith("scrypt$")
    import otp_users
    assert otp_users.check_password("scrypt$c2FsdA==$aGFzaA==", seats[0]["pw"]) is False
    # the imported workspace exports again to the same files
    again = tmp_path / "again.zip"
    result = subprocess.run([sys.executable, str(SCRIPTS / "workspace_export.py"), "--out", str(again), "--workspace", str(destination)],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    with zipfile.ZipFile(again) as archive:
        second = json.loads(archive.read("manifest.json"))
    first = {f["path"]: f["sha256"] for f in manifest["files"]}
    assert {f["path"]: f["sha256"] for f in second["files"] if f["path"] not in (".workspace_import.json", "otp_users.json")} == \
        {k: v for k, v in first.items() if k != "otp_users.json"}


def test_snapshot_is_consistent_while_writes_continue(ws):
    """Files written after the snapshot (atomic replace, append) do not leak into the stream."""
    snapshot = workspace_export.take_snapshot()
    from collab.workspace import atomic_write
    atomic_write(ws / "projects/p1/model.json", json.dumps({"project_id": "p1", "rev": 99}).encode())
    with (ws / "feedback.jsonl").open("a") as log:
        log.write('{"n": 3}\n')
    (ws / "projects/p1/source/new-after.pdf").write_bytes(PDF)
    content = b"".join(workspace_export.stream(snapshot))
    archive, manifest = _open(content)
    _assert_hashes(archive, manifest)
    assert json.loads(archive.read("workspace/projects/p1/model.json"))["rev"] == 3
    assert archive.read("workspace/feedback.jsonl") == b'{"n": 1}\n{"n": 2}\n'
    assert "workspace/projects/p1/source/new-after.pdf" not in archive.namelist()
    assert not (ws / workspace_export.STAGING_DIR).exists()


def test_snapshot_waits_for_project_writers(ws):
    """The snapshot takes every project write lock: a writer holding one delays it."""
    import threading
    from project_lock import project_write_lock
    entered, done = threading.Event(), threading.Event()
    result = {}

    def export():
        entered.set()
        result["snapshot"] = workspace_export.take_snapshot()
        done.set()

    with project_write_lock("p1"):
        worker = threading.Thread(target=export)
        worker.start()
        entered.wait(5)
        assert not done.wait(0.5)
        (ws / "projects/p1/project.json").write_text(json.dumps({"id": "p1", "name": "Renamed under lock"}))
    worker.join(30)
    snapshot = result["snapshot"]
    archive, _ = _open(b"".join(workspace_export.stream(snapshot)))
    assert json.loads(archive.read("workspace/projects/p1/project.json"))["name"] == "Renamed under lock"


def test_one_export_at_a_time_and_cleanup_on_disconnect(ws):
    snapshot = workspace_export.take_snapshot()
    assert _download().status_code == 409
    pieces = workspace_export.stream(snapshot)
    next(pieces)
    pieces.close()   # the client went away mid-download
    assert not (ws / workspace_export.STAGING_DIR).exists()
    assert _download().status_code == 200
    # a stream dropped before its first piece (the client left during the snapshot) still lets go
    never_started = workspace_export.stream(workspace_export.take_snapshot())
    del never_started
    import gc
    gc.collect()
    assert not (ws / workspace_export.STAGING_DIR).exists()
    assert _download().status_code == 200


def test_abandoned_staging_from_a_dead_process_is_removed(ws):
    old = ws / workspace_export.STAGING_DIR / "deadbeef"
    old.mkdir(parents=True)
    (old / "leftover").write_bytes(b"x")
    os.utime(old, (0, 0))
    fresh = ws / workspace_export.STAGING_DIR / "cafebabe"   # another process streaming right now
    fresh.mkdir()
    workspace_export.take_snapshot().close()
    assert not old.exists() and fresh.exists()


@pytest.mark.parametrize("who,status", [("Pat Manager", 200), ("Olive Owner", 200), ("Sam Estimator", 403), ("Lee Lead", 403)])
def test_only_admins_and_the_owner_may_export(ws, who, status):
    client = TestClient(main.app)
    client.cookies.set("spline_session", users.make_token(who))
    assert _download(client).status_code == status


def test_agent_tokens_and_signed_out_callers_are_refused(ws, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    client = TestClient(main.app)
    client.cookies.clear()
    assert _download(client, headers={"X-Spline-Agent-Token": "test-agent-token"}).status_code == 403
    assert _download(client).status_code == 401


def test_import_rejects_tampering_traversal_and_non_empty_destinations(ws, tmp_path):
    good = _download().content
    _, manifest = _open(good)

    def rebuild(mutate):
        source = zipfile.ZipFile(io.BytesIO(good))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as target:
            for info in source.infolist():
                data = source.read(info.filename)
                name, data = mutate(info.filename, data)
                if name:
                    target.writestr(name, data)
        path = tmp_path / f"bad-{len(list(tmp_path.iterdir()))}.zip"
        path.write_bytes(out.getvalue())
        return path

    tampered = rebuild(lambda n, d: (n, d.replace(b"Maple Clinic", b"Mapl3 Clinic")))
    with pytest.raises(workspace_export.WorkspaceImportError, match="checksum"):
        workspace_export.import_export(tampered, tmp_path / "t1")
    assert not (tmp_path / "t1").exists()
    with pytest.raises(workspace_export.WorkspaceImportError, match="checksum"):
        workspace_export.verify_zip(tampered)
    extra = rebuild(lambda n, d: ("workspace/../escape.txt" if n == "README.txt" else n, d))
    with pytest.raises(workspace_export.WorkspaceImportError, match="unsafe path"):
        workspace_export.import_export(extra, tmp_path / "t2")
    dropped = rebuild(lambda n, d: (None if n == "workspace/company_settings.json" else n, d))
    with pytest.raises(workspace_export.WorkspaceImportError, match="missing"):
        workspace_export.import_export(dropped, tmp_path / "t3")
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "keep.txt").write_text("mine")
    export = tmp_path / "good.zip"
    export.write_bytes(good)
    with pytest.raises(workspace_export.WorkspaceImportError, match="not empty"):
        workspace_export.import_export(export, occupied)
    assert (occupied / "keep.txt").read_text() == "mine"
    assert not (tmp_path / "escape.txt").exists()
    assert manifest["file_count"] > 0


def test_large_files_stream_in_pieces_without_loading_whole(ws, monkeypatch):
    big = ws / "projects/p1/source/big.pdf"
    with big.open("wb") as out:
        for i in range(24):
            out.write(os.urandom(1 << 20))
    snapshot = workspace_export.take_snapshot()
    largest = 0
    total = 0
    sink = io.BytesIO()
    for piece in workspace_export.stream(snapshot):
        largest = max(largest, len(piece))
        total += len(piece)
        sink.write(piece)
    assert total > 24 << 20
    assert largest < 4 << 20   # pieces stay near the 1 MiB chunk, never a whole file
    archive, manifest = _open(sink.getvalue())
    item = next(f for f in manifest["files"] if f["path"] == "projects/p1/source/big.pdf")
    assert item["sha256"] == _sha(big.read_bytes())
    assert archive.getinfo("workspace/projects/p1/source/big.pdf").compress_type == zipfile.ZIP_STORED


def test_exclusion_rules():
    reason = workspace_export.excluded_reason
    assert reason("secrets/x.enc") and reason("secrets", is_dir=True)
    assert reason("projects/p1/secrets/token.json")
    assert reason("billing.sqlite3-wal") and reason("agent_v2/dbos.sqlite3")
    assert reason("anything/openai_key.enc") and reason("x/.env")
    assert reason("projects/p1/source/A101.pdf") is None
    # a staged, never-finished import upload is a copy of a file the person still has: not part of a backup
    assert reason("import_staging", is_dir=True) and reason("import_staging/ab12/upload.otk")
    assert reason("contacts.sqlite3") is None and reason("inbox/inbox.sqlite3") is None
    assert reason("library/costbook.json") is None and reason("agent_v2/traces.sqlite3") is None
    assert workspace_export.table_excluded_reason("revoked_sessions")
    assert workspace_export.table_excluded_reason("turn_tokens")
    assert workspace_export.table_excluded_reason("some_future_api_key_table")
    assert workspace_export.table_excluded_reason("entities") is None
    assert workspace_export.table_excluded_reason("teaching_sessions") is None


# ── database modes ────────────────────────────────────────────────────────────────────

@pytest.fixture
def postgres_ws(ws, monkeypatch):
    pytest.importorskip("psycopg")
    if not os.getenv("DATABASE_URL", "").strip():
        pytest.skip("DATABASE_URL is unset")
    return ws


@pytest.mark.parametrize("mode", ["postgres", "dual"])
def test_database_mode_export_projects_postgres_back_to_files(postgres_ws, request, monkeypatch, mode):
    request.getfixturevalue("database")
    import db
    write_document = pytest.importorskip("collab.team.store").write_document
    write_project = pytest.importorskip("collab.team.store").write_project
    from collab import projection
    monkeypatch.setenv("OTP_COLLAB_STORE", mode)
    db.migrate()
    write_project("p1", {"id": "p1", "name": "Maple Clinic (canonical)", "owner": "Pat Manager"}, new=True)
    annotations = {"project_id": "p1", "schema": "spline.takeoff_canvas.v1", "rev": 4,
                   "sheets": [{"sheet_id": "A101 Floor Plan.pdf", "units_per_px": 0.2}],
                   "conditions": [{"id": "c1", "name": "LVT"}],
                   "shapes": [{"id": "s1", "condition_id": "c1", "verts_norm": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]]}]}
    write_document("p1", "annotations", annotations, actor={"by": "Pat Manager", "actor_kind": "user", "on_behalf_of": ""})
    with db.transaction() as conn:
        conn.execute("insert into revoked_sessions (jti, expires_at) values ('jti-secret', now() + interval '1 day')")
    # the disk copies are stale (or gone): the export must come from Postgres
    (postgres_ws / "projects/p1/project.json").write_text(json.dumps({"id": "p1", "name": "STALE"}))
    (postgres_ws / "projects/p1/takeoff_canvas/annotations.json").unlink()
    response = _download()
    assert response.status_code == 200, response.text
    archive, manifest = _open(response.content)
    _assert_hashes(archive, manifest)
    assert manifest["storage_mode"] == mode
    assert json.loads(archive.read("workspace/projects/p1/project.json"))["name"] == "Maple Clinic (canonical)"
    assert json.loads(archive.read("workspace/projects/p1/takeoff_canvas/annotations.json")) == projection.annotations("p1")
    # untouched file-only data still comes from disk
    assert archive.read("workspace/projects/p1/source/A101 Floor Plan.pdf") == PDF
    # collaboration tables as JSON lines; credentials and sessions never
    tables = {item["table"]: item["rows"] for item in manifest["database_tables"]}
    assert tables["projects"] >= 1 and tables["entities"] >= 3 and tables["change_log"] >= 1
    entities = [json.loads(line) for line in archive.read("workspace/database_export/entities.jsonl").splitlines()]
    assert any(row["kind"] == "shape" and row["id"] == "s1" for row in entities)
    names = archive.namelist()
    for table in ("revoked_sessions", "login_failures", "turn_tokens"):
        assert f"workspace/database_export/{table}.jsonl" not in names
    assert b"jti-secret" not in response.content
    # and the zip opens as a files-mode workspace
    destination = postgres_ws.parent / f"opened-{mode}"
    export = postgres_ws.parent / f"export-{mode}.zip"
    export.write_bytes(response.content)
    workspace_export.import_export(export, destination)
    assert json.loads((destination / "projects/p1/project.json").read_text())["name"] == "Maple Clinic (canonical)"


def test_replica_mode_export_materialises_r2_and_shared_documents(postgres_ws, request, monkeypatch):
    request.getfixturevalue("database")
    import db
    from collab import workspace
    write_project = pytest.importorskip("collab.team.store").write_project
    monkeypatch.setenv("OTP_COLLAB_STORE", "postgres")
    db.migrate()
    write_project("p1", {"id": "p1", "name": "Maple Clinic", "owner": "Pat Manager"}, new=True)
    objects = {}

    class R2:
        def put_object(self, *, Bucket, Key, Body):
            objects[Key] = Body

        def get_object(self, *, Bucket, Key):
            return {"Body": io.BytesIO(objects[Key])}

    for name, value in {"OTP_MULTI_REPLICA": "1", "OTP_R2_ENDPOINT": "https://r2.example.invalid", "OTP_R2_BUCKET": "otp-disposable",
                        "AWS_ACCESS_KEY_ID": "disposable", "AWS_SECRET_ACCESS_KEY": "disposable"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(pytest.importorskip("collab.team.replica"), "client", lambda: R2())
    shared_pdf = PDF + b"replica"
    workspace.write_bytes(postgres_ws / "projects/p1/source/R201.pdf", shared_pdf)
    workspace.write_json(postgres_ws / "company_settings.json", {"company_name": "Shared Floors"})
    workspace.write_json(postgres_ws / "agent_tokens.json", {"tokens": [SECRET.decode()]})
    workspace.write_json(postgres_ws / "otp_users.json", [{"email": "pat@example.invalid", "name": "Pat Manager",
                                                            "role": "precon_manager", "pw": "scrypt$c2FsdA==$aGFzaA=="}])
    workspace.append_events(postgres_ws / "feedback.jsonl", [{"n": "shared-1"}, {"n": "shared-2"}])
    # this server's disk knows none of it: the bytes live only in R2 and Postgres
    (postgres_ws / "projects/p1/source/R201.pdf").unlink()
    (postgres_ws / "company_settings.json").write_text('{"company_name": "stale local copy"}')
    for cached in (postgres_ws / ".r2-cache").glob("*"):
        cached.unlink()
    response = _download()
    assert response.status_code == 200, response.text
    archive, manifest = _open(response.content)
    _assert_hashes(archive, manifest)
    assert manifest["multi_replica"] is True and manifest["r2_files"] == 1
    assert archive.read("workspace/projects/p1/source/R201.pdf") == shared_pdf
    assert json.loads(archive.read("workspace/company_settings.json")) == {"company_name": "Shared Floors"}
    assert [json.loads(l) for l in archive.read("workspace/feedback.jsonl").splitlines()] == [{"n": "shared-1"}, {"n": "shared-2"}]
    assert json.loads(archive.read("workspace/otp_users.json"))[0].get("pw") is None
    assert "workspace/agent_tokens.json" not in archive.namelist()
    assert SECRET not in response.content
    assert not any(n.startswith("workspace/.r2-cache") for n in archive.namelist())
    assert json.loads(archive.read("workspace/projects/p1/project.json"))["name"] == "Maple Clinic"


def test_the_uploaded_copy_leaves_out_mail_contacts_purchase_orders_and_people(ws):
    """Cloud Backup and workspace sync send take_snapshot(upload=True). The "Download everything" zip is unchanged."""
    _sqlite(ws / "contacts.sqlite3", 5)
    _sqlite(ws / "inbox" / "inbox.sqlite3", 3)
    (ws / "inbox" / "attachments").mkdir()
    (ws / "inbox" / "attachments" / "quote.pdf").write_bytes(b"%PDF-1.4 fictional")
    reason = workspace_export.excluded_reason
    for path in ("inbox/inbox.sqlite3", "inbox/attachments/quote.pdf", "contacts.sqlite3", "contacts.sqlite3-wal",
                 "otp_users.json", "purchase_orders/counter.json", "projects/p1/purchase_orders/po-1.json"):
        assert reason(path) is None, path
        assert reason(path, upload=True).startswith("not uploaded"), path
    assert reason("inbox", is_dir=True, upload=True) and reason("projects/p1/purchase_orders", is_dir=True, upload=True)
    # a project's own files, the cost library and anything merely named alike still go up
    for path in ("projects/p1/project.json", "projects/p1/source/A101.pdf", "library/costbook.json", "vendors.yaml",
                 "projects/p1/inbox/note.json", "projects/p1/contacts.sqlite3"):
        assert reason(path, upload=True) is None, path

    snapshot = workspace_export.take_snapshot(ws, live=False, upload=True)
    try:
        data = b"".join(workspace_export.stream(snapshot))
    finally:
        snapshot.close()
    archive, manifest = _open(data)
    _assert_hashes(archive, manifest)
    names = {f["path"] for f in manifest["files"]}
    assert not any(n.startswith("inbox/") or n == "contacts.sqlite3" or n == "otp_users.json" or "purchase_orders/" in n
                   for n in names), sorted(names)
    assert "projects/p1/project.json" in names
    excluded = {item["path"]: item["reason"] for item in manifest["excluded"]}
    for path in ("inbox/", "contacts.sqlite3", "otp_users.json", "purchase_orders/", "projects/p1/purchase_orders/"):
        assert excluded[path].startswith("not uploaded"), path
    assert manifest["upload"] is True and manifest["redacted"] == []
    assert b"are not uploaded" in archive.read("README.txt")
    # an uploaded copy still opens as a workspace
    opened = ws.parent / "opened-upload"
    workspace_export.import_export(_save(ws.parent / "upload.zip", data), opened)
    assert (opened / "projects" / "p1" / "project.json").is_file() and not (opened / "inbox").exists()

    # the zip a company downloads for itself still holds all of it
    full, full_manifest = _open(_download().content)
    kept = {f["path"] for f in full_manifest["files"]}
    assert {"inbox/inbox.sqlite3", "inbox/attachments/quote.pdf", "contacts.sqlite3", "otp_users.json",
            "purchase_orders/counter.json", "projects/p1/purchase_orders/po-1.json"} <= kept
    assert "upload" not in full_manifest and b"contacts, inbox" in full.read("README.txt")


def _save(path, data):
    path.write_bytes(data)
    return path
