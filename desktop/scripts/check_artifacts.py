#!/usr/bin/env python3
"""Fail when a folder about to be uploaded as a CI or release artifact holds a loose macOS ``.app`` folder.

Why (founder retest 2026-11-28): the CI build uploaded desktop/src-tauri/target/release/bundle/, loose OpenTakeoff.app
included. upload-artifact zips it without hidden folders (the app's bundled Python keeps PIL/.dylibs there) and without
symlinks and permissions, so the downloaded app crashed on start with libtiff missing. A macOS app ships as the .dmg (it
keeps everything), or as the updater's .app.tar.gz; to put a .app in a zip, archive it with
``ditto -c -k --keepParent OpenTakeoff.app OpenTakeoff.app.zip``. Nothing else is judged here.

    python3 desktop/scripts/check_artifacts.py DIR [DIR ...]
"""
from __future__ import annotations

import sys
from pathlib import Path


def loose_apps(root: Path) -> list[Path]:
    """Every ``*.app`` DIRECTORY under root (a ``.app.tar.gz`` or ``.app.zip`` file is an archive, and fine)."""
    return sorted(p for p in root.rglob("*") if p.is_dir() and p.name.lower().endswith(".app"))


def check(root: Path) -> list[str]:
    if not root.exists():
        return [f"{root}: nothing to upload (the folder does not exist)"]
    return [f"{p}: a loose macOS .app in an artifact loses its hidden folders (PIL/.dylibs) and crashes on start; "
            f"ship the .dmg, or archive it with: ditto -c -k --keepParent {p.name} {p.name}.zip" for p in loose_apps(root)]


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    problems = [msg for arg in argv for msg in check(Path(arg))]
    for msg in problems:
        print(f"::error::{msg}" if "GITHUB_ACTIONS" in __import__("os").environ else f"error: {msg}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
