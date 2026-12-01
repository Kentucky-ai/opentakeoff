"""Any new direct canonical write outside collab/ must fail database route tests."""
import builtins
import inspect
import io
import os
from pathlib import Path

import pytest

import store


def _canonical(path) -> bool:
    try:
        relative = Path(path).relative_to(store.PROJECTS_DIR)
    except (ValueError, TypeError):
        return False
    parts = relative.parts
    return (len(parts) == 2 and parts[-1] in ("model.json", "model.json.tmp", "decisions.json", "decisions.json.tmp")) or (
        len(parts) == 3 and parts[1] == "takeoff_canvas" and parts[-1] in ("annotations.json", "annotations.json.tmp"))


def _assert_collab(frame):
    while frame and frame.f_globals.get("__name__") in ("pathlib", "io"):
        frame = frame.f_back
    module = frame.f_globals.get("__name__", "") if frame else ""
    assert module.startswith("collab."), f"direct canonical write outside collab/: {module}"


@pytest.fixture
def primary_file_guard(monkeypatch):
    original_open, original_io, original_replace = builtins.open, io.open, os.replace

    def guarded_open(path, mode="r", *args, **kwargs):
        if any(flag in mode for flag in "wax+") and _canonical(path):
            _assert_collab(inspect.currentframe().f_back)
        return original_open(path, mode, *args, **kwargs)

    def guarded_io(path, mode="r", *args, **kwargs):
        if any(flag in mode for flag in "wax+") and _canonical(path):
            _assert_collab(inspect.currentframe().f_back)
        return original_io(path, mode, *args, **kwargs)

    def guarded_replace(source, target, *args, **kwargs):
        if _canonical(target):
            _assert_collab(inspect.currentframe().f_back)
        return original_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(io, "open", guarded_io)
    monkeypatch.setattr(os, "replace", guarded_replace)


@pytest.mark.parametrize("filename", ["model.json", "decisions.json", "takeoff_canvas/annotations.json"])
def test_guard_rejects_new_direct_writer(primary_file_guard, monkeypatch, tmp_path, filename):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    path = tmp_path / "p1" / filename
    path.parent.mkdir(parents=True)
    with pytest.raises(AssertionError, match="outside collab"):
        path.write_text("{}")
