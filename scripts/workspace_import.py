#!/usr/bin/env python3
"""Open a workspace export (Settings → Download everything, or scripts/workspace_export.py) as a fresh
files-mode workspace.

  workspace_import.py EXPORT.zip DEST

DEST must be missing or empty. Every file's size and sha256 is checked against the export's manifest
as it is written; on any mismatch nothing is left behind. Then start the app on it:

  SPLINE_WORKSPACE=DEST OTP_COLLAB_STORE=files ...

Seat passwords are never exported: every seat must be given a new password (scripts/otp_user.py)
before it can sign in. Provider keys and mailbox connections were not exported either; enter them
again in Settings.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import workspace_export  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("export", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    try:
        result = workspace_export.import_export(args.export, args.destination)
    except (workspace_export.WorkspaceImportError, OSError, ValueError, KeyError, __import__("zipfile").BadZipFile) as error:
        print(f"!! import failed: {error}", file=sys.stderr)
        return 1
    print(f"imported {result['projects']} project(s), {result['files']} file(s), {result['bytes']} bytes "
          f"into {result['destination']} (export of {result['export_created']})")
    if any(item.get("path") == "otp_users.json" for item in result["redacted"]):
        print("seat passwords were not exported: set a new one for each seat with scripts/otp_user.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
