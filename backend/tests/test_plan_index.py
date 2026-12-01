"""The plan-set index: every page of every discipline, read once when plans arrive.

Pinned:
- an upload starts the background pass; the upload itself doesn't wait for it
- every page is read — no page cap, no trade filter: an architectural, a
  mechanical and an electrical sheet all come back with their sheet numbers
  (the canvas's reader: a building-prefixed 607-M-402 too), the drawn scale
  note, and a scanned page NAMED as scanned
- set-wide search runs on the index (every page, the SHX labels included), and
  a phrase stacked on two printed lines ("MENS" over "RESTROOM") is one hit
- the sheet graph lists the schedules across the set, cells cited
- the addenda reader takes the index's sheet number where its own reads none
- the index lives in the project's workspace (backed up with it), never the browser
- the chat assistant reads it through the same routes
- a host that can't index says so, and search still walks the set
Skipped where Node or the frontend packages are missing — except the
`unavailable` contract, pinned everywhere.
"""
import json
import shutil
import time
import threading
from pathlib import Path

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import main
import plan_index
import sheet_index
import store

FIX = Path(__file__).resolve().parents[2] / "scripts" / "fixtures"
W, H = 1224, 792   # 17 x 11 in

needs_indexer = pytest.mark.skipif(not plan_index.available(),
                                   reason="Node or the frontend packages are not installed — the unavailable path is pinned instead")


def _shx(page, rect, text):
    a = page.add_rect_annot(fitz.Rect(*rect))
    a.set_info(title="AutoCAD SHX Text", content=text)
    a.set_border(width=0)
    a.update()


def _set(path):
    """Three disciplines and a scan: a building-prefixed number on the mechanical
    sheet, SHX labels on the electrical one, a stacked room name, scale notes."""
    doc = fitz.open()
    for no, title, body in (("A-101", "FLOOR PLAN", "arch"), ("607-M-402", "MECHANICAL PLAN", "mech"),
                            ("E-201", "LIGHTING PLAN", "elec")):
        p = doc.new_page(width=W, height=H)
        p.insert_text((1080, 760), no, fontsize=18)
        p.insert_text((1000, 700), title, fontsize=9)
        p.insert_text((1000, 715), 'SCALE: 1/8" = 1\'-0"', fontsize=7)
        if body == "arch":
            p.insert_text((200, 300), "MENS", fontsize=8)
            p.insert_text((200, 310), "RESTROOM", fontsize=8)
            p.insert_text((200, 322), "104", fontsize=8)
            p.insert_text((400, 300), "OFFICE", fontsize=8)
        if body == "mech":
            p.insert_text((300, 300), "RTU-1", fontsize=8)
        if body == "elec":
            p.draw_line((300, 400), (360, 400))
            _shx(p, (300, 390, 360, 402), "PANEL LP-2")
    scan = doc.new_page(width=W, height=H)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 40), False)
    pix.clear_with(200)
    scan.insert_image(fitz.Rect(0, 0, W, H), pixmap=pix)
    doc.save(path)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    c = TestClient(main.app)
    rec = store.create_project("Index", "", "", "")
    c.pid = rec["id"]
    c.tmp = tmp_path
    return c


def _upload(c, *paths):
    for p in paths:
        with open(p, "rb") as fh:
            r = c.post(f"/api/projects/{c.pid}/upload", files={"files": (Path(p).name, fh, "application/pdf")})
        assert r.status_code == 200, r.text


def _wait(c, timeout=120):
    t0 = time.time()
    while plan_index.running(c.pid):
        assert time.time() - t0 < timeout, "index pass never finished"
        time.sleep(0.1)


def test_a_host_that_cannot_index_says_so_and_search_still_works(client, tmp_path, monkeypatch):
    monkeypatch.setattr(plan_index, "available", lambda: False)
    _upload(client, _set(tmp_path / "set.pdf"))
    s = client.get(f"/api/projects/{client.pid}/plan-index").json()
    assert s["state"] == "unavailable" and s["pages_indexed"] == 0
    assert client.post(f"/api/projects/{client.pid}/plan-index/rebuild").status_code == 503
    r = client.get(f"/api/projects/{client.pid}/canvas/plan-search", params={"q": "OFFICE"}).json()
    assert r["count"] == 1 and r["pages_indexed"] == 0, "the page-by-page walk still answers"
    g = client.get(f"/api/projects/{client.pid}/sheet-graph").json()
    assert g["items"] == [] and g["state"] == "unavailable"


def test_routes_need_a_seat(client):
    client.cookies.clear()
    assert client.get(f"/api/projects/{client.pid}/plan-index").status_code == 401
    assert client.get(f"/api/projects/{client.pid}/sheet-graph").status_code == 401


@needs_indexer
def test_every_page_of_every_discipline_is_read_on_upload(client, tmp_path):
    t0 = time.time()
    _upload(client, _set(tmp_path / "set.pdf"))
    assert time.time() - t0 < 5, "the upload never waits for the index"
    _wait(client)
    s = client.get(f"/api/projects/{client.pid}/plan-index").json()
    assert s["state"] == "ready", s
    assert s["pages_indexed"] == s["pages_total"] == 4
    nums = {x["sheet_id"]: x["sheet_no"] for x in s["sheets"]}
    assert nums == {"set.pdf": "A-101", "set.pdf#2": "607-M-402", "set.pdf#3": "E-201", "set.pdf#4": ""}
    assert all(x["scale"] and x["scale"]["label"] == '1/8" = 1\'-0"' for x in s["sheets"][:3])
    assert s["scanned_pages"] == ["set.pdf#4"], "a scan is named, never silently skipped"
    assert s["shx_labels"] == 1
    # stored with the project (the workspace the R2 backup carries), keyed by content
    idx = client.tmp / client.pid / "index"
    assert list((idx / "pages").glob("*.json.gz")) and (idx / "state.json").exists()


@needs_indexer
def test_search_reads_the_index_with_shx_and_stacked_lines(client, tmp_path):
    _upload(client, _set(tmp_path / "set.pdf"))
    _wait(client)
    q = lambda t: client.get(f"/api/projects/{client.pid}/canvas/plan-search", params={"q": t}).json()   # noqa: E731
    r = q("mens restroom")
    assert r["pages_indexed"] == r["pages_total"] == 4 and not r["partial"]
    assert r["count"] == 1 and r["hits"][0]["sheet_id"] == "set.pdf", "a name stacked on two lines is one hit"
    x0, y0, x1, y1 = r["hits"][0]["bbox_norm"]
    assert x0 < 200 / W + 0.01 and y1 > 305 / H, "the hit box covers both printed lines"
    shx = q("LP-2")
    assert shx["count"] == 1 and shx["hits"][0]["sheet_id"] == "set.pdf#3", "a label drawn as CAD linework is found"
    assert q("RTU-1")["sheets"][0]["sheet_no"] == "607-M-402"
    assert q("NOT ON ANY SHEET")["count"] == 0
    assert q("OFFICE")["no_text_pages"] == ["set.pdf#4"]


@needs_indexer
def test_the_addenda_reader_takes_the_indexed_sheet_number(client, tmp_path):
    _upload(client, _set(tmp_path / "set.pdf"))
    _wait(client)
    rec = store.get_project(client.pid)
    sha = rec["source_files"][0]["sha256"]
    pages = sheet_index.index_file(client.tmp / client.pid, "set.pdf", sha)
    by = {p["page"]: p for p in pages}
    assert by[2]["sheet_no"] == "607-M-402"
    assert by[1]["sheet_no"] == "A-101"


@needs_indexer
def test_a_new_upload_indexes_only_what_changed(client, tmp_path):
    _upload(client, _set(tmp_path / "set.pdf"))
    _wait(client)
    first = json.loads((client.tmp / client.pid / "index" / "state.json").read_text())
    _upload(client, FIX / "room-finish-schedule.pdf")
    _wait(client)
    s = client.get(f"/api/projects/{client.pid}/plan-index").json()
    assert s["files_indexed"] == 2 and s["state"] == "ready"
    after = json.loads((client.tmp / client.pid / "index" / "state.json").read_text())
    sha = store.get_project(client.pid)["source_files"][0]["sha256"]
    assert after["files"][sha] == first["files"][sha], "the first file was not read again"


def test_the_page_cache_is_bounded_by_pages_not_just_files(tmp_path, monkeypatch):
    """Twelve 1,500-page files parsed in memory is gigabytes: the cache also
    evicts by total pages."""
    monkeypatch.setattr(plan_index, "_PAGES_CACHE", {})
    monkeypatch.setattr(plan_index, "_PAGES_CACHE_MAX_PAGES", 100)
    shas = []
    for i in range(4):
        sha = f"{i:02d}" * 16
        shas.append(sha)
        doc = {"version": plan_index.INDEX_VERSION, "pages": [{"page": n + 1} for n in range(60)]}
        p = plan_index._pages_path(tmp_path, sha)
        p.parent.mkdir(parents=True, exist_ok=True)
        import gzip
        p.write_bytes(gzip.compress(json.dumps(doc).encode()))
        assert len(plan_index.pages_for(tmp_path, sha)) == 60
        assert sum(len(v) for v in plan_index._PAGES_CACHE.values()) <= 100, "cache holds more pages than its cap"
    assert len(plan_index._PAGES_CACHE) == 1


def test_rereading_needs_a_seat(client):
    """UX audit #9: "Re-read these pages" is an authenticated recovery."""
    client.cookies.clear()
    assert client.post(f"/api/projects/{client.pid}/plan-index/reread", json={}).status_code == 401


def test_a_host_that_cannot_index_refuses_a_reread(client, tmp_path, monkeypatch):
    monkeypatch.setattr(plan_index, "available", lambda: False)
    _upload(client, _set(tmp_path / "set.pdf"))
    assert client.post(f"/api/projects/{client.pid}/plan-index/reread", json={}).status_code == 503


