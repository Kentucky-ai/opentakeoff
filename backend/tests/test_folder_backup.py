"""Back up to my own folder: the free, self-hosted backup (owner 2026-11-21). Fictional fixtures only."""
import zipfile

import pytest

import config
import folder_backup


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "projects").mkdir()
    monkeypatch.setattr(config, "WORKSPACE_DIR", root)
    calls = []

    def fake_export(dest, *a, **k):
        calls.append(dest)
        with zipfile.ZipFile(dest, "w") as z:
            z.writestr("manifest.json", "{}")
        return {"ok": True}
    import workspace_export
    monkeypatch.setattr(workspace_export, "export_to_file", fake_export)
    return tmp_path, calls


def test_a_backup_lands_in_the_chosen_folder_and_keeps_the_newest(ws):
    tmp, calls = ws
    dest = tmp / "Dropbox"
    dest.mkdir()
    folder_backup._save({"folder": str(dest), "keep": 2, "manager_approved": True})
    for _ in range(3):
        assert folder_backup.run("manual")["ok"]
        import time
        time.sleep(1.05)                     # distinct names (seconds) and mtimes
    kept = sorted(p.name for p in dest.glob("OpenTakeoff-backup-*.zip"))
    assert len(kept) == 2 and len(calls) == 3
    assert folder_backup.load()["last_ok"]


def test_a_missing_folder_is_reported_not_raised(ws):
    tmp, _ = ws
    folder_backup._save({"folder": str(tmp / "unplugged-drive"), "keep": 7, "manager_approved": True})
    out = folder_backup.run("nightly")
    assert out["ok"] is False and "isn't there" in out["error"]
    assert "isn't there" in folder_backup.load()["last_error"]


def test_nothing_runs_until_a_folder_is_chosen(ws):
    assert folder_backup.tick() == "off"


def test_legacy_hosted_destination_needs_manager_confirmation(ws, monkeypatch):
    tmp, calls = ws
    monkeypatch.delenv("OTP_LOCAL", raising=False)
    folder_backup._save({"folder": str(tmp), "keep": 1})
    assert not folder_backup.run("nightly")["ok"]
    assert not calls


def test_hosted_pause_logs_once_until_state_changes(ws, monkeypatch, caplog):
    import logging
    tmp, calls = ws
    monkeypatch.delenv("OTP_LOCAL", raising=False)
    monkeypatch.setattr(folder_backup, "_paused_logged_folder", None)
    dest_a = tmp / "dest-a"
    dest_b = tmp / "dest-b"
    dest_a.mkdir()
    dest_b.mkdir()
    folder_backup._save({"folder": str(dest_a), "keep": 1})
    with caplog.at_level(logging.WARNING, logger="spline.folder_backup"):
        assert folder_backup.tick() == "failed"
        assert folder_backup.tick() == "failed"
        assert folder_backup.run("nightly")["ok"] is False
        assert len([r for r in caplog.records if "folder backup paused" in r.message]) == 1
        folder_backup._save({"folder": str(dest_b), "keep": 1})
        assert folder_backup.tick() == "failed"
        assert len([r for r in caplog.records if "folder backup paused" in r.message]) == 2
    assert not calls


def test_public_and_workspace_destinations_are_refused_at_save_and_run(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import main
    public = tmp_path / "static"
    public.mkdir()
    alias = tmp_path / "link"
    alias.symlink_to(public, target_is_directory=True)
    monkeypatch.setattr(config, "STATIC_DIR", public)
    client = TestClient(main.app)
    for dest in (public, alias, config.WORKSPACE_DIR):
        assert client.put("/api/folder-backup", json={"folder": str(dest)}).status_code == 422
        folder_backup._save({"folder": str(dest), "manager_approved": True})
        assert not folder_backup.run("nightly")["ok"]
        assert not list(dest.glob("OpenTakeoff-backup-*.zip"))
    ok = tmp_path / "private"
    ok.mkdir()
    assert client.put("/api/folder-backup", json={"folder": str(ok)}).status_code == 200
    assert folder_backup.load()["manager_approved"] is True


@pytest.mark.parametrize("who", ["Sam Estimator", "Lee Lead", "Olive Owner"])
def test_only_manager_can_manage_folder_backups(who, tmp_path):
    from fastapi.testclient import TestClient
    import main
    import users
    client = TestClient(main.app)
    client.cookies.set("spline_session", users.make_token(who))
    assert client.get("/api/folder-backup").status_code == 403
    assert client.put("/api/folder-backup", json={"folder": str(tmp_path)}).status_code == 403
    assert client.post("/api/folder-backup/run").status_code == 403
    assert not folder_backup.load()

@pytest.mark.parametrize("path", ["/OpenTakeoff-backup-20261207-120000.zip", "/assets/OpenTakeoff-backup-20261207-120000.zip"])
def test_preexisting_backup_is_not_served_as_a_public_asset(path, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import main
    from starlette.staticfiles import StaticFiles
    monkeypatch.setattr(main, "STATIC_DIR", tmp_path)
    (tmp_path / "index.html").write_text("app")
    asset = tmp_path / path.lstrip("/")
    asset.parent.mkdir(exist_ok=True)
    asset.write_bytes(b"dummy backup")
    for route in main.app.routes:
        if isinstance(getattr(route, "app", None), StaticFiles):
            monkeypatch.setattr(route.app, "all_directories", [str(asset.parent)])
    client = TestClient(main.app)
    client.cookies.clear()
    assert client.get(path).status_code == 404
