#!/usr/bin/env python3
"""Write the Tauri updater manifest (latest.json / beta.json) for one release.

    make_update_manifest.py --version 0.2.0 --base-url https://github.com/OWNER/REPO/releases/download/v0.2.0 \\
        --notes "..." --out dist/latest.json dist/

It scans the given folders for updater artifacts that have a detached signature next to them (`<file>.sig`, written
by `tauri build` when TAURI_SIGNING_PRIVATE_KEY is set) and maps each to the updater's platform keys:

    *.AppImage                 linux-<arch>, linux-<arch>-appimage
    *.deb                      linux-<arch>-deb
    *.app.tar.gz               darwin-<arch>, darwin-<arch>-app   (arch from the file name: aarch64 / x86_64)
    *-setup.exe (NSIS)         windows-<arch>, windows-<arch>-nsis
    *.msi                      windows-<arch>-msi

The plain `<os>-<arch>` key points at the default installer of each OS (AppImage, the .app, NSIS); the app asks
for `<os>-<arch>-<installer>` first, so a .deb or .msi install updates itself in kind. Standard library only.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from urllib.parse import quote

ARCH_WORDS = {
    "aarch64": "aarch64", "arm64": "aarch64",
    "x86_64": "x86_64", "x64": "x86_64", "amd64": "x86_64",
}


def arch_of(name: str) -> str | None:
    low = name.lower().replace("-", "_")
    for token in sorted(ARCH_WORDS, key=len, reverse=True):
        if f"_{token}" in low or f"{token}_" in low or f".{token}." in low:
            return ARCH_WORDS[token]
    return None


def classify(path: Path) -> list[str]:
    """Updater platform keys for one artifact (empty: not an updater artifact)."""
    name = path.name
    arch = arch_of(name)
    if name.endswith(".AppImage"):
        arch = arch or "x86_64"
        return [f"linux-{arch}", f"linux-{arch}-appimage"]
    if name.endswith(".deb"):
        return [f"linux-{arch or 'x86_64'}-deb"]
    if name.endswith(".app.tar.gz"):
        if not arch:
            raise SystemExit(f"{name}: macOS updater archives must name their arch (…_aarch64.app.tar.gz)")
        return [f"darwin-{arch}", f"darwin-{arch}-app"]
    if name.endswith("-setup.exe"):
        arch = arch or "x86_64"
        return [f"windows-{arch}", f"windows-{arch}-nsis"]
    if name.endswith(".msi"):
        return [f"windows-{arch or 'x86_64'}-msi"]
    return []


def build_manifest(version: str, base_url: str, folders: list[Path], notes: str = "", pub_date: str | None = None) -> dict:
    platforms: dict[str, dict] = {}
    for folder in folders:
        for sig in sorted(folder.rglob("*.sig")):
            artifact = sig.with_name(sig.name[: -len(".sig")])
            if not artifact.is_file():
                continue
            for key in classify(artifact):
                if key in platforms:
                    raise SystemExit(f"two artifacts for {key}: {platforms[key]['url']} and {artifact.name}")
                platforms[key] = {
                    "signature": sig.read_text().strip(),
                    "url": f"{base_url.rstrip('/')}/{quote(artifact.name)}",
                }
    if not platforms:
        raise SystemExit("no signed updater artifacts found (is TAURI_SIGNING_PRIVATE_KEY set for the build?)")
    return {
        "version": version.lstrip("v"),
        "notes": notes,
        "pub_date": pub_date or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": dict(sorted(platforms.items())),
    }


def require_complete(manifest: dict, folder: Path) -> None:
    """Block a partial stable release before creating the GitHub release."""
    version = manifest["version"]
    required = {
        "darwin-aarch64": "aarch64.app.tar.gz",
        "darwin-x86_64": "x86_64.app.tar.gz",
        "windows-x86_64": "x64-setup.exe",
        "windows-x86_64-msi": "x64_en-US.msi",
        "linux-x86_64": "amd64.AppImage",
        "linux-x86_64-deb": "amd64.deb",
    }
    for key, suffix in required.items():
        name = f"OpenTakeoff_{version}_{suffix}"
        entry = manifest["platforms"].get(key)
        if not entry or not entry["signature"] or not entry["url"].endswith("/" + name):
            raise SystemExit(f"missing or incorrectly named signed update for {key}: {name}")
        if not (folder / name).stat().st_size:
            raise SystemExit(f"empty update: {name}")
    for arch in ("aarch64", "x64"):
        dmg = folder / f"OpenTakeoff_{version}_{arch}.dmg"
        if not dmg.is_file() or not dmg.stat().st_size:
            raise SystemExit(f"missing or empty installer: {dmg.name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--require-complete", action="store_true", help="check all stable installers in one folder")
    parser.add_argument("--version", required=True)
    parser.add_argument("--base-url", required=True, help="where the release assets are downloaded from")
    parser.add_argument("--notes", default="")
    parser.add_argument("--pub-date")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("folders", nargs="+", type=Path)
    args = parser.parse_args(argv)
    manifest = build_manifest(args.version, args.base_url, args.folders, args.notes, args.pub_date)
    if args.require_complete:
        if len(args.folders) != 1:
            parser.error("--require-complete needs a single distribution folder")
        require_complete(manifest, args.folders[0])
    args.out.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"wrote {args.out}: {', '.join(manifest['platforms'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
