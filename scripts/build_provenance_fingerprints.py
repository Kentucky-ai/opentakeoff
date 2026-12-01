#!/usr/bin/env python3
"""Hash marked upstream files without displaying or copying their contents.

Run only against the pinned default-branch checkout. Output is a JSON object
recording the normalization version and an array of hash arrays, one per source
file. There are no paths, names or code in the file. (The committed corpus
predates the version field: a bare array is read as normalization 1.) After a
rebuild, rebuild the OpenTakeoff allowlist too: scripts/provenance_opentakeoff.py.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from check_provenance import NORMALIZATION, ROOT, SOURCE_SUFFIXES, SOURCE_TAGS, fingerprints

SOURCE_COMMIT = "e019c60e709e7c7310b1b2f8d3e018c1c7ff7dd9"


def build(source: Path, output: Path) -> tuple[int, int]:
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=source,
                              capture_output=True, text=True, check=True).stdout.strip()
    if revision != SOURCE_COMMIT:
        raise ValueError("source must be at the pinned revision")
    subprocess.run(["git", "merge-base", "--is-ancestor", SOURCE_COMMIT, "origin/main"],
                   cwd=source, check=True, capture_output=True)
    # Verify the working tree has not modified fingerprint inputs.
    status = subprocess.run(["git", "status", "--porcelain", "--", "opentakeoff"],
                            cwd=source, capture_output=True, text=True, check=True)
    if status.stdout:
        raise ValueError("source working tree is modified")
    listing = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "-z", SOURCE_COMMIT, "--", "opentakeoff"],
        cwd=source, capture_output=True, check=True,
    )
    groups = []
    for name in sorted(listing.stdout.split(b"\0")):
        if not name:
            continue
        path = source / name.decode("utf-8")
        if path.suffix not in SOURCE_SUFFIXES:
            continue
        if not path.is_file():
            raise ValueError("source checkout is incomplete")
        if path.is_symlink():
            raise ValueError("source contains a symlink")
        data = path.read_bytes()
        if SOURCE_TAGS.search(data):
            group = sorted(fingerprints(data.decode("utf-8"), path.suffix, NORMALIZATION))
            if group:
                groups.append(group)
    if not groups:
        raise ValueError("no marked source files found")
    groups.sort()
    output.write_text(json.dumps({"normalization": NORMALIZATION, "groups": groups},
                                 separators=(",", ":")) + "\n")
    return len(groups), sum(map(len, groups))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "scripts/provenance_fingerprints.json")
    args = parser.parse_args()
    try:
        files, windows = build(args.source.resolve(), args.output)
    except (OSError, ValueError, subprocess.SubprocessError):
        print("fingerprint build failed: verify pinned, clean default-branch checkout", file=sys.stderr)
        return 1
    print(f"fingerprinted {files} files / {windows} windows; no source content displayed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
