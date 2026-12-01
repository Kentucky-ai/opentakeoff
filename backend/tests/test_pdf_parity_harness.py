"""Verify the release harness rejects omitted or changed evidence."""
import importlib.util
import json
import os
import subprocess
import sys
from argparse import Namespace
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import pdf_parity as parity
from pdf_parity_fixtures import frame_fixture


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("case", ["plain", "crop", "origin", "unit", "inherited"])
def test_raw_baseline_records_frames_layers_search_and_full_pixels(tmp_path, rotation, case):
    source = tmp_path / "source.pdf"
    frame_fixture(source, rotation, case)
    out = tmp_path / "old"
    counts = parity.capture_pdf(source, out, "pymupdf")
    data = json.loads((out / "pages.json").read_text())
    page = data["pages"][0]
    assert counts["pages"] == 1 and counts["words"] > 0
    assert page["frame"]["rotation"] == rotation
    assert len(page["frame"]["rotation_matrix"]) == 6
    w, h = (320.25, 220.75) if case == "plain" else (265.75, 155.375)
    if case == "unit":
        w, h = w * 1.75, h * 1.75
    assert page["frame"]["unrotated"] == [0, 0, w, h]
    if case == "plain":
        assert page["layers"] and "A-WALL" in page["layers"] and "A-FURN" in page["layers"]
    else:
        # Existing ocwalk withholds facts when MuPDF adds a CropBox clip that
        # cannot align to the content walk. This intentional fail-safe is a
        # baseline fact, not a reason to manufacture layer attribution.
        assert page["layers"] is None
    assert len(page["renders"]) == 4
    for render in page["renders"]:
        with Image.open(out / render["image"]) as image:
            assert list(image.size) == render["size"]
            assert parity.digest(image.convert("RGB").tobytes()) == render["pixels_sha256"]


def test_visual_diff_catches_local_damage_and_dimension_changes(tmp_path):
    a, b, diff = tmp_path / "old.png", tmp_path / "new.png", tmp_path / "diff.png"
    image = Image.new("RGB", (100, 100), "white")
    image.save(a)
    image.paste("black", (20, 20, 40, 40))
    image.save(b)
    report = parity.compare_image(a, b, diff)
    assert not report["passed"] and report["affected_fraction"] == .04 and diff.exists()
    Image.new("RGB", (101, 100), "white").save(b)
    assert not parity.compare_image(a, b, diff)["passed"]


def test_read_tolerances_preserve_order_and_counts():
    words = [[10., 10., 20., 20., "ROOM", 0, 0, 0], [25., 10., 35., 20., "101", 0, 0, 1]]
    moved = [[10.4, 10., 20., 20., "ROOM", 0, 0, 0], words[1]]
    assert parity.near(words, moved, .5)
    assert not parity.near(words, list(reversed(words)), .5)
    assert not parity.near(words, words[:-1], .5)
    assert not parity.near([0., 0., 320., 220.], [0., 0., 320.00001, 220.], 1e-6)
    assert not parity.near(float("nan"), float("nan"), .5)
    changed_index = [words[0][:-1] + [.2], words[1]]
    assert not parity.reader_match("words", words, changed_index, .5)
    drawing = [{"type": "s", "width": 1., "rect": [0., 0., 10., 10.]}]
    assert not parity.reader_match("drawings", drawing, [{**drawing[0], "width": 1.2}], .25)


def test_omitted_document_is_a_failing_comparison(tmp_path):
    base, candidate = tmp_path / "old", tmp_path / "new"
    for directory in (base, candidate):
        directory.mkdir()
    summary = {"schema": parity.SCHEMA, "complete": True, "documents": {"missing.pdf": {}},
               "text_widths": [], "projects": {}}
    parity.write_json(base / "summary.json", summary)
    parity.write_json(candidate / "summary.json", {**summary, "documents": {}})
    report = tmp_path / "report.json"
    assert parity.compare(Namespace(baseline=base, candidate=candidate, output=report)) == 1
    assert not json.loads(report.read_text())["passed"]


FIXTURES = ROOT / "backend/tests/fixtures/pdf_parity"


