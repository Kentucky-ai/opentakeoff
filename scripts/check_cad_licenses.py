#!/usr/bin/env python3
"""Verify the converter's locked NuGet graph, actual archives and MIT notices."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "backend/reading/dwg2dxf"


def digest(path, algorithm):
    value = hashlib.new(algorithm)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value


def check(packages, assets):
    manifest = json.loads((PROJECT / "licenses.json").read_text())
    lock = json.loads((PROJECT / "packages.lock.json").read_text())
    resolved = json.loads(assets.read_text())
    expected = {(p["package"].lower(), p["version"]): p for p in manifest["packages"]}
    actual = {tuple(name.lower().rsplit("/", 1)) for name, value in resolved["libraries"].items()
              if value["type"] == "package"}
    for framework in resolved["project"]["frameworks"].values():
        for dependency in framework.get("downloadDependencies", []):
            bounds = dependency["version"].strip("[]").split(",")
            if len(bounds) != 2 or bounds[0].strip() != bounds[1].strip():
                raise ValueError("runtime download dependency must have an exact version")
            actual.add((dependency["name"].lower(), bounds[0].strip()))
    if actual != set(expected):
        raise ValueError("resolved NuGet graph differs from the reviewed inventory")
    for (name, version), record in expected.items():
        folder = packages / name / version
        nuspec = folder / f"{name}.nuspec"
        nodes = {node.tag.split("}")[-1]: node for node in ET.parse(nuspec).getroot().iter()}
        if nodes["id"].text.lower() != name or nodes["version"].text != version:
            raise ValueError("package identity mismatch")
        if nodes["license"].text != "MIT" or nodes["license"].get("type") != "expression":
            raise ValueError("converter package is not the reviewed MIT distribution")
        if digest(nuspec, "sha256").hexdigest() != record["nuspec_sha256"]:
            raise ValueError("package licensing metadata changed")
        metadata = json.loads((folder / ".nupkg.metadata").read_text())
        if metadata["contentHash"] != record["restore_content_hash"]:
            raise ValueError("normalized NuGet content hash changed")
        archive = folder / f"{name}.{version}.nupkg"
        if base64.b64encode(digest(archive, "sha512").digest()).decode() != record["archive_sha512"]:
            raise ValueError("NuGet archive checksum changed")
    for framework in lock["dependencies"].values():
        for name, package in framework.items():
            record = expected.get((name.lower(), package["resolved"]))
            if not record or package["contentHash"] != record["restore_content_hash"]:
                raise ValueError("lockfile differs from the reviewed package content")
    actual_notices = {str(path.relative_to(PROJECT)) for path in (PROJECT / "notices").iterdir()}
    if actual_notices != set(manifest["notices"]):
        raise ValueError("converter notice inventory has unreviewed or missing files")
    for name, expected_hash in manifest["notices"].items():
        if not name.startswith("notices/") or not name.endswith(".txt"):
            raise ValueError("notice inventory contains a non-notice path")
        if digest(PROJECT / name, "sha256").hexdigest() != expected_hash:
            raise ValueError("distributed converter notice changed")
    return {"passed": True, "packages": len(expected), "notice_files": len(manifest["notices"]),
            "sdk": manifest["sdk"], "runtime": manifest["runtime"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", type=Path, required=True)
    parser.add_argument("--assets", type=Path, default=PROJECT / "obj/project.assets.json")
    args = parser.parse_args()
    print(json.dumps(check(args.packages, args.assets)))
