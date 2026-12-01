#!/usr/bin/env python3
"""CI guard: the Plan Indexer's own code stays out of this repository (owner, 2026-11-24).

The app reaches paid services only through their APIs: the Plan Indexer through ``backend/plan_indexer_client.py`` and
``backend/served_reading.py`` (``kentucky_ai.call``), Kentucky AI models through ``llm.kentucky_client``, Teams through
the relay (``teams_sync.py``). The Plan Indexer's readers (the former test stand-in ``backend/indexer_standin``, the
private page readers, the reading engines and their tests and tools) were removed; ``scripts/paid_code_removed.txt``
lists them. This check fails when

* any listed path is tracked again (a file, or anything under a listed folder), or
* a tracked file imports one of them or names its path or module (Python imports at any depth, ``-m`` module names,
  JS/TS import specifiers and other path-like strings), outside a line marked ``public-build: optional`` (a reader the
  app already goes without, named only to report it absent) and outside documentation (``docs/``, ``*.md``) and the
  files that list these paths as data (EXEMPT).

  python scripts/check_paid_code.py          exit 1 and one line per problem when anything is back
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIST = ROOT / "scripts" / "paid_code_removed.txt"
# this check's own list and the files that name the removed paths as data: the public build's manifests and the free
# readers' own guard (test_os_free_readers bans these names from the free path)
EXEMPT = {"scripts/paid_code_removed.txt", "scripts/check_paid_code.py", "scripts/private_paths.txt",
          "scripts/reader_classification.txt", "scripts/public_build.py", "backend/tests/test_os_free_readers.py"}
CODE = {".py", ".mjs", ".js", ".ts", ".tsx", ".jsx", ".sh", ".yml", ".yaml", ".json", ".cjs"}


def removed() -> list[str]:
    out = []
    for line in LIST.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(line)
    return out


def tracked() -> list[str]:
    got = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True).stdout.decode()
    return [p for p in got.split("\0") if p]


def is_removed(rel: str, paths: list[str]) -> bool:
    return any(rel.startswith(p) if p.endswith("/") else rel == p for p in paths)


def names(paths: list[str]) -> tuple[set[str], set[str], list[str]]:
    """(python module names, JS specifier stems, path fragments) the removed code is imported or run by."""
    py, js, frags = set(), set(), []
    for p in paths:
        frags.append(p.rstrip("/"))
        if p.startswith("backend/"):
            frags.append(p[len("backend/"):].rstrip("/"))
        if p.endswith("/"):
            mod = p.rstrip("/").replace("/", ".")
            py |= {mod, mod.removeprefix("backend.")}
        elif p.endswith(".py"):
            mod = p[:-3].replace("/", ".")
            py |= {mod, mod.removeprefix("backend.")}
        elif p.endswith((".mjs", ".ts", ".js", ".tsx", ".jsx")) and "/test" not in p:
            js.add(Path(p).name.rsplit(".", 1)[0])
    # a bare name is kept only for a removed package folder under backend/ (imported as ``import <name>``)
    bare = {p.rstrip("/").split("/", 1)[1] for p in paths if p.startswith("backend/") and p.endswith("/") and p.count("/") == 2}
    py = {m for m in py if "." in m or m in bare}
    return py, js, [f for f in frags if "/" in f or f in bare]


def _py_imports(text: str):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name, node.lineno
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module, node.lineno
            for a in node.names:
                yield f"{node.module}.{a.name}", node.lineno


_JS_SPEC = re.compile(r"""(?:\bfrom\s+|\bimport\s*\(\s*|\bimport\s+|\brequire\s*\(\s*)["']([^"'\n]+)["']""")


def problems() -> list[str]:
    paths = removed()
    files = tracked()
    out = [f"{rel}: removed paid code is tracked again" for rel in files if is_removed(rel, paths)]
    py, js, frags = names(paths)
    frag_rx = re.compile(r"(?<![\w.-])(?:" + "|".join(re.escape(f) for f in sorted(frags, key=len, reverse=True)) + r")(?![\w-])") if frags else None
    for rel in files:
        if rel in EXEMPT or is_removed(rel, paths) or Path(rel).suffix not in CODE or "node_modules" in rel \
                or rel.startswith("docs/"):          # documentation and its test-run records name history, not code
            continue
        path = ROOT / rel
        if rel.startswith("backend/tests/fixtures/") or (path.exists() and path.stat().st_size > 2 * 1024 * 1024):
            continue    # recorded data, not code
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        lines = text.splitlines()
        def optional(n: int) -> bool:
            return 0 < n <= len(lines) and "public-build: optional" in lines[n - 1]
        if rel.endswith(".py") and any(m.rsplit(".", 1)[-1] in text for m in py):   # parse only a file that could import one
            for mod, n in _py_imports(text):
                if any(mod == m or mod.startswith(m + ".") for m in py) and not optional(n):
                    out.append(f"{rel}:{n}: imports {mod}")
        for n, line in enumerate(lines, 1):
            if "public-build: optional" in line:
                continue
            for spec in _JS_SPEC.findall(line):
                if not spec.startswith("."):
                    continue
                target = os.path.normpath(os.path.join(os.path.dirname(rel), spec)).replace(os.sep, "/")
                stem = target.rsplit(".", 1)[0] if Path(target).suffix else target
                if any(r.rsplit(".", 1)[0] == stem for r in paths if not r.endswith("/")) \
                        or any(target.startswith(r) for r in paths if r.endswith("/")):
                    out.append(f"{rel}:{n}: imports {spec}")
            if frag_rx is not None:
                for m in frag_rx.finditer(line):
                    out.append(f"{rel}:{n}: names {m.group(0)}")
            for mod in re.findall(r"-m\s+([\w.]+)", line) + re.findall(r"""["']([\w]+(?:\.[\w]+)+)["']""", line):
                if any(mod == x or mod.startswith(x + ".") for x in py if "." in x):
                    out.append(f"{rel}:{n}: runs {mod}")
    return sorted(set(out))


def main() -> int:
    found = problems()
    for p in found:
        print("PAID CODE", p)
    print(f"check_paid_code: {len(found)} problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
