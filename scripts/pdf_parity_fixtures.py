#!/usr/bin/env python3
"""Generate owned, deterministic coordinate/layer fixtures (no customer data)."""
import argparse
import shutil
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import (ArrayObject, DictionaryObject, FloatObject, NameObject,
                           NumberObject, RectangleObject, TextStringObject, DecodedStreamObject)


def frame_fixture(path, rotation, case):
    writer = PdfWriter()
    page = writer.add_blank_page(width=320.25, height=220.75)
    page[NameObject("/Rotate")] = NumberObject(rotation)
    if case in {"origin", "inherited"}:
        page.mediabox = RectangleObject([13.25, 27.5, 333.5, 248.25])
    if case in {"crop", "origin", "unit", "inherited"}:
        page.cropbox = RectangleObject([34.125, 45.25, 299.875, 200.625])
    if case == "unit":
        page[NameObject("/UserUnit")] = FloatObject(1.75)
    if case == "inherited":
        parent = page["/Parent"]
        for key in ("/Rotate", "/MediaBox", "/CropBox"):
            parent[NameObject(key)] = page[key]
            del page[key]
    font = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"),
           NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")}))
    walls = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/OCG"),
                                               NameObject("/Name"): TextStringObject("A-WALL")}))
    furniture = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/OCG"),
                                                   NameObject("/Name"): TextStringObject("A-FURN")}))
    writer._root_object[NameObject("/OCProperties")] = DictionaryObject({
        NameObject("/OCGs"): ArrayObject([walls, furniture]), NameObject("/D"): DictionaryObject({
            NameObject("/Order"): ArrayObject([walls, furniture]), NameObject("/ON"): ArrayObject([walls, furniture])})})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        NameObject("/Properties"): DictionaryObject({NameObject("/Walls"): walls, NameObject("/Furniture"): furniture})})
    content = DecodedStreamObject()
    content.set_data(b"q 0 0 0 RG 1.5 w /OC /Walls BDC 50 60 200 100 re S\n"
                     b"/OC /Furniture BDC 90 95 20 30 re S EMC EMC\n"
                     b"BT /F1 12 Tf 55 175 Td (ROOM 101 FINISH LVT-1) Tj ET\n"
                     b"BT /F1 10 Tf 65 145 Td (BASE DOOR SCALE A2.01) Tj ET\n"
                     b"q 45 70 230 110 re W n 60 80 m 100 130 140 75 180 100 c S Q Q\n")
    page[NameObject("/Contents")] = writer._add_object(content)
    with path.open("wb") as stream:
        writer.write(stream)


def generate(output):
    output.mkdir(parents=True, exist_ok=False)
    for case in ("plain", "crop", "origin", "unit", "inherited"):
        for rotation in (0, 90, 180, 270):
            frame_fixture(output / f"frame-{case}-{rotation}.pdf", rotation, case)
    root = Path(__file__).resolve().parents[1]
    for path in (root / "scripts/fixtures").glob("*.pdf"):
        shutil.copyfile(path, output / path.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    generate(parser.parse_args().output)
