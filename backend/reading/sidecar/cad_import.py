"""Convert a local CAD fixture using the premium converters, for evaluation."""
import json
import sys
from pathlib import Path

from backend import cad_to_pdf
from backend.reading.cad import dwg_to_dxf


def main():
    src, dst = map(Path, sys.argv[1:3])
    if src.suffix.lower() == ".dwg":
        data, report = dwg_to_dxf(src.read_bytes())
        intermediate = dst.with_suffix(".dxf")
        intermediate.write_bytes(data)
        src = intermediate
    cad_to_pdf.MAX_PATHS = 2_000_000
    result = cad_to_pdf.convert(str(src), str(dst))
    print(json.dumps({"ok": True, **result}))


if __name__ == "__main__":
    main()
