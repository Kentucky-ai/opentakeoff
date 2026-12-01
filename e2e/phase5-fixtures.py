"""Fictional fixtures for e2e/ui-phase5-canvas-tools.mjs, written into a disposable tenant folder:

  phase5-plan.pdf  page 1: a drawn floor plan at 1/8" = 1'-0" whose doors are half linework, half a scanned paste-in
                   (the linework reader sees three, the door detector six); page 2: a plan whose ink is on stated PDF
                   layers (A-WALL, A-FURN hidden by default, A-DEMO), for the Layers panel
  phase5-elec.pdf  one more sheet, to merge into the plan file

Usage: python e2e/phase5-fixtures.py <tenant dir>"""
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend" / "tests")]

from pypdf import PdfWriter  # noqa: E402
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, StreamObject, TextStringObject  # noqa: E402

import pdf_page_tools  # noqa: E402
from test_door_detect import patched_plan  # noqa: E402


def layered(names_off, tag, size=(1224, 792)) -> bytes:
    w = PdfWriter()
    names = [n for n, _ in names_off]
    ocgs = [w._add_object(DictionaryObject({NameObject("/Type"): NameObject("/OCG"), NameObject("/Name"): TextStringObject(n)}))
            for n in names]
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    p = w.add_blank_page(*size)
    p[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Properties"): DictionaryObject({NameObject(f"/oc{k}"): r for k, r in enumerate(ocgs)}),
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    H = size[1]
    body = []
    if "A-WALL" in names:                                  # two rooms side by side, 6" walls
        k = names.index("A-WALL")
        rects = [(150, 200, 450, 400), (450, 200, 800, 400)]
        body.append(f"/OC /oc{k} BDC 0.8 w " + "".join(f"{x0} {H - y1} {x1 - x0} {y1 - y0} re S " for x0, y0, x1, y1 in rects) + "EMC")
    if "A-FURN" in names:                                  # furniture inside the rooms
        k = names.index("A-FURN")
        body.append(f"/OC /oc{k} BDC 0.3 w 200 {H - 300} 60 30 re S 600 {H - 330} 80 40 re S EMC")
    if "A-DEMO" in names:                                  # a demolished partition across the second room
        k = names.index("A-DEMO")
        body.append(f"/OC /oc{k} BDC 0.5 w [6 3] 0 d 625 {H - 200} m 625 {H - 400} l S EMC")
    body.append(f"BT /F1 14 Tf 150 {H - 150} Td ({tag}) Tj ET")
    s = StreamObject()
    s._data = " ".join(body).encode()
    p[NameObject("/Contents")] = w._add_object(s)
    if ocgs:
        w._root_object[NameObject("/OCProperties")] = DictionaryObject({
            NameObject("/OCGs"): ArrayObject(ocgs),
            NameObject("/D"): DictionaryObject({NameObject("/OFF"): ArrayObject([ocgs[i] for i, (_, off) in enumerate(names_off) if off])})})
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


if __name__ == "__main__":
    out = Path(sys.argv[1])
    tmp = out / "phase5-tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    doors = patched_plan(tmp)
    lay = layered([("A-WALL", False), ("A-FURN", True), ("A-DEMO", False)], "A102 LAYERED PLAN (fictional)")
    (out / "phase5-plan.pdf").write_bytes(pdf_page_tools.merge_documents([doors, lay]))
    (out / "phase5-elec.pdf").write_bytes(layered([("E-LITE", False)], "E101 LIGHTING (fictional)"))
    print("wrote phase5-plan.pdf and phase5-elec.pdf to", out)
