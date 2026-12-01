"""Takeoff Canvas endpoint tests (no Claude, no network).

Covers the Phase 0 spike's two read endpoints:
  GET /canvas/sheets         — list source PDFs available to the canvas
  GET /canvas/source/{name}  — serve a source PDF for in-browser rendering

Regression guard: source_files entries are dicts ({name, bytes, sha256, kind}),
not strings — the first cut of canvas_sheets ran .endswith() on the dict repr and
returned an empty list. These tests pin the dict handling.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    proj = tmp_path / "proj1"
    (proj / "source").mkdir(parents=True)
    # two plan PDFs + one spec PDF on disk
    for name in ("A-160 FINISH PLAN.pdf", "A-121 FLOOR PLAN.pdf", "A-800 SPECS.pdf"):
        (proj / "source" / name).write_bytes(b"%PDF-1.4\n" + b"x" * 200)
    record = {
        "id": "proj1",
        "name": "P",
        "source_files": [
            {"name": "A-160 FINISH PLAN.pdf", "bytes": 209, "sha256": "a", "kind": "plan"},
            {"name": "A-121 FLOOR PLAN.pdf", "bytes": 209, "sha256": "b", "kind": "plan"},
            {"name": "A-800 SPECS.pdf", "bytes": 209, "sha256": "c", "kind": "spec"},
            {"name": "notes.txt", "bytes": 10, "sha256": "d", "kind": "plan"},   # non-pdf → excluded
            {"name": "GHOST.pdf", "bytes": 1, "sha256": "e", "kind": "plan"},     # not on disk → excluded
        ],
    }
    (proj / "project.json").write_text(json.dumps(record))
    return TestClient(main.app)


def test_sheets_lists_pdfs_from_dict_entries(client):
    r = client.get("/api/projects/proj1/canvas/sheets")
    assert r.status_code == 200
    names = [s["name"] for s in r.json()["sheets"]]
    # the three real PDFs present on disk, in record order; txt + missing excluded
    assert names == ["A-160 FINISH PLAN.pdf", "A-121 FLOOR PLAN.pdf", "A-800 SPECS.pdf"]
    assert "notes.txt" not in names and "GHOST.pdf" not in names


def test_sheets_reports_kind(client):
    sheets = {s["name"]: s["kind"] for s in client.get("/api/projects/proj1/canvas/sheets").json()["sheets"]}
    assert sheets["A-160 FINISH PLAN.pdf"] == "plan"
    assert sheets["A-800 SPECS.pdf"] == "spec"


def test_source_serves_pdf(client):
    r = client.get("/api/projects/proj1/canvas/source/A-160 FINISH PLAN.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")


def test_source_404_for_missing(client):
    assert client.get("/api/projects/proj1/canvas/source/nope.pdf").status_code == 404


def test_source_rejects_non_pdf(client, tmp_path):
    (tmp_path / "proj1" / "source" / "notes.txt").write_text("hi")
    assert client.get("/api/projects/proj1/canvas/source/notes.txt").status_code == 404


def test_source_path_traversal_blocked(client):
    # Path(name).name strips any directory component → can't escape source/
    r = client.get("/api/projects/proj1/canvas/source/..%2f..%2fproject.json")
    assert r.status_code == 404


def test_sheets_unknown_project_404(client):
    assert client.get("/api/projects/ghostproj/canvas/sheets").status_code == 404


def test_sheets_surfaces_manifest_page_counts(client):
    """Manifest `pages` reaches the gallery; entries without it omit the key
    (the frontend falls back to client-side enumeration for those)."""
    store.patch_source_pages("proj1", {("A-160 FINISH PLAN.pdf", "a"): 3})
    sheets = {s["name"]: s for s in client.get("/api/projects/proj1/canvas/sheets").json()["sheets"]}
    assert sheets["A-160 FINISH PLAN.pdf"]["pages"] == 3
    assert "pages" not in sheets["A-121 FLOOR PLAN.pdf"]


def test_patch_source_pages_is_surgical(client):
    """Only recognized (name, sha) entries gain pages; an existing count is
    never overwritten; unknown keys are ignored."""
    store.patch_source_pages("proj1", {("A-160 FINISH PLAN.pdf", "a"): 3})
    store.patch_source_pages("proj1", {
        ("A-160 FINISH PLAN.pdf", "a"): 99,          # already stamped — keep 3
        ("A-121 FLOOR PLAN.pdf", "WRONG-SHA"): 7,     # sha mismatch — ignored
        ("NOPE.pdf", "z"): 5,                          # unknown — ignored
    })
    rec = store.get_project("proj1")
    by = {s["name"]: s for s in rec["source_files"] if isinstance(s, dict)}
    assert by["A-160 FINISH PLAN.pdf"]["pages"] == 3
    assert "pages" not in by["A-121 FLOOR PLAN.pdf"]
