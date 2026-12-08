"""The public, open-source OpenTakeoff is made ONLY from this script's output (RELEASING.md).

  python scripts/public_build.py export DIR      the tracked tree minus scripts/private_paths.txt, written to DIR; the npm packages
        listed in scripts/private_npm_packages.txt (private) are left out of frontend/package.json and package-lock.json
  python scripts/public_build.py check-imports DIR
        no file in DIR refers to a private path: Python imports (static and inside functions), JS/TS imports and dynamic
        import() specifiers, Node script paths, subprocess / run_json / ``-m`` module names, page-worker targets
  python scripts/public_build.py check-classified
        every file under the reader folders (CLASSIFIED below) is listed in scripts/reader_classification.txt as public
        or private: a new reader cannot reach the public build by default
  python scripts/public_build.py test DIR
        DIR's backend tests (on the recorded Plan Indexer answers), the frontend build and the Node suites, then the
        leak scan over DIR

scripts/public_build.sh runs all four in order."""
from __future__ import annotations

import fnmatch
import os
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "scripts" / "private_paths.txt"
CLASSIFICATION = ROOT / "scripts" / "reader_classification.txt"
CLASSIFIED = ("backend/reading/", "frontend/src/lib/reading/", "backend/indexer_standin/", "mcp/scripts/",
              "mcp/src/")


def _patterns(path: Path) -> list[str]:
    out = []
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(line)
    return out


def private_patterns() -> list[str]:
    pats = _patterns(MANIFEST)
    if CLASSIFICATION.exists():
        for line in _patterns(CLASSIFICATION):
            kind, _, path = line.partition(" ")
            if kind == "private":
                pats.append(path.strip())
    return pats


def is_private(rel: str, pats: list[str]) -> bool:
    for p in pats:
        if p.endswith("/"):
            if rel.startswith(p):
                return True
        elif fnmatch.fnmatchcase(rel, p):
            return True
    return False


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
    return [p for p in out.decode().split("\0") if p and (ROOT / p).is_file()]


CLIENTS = ROOT / "scripts" / "client_names.tsv"      # private: never exported (scripts/private_paths.txt)
NPM_PRIVATE = ROOT / "scripts" / "private_npm_packages.txt"   # private: npm packages only private code uses
NPM_TREES = ("frontend",)                              # folders whose package.json / package-lock.json are cleaned
OVERLAY = "scripts/public_overlay/"                    # files that replace their private counterparts in the public tree
_TEXT_LIMIT = 8 * 1024 * 1024


def client_rules(path: Path = CLIENTS) -> list[tuple[re.Pattern, str]]:
    """(compiled regex, neutral description) per client/project name, from the private list; [] without it."""
    out = []
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        if not line.strip() or line.startswith("#") or "\t" not in line:
            continue
        pat, rep = line.split("\t", 1)
        out.append((re.compile(pat), rep.strip()))
    return out


def scrub(text: str, rules) -> tuple[str, int]:
    n = 0
    for rx, rep in rules:
        text, k = rx.subn(rep, text)
        n += k
    return text, n


def _read_text(path: Path) -> str | None:
    if path.stat().st_size > _TEXT_LIMIT:
        return None
    raw = path.read_bytes()
    if b"\0" in raw[:8192]:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def export(dest: Path) -> list[str]:
    pats = private_patterns()
    rules = client_rules()
    if not rules and any(is_private(rel, pats) for rel in tracked()):
        # the private tree must be scrubbed; the public tree (no private files, no client list) has nothing to scrub
        raise SystemExit(f"public build: {CLIENTS} is missing or empty; refusing to export without the client-name scrub")
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    kept, dropped, scrubbed = [], [], 0
    files = tracked()
    overlay = {rel[len(OVERLAY):]: rel for rel in files if rel.startswith(OVERLAY)}
    for rel in files:
        if rel.startswith(OVERLAY):
            continue
        if is_private(rel, pats) and rel not in overlay:
            dropped.append(rel)
            continue
        src = ROOT / overlay.get(rel, rel)
        out_rel, _ = scrub(rel, rules)           # a client name in a path is renamed too
        target = dest / out_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        text = _read_text(src) if rules else None
        if text is not None and rel == "scripts/leak_line_allowlist.json":
            # entries for files the public tree does not carry would only point at private paths
            doc = json.loads(text)
            doc["lines"] = [e for e in doc.get("lines", []) if not is_private(e.get("path", ""), pats)]
            text = json.dumps(doc, indent=1) + "\n"
        if text is not None:
            clean, n = scrub(text, rules)
            scrubbed += n
            target.write_text(clean, encoding="utf-8")
            shutil.copymode(src, target)
        else:
            shutil.copy2(src, target)
        kept.append(rel)
    for rel, src_rel in overlay.items():          # an overlay with no private counterpart (a public-only file)
        if not (dest / rel).exists():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / src_rel, dest / rel)
            kept.append(rel)
    npm_names = private_npm_packages()
    npm_removed = clean_npm(dest, npm_names)
    # the language tables carry the private screens' strings too (the setup guide's among them): keep only what the public
    # code uses, so no private copy ships and the public i18n check sees no stale entries
    if (dest / "scripts/i18n_catalog.mjs").exists():
        # the catalog parses with the frontend's own packages: borrow this checkout's node_modules for the run
        mods, link = ROOT / "frontend/node_modules", dest / "frontend/node_modules"
        borrowed = mods.is_dir() and not link.exists()
        if borrowed:
            link.symlink_to(mods, target_is_directory=True)
        try:
            subprocess.run(["node", "scripts/i18n_catalog.mjs", "--write", "--prune"], cwd=dest, check=True,
                           stdout=subprocess.DEVNULL)
        finally:
            if borrowed:
                link.unlink()
    print(f"public build: {len(kept)} files written to {dest}, {len(dropped)} private files left out, "
          f"{scrubbed} client/project name(s) rewritten, {len(npm_names)} private npm package(s) and "
          f"{npm_removed} lockfile entr(ies) left out")
    return dropped


# ── npm packages only private code uses ───────────────────────────────────────

_DEP_KEYS = ("dependencies", "optionalDependencies", "peerDependencies")


def private_npm_packages(path: Path = NPM_PRIVATE) -> list[str]:
    """The npm package names the public tree must not carry; [] without the private list."""
    try:
        return _patterns(Path(path))
    except OSError:
        return []


def drop_from_package_json(doc: dict, names) -> dict:
    """Remove ``names`` from a package.json (or a lockfile's root entry): dependencies of every kind and overrides."""
    for key in (*_DEP_KEYS, "devDependencies", "overrides"):
        section = doc.get(key)
        if isinstance(section, dict):
            for name in names:
                section.pop(name, None)
    return doc


def _lock_resolve(packages: dict, at: str, name: str) -> str | None:
    """Node's lookup from the package at ``at``: its own node_modules, then each enclosing one, then the root's."""
    base = at
    while True:
        cand = f"{base}/node_modules/{name}" if base else f"node_modules/{name}"
        if cand in packages:
            return cand
        if not base:
            return None
        cut = base.rfind("/node_modules/")
        base = base[:cut] if cut >= 0 else ""


def _lock_reachable(packages: dict) -> set[str]:
    """Every lockfile entry an install of the root (and any workspace folder) reaches: dependencies, optional and peer
    dependencies of each package, devDependencies of the roots only, and the targets of links."""
    roots = [k for k in packages if not k.startswith("node_modules/") and "/node_modules/" not in k]
    seen: set[str] = set()
    stack = list(roots)
    while stack:
        key = stack.pop()
        if key in seen or key not in packages:
            continue
        seen.add(key)
        entry = packages[key] or {}
        if entry.get("link") and isinstance(entry.get("resolved"), str):
            stack.append(entry["resolved"])
        for kind in (*_DEP_KEYS, *(("devDependencies",) if key in roots else ())):
            for name in entry.get(kind) or {}:
                hit = _lock_resolve(packages, key, name)
                if hit:
                    stack.append(hit)
    return seen


def drop_from_lock(doc: dict, names) -> list[str]:
    """Remove ``names`` from an npm lockfile (v2/v3 ``packages``): from the root entry, then every entry that only they made
    reachable. Entries that were already unreachable are left as they were. Raises ValueError when the lockfile is of a form
    this cannot clean safely (a v1 ``dependencies`` tree) or a named package is still needed by another one."""
    packages = doc.get("packages")
    if not isinstance(packages, dict) or "" not in packages:
        raise ValueError("not an npm v2/v3 lockfile")
    if "dependencies" in doc:
        raise ValueError("a v1 dependencies tree: regenerate the lockfile with npm 7 or later")
    before = _lock_reachable(packages)
    drop_from_package_json(packages[""], names)
    after = _lock_reachable(packages)
    gone = sorted(k for k in before - after)
    for key in gone:
        del packages[key]
    still = [k for k in packages if any(k == f"node_modules/{n}" or k.endswith(f"/node_modules/{n}") for n in names)]
    if still:
        raise ValueError(f"still needed by another package: {', '.join(still)}")
    return gone


def clean_npm(dest: Path, names) -> int:
    """Apply drop_from_package_json / drop_from_lock to the exported NPM_TREES. Returns the number of lockfile entries removed."""
    removed = 0
    if not names:
        return 0
    for tree in NPM_TREES:
        pkg, lock = Path(dest) / tree / "package.json", Path(dest) / tree / "package-lock.json"
        if pkg.exists():
            doc = json.loads(pkg.read_text(encoding="utf-8"))
            pkg.write_text(json.dumps(drop_from_package_json(doc, names), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if lock.exists():
            doc = json.loads(lock.read_text(encoding="utf-8"))
            removed += len(drop_from_lock(doc, names))
            lock.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return removed


def check_clients(public: Path, rules_path: Path = CLIENTS) -> int:
    """Fail when a client or project name from the private list is in the public tree (content or path)."""
    rules = client_rules(rules_path)
    if not rules:
        print("check-clients: no client list (scripts/client_names.tsv or LEAK_SCAN_CLIENT_NAMES); skipped")
        return 0
    public = Path(public)
    hits = []
    for path in public.rglob("*"):
        if not path.is_file() or "node_modules" in path.parts or ".git" in path.parts:
            continue
        rel = path.relative_to(public).as_posix()
        if any(rx.search(rel) for rx, _ in rules):
            hits.append(f"{rel}: (file name)")
        text = _read_text(path)
        if text is None:
            continue
        for rx, _ in rules:
            for m in rx.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                hits.append(f"{rel}:{line}: {m.group(0)}")
    for h in hits[:200]:
        print("CLIENT NAME", h)
    print(f"check-clients: {len(hits)} client/project name(s) in the public tree")
    return 1 if hits else 0


# ── references to private paths ──────────────────────────────────────────────

def _module_names(rel: str) -> set[str]:
    """The names a file is imported or run by: python dotted module names (with and without backend.), the path."""
    names = {rel}
    if rel.endswith(".py"):
        mod = rel[:-3].replace("/", ".")
        names |= {mod, mod.removesuffix(".__init__")}
        if mod.startswith("backend."):
            names |= {mod[len("backend."):], mod[len("backend."):].removesuffix(".__init__")}
    stem = Path(rel).name
    for suffix in (".mjs", ".ts", ".js", ".tsx", ".jsx"):
        if stem.endswith(suffix):
            names.add(stem[: -len(suffix)])     # a JS specifier names the file without its directory
    return names


# files that may name private paths as data (the leak scan's own allow-list of reference data)
EXEMPT = {"scripts/leak_scan.sh", "scripts/public_data_leak_allowlist.json", "scripts/public_build.py",
          "scripts/private_paths.txt", "scripts/reader_classification.txt"}


def _py_imports(text: str):
    """(module, line, guarded) for every import in a Python file, at any depth. guarded: inside a try whose handler
    catches ImportError (the public build simply goes without it), or a pytest.importorskip(...) call."""
    import ast
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def guarded(node):
        n = node
        while n in parents:
            p = parents[n]
            if isinstance(p, ast.Try) and n in p.body and any(
                    h.type is None or "ImportError" in ast.unparse(h.type) or "ModuleNotFoundError" in ast.unparse(h.type)
                    for h in p.handlers):
                return True
            n = p
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name, node.lineno, guarded(node)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module, node.lineno, guarded(node)
            for a in node.names:
                yield f"{node.module}.{a.name}", node.lineno, guarded(node)
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "importorskip" and node.args \
                and isinstance(node.args[0], ast.Constant):
            yield str(node.args[0].value), node.lineno, True


_PY_IMPORT = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import\s+([\w.,\s()*]+)|import\s+([\w.,\s]+))", re.M)
_STRING = re.compile(r"""["']([^"'\n]{2,200})["']""")


def _private_target(public: Path, path: Path, spec: str, private_set: set, pats: list) -> str | None:
    """The private file a path-like string names: resolved against the file's folder or the repository root, with
    the usual script extensions; None when it names no private file."""
    exts = ("", ".mjs", ".ts", ".js", ".tsx", ".jsx", ".py", ".json")
    for base in (path.parent, public):
        try:
            target = (base / spec).resolve()
            rel = target.relative_to(public.resolve()).as_posix()
        except (ValueError, OSError):
            continue
        for ext in exts:
            cand = rel + ext
            if cand in private_set or (is_private(cand, pats) and (ROOT / cand).exists()):
                return cand
    return None


def check_imports(public: Path) -> int:
    public = Path(public)
    pats = private_patterns()
    private = [rel for rel in tracked() if is_private(rel, pats)]
    py_private: dict[str, str] = {}
    js_private: dict[str, str] = {}
    for rel in private:
        for n in _module_names(rel):
            if rel.endswith(".py") and "." in n and "/" not in n:
                py_private[n] = rel
            elif rel.endswith(".py") and "/" not in n and not n.endswith(".py"):
                py_private[n] = rel
            elif not rel.endswith(".py"):
                js_private[n] = rel
    # top-level private python module names (a private package): any import of it or below it
    py_roots = {n for n in py_private}
    private_set = set(private)
    problems = []
    for path in public.rglob("*"):
        if not path.is_file() or path.suffix not in {".py", ".mjs", ".js", ".ts", ".tsx", ".jsx", ".sh", ".json", ".yml"}:
            continue
        if "node_modules" in path.parts:
            continue
        rel = path.relative_to(public).as_posix()
        text = path.read_text(errors="ignore")
        guarded_lines: set = set()
        if path.suffix == ".py":
            for mod, line, guarded in _py_imports(text):
                for cand in {mod, mod.removeprefix("backend.")}:
                    if cand in py_roots and not guarded:
                        problems.append(f"{rel}:{line}: imports {cand} ({py_private[cand]})")
                if guarded:
                    guarded_lines.add(line)
        if rel in EXEMPT:
            continue
        for lineno, line_text in enumerate(text.splitlines(), 1):
          if lineno in guarded_lines or "importorskip(" in line_text or "public-build: optional" in line_text:
              continue
          for s in _STRING.findall(line_text):
            s2 = s.strip().removeprefix("-m ").split(":")[0]
            for cand in {s2, s2.removeprefix("backend."), s2.lstrip("./")}:
                if cand in py_roots and "." in cand:
                    problems.append(f"{rel}:{lineno}: names module {cand!r} ({py_private[cand]})")
            if "/" in s and not s.startswith(("http", "/")) and " " not in s:
                hit = _private_target(public, path, s, private_set, pats)
                if hit:
                    problems.append(f"{rel}:{lineno}: refers to {s!r} ({hit})")
    for p in sorted(set(problems)):
        print("PRIVATE REFERENCE", p)
    print(f"check-imports: {len(set(problems))} reference(s) to private paths")
    return 1 if problems else 0


def check_classified() -> int:
    listed = {}
    for line in _patterns(CLASSIFICATION):
        kind, _, path = line.partition(" ")
        listed[path.strip()] = kind
    missing = [rel for rel in tracked() if rel.startswith(CLASSIFIED) and not rel.endswith((".md", "__init__.py"))
               and rel not in listed and not is_private(rel, _patterns(MANIFEST))]
    bad = [p for p, k in listed.items() if k not in ("public", "private")]
    for rel in missing:
        print("UNCLASSIFIED", rel)
    for p in bad:
        print("BAD CLASS", p)
    print(f"check-classified: {len(missing)} unclassified reader file(s)")
    return 1 if missing or bad else 0


def test(public: Path) -> int:
    public = Path(public)
    env = {**os.environ, "OTP_STANDIN_MODE": "replay"}
    if CLIENTS.exists():
        env["LEAK_SCAN_CLIENT_NAMES"] = str(CLIENTS)      # the leak scan checks client names with the private list
    env.pop("OTP_TEST_INDEXER_STANDIN", None)
    steps = [
        ("backend tests", [sys.executable, "-m", "pytest", "-q", "-n", "auto", "-p", "no:cacheprovider"], public / "backend"),
        ("frontend build", ["npm", "run", "build"], public / "frontend"),
    ]
    node_modules = ROOT / "frontend" / "node_modules"
    if node_modules.is_dir() and not (public / "frontend" / "node_modules").exists():
        os.symlink(node_modules, public / "frontend" / "node_modules")
    mcp_modules = ROOT / "mcp" / "node_modules"
    if mcp_modules.is_dir() and not (public / "mcp" / "node_modules").exists():
        os.symlink(mcp_modules, public / "mcp" / "node_modules")
    # staged in its own repository first, as the release commit will be: the leak scan and the tests that list
    # tracked files (git ls-files) see the public tree, not nothing
    if not (public / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=public, check=True)
    subprocess.run(["git", "add", "-A"], cwd=public, check=True)          # node_modules: ignored by .gitignore
    failed = 0
    for name, cmd, cwd in steps:
        print(f"== {name}", flush=True)
        if subprocess.run(cmd, cwd=cwd, env=env).returncode:
            print(f"FAILED: {name}")
            failed += 1
    print("== node suites", flush=True)
    for f in sorted((public / "scripts").glob("test_*.mjs")):
        if subprocess.run(["node", str(f)], cwd=public, env=env, capture_output=True).returncode:
            print(f"FAILED: {f.name}")
            failed += 1
    print("== leak scan", flush=True)
    listed = subprocess.run(["git", "ls-files"], cwd=public, capture_output=True, text=True).stdout.splitlines()
    if len(listed) < 100:
        print(f"FAILED: leak scan would see only {len(listed)} files")
        failed += 1
    elif subprocess.run(["bash", "scripts/leak_scan.sh"], cwd=public, env=env).returncode:
        print("FAILED: leak scan")
        failed += 1
    print(f"public build tests: {failed} failed step(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "export":
        export(Path(sys.argv[2]))
        sys.exit(0)
    if cmd == "check-imports":
        sys.exit(check_imports(Path(sys.argv[2])))
    if cmd == "check-clients":
        sys.exit(check_clients(Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) > 3 else CLIENTS))
    if cmd == "check-classified":
        sys.exit(check_classified())
    if cmd == "test":
        sys.exit(test(Path(sys.argv[2])))
    print(__doc__)
    sys.exit(2)
