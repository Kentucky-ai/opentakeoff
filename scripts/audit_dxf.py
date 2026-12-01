#!/usr/bin/env python3
"""Strict audit of an OpenTakeoff DXF export — the ruler the writer is held to.

    python scripts/audit_dxf.py <file.dxf | file.zip> [...]

Opens each drawing with ezdxf (a .zip is unpacked per member), runs
``doc.audit()`` and prints the model-space census: entity count by type and
by layer, the layer table, $INSUNITS, and the audit's errors/fixes. Exit 1 on
any audit ERROR (fixes are reported but tolerated — OT's bar is 0 errors
AND 0 fixes; both are printed so the number is on the record).

Needs ``pip install ezdxf`` (test-only; not a runtime dependency).
"""
from __future__ import annotations

import io
import sys
import zipfile
from collections import Counter
from pathlib import Path

try:
    import ezdxf
except ImportError:  # pragma: no cover
    sys.exit("ezdxf is not installed — pip install ezdxf (into a scratch venv is fine)")


def audit_text(name: str, text: str) -> tuple[int, int]:
    doc = ezdxf.read(io.StringIO(text))
    auditor = doc.audit()
    msp = doc.modelspace()
    by_type = Counter(e.dxftype() for e in msp)
    by_layer = Counter(e.dxf.layer for e in msp)
    layers = [ly.dxf.name for ly in doc.layers]
    closed = sum(1 for e in msp.query("LWPOLYLINE") if e.closed)
    print(f"== {name}")
    print(f"   version {doc.dxfversion}  $INSUNITS {doc.header.get('$INSUNITS')}  "
          f"entities {len(msp)}  closed polylines {closed}")
    print(f"   by type  {dict(by_type)}")
    print(f"   layers   {layers}")
    for ly, n in sorted(by_layer.items()):
        print(f"     {ly:<40} {n}")
    print(f"   audit    errors={len(auditor.errors)} fixes={len(auditor.fixes)}")
    for err in auditor.errors:
        print(f"     ERROR {err.code}: {err.message}")
    for fix in auditor.fixes:
        print(f"     fix   {fix.code}: {fix.message}")
    return len(auditor.errors), len(auditor.fixes)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    errors = 0
    for arg in argv:
        p = Path(arg)
        if p.suffix.lower() == ".zip":
            with zipfile.ZipFile(p) as zf:
                for member in zf.namelist():
                    if member.lower().endswith(".dxf"):
                        e, _ = audit_text(f"{p.name}:{member}", zf.read(member).decode("utf-8"))
                        errors += e
        else:
            e, _ = audit_text(p.name, p.read_text(encoding="utf-8"))
            errors += e
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
