"""A full plan set dropped into the chat goes through the project's chunked upload and every page is indexed.

Live 2026-11-05: a customer's plan set (50-200 MB) was refused by the chat's 10 MB / one-PDF attachment limit. The
panel now routes an oversized PDF to /api/projects/{id}/upload-chunk (frontend lib/assistantIntake.routeComposerFile,
scripts/test_assistant_intake.mjs); this pins the server half end to end with a generated, fictional set over 50 MB:
4 MB chunks as the browser sends them, one stored file byte-for-byte, and every page read by the plan index.
"""
import hashlib
import json
import random

import pytest
from fastapi.testclient import TestClient

import main
import plan_index
import store

PAGES = 24
CHUNK = 4 * 1024 * 1024   # frontend/src/api.js uploadDocuments
needs_indexer = pytest.mark.skipif(not plan_index.available(), reason="Node or the frontend packages are not installed")


def fictional_plan_set(pages: int = PAGES, image_bytes: int = 2_300_000) -> bytes:
    """A valid multi-page PDF, each page a fictional sheet with native title text and an uncompressed noise image so
    the file is large the way a scanned/raster-heavy set is. Deterministic."""
    rnd = random.Random(20261105)
    side = int((image_bytes / 3) ** 0.5)
    objects = []                                   # (number, body bytes)

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids = []
    pages_obj = len(objects) + 1 + pages * 3       # placeholder number, fixed below
    page_bodies = []
    for i in range(1, pages + 1):
        pixels = rnd.randbytes(side * side * 3)
        image = add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 "
                    b"/Length %d >>\nstream\n" % (side, side, len(pixels)) + pixels + b"\nendstream")
        text = (f"BT /F1 28 Tf 72 1100 Td (FICTIONAL SHEET A-{100 + i}) Tj ET "
                f"BT /F1 18 Tf 72 1060 Td (FLOOR PLAN LEVEL {i} - DEMO ONLY) Tj ET "
                f"q 1200 0 0 900 72 72 cm /Im{i} Do Q").encode()
        content = add(b"<< /Length %d >>\nstream\n" % len(text) + text + b"\nendstream")
        page_bodies.append((image, content, i))
    pages_obj = len(objects) + pages + 1
    for image, content, i in page_bodies:
        kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 1584 1224] /Resources << /Font << /F1 %d 0 R >> "
                        b"/XObject << /Im%d %d 0 R >> >> /Contents %d 0 R >>" % (pages_obj, font, i, image, content)))
    assert add(b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % pages) == pages_obj
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_obj)
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, catalog, xref)
    return bytes(out)


@needs_indexer
def test_a_plan_set_over_50_mb_uploads_in_chunks_and_every_page_indexes(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "bigset").mkdir()
    (tmp_path / "bigset" / "project.json").write_text(json.dumps({"id": "bigset", "name": "Fictional big set",
                                                                  "source_files": []}))
    body = fictional_plan_set()
    assert len(body) > 50 * 1024 * 1024
    client = TestClient(main.app)
    total = -(-len(body) // CHUNK)
    last = None
    for index in range(total):
        r = client.post("/api/projects/bigset/upload-chunk",
                        data={"upload_id": "fictional-big-set", "name": "Fictional Plan Set.pdf", "index": str(index),
                              "total": str(total), "document_type": "drawing"},
                        files={"chunk": ("chunk", body[index * CHUNK:(index + 1) * CHUNK], "application/octet-stream")})
        assert r.status_code == 200, r.text
        last = r.json()
    assert last["done"] is True and last["added"] == 1
    saved = tmp_path / "bigset" / "source" / "Fictional Plan Set.pdf"
    assert hashlib.sha256(saved.read_bytes()).hexdigest() == hashlib.sha256(body).hexdigest()

    assert plan_index.build("bigset")["state"] != "error"
    import time
    # the upload queued its own index pass too: let it finish (15 s alone; past 30 s under the parallel full suite)
    deadline = time.monotonic() + 120
    while plan_index.running("bigset") and time.monotonic() < deadline:
        time.sleep(0.2)
    summary = plan_index.summary("bigset")
    assert summary["state"] == "ready", summary.get("error")
    assert summary["pages_indexed"] == PAGES and summary["pages_total"] == PAGES
    assert all(f["indexed"] and not f.get("error") for f in summary["files"])
    assert all(s["has_text"] for s in summary["sheets"]) and len(summary["sheets"]) == PAGES
