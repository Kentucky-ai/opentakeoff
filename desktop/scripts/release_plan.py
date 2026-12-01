#!/usr/bin/env python3
"""Decide the channel, version and tag of a desktop release build (used by .github/workflows/release.yml).

* tag `vX.Y.Z` (no suffix)   -> stable `X.Y.Z`; must equal the version in tauri.conf.json.
* tag `vX.Y.Z-beta.N`        -> beta pre-release of exactly that version (never marked latest).
* push to main                -> stable `X.Y.(Z+<run>)` (owner 2026-12-01: every merge to main updates the installed apps):
  newer than the last one, tag `vX.Y.(Z+<run>)`, published as latest.json.
* dispatch beta                -> beta `X.Y.(Z+1)-beta.<run>`: newer than the last stable `X.Y.Z` (released
  from the same tauri.conf version), older than the next stable.
* dispatch stable              -> stable from tauri.conf's version (tag `vX.Y.Z`).

The MSI (WiX) cannot carry a semver pre-release, so it gets `X.Y.(Z+1).<run>` (each field within MSI limits).
Writes `key=value` lines for $GITHUB_OUTPUT.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def plan(event: str, ref_type: str, ref_name: str, base_version: str, run_number: int, dispatch_channel: str = "") -> dict:
    m = SEMVER.match(base_version)
    if not m:
        raise SystemExit(f"tauri.conf.json version {base_version!r} must be plain X.Y.Z")
    major, minor, patch = (int(x) for x in m.groups())
    if major > 255 or minor > 255 or patch >= 65535:
        raise SystemExit(f"version {base_version} is outside the MSI limits (255.255.65534)")
    pre = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)-beta\.(\d+)", ref_name) if (event == "push" and ref_type == "tag") else None
    if pre:   # a pre-release tag vX.Y.Z-beta.N publishes a beta (pre-release) build of exactly that version
        x, y, z, n = (int(g) for g in pre.groups())
        if x > 255 or y > 255 or z >= 65535 or n >= 65535:
            raise SystemExit(f"tag {ref_name} is outside the MSI limits")
        version = f"{x}.{y}.{z}-beta.{n}"
        return {"channel": "beta", "version": version, "tag": ref_name, "prerelease": "true",
                "manifest": "beta.json", "wix_version": f"{x}.{y}.{z}.{n}"}
    if event == "push" and ref_type == "branch":   # a merge to main: a stable release every installed app updates to
        z = patch + run_number
        if z >= 65535:
            raise SystemExit(f"patch {patch} + run {run_number} is outside the MSI limits: bump the minor version")
        version = f"{major}.{minor}.{z}"
        return {"channel": "stable", "version": version, "tag": f"v{version}", "prerelease": "false",
                "manifest": "latest.json", "wix_version": version}
    if event == "push" and ref_type == "tag":
        if not re.fullmatch(r"v\d+\.\d+\.\d+", ref_name):
            raise SystemExit(f"tag {ref_name!r} is not a stable release tag (vX.Y.Z); pre-release tags are not published")
        channel = "stable"
    elif event == "workflow_dispatch" and dispatch_channel == "stable":
        channel = "stable"
    else:
        channel = "beta"
    if channel == "stable":
        version = base_version
        if ref_type == "tag" and ref_name != f"v{version}":
            raise SystemExit(f"tag {ref_name} does not match tauri.conf.json version {version}: bump it before tagging")
        wix = version
    else:
        build = run_number % 65535
        version = f"{major}.{minor}.{patch + 1}-beta.{run_number}"
        wix = f"{major}.{minor}.{patch + 1}.{build}"
    return {
        "channel": channel,
        "version": version,
        "tag": f"v{version}",
        "prerelease": "true" if channel == "beta" else "false",
        "manifest": "latest.json" if channel == "stable" else "beta.json",
        "wix_version": wix,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--event", required=True)
    p.add_argument("--ref-type", required=True)
    p.add_argument("--ref-name", required=True)
    p.add_argument("--run-number", type=int, required=True)
    p.add_argument("--dispatch-channel", default="")
    p.add_argument("--conf", type=Path, default=Path(__file__).resolve().parents[1] / "src-tauri" / "tauri.conf.json")
    a = p.parse_args(argv)
    base = json.loads(a.conf.read_text())["version"]
    for key, value in plan(a.event, a.ref_type, a.ref_name, base, a.run_number, a.dispatch_channel).items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
