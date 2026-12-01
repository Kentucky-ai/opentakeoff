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
    folder_backup._save({"folder": str(dest), "keep": 2})
    for _ in range(3):
        assert folder_backup.run("manual")["ok"]
        import time
        time.sleep(1.05)                     # distinct names (seconds) and mtimes
    kept = sorted(p.name for p in dest.glob("OpenTakeoff-backup-*.zip"))
    assert len(kept) == 2 and len(calls) == 3
    assert folder_backup.load()["last_ok"]


def test_a_missing_folder_is_reported_not_raised(ws):
    tmp, _ = ws
    folder_backup._save({"folder": str(tmp / "unplugged-drive"), "keep": 7})
    out = folder_backup.run("nightly")
    assert out["ok"] is False and "isn't there" in out["error"]
    assert "isn't there" in folder_backup.load()["last_error"]


def test_nothing_runs_until_a_folder_is_chosen(ws):
    assert folder_backup.tick() == "off"
