"""Saves on Windows: a rename over a file another process holds for a moment is retried, not refused.

Field data 2026-12: first-run setup saves (POST /api/company/setup/progress) answered 503 workspace_no_permission on
Windows, because antivirus, the search indexer or OneDrive briefly had settings.json open when atomic_write renamed the
new file over it (PermissionError, WinError 5/32). durable.os_replace now retries that, as Git and VS Code do."""
import json
import os

import pytest

import durable
from collab import workspace


@pytest.fixture
def windows(monkeypatch):
    """Turn the Windows retry on here and record the waits instead of sleeping."""
    waits = []
    monkeypatch.setattr(durable, "RETRY_PERMISSION_ERRORS", True)
    monkeypatch.setattr(durable, "_sleep", waits.append)
    return waits


def _flaky_replace(monkeypatch, failures):
    """os.replace that is refused `failures` times (None: always), then renames."""
    real = os.replace
    calls = {"n": 0}

    def replace(src, dst):
        calls["n"] += 1
        if failures is None or calls["n"] <= failures:
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return real(src, dst)
    monkeypatch.setattr(durable.os, "replace", replace)
    return calls


def test_atomic_write_survives_a_briefly_held_file(tmp_path, monkeypatch, windows):
    target = tmp_path / "settings.json"
    target.write_text(json.dumps({"company": "old"}))
    calls = _flaky_replace(monkeypatch, 3)
    workspace.atomic_write(target, json.dumps({"company": "new"}).encode())
    assert json.loads(target.read_text()) == {"company": "new"}
    assert calls["n"] == 4 and len(windows) == 3
    assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]   # no temp file left behind


def test_atomic_write_still_raises_when_the_file_stays_held(tmp_path, monkeypatch, windows):
    target = tmp_path / "settings.json"
    target.write_text(json.dumps({"company": "old"}))
    calls = _flaky_replace(monkeypatch, None)
    with pytest.raises(PermissionError):
        workspace.atomic_write(target, json.dumps({"company": "new"}).encode())
    assert json.loads(target.read_text()) == {"company": "old"}   # the earlier save is untouched
    assert calls["n"] == len(durable.RETRY_DELAYS) + 1
    assert windows == list(durable.RETRY_DELAYS)
    assert 1.0 <= sum(durable.RETRY_DELAYS) <= 2.0                 # bounded: a real refusal answers within ~2 s
    assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]


def test_durable_replace_retries_too(tmp_path, monkeypatch, windows):
    src, dst = tmp_path / "a.tmp", tmp_path / "a.json"
    src.write_text("new")
    dst.write_text("old")
    _flaky_replace(monkeypatch, 2)
    durable.replace(src, dst)
    assert dst.read_text() == "new" and not src.exists()


def test_no_retry_off_windows(tmp_path, monkeypatch):
    """Elsewhere a PermissionError is a real permission problem: raised at once, no waiting."""
    monkeypatch.setattr(durable, "RETRY_PERMISSION_ERRORS", False)
    waits = []
    monkeypatch.setattr(durable, "_sleep", waits.append)
    calls = _flaky_replace(monkeypatch, 1)
    src, dst = tmp_path / "a.tmp", tmp_path / "a.json"
    src.write_text("new")
    with pytest.raises(PermissionError):
        durable.os_replace(src, dst)
    assert calls["n"] == 1 and waits == []


def test_other_errors_are_not_retried(tmp_path, monkeypatch, windows):
    def replace(src, dst):
        raise FileNotFoundError(2, "gone")
    monkeypatch.setattr(durable.os, "replace", replace)
    with pytest.raises(FileNotFoundError):
        durable.os_replace(tmp_path / "a", tmp_path / "b")
    assert windows == []


def test_setup_progress_save_survives_a_held_settings_file(monkeypatch, windows):
    """The field case end to end: a setup step saved while settings.json is briefly held answers 200, not 503."""
    from fastapi.testclient import TestClient
    import main
    calls = _flaky_replace(monkeypatch, 2)
    r = TestClient(main.app).post("/api/company/setup/progress", json={"sheet": "company", "action": "saved"})
    assert r.status_code == 200, r.text
    assert calls["n"] > 2 and windows, "the save never met the held file, so nothing was retried"   # it really retried
