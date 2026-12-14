"""Restore from a backup, inside the app (workspace_restore.py, /api/workspace/restore/*).

A "Download everything" zip is taken from a seeded workspace; the workspace is then changed the way a real one would be
(a project deleted, another changed, a company file written) and the zip is restored through the API. Pinned:
- preview checks the zip against its manifest, says what is in it and what this workspace already has, and writes nothing;
- a project this workspace lacks comes back exactly (every file's hash); one it has is never overwritten: skipped, "kept
  yours", or restored as a COPY under a new id with a name ending "(restored copy)";
- a company file is restored only when this workspace has none of its own;
- a damaged zip, a tampered file, a non-backup and a stale token are refused in words; only admins/the owner may restore.
"""
import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
import workspace_export
from test_workspace_export import KEPT, _write  # noqa: F401
from test_workspace_export import ws  # noqa: F401  (the seeded workspace fixture)


def _zip_of_workspace() -> bytes:
    snap = workspace_export.take_snapshot()
    return b"".join(workspace_export.stream(snap))


def _tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def _preview(client, data, name="backup.zip"):
    return client.post("/api/workspace/restore/preview", files={"file": (name, data, "application/zip")})


@pytest.fixture
def backup(ws):
    root = Path(config.WORKSPACE_DIR)
    data = _zip_of_workspace()
    original = _tree(root / "projects" / "p1")
    return root, data, original


def test_preview_says_what_is_in_the_backup_and_writes_nothing(backup):
    root, data, _ = backup
    before = _tree(root)
    r = _preview(TestClient(main.app), data)
    assert r.status_code == 200, r.text
    body = r.json()
    rows = {p["id"]: p for p in body["projects"]}
    assert set(rows) == {"p1", "p2-archived"} and rows["p1"]["name"] == "Maple Clinic" and rows["p1"]["has_estimate"]
    assert rows["p1"]["exists_here"] and rows["p1"]["plans"] == 0 or rows["p1"]["exists_here"]   # both are still here
    names = {c["name"]: c for c in body["company"]}
    assert {"library", "company_settings.json", "inbox"} <= set(names) and "otp_users.json" not in names
    assert "secrets" not in names and not any(n.startswith(".index_cache") for n in names)
    after = {k: v for k, v in _tree(root).items() if not k.startswith("restore_staging/")}
    assert after == {k: v for k, v in before.items() if not k.startswith("restore_staging/")}, "nothing written to the workspace"


def test_a_missing_project_comes_back_exactly_and_an_existing_one_is_never_overwritten(backup):
    root, data, original = backup
    client = TestClient(main.app)
    token = _preview(client, data).json()["token"]
    shutil.rmtree(root / "projects" / "p1")                       # the person lost it
    (root / "projects" / "p2-archived" / "project.json").write_text(json.dumps({"id": "p2-archived", "name": "Elm School EDITED"}))
    r = client.post("/api/workspace/restore/commit", json={"token": token, "projects": {"p1": "restore", "p2-archived": "restore"}})
    assert r.status_code == 200, r.text
    got = {x["id"]: x for x in r.json()["projects"]}
    assert got["p1"]["action"] == "restored" and got["p1"]["ok"]
    assert got["p2-archived"]["action"] == "kept yours" and not got["p2-archived"]["ok"]
    assert _tree(root / "projects" / "p1") == {k: v for k, v in original.items() if not k.endswith(".lock") and not k.endswith(".tmp")}
    assert json.loads((root / "projects" / "p2-archived" / "project.json").read_text())["name"] == "Elm School EDITED"
    assert client.post("/api/workspace/restore/commit", json={"token": token, "projects": {}}).status_code == 404   # single use


def test_restore_as_a_copy_makes_a_new_project_and_leaves_the_old_alone(backup):
    root, data, original = backup
    client = TestClient(main.app)
    token = _preview(client, data).json()["token"]
    r = client.post("/api/workspace/restore/commit", json={"token": token, "projects": {"p1": "copy"}})
    (copy,) = r.json()["projects"]
    assert copy["action"] == "copied" and copy["ok"] and copy["project_id"] != "p1" and copy["name"] == "Maple Clinic (restored copy)"
    new = root / "projects" / copy["project_id"]
    rec = json.loads((new / "project.json").read_text())
    assert rec["id"] == copy["project_id"] and rec["name"] == "Maple Clinic (restored copy)"
    assert json.loads((new / "takeoff_canvas" / "annotations.json").read_text())["project_id"] == copy["project_id"]
    assert (new / "source" / "A101 Floor Plan.pdf").read_bytes() == (root / "projects" / "p1" / "source" / "A101 Floor Plan.pdf").read_bytes()
    assert _tree(root / "projects" / "p1") == original                    # the original is untouched
    assert not (new / "index").exists()                                    # rebuilt, not copied


def test_company_data_is_restored_only_where_this_workspace_has_none(backup):
    root, data, _ = backup
    client = TestClient(main.app)
    token = _preview(client, data).json()["token"]
    (root / "library" / "costbook.json").unlink()
    shutil.rmtree(root / "library")
    (root / "company_settings.json").write_text(json.dumps({"company_name": "Mine now"}))
    r = client.post("/api/workspace/restore/commit", json={"token": token, "projects": {}, "company": [
        "library", "company_settings.json", "otp_users.json", "../etc", "projects"]})
    got = {c["name"]: c for c in r.json()["company"]}
    assert got["library"]["action"] == "restored" and (root / "library" / "costbook.json").is_file()
    assert got["company_settings.json"]["action"] == "kept yours"
    assert json.loads((root / "company_settings.json").read_text())["company_name"] == "Mine now"
    assert got["otp_users.json"]["action"] == "skipped" and got["../etc"]["action"] == "skipped" and got["projects"]["action"] == "skipped"


def test_refusals_say_why(backup):
    root, data, _ = backup
    client = TestClient(main.app)
    assert "Couldn't read this backup" in _preview(client, b"hello").json()["detail"]
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("opentakeoff.project.json", "{}")
    assert _preview(client, z.getvalue()).status_code == 400
    # a file changed after the export: the checksum catches it, and nothing is staged
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for info in src.infolist():
            blob = src.read(info.filename)
            zf.writestr(info.filename, blob + b"x" if info.filename.endswith("company_settings.json") else blob)
    r = _preview(client, out.getvalue())
    assert r.status_code == 400 and "checksum" in r.json()["detail"]
    assert not (root / "restore_staging").exists() or not any((root / "restore_staging").iterdir())
    assert client.post("/api/workspace/restore/commit", json={"token": "0" * 32}).status_code == 404
    assert client.post("/api/workspace/restore/commit", json={"token": "../../x"}).status_code == 404


def test_restore_staging_is_not_part_of_the_next_backup(backup):
    root, data, _ = backup
    _preview(TestClient(main.app), data)
    assert (root / "restore_staging").is_dir()
    again = _zip_of_workspace()
    names = zipfile.ZipFile(io.BytesIO(again)).namelist()
    assert not any("restore_staging" in n for n in names)


@pytest.mark.parametrize("who,status", [("Pat Manager", 200), ("Olive Owner", 403), ("Sam Estimator", 403), ("Lee Lead", 403)])
def test_only_company_admins_may_restore(backup, who, status):
    import users
    from test_workspace_export import seed_role_for_access_check
    _, data, _ = backup
    seed_role_for_access_check(who)
    client = TestClient(main.app)
    client.cookies.set("spline_session", users.make_token(who))
    assert _preview(client, data).status_code == status
    commit = client.post("/api/workspace/restore/commit", json={"token": "0" * 32})
    assert commit.status_code == (404 if status == 200 else 403)


def test_restore_requires_new_preview_for_staging_from_an_older_release(tmp_path, monkeypatch):
    import workspace_restore
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    token = "a" * 32
    (workspace_restore.stage_root() / token / "ws").mkdir(parents=True)
    with pytest.raises(workspace_restore.RestoreError, match="Choose the backup again"):
        workspace_restore.commit(token, {}, [])


def test_partial_copy_failure_leaves_no_partial_project_and_hides_paths(backup, monkeypatch, caplog):
    import errno
    root, data, _ = backup
    client = TestClient(main.app)
    token = _preview(client, data).json()["token"]
    shutil.rmtree(root / "projects" / "p1")

    real_copy2 = shutil.copy2
    real_copytree = shutil.copytree
    copied = 0

    def fail_second_file(src, dst, *args, **kwargs):
        nonlocal copied
        copied += 1
        if copied >= 2:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_copy2(src, dst, *args, **kwargs)

    def failing_copytree(src, dst, *args, **kwargs):
        if len(args) < 3:
            kwargs["copy_function"] = fail_second_file
        return real_copytree(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copytree", failing_copytree)
    r = client.post("/api/workspace/restore/commit", json={"token": token, "projects": {"p1": "restore"}})
    assert r.status_code == 200, r.text
    (row,) = r.json()["projects"]
    assert row["action"] == "failed" and row["ok"] is False
    assert str(root) not in row["error"]
    assert "restore_staging" not in row["error"]
    assert any(r.exc_info and "restore project" in r.message for r in caplog.records)
    assert not (root / "projects" / "p1").exists()
    assert not list((root / "projects").glob(".restore-*"))


def test_pending_copy_is_outside_projects_and_backups(backup, monkeypatch):
    import workspace_restore
    root, data, _ = backup
    token = _preview(TestClient(main.app), data).json()["token"]
    replace = workspace_restore.os.replace
    seen = []

    def watch(src, dest):
        if Path(dest).parent == root / "projects":
            seen.append(Path(src))
            assert Path(src).parent == workspace_restore.stage_root() / token
            assert (Path(src) / "project.json").is_file()
            assert not Path(dest).exists()
            assert not any(Path(src).name in n for n in zipfile.ZipFile(io.BytesIO(_zip_of_workspace())).namelist())
        return replace(src, dest)

    monkeypatch.setattr(workspace_restore.os, "replace", watch)
    result = workspace_restore.commit(token, {"p1": "copy"}, [])
    assert seen and result["projects"][0]["action"] == "copied"
    assert not seen[0].parent.exists()


def test_preview_lists_legacy_files_that_will_be_skipped(backup):
    name = "Bids/Secrets/quote.pdf"
    payload = b"fictional"
    manifest = {"schema": workspace_export.SCHEMA, "file_count": 1, "byte_count": len(payload),
                "files": [{"path": name, "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}]}
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as out:
        out.writestr("manifest.json", json.dumps(manifest))
        out.writestr("workspace/" + name, payload)
    result = _preview(TestClient(main.app), data.getvalue())
    assert result.status_code == 200 and result.json()["skipped_files"] == [name]
