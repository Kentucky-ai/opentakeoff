"""Saving an Assistant run's progress must work on Windows, where a folder cannot be opened with os.open and
os.O_DIRECTORY does not exist. Before the fix every Assistant turn there stopped with "Paused to keep your work safe"."""
import os

import pytest

import config
from agent_runtime import runs


@pytest.fixture
def files(monkeypatch, tmp_path):
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    return tmp_path


def test_run_evidence_saves_where_folders_cannot_be_opened(files, monkeypatch):
    real_open = os.open

    def windows_open(path, flags, *args, **kwargs):
        if os.path.isdir(path):
            raise PermissionError(13, "Permission denied", str(path))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", windows_open)
    monkeypatch.delattr(os, "O_DIRECTORY", raising=False)
    record, fresh = runs.claim("windows-turn", "Pat Manager", None, "request")
    assert fresh
    runs.append(record["run_id"], "Pat Manager", "final", {"reply": "Done.", "actions": [], "stopped": False})
    saved, again = runs.claim("windows-turn", "Pat Manager", None, "request")
    assert not again and saved["events"][-1]["kind"] == "final"
