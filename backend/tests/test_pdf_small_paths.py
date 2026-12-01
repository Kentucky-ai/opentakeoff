"""Short drawing reads keep exact saved geometry without loading the bulk device."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

import pdfdoc
from pdf_fixtures import Document

CORPUS = Path(__file__).parent / "fixtures/pdf_parity/corpus"


def _coordinates(raw):
    if raw is None:
        return None
    return {key: [list(v) if isinstance(v, tuple) else v for v in value]
            if isinstance(value, list) else value for key, value in raw.items()}


@pytest.mark.parametrize("path", sorted(CORPUS.glob("*.pdf")), ids=lambda p: p.stem)
def test_scalar_paths_exactly_match_bulk_device_on_owned_corpus(path, monkeypatch):
    with pdfdoc.open_pdf(path, engine="pdfium") as doc:
        for page in doc:
            monkeypatch.setattr(pdfdoc, "_SMALL_PATH_POINTS", sys.maxsize)
            small = pdfdoc._read_paths(page.native, tuple(page.to_unrotated))
            monkeypatch.setattr(pdfdoc, "_SMALL_PATH_POINTS", 0)
            bulk = pdfdoc._read_paths(page.native, tuple(page.to_unrotated))
            assert _coordinates(small) == _coordinates(bulk)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("matrix", [
    b"1.0137 .0019 -.7283 .9911 17.383 -21.7183",
    b"-1.317 2.611 .438 -2.873 1387.123 2783.184",
    b"16384 .00391 -.001953 8192 .011719 -.234375",
])
def test_affine_rounding_and_closed_subpaths_are_exact(matrix, rotation, monkeypatch):
    fixture = Document()
    page = fixture.new_page(width=200, height=200)
    page.set_rotation(rotation)
    page.set_contents(b"q " + matrix + b" cm 1 w "
                      b"10 10 m h 11.1823 18.891 m 19.73 33.681 m 30.282 78.912 l "
                      b"21.897 83.91 43.31 17.6 49.87 32.719 c h "
                      b"52.739 35.182 m 72.953 39.271 l 52.739 35.182 l h S Q")
    with pdfdoc.open_pdf(fixture.tobytes(), engine="pdfium") as doc:
        page = doc[0]
        monkeypatch.setattr(pdfdoc, "_SMALL_PATH_POINTS", 128)
        small = pdfdoc._read_paths(page.native, tuple(page.to_unrotated))
        monkeypatch.setattr(pdfdoc, "_SMALL_PATH_POINTS", 0)
        bulk = pdfdoc._read_paths(page.native, tuple(page.to_unrotated))
        assert small is not None
        assert _coordinates(small) == _coordinates(bulk)


def test_fresh_small_drawing_read_does_not_import_numpy():
    script = """
import sys
import pdfdoc
assert 'numpy' not in sys.modules
with pdfdoc.open_pdf(sys.argv[1], engine='pdfium') as doc:
    rows = pdfdoc.drawings(doc[0])
    assert rows and any(row['type'] == 's' for row in rows)
assert 'numpy' not in sys.modules
"""
    backend = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-c", script, str(CORPUS / "frame-plain-0.pdf")],
                   cwd=backend, env={**os.environ, "PYTHONPATH": str(backend)},
                   check=True, capture_output=True, text=True)
