"""The overview's Documents figure is the uploaded set's size, beside how much is read (live 2026-11-06).

Fictional files. On the hosted app the overview read "DOCUMENTS 44 pages" while 56 pages were uploaded in 7 files (and
"33" of 56 the day before): the files still queued for reading were left out, so the count looked final and wrong.
plan_index.summary now reports pages_uploaded (every uploaded PDF, from the manifest or the file) and the overview shows
"56 pages · 44 read" until every page is read.
"""
import json
import subprocess
from pathlib import Path

import pdf_fixtures as fitz

import plan_index
import store

ROOT = Path(__file__).resolve().parents[2]


def _pdf(path, pages):
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page(width=100, height=100)
    doc.save(path)
    doc.close()


def test_summary_counts_every_uploaded_pdf_read_or_queued(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    for name, pages in (("a.pdf", 2), ("b.pdf", 3), ("specs.pdf", 4), ("photo.pdf", 1)):
        _pdf(src / name, pages)
    record = {"id": "p1", "source_files": [
        {"name": "a.pdf", "sha256": "a" * 64},
        {"name": "b.pdf", "sha256": "b" * 64},                                   # queued: no count anywhere yet
        {"name": "specs.pdf", "sha256": "c" * 64, "document_role": "specification", "pages": 4},
        {"name": "photo.pdf", "sha256": "d" * 64, "kind": "attachment"},          # not a document of the set
    ]}
    monkeypatch.setattr(store, "get_project", lambda pid: record)
    monkeypatch.setattr(plan_index, "_pages_for", lambda d, sha: [{"page": 1, "has_text": True}, {"page": 2, "has_text": True}]
                        if sha == "a" * 64 else None)
    monkeypatch.setattr(plan_index, "state", lambda d: {"files": {"a" * 64: {"pages": 2}}})
    monkeypatch.setattr(plan_index, "running", lambda pid: True)
    monkeypatch.setattr(plan_index, "available", lambda: True)
    out = plan_index.summary("p1", sheets=False)
    assert out["pages_uploaded"] == 9 and out["pages_uploaded_known"] is True and out["files_uploaded"] == 3
    assert out["pages_total"] == 5 and out["pages_drawings"] == 5 and out["pages_read"] == 2


def _figure(index, files=0):
    script = ("import {documentsFigure} from './frontend/src/lib/planIndexStatus.js';"
              f"console.log(JSON.stringify(documentsFigure({json.dumps(index)}, {files})));")
    result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True,
                            timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_the_overview_shows_the_uploaded_size_and_how_much_is_read():
    reading = {"state": "indexing", "pages_uploaded": 56, "pages_uploaded_known": True, "pages_total": 56,
               "pages_total_known": True, "pages_read": 44}
    assert _figure(reading, 7) == "56 pages · 44 read"
    # a backend that still left the queued files out of pages_total: the uploaded size wins, the read count is shown
    assert _figure({**reading, "state": "ready", "pages_total": 44}, 7) == "56 pages"
    assert _figure({**reading, "state": "stale", "pages_total": 44}, 7) == "56 pages · 44 read"
    # every page read: the size alone
    assert _figure({**reading, "state": "ready", "pages_read": 56}, 7) == "56 pages"
    # a spec book is not read by the plan reader: a finished set does not read "· 44 read" forever
    assert _figure({**reading, "state": "ready", "pages_total": 44, "pages_drawings": 44, "pages_read": 44}, 7) == "56 pages"
    # nothing counted yet: the file count
    assert _figure({"state": "indexing", "pages_uploaded_known": False, "pages_total_known": False}, 7) == "7 files"
    # an older server without pages_uploaded keeps its own total, with the read count while reading
    assert _figure({"state": "indexing", "pages_total": 33, "pages_total_known": True, "pages_read": 10}, 7) == "33 pages · 10 read"


def test_signed_out_sheet_list_shows_the_scale_set_by_hand(tmp_path, monkeypatch):
    """Concrete trade check 2026-11-21: without the Plan Indexer every sheet read "Scale not read" in Documents, even
    the ones whose 1/4" = 1'-0" the estimator set on the canvas. A hand-set scale is shown as set; the rest stay unread."""
    import plan_reading
    SCALE = '1/4" = 1\'-0"'
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    _pdf(src / "set.pdf", 2)
    (tmp_path / "p1" / "takeoff_canvas").mkdir()
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps({"sheets": [
        {"sheet_id": "set.pdf#2", "units_per_px": 1 / 36, "scale_origin": {"selected_label": SCALE, "actor": "human"}}]}))
    record = {"id": "p1", "source_files": [{"name": "set.pdf", "sha256": "a" * 64}]}
    monkeypatch.setattr(store, "get_project", lambda pid: record)
    monkeypatch.setattr(plan_index, "_pages_for", lambda d, sha: None)
    monkeypatch.setattr(plan_index, "state", lambda d: {"files": {"a" * 64: {"pages": 2}}})
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)
    sheets = {s["sheet_id"]: s for s in plan_index.summary("p1", sheets=True)["sheets"]}
    assert sheets["set.pdf#2"]["scale"] == {"label": SCALE, "set_by": "hand"}
    assert sheets["set.pdf"]["scale"] is None
