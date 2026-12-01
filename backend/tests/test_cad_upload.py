"""CAD (DXF) plan ingest: an uploaded DXF drawing becomes a vector PDF plan.

cad_to_pdf.py (ezdxf) draws each paper-space layout as one page with every CAD
text entity as LIVE text and every CAD layer as a PDF layer, so the canvas, the
text search and every vector reader read the drawing like a CAD-exported PDF.
Pinned here:
- /upload stores a .dxf as <stem>.pdf (kind plan, converted_from dxf, pages =
  layouts, cad report) whose text layer carries the drawing's text;
- the same drawing uploaded twice is stored once (dedup on the ORIGINAL bytes);
- a DXF inside a planset .zip is drawn too;
- a .dwg, and a .dxf that can't be read, are NAMED in `skipped` with a reason —
  never silently dropped, and never stored.
"""
import io
import json
import zipfile
from pathlib import Path

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import main
import store

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "proj1").mkdir()
    (tmp_path / "proj1" / "project.json").write_text(json.dumps({"id": "proj1", "name": "P", "source_files": []}))
    return TestClient(main.app)


def _upload(client, *files):
    return client.post("/api/projects/proj1/upload", files=[("files", f) for f in files])


def _dxf(name="cad_sheet.dxf"):
    return (FIX / name).read_bytes()


def test_a_dxf_becomes_a_vector_pdf_with_live_text(client, tmp_path):
    r = _upload(client, ("M-601.dxf", _dxf(), "application/dxf"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["added"] == 1 and "skipped" not in body
    entry = body["source_files"][0]
    assert entry["name"] == "M-601.pdf" and entry["kind"] == "plan" and entry["converted_from"] == "dxf"
    assert entry["pages"] == 1 and entry["cad"]["layouts"] == ["M-601"] and entry["cad"]["text_lines"] >= 7
    doc = fitz.open(tmp_path / "proj1" / "source" / "M-601.pdf")
    text = doc[0].get_text()
    assert "CONTROL DIAGRAMS" in text and "VAV-3" in text      # CAD text is live PDF text
    assert doc[0].get_drawings()                                # and the linework is vector


def test_the_same_drawing_twice_is_stored_once(client):
    _upload(client, ("a.dxf", _dxf(), "application/dxf"))
    r = _upload(client, ("a-again.dxf", _dxf(), "application/dxf"))
    assert r.json()["added"] == 0 and len(r.json()["source_files"]) == 1


def test_cad_layers_become_pdf_layers(client, tmp_path):
    _upload(client, ("layers.dxf", _dxf("cad_layers.dxf"), "application/dxf"))
    doc = fitz.open(tmp_path / "proj1" / "source" / "layers.pdf")
    assert len(doc.get_ocgs()) >= 2


def test_a_dxf_inside_a_planset_zip_is_drawn(client):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("set/M-601.dxf", _dxf())
    r = _upload(client, ("set.zip", buf.getvalue(), "application/zip"))
    assert r.json()["added"] == 1 and r.json()["source_files"][0]["converted_from"] == "dxf"


def test_dwg_and_unreadable_dxf_are_named_not_dropped(client, tmp_path):
    r = _upload(client, ("A-101.dwg", b"AC1032\x00not really a dwg", "application/acad"),
                ("broken.dxf", b"this is not a drawing", "application/dxf"))
    body = r.json()
    assert body["added"] == 0 and body["source_files"] == []
    by = {k["name"]: k["reason"] for k in body["skipped"]}
    assert "export it from AutoCAD as DXF" in by["A-101.dwg"]
    assert by["broken.dxf"]
    assert not any((tmp_path / "proj1" / "source").glob("*.pdf"))


# ── hostile / slow drawings: the server stays up, the drawing is refused ──────

def _nested_dxf(depth=6, fan=10) -> bytes:
    """A few KB of DXF whose blocks each insert the previous block `fan` times: fan**depth lines."""
    import ezdxf
    doc = ezdxf.new("R2010")
    blk = doc.blocks.new("B0")
    blk.add_line((0, 0), (1, 0))
    for i in range(1, depth + 1):
        blk = doc.blocks.new(f"B{i}")
        for k in range(fan):
            blk.add_blockref(f"B{i - 1}", (k * 2.0, 0))
    doc.modelspace().add_blockref(f"B{depth}", (0, 0))
    out = io.StringIO()
    doc.write(out)
    return out.getvalue().encode()


def test_oversize_dxf_is_refused_before_a_child_is_started(client, monkeypatch):
    monkeypatch.setattr(main, "_CAD_MAX_BYTES", 1000)
    monkeypatch.setattr(main.subprocess, "run", lambda *a, **k: pytest.fail("child started for an oversize drawing"))
    r = _upload(client, ("big.dxf", _dxf(), "application/dxf"))
    body = r.json()
    assert body["added"] == 0 and body["source_files"] == []
    assert "too large" in body["skipped"][0]["reason"] and body["skipped"][0]["name"] == "big.dxf"


def test_a_nested_block_bomb_stops_at_the_path_cap(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "_CAD_MAX_PATHS", 5000)
    data = _nested_dxf(depth=6)
    assert len(data) < 100_000                                   # tiny file, a million lines when exploded
    r = _upload(client, ("bomb.dxf", data, "application/dxf"))
    body = r.json()
    assert body["added"] == 0 and body["source_files"] == []
    assert body["skipped"][0]["name"] == "bomb.dxf" and "too complex" in body["skipped"][0]["reason"]
    assert not any((tmp_path / "proj1" / "source").glob("*.pdf"))


def test_the_child_gets_a_memory_limit(client, monkeypatch):
    seen = {}
    real = main.subprocess.run

    def spy(*a, **k):
        # only the drawing child: other subprocesses (the plan-index pass) run after an upload too
        if a and any(str(x).endswith("cad_to_pdf.py") for x in a[0]):
            seen["pre"] = k.get("preexec_fn")
        return real(*a, **k)
    monkeypatch.setattr(main.subprocess, "run", spy)
    assert _upload(client, ("M-601.dxf", _dxf(), "application/dxf")).json()["added"] == 1
    assert seen["pre"] is main._cad_child_limits
    import resource
    calls = []
    monkeypatch.setattr(resource, "setrlimit", lambda *a: calls.append(a))
    monkeypatch.setattr(main, "_CAD_MEM_BYTES", 123 * 1024 * 1024)
    main._cad_child_limits()
    assert calls == [(resource.RLIMIT_AS, (123 * 1024 * 1024,) * 2)]
    monkeypatch.setattr(resource, "setrlimit", lambda *a: (_ for _ in ()).throw(ValueError("not enforceable")))
    main._cad_child_limits()                                      # macOS: ignored, dev still works


@pytest.mark.parametrize("via", ["upload", "zip", "chunk"])
def test_a_slow_conversion_does_not_block_other_requests(tmp_path, monkeypatch, via):
    import asyncio
    import threading
    import time

    import httpx
    import users

    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "proj1").mkdir()
    (tmp_path / "proj1" / "project.json").write_text(json.dumps({"id": "proj1", "name": "P", "source_files": []}))
    started, release = threading.Event(), threading.Event()
    real = main._cad_to_pdf

    def slow(data):
        started.set()
        assert release.wait(timeout=10), "the event loop never got a request through"
        return real(data)
    monkeypatch.setattr(main, "_cad_to_pdf", slow)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("set/M-601.dxf", _dxf())

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as c:
            c.cookies.set("spline_session", users.make_token("Pat Manager"))
            if via == "upload":
                req = c.post("/api/projects/proj1/upload", files=[("files", ("M-601.dxf", _dxf(), "application/dxf"))])
            elif via == "zip":
                req = c.post("/api/projects/proj1/upload", files=[("files", ("set.zip", buf.getvalue(), "application/zip"))])
            else:
                req = c.post("/api/projects/proj1/upload-chunk",
                             data={"upload_id": "u1", "name": "M-601.dxf", "index": "0", "total": "1"},
                             files={"chunk": ("c", _dxf(), "application/octet-stream")})
            task = asyncio.create_task(req)
            try:
                assert await asyncio.to_thread(started.wait, 5)
                t0 = time.monotonic()
                health = await asyncio.wait_for(c.get("/api/health"), timeout=2)
                assert health.status_code == 200 and time.monotonic() - t0 < 2
                assert not task.done()
            finally:
                release.set()
                resp = await asyncio.wait_for(task, timeout=30)
            assert resp.status_code == 200 and resp.json()["added"] == 1, resp.text

    asyncio.run(exercise())
