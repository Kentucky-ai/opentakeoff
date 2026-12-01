"""The version freeze's git commit never lands in the app's own source repository.

modules/estimator_guide/export._git_commit runs `git add -A` and `git commit --allow-empty` in the workspace. The
default workspace (<repo>/workspace, gitignored) sits INSIDE the source checkout, and export.py bound WORKSPACE_DIR at
import time, so a test's isolated workspace never reached it: full-suite runs committed "maple-clinic-… v1 — Maple
Clinic" into the real repository as author "OpenTakeoff" (sweep 15, 2026-11-20), and `add -A` there stages every
pending change of the checkout. Pinned here: the workspace is read at call time; a workspace inside the source tree is
refused; a workspace that is its own repository still gets its commit; and every other test runs with the commit off
(tests/conftest.py _no_workspace_git; the session also fails if the source repository's HEAD gains an "OpenTakeoff"
commit while it runs).
"""
import subprocess
from pathlib import Path

import pytest

import config
from modules.estimator_guide import export


def _repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for args in (["init", "-q"], ["config", "user.email", "dev@example.test"], ["config", "user.name", "Fictional Dev"],
                 ["commit", "-q", "--allow-empty", "-m", "start"]):
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)
    return path


def _git(path: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.mark.workspace_git
def test_a_workspace_inside_the_source_tree_is_never_committed(tmp_path, monkeypatch):
    # a stand-in for this checkout: the app's code inside a repository, the workspace gitignored inside it, and a
    # developer's pending change elsewhere in the tree (what `git add -A` would have swept up)
    source = _repo(tmp_path / "checkout")
    code = source / "backend" / "modules" / "estimator_guide"
    code.mkdir(parents=True)
    (source / ".gitignore").write_text("workspace/\n")
    (source / "pending.py").write_text("work in progress\n")
    monkeypatch.setattr(export, "__file__", str(code / "export.py"))
    workspace = source / "workspace"
    (workspace / "projects").mkdir(parents=True)
    monkeypatch.setattr(config, "WORKSPACE_DIR", workspace)
    head = _git(source, "rev-parse", "HEAD")
    assert export._inside_source_tree() is True
    assert export._git_commit("maple-clinic v1 — Maple Clinic") == ""
    assert _git(source, "rev-parse", "HEAD") == head                   # no commit
    assert _git(source, "diff", "--cached", "--name-only") == ""         # nothing staged either


@pytest.mark.workspace_git
def test_a_workspace_that_is_its_own_repository_still_gets_its_commit(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "__file__", str(_repo(tmp_path / "checkout") / "backend" / "export.py"))
    workspace = _repo(tmp_path / "workspace")
    (workspace / "projects").mkdir()
    (workspace / "projects" / "model.json").write_text("{}")
    monkeypatch.setattr(config, "WORKSPACE_DIR", workspace)
    assert export._inside_source_tree() is False
    sha = export._git_commit("maple-clinic v1 — Maple Clinic")
    assert sha and _git(workspace, "log", "-1", "--format=%an %s") == "OpenTakeoff maple-clinic v1 — Maple Clinic"


def test_the_workspace_is_read_at_call_time(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path / "ws-now")
    assert export._workspace() == tmp_path / "ws-now"
    export.log_suggestion("p1", "1", "fictional note")
    assert (tmp_path / "ws-now" / "suggestions.log").read_text().endswith("fictional note\n")


def test_without_the_marker_a_test_never_runs_the_real_commit():
    # tests/conftest.py replaces it for every test that does not opt in with @pytest.mark.workspace_git
    assert export._git_commit("anything") == ""
    assert export._git_commit.__name__ == "<lambda>"
