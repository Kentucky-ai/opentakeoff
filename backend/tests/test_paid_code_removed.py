"""The Plan Indexer's own code stays out of this repository: the app reaches it only through its API
(plan_indexer_client, served_reading; kentucky_ai.call). scripts/check_paid_code.py is the CI guard; this runs it, and
shows it catches a removed path coming back and an import of one."""
import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _check():
    spec = importlib.util.spec_from_file_location("check_paid_code", ROOT / "scripts" / "check_paid_code.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_removed_paid_code_is_tracked_or_imported():
    found = _check().problems()
    assert not found, "\n".join(found[:50])


def test_the_guard_catches_a_removed_reader_coming_back(tmp_path):
    check = _check()
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "backend" / "pkg").mkdir(parents=True)
    (repo / "frontend" / "src" / "lib").mkdir(parents=True)
    (repo / "scripts" / "paid_code_removed.txt").write_text("# removed\nbackend/pkg/\nfrontend/src/lib/engine.ts\n")
    (repo / "backend" / "app.py").write_text("import os\n")
    (repo / "frontend" / "src" / "lib" / "ui.js").write_text('import { x } from "./other.js";\n')
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    check.ROOT, check.LIST = repo, repo / "scripts" / "paid_code_removed.txt"
    assert check.problems() == []
    # a removed file tracked again, a Python import of the removed package, a JS import of the removed engine
    (repo / "backend" / "pkg" / "reader.py").write_text("X = 1\n")
    (repo / "backend" / "app.py").write_text("def f():\n    from pkg import reader\n    return reader\n")
    (repo / "frontend" / "src" / "lib" / "ui.js").write_text('import { x } from "./engine.ts";\n')
    (repo / "backend" / "child.py").write_text('ARGS = ["-m", "backend.pkg.reader"]\n')
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    found = "\n".join(check.problems())
    assert "backend/pkg/reader.py: removed paid code is tracked again" in found
    assert "backend/app.py:2: imports pkg" in found
    assert "frontend/src/lib/ui.js:1: imports ./engine.ts" in found
    assert "backend/child.py:1: runs backend.pkg.reader" in found
    # a reader the app goes without, named only to report it absent, is allowed
    (repo / "backend" / "child.py").write_text('ARGS = ["-m", "backend.pkg.reader"]   # public-build: optional\n')
    (repo / "frontend" / "src" / "lib" / "ui.js").write_text("export const y = 1;\n")
    (repo / "backend" / "app.py").write_text("import os\n")
    subprocess.run(["git", "rm", "-q", "--cached", "backend/pkg/reader.py"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A", "backend", "frontend"], cwd=repo, check=True)
    (repo / "backend" / "pkg" / "reader.py").unlink()
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    assert check.problems() == []
