"""python3 -m unittest desktop/scripts/test_build_cache.py

assemble-resources.sh skips a stage while the key (hash of its inputs) in its stamp is unchanged, and mirrors app
files with build_cache.py sync so unchanged files keep their mtimes (Cargo's rerun-if-changed on the resources then
sees nothing new). These tests pin the helper: keys change exactly when inputs do, a stamp is fresh only with its
outputs present, sync copies what changed, deletes what is gone and leaves kept paths alone."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import build_cache as bc  # noqa: E402

SCRIPT = (HERE / "assemble-resources.sh").read_text()


def write(p: Path, text: str, mtime: float | None = None) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


class KeyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_key_follows_file_contents(self):
        f = write(self.tmp / "package-lock.json", "{}")
        k1 = bc.key(["--file", str(f), "--str", "v24"])
        self.assertEqual(k1, bc.key(["--file", str(f), "--str", "v24"]))
        os.utime(f, (1, 1))                                   # a touch alone is not a change
        self.assertEqual(k1, bc.key(["--file", str(f), "--str", "v24"]))
        write(f, '{"a": 1}')
        self.assertNotEqual(k1, bc.key(["--file", str(f), "--str", "v24"]))
        self.assertNotEqual(k1, bc.key(["--file", str(f), "--str", "v22"]))

    def test_missing_file_differs_from_empty(self):
        f = self.tmp / "nm" / ".package-lock.json"
        missing = bc.key(["--file", str(f)])
        write(f, "")
        self.assertNotEqual(missing, bc.key(["--file", str(f)]))

    def test_tree_key_skips_names_and_sees_adds_renames_and_exec_bit(self):
        src = self.tmp / "frontend"
        write(src / "src" / "main.jsx", "x")
        write(src / "node_modules" / "dep" / "index.js", "1")
        k = lambda: bc.key(["--tree", str(src), "--skip", "node_modules"])  # noqa: E731
        k1 = k()
        write(src / "node_modules" / "dep" / "index.js", "2")
        self.assertEqual(k1, k(), "node_modules is skipped")
        write(src / "src" / "new.jsx", "")
        k2 = k()
        self.assertNotEqual(k1, k2)
        (src / "src" / "new.jsx").rename(src / "src" / "renamed.jsx")
        k3 = k()
        self.assertNotEqual(k2, k3)
        os.chmod(src / "src" / "renamed.jsx", 0o755)
        self.assertNotEqual(k3, k())
        self.assertNotEqual(bc.key(["--tree", str(self.tmp / "absent")]), bc.key(["--tree", str(src)]))


class StampTest(unittest.TestCase):
    def test_fresh_needs_same_key_and_outputs(self):
        tmp = Path(tempfile.mkdtemp())
        stamps, out = str(tmp / "stamps"), tmp / "out" / "python3"
        self.assertFalse(bc.fresh(stamps, "python", "k1", []))
        bc.done(stamps, "python", "k1")
        self.assertTrue(bc.fresh(stamps, "python", "k1", []))
        self.assertFalse(bc.fresh(stamps, "python", "k2", []))
        self.assertFalse(bc.fresh(stamps, "python", "k1", [str(out)]), "output missing: rebuild")
        write(out, "")
        self.assertTrue(bc.fresh(stamps, "python", "k1", [str(out)]))
        bc.clear(stamps, "python")
        self.assertFalse(bc.fresh(stamps, "python", "k1", [str(out)]))
        bc.clear(stamps, "python")                             # clearing twice is fine

    def test_cli_exit_codes(self):
        tmp = tempfile.mkdtemp()
        run = lambda *a: subprocess.run([sys.executable, str(HERE / "build_cache.py"), *a]).returncode  # noqa: E731
        self.assertEqual(run("fresh", tmp, "node", "abc"), 1)
        self.assertEqual(run("done", tmp, "node", "abc"), 0)
        self.assertEqual(run("fresh", tmp, "node", "abc"), 0)
        self.assertEqual(run("fresh", tmp, "node", "abd"), 1)


class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.src, self.dst = tmp / "stage", tmp / "app"
        old = time.time() - 3600
        write(self.src / "backend" / "main.py", "print(1)", old)
        write(self.src / "backend" / "gone.py", "x", old)
        write(self.src / "mcp" / "package.json", "{}", old)
        os.symlink("main.py", self.src / "backend" / "alias.py")
        bc.sync(self.src, self.dst, set(), set())

    def test_mirror_then_incremental(self):
        self.assertEqual((self.dst / "backend" / "main.py").read_text(), "print(1)")
        self.assertEqual(os.readlink(self.dst / "backend" / "alias.py"), "main.py")
        self.assertEqual(os.stat(self.dst / "backend" / "main.py").st_mtime_ns,
                         os.stat(self.src / "backend" / "main.py").st_mtime_ns, "mtimes are kept")
        # what the app adds itself, and must survive the sync
        write(self.dst / "mcp" / "node_modules" / "sdk" / "index.js", "lib")
        write(self.dst / "backend" / "__pycache__" / "main.cpython-312.pyc", "pyc")
        write(self.dst / "backend" / "__pycache__" / "gone.cpython-312.pyc", "pyc")
        write(self.dst / "stray.txt", "left over")
        mtime_before = os.stat(self.dst / "backend" / "main.py").st_mtime_ns

        (self.src / "backend" / "gone.py").unlink()
        write(self.src / "backend" / "new.py", "new")
        copied, removed = bc.sync(self.src, self.dst, {"mcp/node_modules"}, {"__pycache__"})
        self.assertEqual((copied, removed), (1, 2))            # new.py; gone.py and stray.txt
        self.assertFalse((self.dst / "backend" / "gone.py").exists())
        self.assertFalse((self.dst / "stray.txt").exists())
        self.assertTrue((self.dst / "mcp" / "node_modules" / "sdk" / "index.js").exists())
        self.assertEqual(os.stat(self.dst / "backend" / "main.py").st_mtime_ns, mtime_before, "unchanged: untouched")

        bc.prune_pyc(self.dst)
        self.assertTrue((self.dst / "backend" / "__pycache__" / "main.cpython-312.pyc").exists())
        self.assertFalse((self.dst / "backend" / "__pycache__" / "gone.cpython-312.pyc").exists())

        self.assertEqual(bc.sync(self.src, self.dst, {"mcp/node_modules"}, {"__pycache__"}), (0, 0))

    def test_changed_content_and_type_changes(self):
        write(self.src / "backend" / "main.py", "print(2)")    # new mtime and content
        (self.src / "mcp" / "package.json").unlink()
        write(self.src / "mcp" / "package.json" / "inner", "now a directory")
        bc.sync(self.src, self.dst, set(), set())
        self.assertEqual((self.dst / "backend" / "main.py").read_text(), "print(2)")
        self.assertEqual((self.dst / "mcp" / "package.json" / "inner").read_text(), "now a directory")

    def test_mode_change_is_copied(self):
        os.chmod(self.src / "backend" / "main.py", 0o755)
        self.assertEqual(bc.sync(self.src, self.dst, set(), set()), (1, 0))
        self.assertTrue(os.access(self.dst / "backend" / "main.py", os.X_OK))


class ReplaceIfChangedTest(unittest.TestCase):
    def test_same_contents_keep_the_old_file(self):
        tmp = Path(tempfile.mkdtemp())
        dest = write(tmp / "BUILD-INFO.json", "{}", 1000)
        bc.replace_if_changed(write(tmp / "new", "{}"), dest)
        self.assertEqual(os.stat(dest).st_mtime, 1000)
        self.assertFalse((tmp / "new").exists())
        bc.replace_if_changed(write(tmp / "new", '{"commit": "b"}'), dest)
        self.assertEqual(dest.read_text(), '{"commit": "b"}')


class FrontendInputsTest(unittest.TestCase):
    def test_files_the_frontend_imports_from_outside_it_are_in_the_build_key(self):
        """The vite build is skipped while its key holds; a source it reads outside frontend/ must be in that key."""
        frontend = ROOT / "frontend"
        key_line = re.search(r'^  FE_BUILD_KEY="\$\(.*?\)"\)"$', SCRIPT, re.M | re.S).group(0)
        outside = set()
        for path in (frontend / "src").rglob("*"):
            if path.suffix not in {".js", ".jsx", ".mjs", ".ts", ".tsx", ".css"} or not path.is_file():
                continue
            for spec in re.findall(r"""(?:from|import)\s*\(?\s*['"](\.[^'"]+)['"]""", path.read_text(errors="ignore")):
                target = Path(os.path.normpath(path.parent / spec))
                if frontend not in target.parents:
                    outside.add(target.relative_to(ROOT).as_posix())
        for rel in sorted(outside):
            self.assertIn(f'"$ROOT/{rel}"', key_line, f"{rel} is imported by the frontend but not in FE_BUILD_KEY")


if __name__ == "__main__":
    unittest.main()
