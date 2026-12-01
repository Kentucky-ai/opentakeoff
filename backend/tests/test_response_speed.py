"""Speed paths that must not change what a response says.

- fast_json: a plain JSON value skips FastAPI's per-value encoder and encodes to exactly what the encoder produced;
  anything else still goes through it.
- gzip: JSON is compressed for a browser that accepts it (agents get the bytes they always did); PDFs and other downloads are sent as they are.
- plan_index.graph: the parsed sheet graph is reused until the file is replaced, then read again.
"""
import datetime
import enum
import gzip
import json
import os

import pytest
from pathlib import Path

import fastapi.routing
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

import fast_json
import main
import plan_index
import store


class Color(str, enum.Enum):
    RED = "red"


def test_plain_values_encode_exactly_as_the_encoder_did():
    value = {"a": [1, 2.5, None, True, "x", {"b": [], "c": {}}], "n": -0.0, "s": "é"}
    assert fast_json.encode(value) is value
    assert fast_json.encode(value) == jsonable_encoder(value)


def test_other_values_still_go_through_the_encoder():
    for value in ({"when": datetime.date(2026, 10, 24)}, {"tags": {"x"}}, {1: "int key"}, {"c": Color.RED},
                  {"t": (1, 2)}, {"_sa_state": 1, "keep": 2}, [{"nested": [datetime.datetime(2026, 1, 1)]}]):
        assert fast_json.encode(value) == jsonable_encoder(value)
        assert fast_json.encode(value) is not value


def test_installed_for_route_responses():
    assert fastapi.routing.jsonable_encoder is fast_json.encode


def test_json_is_gzipped_and_identical(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    c = TestClient(main.app)
    browser = "Mozilla/5.0 (X11; Linux x86_64) Chrome/140.0"
    plain = c.get("/api/projects", headers={"Accept-Encoding": "identity", "User-Agent": browser})
    zipped = c.get("/api/projects", headers={"Accept-Encoding": "gzip", "User-Agent": browser})
    agent = c.get("/api/projects", headers={"Accept-Encoding": "gzip", "User-Agent": "python-httpx/0.28"})
    assert plain.headers.get("content-encoding") is None and agent.headers.get("content-encoding") is None
    assert plain.json() == zipped.json() == agent.json()


def test_large_json_is_compressed_and_pdf_is_not():
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse, Response
    from starlette.routing import Route
    gz = next(m for m in main.app.user_middleware if m.cls is fast_json.BrowserGZip)
    body = {"rows": [{"text": "PT-1", "bbox": [0.1, 0.2, 0.3, 0.4]}] * 2000}
    app = Starlette(routes=[Route("/j", lambda r: JSONResponse(body)),
                            Route("/p", lambda r: Response(b"%PDF-1.7" + b"0" * 5000, media_type="application/pdf"))])
    app.add_middleware(fast_json.BrowserGZip, *gz.args, **gz.kwargs)
    c = TestClient(app, headers={"User-Agent": "Mozilla/5.0"})
    j = c.get("/j", headers={"Accept-Encoding": "gzip"})
    assert j.headers["content-encoding"] == "gzip" and j.json() == body
    p = c.get("/p", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in p.headers and p.content.startswith(b"%PDF")


def _write_graph(path, graph):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(gzip.compress(json.dumps({"graph": graph}).encode()))
    os.replace(tmp, path)


def test_graph_is_reused_until_the_file_is_replaced(tmp_path):
    project = tmp_path / "p1"
    path = plan_index._graph_path(project)
    assert plan_index.graph(project) is None
    _write_graph(path, {"tables": [{"title": "DOOR SCHEDULE"}]})
    first = plan_index.graph(project)
    assert first == {"tables": [{"title": "DOOR SCHEDULE"}]}
    assert plan_index.graph(project) is first
    _write_graph(path, {"tables": [{"title": "DOOR SCHEDULE"}, {"title": "ROOM FINISH SCHEDULE"}]})
    assert [t["title"] for t in plan_index.graph(project)["tables"]] == ["DOOR SCHEDULE", "ROOM FINISH SCHEDULE"]
    path.unlink()
    assert plan_index.graph(project) is None


def test_graph_cache_keeps_projects_apart(tmp_path):
    for name in ("a", "b"):
        _write_graph(plan_index._graph_path(tmp_path / name), {"tables": [{"title": name}]})
    assert plan_index.graph(tmp_path / "a")["tables"][0]["title"] == "a"
    assert plan_index.graph(tmp_path / "b")["tables"][0]["title"] == "b"


def test_reading_health_answers_from_one_probe_a_minute(monkeypatch):
    from reading import health
    calls = []
    monkeypatch.setattr(health, "run_json", lambda *a, **kw: calls.append(1) or {"python": "py", "libraries": {}})
    main._READING_HEALTH.clear()
    c = TestClient(main.app)
    first = c.get("/api/reading/health").json()
    assert c.get("/api/reading/health").json() == first
    assert len(calls) == 1
    monkeypatch.setattr(main, "_READING_HEALTH_TTL_S", 0.0)
    c.get("/api/reading/health")
    assert len(calls) == 2


# ── gallery thumbnails drawn on the server (sheet_thumbs.py, mcp/scripts/sheet_thumbs.mjs) ──────────────────────────

def _thumb_project(tmp_path, monkeypatch):
    import pytest
    from pdf_fixtures import Document
    import sheet_thumbs
    pdfjs = Path(__file__).resolve().parents[2] / "frontend" / "node_modules" / "pdfjs-dist" / "package.json"
    if not plan_index.node_bin() or not pdfjs.exists() or not sheet_thumbs._SCRIPT.is_file():
        pytest.skip("Node and the frontend's pdf.js are needed to draw thumbnails")
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1" / "source").mkdir(parents=True)
    doc = Document()
    for label in ("A-101", "A-102"):
        page = doc.new_page(width=792, height=612)
        page.draw_rect((40, 40, 752, 572), width=2)
        page.insert_text((60, 80), label, fontsize=24)
    doc.save(tmp_path / "p1" / "source" / "plans.pdf")
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple", "source_files": [
        {"name": "plans.pdf", "sha256": "ab" * 32}]}))
    return TestClient(main.app)


def test_thumbnail_is_drawn_once_and_served_from_the_cache(tmp_path, monkeypatch):
    import io
    from PIL import Image
    import sheet_thumbs
    c = _thumb_project(tmp_path, monkeypatch)
    r = c.get("/api/projects/p1/canvas/thumb/plans.pdf?page=2&w=640&v=" + "ab" * 32)
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert "immutable" in r.headers["cache-control"]
    image = Image.open(io.BytesIO(r.content))
    assert image.size == (640, 495)   # 792 x 612 points at 640 px wide, rounded up as the gallery's canvas
    assert min(image.convert("L").getdata()) < 64   # the drawing is on it
    cached = sheet_thumbs.cache_path(tmp_path / "p1", "ab" * 32, 2, 640)
    assert cached.read_bytes() == r.content
    cached.write_bytes(b"RIFFcached")   # a second ask reads the stored image, never draws again
    assert c.get("/api/projects/p1/canvas/thumb/plans.pdf?page=2&w=640").content == b"RIFFcached"


def test_thumbnail_of_a_missing_page_or_file_is_not_found(tmp_path, monkeypatch):
    c = _thumb_project(tmp_path, monkeypatch)
    assert c.get("/api/projects/p1/canvas/thumb/plans.pdf?page=3").status_code == 404
    assert c.get("/api/projects/p1/canvas/thumb/other.pdf?page=1").status_code == 404
    assert c.get("/api/projects/p1/canvas/thumb/..%2Fproject.json?page=1").status_code == 404


def test_thumbnail_without_a_renderer_leaves_the_gallery_to_draw_it(tmp_path, monkeypatch):
    import sheet_thumbs
    c = _thumb_project(tmp_path, monkeypatch)
    monkeypatch.setattr(plan_index, "node_bin", lambda: "")
    monkeypatch.setattr(sheet_thumbs, "_USE_PDFIUM", False)   # no PDFium worker either: no renderer at all
    r = c.get("/api/projects/p1/canvas/thumb/plans.pdf?page=1&w=320")
    assert r.status_code == 503


def test_thumbnail_pdfium_failing_falls_back_to_pdfjs(tmp_path, monkeypatch):
    import sheet_thumbs
    if not plan_index.node_bin():
        pytest.skip("node not on this host")
    c = _thumb_project(tmp_path, monkeypatch)
    monkeypatch.setattr(sheet_thumbs, "_PDFIUM_SCRIPT", tmp_path / "missing_worker.py")   # PDFium's worker cannot run
    r = c.get("/api/projects/p1/canvas/thumb/plans.pdf?page=1&w=320")
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/")   # pdf.js drew it


def test_thumbnail_asked_twice_at_once_is_drawn_once(tmp_path, monkeypatch):
    # the gallery's retry and a second viewer asking for a page still being drawn wait for that draw (Office Building
    # 2026-10-27: two renderers, a 100-page set, retries piling onto the same cold pages)
    import threading
    import time
    import sheet_thumbs
    _thumb_project(tmp_path, monkeypatch)
    draws = []

    def slow_draw(path, page, width, out):
        draws.append(page)
        time.sleep(0.3)
        out.write_bytes(b"RIFFdrawn")
        return {"ok": True}
    monkeypatch.setattr(sheet_thumbs, "_draw", slow_draw)
    got = []
    ask = lambda: got.append(sheet_thumbs.thumbnail(tmp_path / "p1", tmp_path / "p1" / "source" / "plans.pdf",  # noqa: E731
                                                    "ab" * 32, 1, 640))
    threads = [threading.Thread(target=ask) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert draws == [1] and got == [b"RIFFdrawn"] * 4


def test_thumbnail_warm_up_draws_the_gallery_widths(tmp_path, monkeypatch):
    import sheet_thumbs
    _thumb_project(tmp_path, monkeypatch)
    monkeypatch.setattr(plan_index, "plan_files", lambda d, r: [{"name": "plans.pdf", "sha256": "ab" * 32}])
    monkeypatch.setattr(plan_index, "pages_for", lambda d, sha: [{"page": 1}, {"page": 2}])
    sheet_thumbs._prewarm("p1")
    for width in sheet_thumbs.PREWARM_WIDTHS:
        for page in (1, 2):
            assert sheet_thumbs.cache_path(tmp_path / "p1", "ab" * 32, page, width).is_file()


@pytest.mark.anonymous
def test_thumbnail_needs_a_signed_in_person(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    assert TestClient(main.app).get("/api/projects/p1/canvas/thumb/plans.pdf?page=1").status_code == 401
