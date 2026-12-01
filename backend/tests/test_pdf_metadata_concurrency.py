"""Quantity metadata must stay source-correct without waiting on native indexing."""
from concurrent.futures import ThreadPoolExecutor
import threading

import pytest
from pypdf import PdfWriter
from pypdf.generic import FloatObject, NameObject, NumberObject, RectangleObject

import pdfdoc
import sheet_image


def source(tmp_path, rotation=0, unit=1):
    path = tmp_path / 'source.pdf'
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    page.mediabox = RectangleObject([-20, -10, 280, 190])
    page.cropbox = RectangleObject([10, 20, 250, 170])
    page[NameObject('/Rotate')] = NumberObject(rotation)
    page[NameObject('/UserUnit')] = FloatObject(unit)
    writer.add_blank_page(width=400, height=500)
    with path.open('wb') as output:
        writer.write(output)
    return path


@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
@pytest.mark.parametrize('unit', [1, 2.5])
def test_metadata_preserves_crop_origin_rotation_and_user_unit(tmp_path, monkeypatch, rotation, unit):
    monkeypatch.delenv('OTP_PDF_ENGINE', raising=False)
    path = source(tmp_path, rotation, unit)
    expected = (150 * unit, 240 * unit) if rotation in (90, 270) else (240 * unit, 150 * unit)
    assert pdfdoc.engine_name() == 'pdfium'
    assert sheet_image.sheet_page_pt(tmp_path, path.name) == (*expected, rotation)
    with pdfdoc.open_pdf(path) as doc:
        assert (doc[0].rect.width, doc[0].rect.height) == expected
    assert sheet_image.sheet_page_pt(tmp_path, path.name + '#2') == (400, 500, 0)
    with pytest.raises(IndexError):
        sheet_image.sheet_page_pt(tmp_path, path.name + '#3')


def test_metadata_read_completes_while_native_index_lock_is_held(tmp_path, monkeypatch):
    path = source(tmp_path, 90, 2.5)
    held, release = threading.Event(), threading.Event()
    def indexing():
        with pdfdoc._NATIVE_LOCK:
            held.set()
            assert release.wait(10)
    with ThreadPoolExecutor(max_workers=2) as pool:
        index = pool.submit(indexing)
        assert held.wait(5)
        try:
            read = pool.submit(sheet_image.sheet_page_pt, tmp_path, path.name)
            assert read.result(timeout=5) == (375, 600, 90)
        finally:
            release.set()
        index.result(timeout=5)
    writer = PdfWriter()
    writer.add_blank_page(width=123, height=456)
    with path.open('wb') as output:
        writer.write(output)
    assert sheet_image.sheet_page_pt(tmp_path, path.name) == (123, 456, 0)
