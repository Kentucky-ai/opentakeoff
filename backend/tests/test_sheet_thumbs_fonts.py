"""Gallery thumbnails draw text set in an unembedded standard font (sweep-10).

The Node renderer (mcp/scripts/sheet_thumbs.mjs, pdf.js) had no standard-font data, so a sheet whose title block is set in
an unembedded Helvetica/Arial (common from CAD exports) came back as a blank page in the gallery."""
import io
import os
import shutil

import pytest

import pdf_fixtures as fitz
import sheet_thumbs

pytestmark = pytest.mark.skipif(
    not (shutil.which("node") or os.path.exists("/opt/homebrew/bin/node")), reason="node not on this host")


def _dark_pixels(webp: bytes) -> int:
    from PIL import Image
    image = Image.open(io.BytesIO(webp)).convert("L")
    return sum(1 for value in image.tobytes() if value < 200)


def test_unembedded_helvetica_text_is_drawn(tmp_path):
    pdf = tmp_path / "plan.pdf"
    doc = fitz.open()
    page = doc.new_page(width=3000, height=2000)
    page.insert_text((100, 100), "A-101 FLOOR PLAN", fontsize=40)   # base-14 Helvetica, not embedded
    doc.save(pdf)
    doc.close()
    out = tmp_path / "thumb.webp"
    try:
        reply = sheet_thumbs._draw(pdf, 1, 640, out)
    except sheet_thumbs.ThumbnailUnavailable as exc:
        pytest.skip(f"renderer unavailable: {exc}")
    assert reply == {"ok": True}
    assert _dark_pixels(out.read_bytes()) > 100   # blank before the fix: 0


def test_a_renderer_grown_past_its_limit_is_replaced_and_draws_the_same_picture(tmp_path, monkeypatch):
    """A renderer keeps what it decoded for as long as it lives (1 GB after a few scanned sheets). Past the limit it is
    ended after its reply and the next draw runs in a fresh process: the picture is byte-identical."""
    pdf = tmp_path / "plan.pdf"
    doc = fitz.open()
    for _ in range(2):
        page = doc.new_page(width=3000, height=2000)
        page.insert_text((100, 100), "A-101 FLOOR PLAN", fontsize=40)
    doc.save(pdf)
    doc.close()

    def run(limit):
        monkeypatch.setattr(sheet_thumbs, "RECYCLE_BYTES", limit)
        pids, pictures = [], []
        real = sheet_thumbs._Renderer.draw

        def spy(self, *args):
            pids.append(self.proc.pid)
            return real(self, *args)
        monkeypatch.setattr(sheet_thumbs._Renderer, "draw", spy)
        for number in (1, 2, 1, 2):
            out = tmp_path / f"{limit}-{number}-{len(pictures)}.webp"
            try:
                assert sheet_thumbs._draw(pdf, number, 640, out) == {"ok": True}
            except sheet_thumbs.ThumbnailUnavailable as exc:
                pytest.skip(f"renderer unavailable: {exc}")
            pictures.append(out.read_bytes())
        monkeypatch.undo()
        return pids, pictures

    # every slot idle at most one process; drain them so the pids below belong to this test
    while True:
        try:
            slot = sheet_thumbs._IDLE.get_nowait()
        except Exception:   # noqa: BLE001 - queue.Empty
            break
        if slot is not None:
            slot.close()
    for _ in range(sheet_thumbs._WORKERS):
        sheet_thumbs._IDLE.put(None)
    kept_pids, kept = run(0)                 # never recycle
    fresh_pids, fresh = run(1)               # recycle after every draw
    assert kept == fresh
    assert len(set(fresh_pids)) == 4         # a new process for each of the four draws
    assert len(set(kept_pids)) < 4           # without the limit a process is reused


def test_pdfium_and_pdfjs_draw_the_same_frame(tmp_path, monkeypatch):
    """PDFium draws gallery thumbnails first (a scanned sheet 10x faster); the picture keeps pdf.js's size and its ink."""
    from PIL import Image
    pdf = tmp_path / "plan.pdf"
    doc = fitz.open()
    page = doc.new_page(width=3000, height=2000)
    page.insert_text((100, 100), "A-101 FLOOR PLAN", fontsize=40)
    page.draw_rect(fitz.Rect(200, 300, 2600, 1700))
    doc.save(pdf)
    doc.close()
    pictures = {}
    for engine in (True, False):
        monkeypatch.setattr(sheet_thumbs, "_USE_PDFIUM", engine)
        out = tmp_path / f"{engine}.webp"
        try:
            assert sheet_thumbs._draw(pdf, 1, 640, out) == {"ok": True}
        except sheet_thumbs.ThumbnailUnavailable as exc:
            pytest.skip(f"renderer unavailable: {exc}")
        pictures[engine] = Image.open(out)
    assert pictures[True].size == pictures[False].size == (640, 427)
    ink = {k: sum(1 for p in v.convert("L").tobytes() if p < 200) for k, v in pictures.items()}
    assert 0.8 < ink[True] / ink[False] < 1.25, ink
