"""Out-of-process PDF ops (pdf_ops) — the 2026-07-09 wedge fix.

Every pypdf touch now runs in a killable child process: a pathological PDF
(broken xref grinding object-stream reconstruction) burns a core in a process
the wall-clock cap terminates, instead of holding the GIL inside uvicorn until
the whole API buffers. These tests pin the contract: real work round-trips
through the child, every failure mode falls back (never raises through the
callers), and the timeout actually kills a grinder fast.
"""
import base64
import io
import subprocess
import time

import pypdf
import pytest

from modules.estimator_guide import pdf_ops, pipeline
from modules.estimator_guide.engines import sanity


def _blank_pdf_bytes(pages: int) -> bytes:
    w = pypdf.PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _text_pdf_bytes(text: str) -> bytes:
    """A minimal one-page PDF with a real text layer. The xref table is
    deliberately junk (startxref 0) — pypdf reconstructs it, which is exactly
    the code path the wedge PDF exercised, just on one benign page."""
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    return (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
        b"5 0 obj << /Length " + str(len(content)).encode() + b" >> stream\n"
        + content + b"\nendstream endobj\n"
        b"trailer << /Root 1 0 R /Size 6 >>\nstartxref\n0\n%%EOF\n"
    )


def _b64(data: bytes) -> str:
    return base64.standard_b64encode(data).decode()


# ── page count (feeds estimate_parse, a sync request handler) ─────────────────

def test_page_count_round_trips_through_the_child(tmp_path):
    fp = tmp_path / "three.pdf"
    fp.write_bytes(_blank_pdf_bytes(3))
    assert pipeline._pdf_page_count(fp, sha="") == 3


def test_page_count_garbage_file_falls_back_to_zero(tmp_path):
    fp = tmp_path / "not-a.pdf"
    fp.write_bytes(b"this is not a pdf at all")
    assert pipeline._pdf_page_count(fp, sha="") == 0  # pages_known=False path


# ── curate (Div-9 triage — the heaviest per-page work) ────────────────────────

def test_curate_keeps_a_scanned_pdf_whole():
    p = {"name": "scan.pdf", "kind": "plan", "b64": _b64(_blank_pdf_bytes(4))}
    cur, total, selected, _kept = pipeline._curate_pdf(p, seen=set())
    assert cur is p            # identity: the original object, untouched
    assert (total, selected) == (4, 4)


def test_curate_selects_a_flooring_page_and_claims_its_hash():
    p = {"name": "arch.pdf", "kind": "plan",
         "b64": _b64(_text_pdf_bytes("A-101 finish schedule carpet tile and resilient flooring notes"))}
    seen: set = set()
    cur, total, selected, _kept = pipeline._curate_pdf(p, seen)
    assert (total, selected) == (1, 1)
    assert cur is not None and cur["name"] == "arch.pdf"
    assert len(seen) == 1      # the page's text hash was claimed for cross-file dedup
    # the same sheet arriving in a second (COMBINED) file dedups to nothing
    cur2, total2, selected2, _kept2 = pipeline._curate_pdf(dict(p, name="combined.pdf"), seen)
    assert (cur2, selected2) == (None, 0)
    assert total2 == 1


def test_curate_drops_a_pure_mep_page():
    p = {"name": "mech.pdf", "kind": "plan",
         "b64": _b64(_text_pdf_bytes("M-501 mechanical piping and hvac panel schedule details for bidders"))}
    cur, total, selected, _kept = pipeline._curate_pdf(p, seen=set())
    assert (cur, total, selected) == (None, 1, 0)


# ── split (oversized planset chunking) ────────────────────────────────────────

def test_split_chunks_an_oversized_pdf():
    p = {"name": "big.pdf", "kind": "plan", "b64": _b64(_blank_pdf_bytes(8))}
    parts = pipeline._split_pdf(p, max_b64=len(p["b64"]) // 3)
    assert len(parts) >= 2
    assert all("(p" in q["name"] for q in parts)
    assert all(q["kind"] == "plan" for q in parts)  # non-b64 keys carry through
    pages = sum(len(pypdf.PdfReader(io.BytesIO(base64.standard_b64decode(q["b64"]))).pages)
                for q in parts)
    assert pages == 8          # a split drops no pages


def test_split_failure_sends_the_file_through_unsplit(monkeypatch):
    def boom(*a, **k):
        raise pdf_ops.PdfOpError("child died")
    monkeypatch.setattr(pdf_ops, "run_op", boom)
    p = {"name": "big.pdf", "b64": "zzzz"}
    assert pipeline._split_pdf(p, max_b64=1) == [p]


# ── sanity haystack ───────────────────────────────────────────────────────────

def test_haystack_reads_text_through_the_child():
    pdfs = [{"name": "a.pdf", "b64": _b64(_text_pdf_bytes("CPT-1 Shaw Industries carpet tile"))}]
    hay = sanity._haystack(pdfs)
    assert "cpt1" in hay and "shawindustries" in hay


def test_haystack_skips_a_file_the_worker_cannot_read():
    pdfs = [{"name": "bad.pdf", "b64": _b64(b"garbage")},
            {"name": "ok.pdf", "b64": _b64(_text_pdf_bytes("CPT-1 Shaw"))}]
    assert "cpt1" in sanity._haystack(pdfs)


# ── the invariant itself: a grinder dies at the cap, fast ─────────────────────

def test_timeout_kills_the_grinding_child():
    t0 = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        pdf_ops.run_op("_test_sleep", {"s": 30}, timeout_s=1)
    assert time.monotonic() - t0 < 5  # killed at the cap, not after the sleep


def test_timeout_in_curate_keeps_the_file_whole(monkeypatch):
    def grind(*a, **k):
        raise subprocess.TimeoutExpired(cmd="pdf_ops", timeout=1)
    monkeypatch.setattr(pdf_ops, "run_op", grind)
    p = {"name": "wedge.pdf", "b64": "zzzz"}
    cur, total, selected, _kept = pipeline._curate_pdf(p, seen=set())
    assert cur is p and (total, selected) == (0, 0)
