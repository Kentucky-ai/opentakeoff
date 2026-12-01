#!/usr/bin/env python3
"""Check that desktop/requirements.lock installs from wheels on every bundle target (no source builds).

    check_lock_wheels.py [--lock desktop/requirements.lock] [--json report.json]

For each target (Windows x64, macOS arm64 and x86_64 at the bundle's minimum macOS, Linux x86_64/aarch64 with
glibc 2.31+, CPython 3.12) it evaluates each pin's environment marker, then asks PyPI which files that exact version
publishes and whether one of them is a wheel this target accepts (by `packaging.tags`), and whose sha256 is among
the hashes in the lock. Prints the problems per target and exits non-zero when any target has one. Needs network
access to pypi.org and the `packaging` module.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from functools import lru_cache
from pathlib import Path

from packaging.markers import Marker
from packaging.tags import Tag, compatible_tags, cpython_tags, mac_platforms
from packaging.utils import parse_wheel_filename

ROOT = Path(__file__).resolve().parents[2]
CONF = ROOT / "desktop" / "src-tauri" / "tauri.conf.json"


def macos_minimum() -> tuple[int, int]:
    raw = json.loads(CONF.read_text())["bundle"]["macOS"]["minimumSystemVersion"]
    major, minor, *_ = (int(x) for x in (raw + ".0").split("."))
    return major, minor


def targets() -> dict[str, tuple[dict, list[str]]]:
    """name -> (marker environment, accepted platform tags in preference order)."""
    base = {"implementation_name": "cpython", "platform_python_implementation": "CPython",
            "python_version": "3.12", "python_full_version": "3.12.13", "extra": ""}
    mac = macos_minimum()
    linux = lambda arch: [f"manylinux_2_{m}_{arch}" for m in range(31, 4, -1)] + \
        ([f"manylinux2014_{arch}"] if arch in ("x86_64", "aarch64") else []) + [f"manylinux2010_{arch}", f"manylinux1_{arch}"] * (arch == "x86_64")
    return {
        "windows-x86_64": ({**base, "sys_platform": "win32", "platform_system": "Windows", "os_name": "nt",
                            "platform_machine": "AMD64"}, ["win_amd64"]),
        "macos-aarch64": ({**base, "sys_platform": "darwin", "platform_system": "Darwin", "os_name": "posix",
                           "platform_machine": "arm64"}, list(mac_platforms(mac, "arm64"))),
        "macos-x86_64": ({**base, "sys_platform": "darwin", "platform_system": "Darwin", "os_name": "posix",
                          "platform_machine": "x86_64"}, list(mac_platforms(mac, "x86_64"))),
        "linux-x86_64": ({**base, "sys_platform": "linux", "platform_system": "Linux", "os_name": "posix",
                          "platform_machine": "x86_64"}, linux("x86_64")),
        "linux-aarch64": ({**base, "sys_platform": "linux", "platform_system": "Linux", "os_name": "posix",
                           "platform_machine": "aarch64"}, linux("aarch64")),
    }


def parse_lock(path: Path) -> list[tuple[str, str, Marker | None, set[str]]]:
    pins, current = [], None
    for line in path.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;\\]+)\s*(?:;\s*([^\\]+?))?\s*\\?$", line)
        if m:
            current = (m.group(1).lower(), m.group(2), Marker(m.group(3)) if m.group(3) else None, set())
            pins.append(current)
            continue
        h = re.search(r"--hash=sha256:([0-9a-f]{64})", line)
        if h and current:
            current[3].add(h.group(1))
    return pins


@lru_cache(maxsize=None)
def release_files(name: str, version: str) -> tuple[tuple[str, str], ...]:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=60) as r:
        data = json.load(r)
    return tuple((f["filename"], f["digests"]["sha256"]) for f in data["urls"])


def accepted_tags(platforms: list[str]) -> set[Tag]:
    tags = set(cpython_tags((3, 12), platforms=platforms))
    tags |= set(compatible_tags((3, 12), "cp312", platforms=platforms))
    return tags


def check(lock: Path) -> dict[str, list[str]]:
    pins = parse_lock(lock)
    problems: dict[str, list[str]] = {}
    for name, (env, platforms) in targets().items():
        ok_tags = accepted_tags(platforms)
        missing = []
        for pkg, version, marker, hashes in pins:
            if marker is not None and not marker.evaluate(env):
                continue
            wheels = [(fn, sha) for fn, sha in release_files(pkg, version) if fn.endswith(".whl")]
            usable = [fn for fn, sha in wheels if sha in hashes and set(parse_wheel_filename(fn)[3]) & ok_tags]
            if not usable:
                missing.append(f"{pkg}=={version}")
        problems[name] = missing
    return problems


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lock", type=Path, default=ROOT / "desktop" / "requirements.lock")
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    problems = check(a.lock)
    major, minor = macos_minimum()
    for name, missing in problems.items():
        note = f" (macOS {major}.{minor}+)" if name.startswith("macos") else ""
        print(f"{'ok  ' if not missing else 'FAIL'} {name}{note}: " + ("all wheels available" if not missing else ", ".join(missing)))
    if a.json:
        a.json.write_text(json.dumps(problems, indent=2) + "\n")
    return 1 if any(problems.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
