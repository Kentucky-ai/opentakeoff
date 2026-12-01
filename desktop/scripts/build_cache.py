"""Helpers that make desktop/scripts/assemble-resources.sh incremental (stdlib only; Python 3.9+, the macOS CLT one).

  build_cache.py key [--str TEXT]... [--file PATH]... [--tree DIR]... [--skip NAME]...
      print a sha256 over the given strings, file contents and directory trees (relative path, executable bit and
      content of every file; symlink targets). A missing file or tree hashes as "missing", so creating it changes the
      key. --skip leaves out directories or files of that name anywhere in a tree (node_modules, __pycache__).
  build_cache.py fresh <stamp dir> <stage> <key> [<output path>]...
      exit 0 when <stage>'s stamp holds <key> and every output path exists, else 1
  build_cache.py done <stamp dir> <stage> <key>      record the stage as built from <key>
  build_cache.py clear <stamp dir> <stage>           forget the stage (before rebuilding it, so an interrupted run redoes it)
  build_cache.py sync <src> <dst> [--keep REL]... [--keep-name NAME]...
      make <dst> a mirror of <src>: copy what is missing or differs (type, size, mtime, mode), keeping mtimes, and
      delete what <src> lacks, except the relative paths given with --keep and entries named --keep-name (left as they
      are). Unchanged files are not touched, so their mtimes stay and Cargo/Tauri see nothing new.
  build_cache.py prune-pyc <dir>...
      remove __pycache__/*.pyc whose source .py is gone (a kept __pycache__ would otherwise ship stale bytecode)
  build_cache.py replace-if-changed <new file> <dest>
      move <new file> over <dest> only when the contents differ (else delete it), so an unchanged dest keeps its mtime
"""
from __future__ import annotations

import hashlib
import os
import shutil
import stat
import sys
from pathlib import Path

CHUNK = 1 << 20


def _file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _walk(root: Path, skip: set[str]):
    """Yield (relative posix path, entry path) for every file and symlink under root, sorted, pruning skipped names."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip and not os.path.islink(os.path.join(dirpath, d)))
        base = Path(dirpath)
        links = [d for d in os.listdir(dirpath) if d not in skip and os.path.islink(os.path.join(dirpath, d))
                 and os.path.isdir(os.path.join(dirpath, d))]
        for name in sorted(set(filenames) | set(links)):
            if name in skip:
                continue
            p = base / name
            yield p.relative_to(root).as_posix(), p


def tree_digest(root: Path, skip: set[str]) -> str:
    h = hashlib.sha256()
    if not root.is_dir():
        h.update(b"missing")
        return h.hexdigest()
    for rel, p in _walk(root, skip):
        if p.is_symlink():
            entry = f"L {rel} {os.readlink(p)}"
        else:
            mode = p.stat().st_mode
            entry = f"F {rel} {'x' if mode & stat.S_IXUSR else '-'} {_file_digest(p)}"
        h.update(entry.encode("utf-8", "surrogateescape") + b"\0")
    return h.hexdigest()


def key(args: list[str]) -> str:
    h = hashlib.sha256()
    skip: set[str] = set()
    parts: list[tuple[str, str]] = []
    it = iter(args)
    for flag in it:
        try:
            value = next(it)
        except StopIteration:
            raise SystemExit(f"{flag} needs a value")
        if flag == "--skip":
            skip.add(value)
        elif flag in ("--str", "--file", "--tree"):
            parts.append((flag, value))
        else:
            raise SystemExit(f"unknown key argument: {flag}")
    for flag, value in parts:
        if flag == "--str":
            digest = hashlib.sha256(value.encode()).hexdigest()
        elif flag == "--file":
            p = Path(value)
            digest = _file_digest(p) if p.is_file() else "missing"
        else:
            digest = tree_digest(Path(value), skip)
        h.update(f"{flag}\0{digest}\0".encode())
    return h.hexdigest()


def _stamp(stamps: str, stage: str) -> Path:
    return Path(stamps) / f"{stage}.stamp"


def fresh(stamps: str, stage: str, want: str, outputs: list[str]) -> bool:
    try:
        have = _stamp(stamps, stage).read_text().strip()
    except OSError:
        return False
    return have == want and all(os.path.lexists(o) for o in outputs)


def done(stamps: str, stage: str, value: str) -> None:
    p = _stamp(stamps, stage)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(value + "\n")
    os.replace(tmp, p)


def clear(stamps: str, stage: str) -> None:
    try:
        _stamp(stamps, stage).unlink()
    except FileNotFoundError:
        pass


def _remove(p: Path) -> None:
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    else:
        p.unlink()


def _same(s: os.stat_result, d: os.stat_result) -> bool:
    return (stat.S_IFMT(s.st_mode) == stat.S_IFMT(d.st_mode) and s.st_size == d.st_size
            and s.st_mtime_ns == d.st_mtime_ns and stat.S_IMODE(s.st_mode) == stat.S_IMODE(d.st_mode))


def sync(src: Path, dst: Path, keep: set[str], keep_names: set[str]) -> tuple[int, int]:
    """Mirror src into dst. Returns (copied, removed)."""
    copied = removed = 0
    dst.mkdir(parents=True, exist_ok=True)

    def walk(s: Path, d: Path, rel: str) -> None:
        nonlocal copied, removed
        src_names = set(os.listdir(s))
        for name in sorted(os.listdir(d)):
            r = f"{rel}{name}"
            if name not in src_names and r not in keep and name not in keep_names:
                _remove(d / name)
                removed += 1
        for name in sorted(src_names):
            r = f"{rel}{name}"
            sp, dp = s / name, d / name
            ss = os.lstat(sp)
            try:
                ds = os.lstat(dp)
            except FileNotFoundError:
                ds = None
            if stat.S_ISDIR(ss.st_mode):
                if ds is not None and not stat.S_ISDIR(ds.st_mode):
                    _remove(dp)
                    removed += 1
                    ds = None
                if ds is None:
                    dp.mkdir()
                if ds is None or stat.S_IMODE(ds.st_mode) != stat.S_IMODE(ss.st_mode):
                    os.chmod(dp, stat.S_IMODE(ss.st_mode))
                # a directory's own mtime is left alone: it changes only when entries come or go, so a rebuild
                # that changes nothing gives Cargo's rerun-if-changed scan of the resources nothing new
                walk(sp, dp, r + "/")
                continue
            if ds is not None and stat.S_ISLNK(ss.st_mode) and stat.S_ISLNK(ds.st_mode):
                if os.readlink(sp) == os.readlink(dp):
                    continue
            elif ds is not None and _same(ss, ds):
                continue
            if ds is not None:
                _remove(dp)
            if stat.S_ISLNK(ss.st_mode):
                os.symlink(os.readlink(sp), dp)
            else:
                shutil.copy2(sp, dp)
            copied += 1

    walk(src, dst, "")
    return copied, removed


def prune_pyc(root: Path) -> int:
    n = 0
    for cache in list(root.rglob("__pycache__")):
        if not cache.is_dir():
            continue
        for pyc in cache.glob("*.pyc"):
            stem = pyc.name.split(".", 1)[0]
            if not (cache.parent / f"{stem}.py").exists():
                pyc.unlink()
                n += 1
        if not any(cache.iterdir()):
            cache.rmdir()
    return n


def replace_if_changed(new: Path, dest: Path) -> bool:
    if dest.is_file() and _file_digest(new) == _file_digest(dest):
        new.unlink()
        return False
    os.replace(new, dest)
    return True


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "key":
        print(key(rest))
    elif cmd == "fresh":
        return 0 if fresh(rest[0], rest[1], rest[2], rest[3:]) else 1
    elif cmd == "done":
        done(rest[0], rest[1], rest[2])
    elif cmd == "clear":
        clear(rest[0], rest[1])
    elif cmd == "sync":
        keep: set[str] = set()
        names: set[str] = set()
        it = iter(rest[2:])
        for flag in it:
            if flag not in ("--keep", "--keep-name"):
                raise SystemExit(f"unknown sync argument: {flag}")
            (keep if flag == "--keep" else names).add(next(it))
        copied, removed = sync(Path(rest[0]), Path(rest[1]), keep, names)
        print(f"   synced {rest[1]}: {copied} copied, {removed} removed")
    elif cmd == "prune-pyc":
        for d in rest:
            prune_pyc(Path(d))
    elif cmd == "replace-if-changed":
        replace_if_changed(Path(rest[0]), Path(rest[1]))
    else:
        print(f"unknown command {cmd}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
