#!/usr/bin/env python3
"""Export a company's WHOLE workspace as one zip (the same code as Settings → Download everything).

  workspace_export.py --out FILE                         this tenant, live: run where the app runs (its
                                                         SPLINE_WORKSPACE, OTP_COLLAB_STORE, DATABASE_URL and R2
                                                         variables); Postgres and R2 are projected back to files
  workspace_export.py --out FILE --workspace DIR         a workspace folder exactly as it is (a stopped tenant's
                                                         volume, or a restored copy); no locks, no database
  workspace_export.py --verify FILE                      check every file of an export against its manifest

The zip and its manifest are described in backend/workspace_export.py; open one with
scripts/workspace_import.py. Prints a one-line summary; never prints file contents or credentials.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import workspace_export  # noqa: E402


def _summary(manifest: dict, out: Path) -> str:
    return (f"exported {manifest['project_count']} project(s), {manifest['file_count']} file(s), "
            f"{manifest['byte_count']} bytes; {len(manifest['excluded'])} path(s) excluded -> {out}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, help="zip to write")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--workspace", type=Path, help="export this workspace folder as it is")
    parser.add_argument("--verify", type=Path, metavar="ZIP", help="verify an existing export and exit")
    args = parser.parse_args(argv)
    try:
        if args.verify:
            manifest = workspace_export.verify_zip(args.verify)
            print(f"OK: {manifest['file_count']} file(s), {manifest['byte_count']} bytes match the manifest")
            return 0
        if not args.out:
            parser.error("--out is required")
        if args.out.exists():
            parser.error(f"{args.out} already exists")
        if args.workspace:
            manifest = workspace_export.export_to_file(args.out, args.workspace, live=False,
                                                       source={"kind": "directory"})
        else:
            manifest = workspace_export.export_to_file(args.out)
    except (workspace_export.ExportError, workspace_export.WorkspaceImportError) as error:
        print(f"!! export failed: {error}", file=sys.stderr)
        return 1
    except Exception as error:   # database errors: the type only, never their text (it can hold URLs)
        print(f"!! export failed: {type(error).__name__}", file=sys.stderr)
        return 1
    print(_summary(manifest, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
