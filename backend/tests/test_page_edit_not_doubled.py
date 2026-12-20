"""Retest G17: a page edit (Rotate) saves the file as a new revision and supersedes the old one; the set then counted both
(a 43-sheet set read 86 pages). plan_index.summary counts the current files only (pages_total, pages_read,
pages_indexed), and the uploaded size leaves the page edit's old file out. Fictional files."""
import pdf_fixtures as fitz

import plan_index
import store


def _pdf(path, pages):
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page(width=100, height=100)
    doc.save(path)
    doc.close()


def test_a_rotated_file_is_counted_once(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    _pdf(src / "set.pdf", 3)
    _pdf(src / "set-2.pdf", 3)
    record = {"id": "p1", "source_files": [
        {"name": "set.pdf", "sha256": "a" * 64, "superseded_by": "set-2.pdf", "superseded_reason": "page_edit"},
        {"name": "set-2.pdf", "sha256": "b" * 64},
    ]}
    read = {"a" * 64: [{"page": p, "has_text": True} for p in (1, 2, 3)],
            "b" * 64: [{"page": p, "has_text": True} for p in (1, 2, 3)]}
    monkeypatch.setattr(store, "get_project", lambda pid: record)
    monkeypatch.setattr(plan_index, "_pages_for", lambda d, sha: read.get(sha))
    monkeypatch.setattr(plan_index, "state", lambda d: {"files": {k: {"pages": 3} for k in read}})
    monkeypatch.setattr(plan_index, "running", lambda pid: False)
    monkeypatch.setattr(plan_index, "available", lambda: True)
    out = plan_index.summary("p1", sheets=False)
    assert out["pages_total"] == 3 and out["pages_indexed"] == 3 and out["pages_read"] == 3
    assert out["pages_uploaded"] == 3 and out["files_uploaded"] == 1
    # the old file is still listed, marked, for the gallery and Documents
    assert [f["name"] for f in out["files"]] == ["set.pdf", "set-2.pdf"]
    assert out["files"][0].get("superseded_by") == "set-2.pdf"
