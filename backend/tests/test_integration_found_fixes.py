"""Bugs found while integrating the phase branches (claude/integration), each pinned here.

- wall_openings._tag_segments_pt called sheet_image without importing it: any engine other than PDFium (the
  PyMuPDF rollback) raised NameError instead of reading the tag's outline.
- the Plan Indexer stand-in's scale_reader.read_all logged a failed sheet through an undefined ``log``: one bad
  sheet raised NameError and stopped the whole set's scale reads instead of being skipped.
- a save on a checkout without its JavaScript packages (frontend/node_modules: a fresh git worktree) answered the
  generic 503 "Quantity calculation did not complete", logged nothing, and read as a flaky round-trip test; it now
  names the missing ruler and logs the engine's cause.
"""
import pytest


def test_tag_segments_read_through_the_walk_when_the_engine_is_not_pdfium(monkeypatch):
    import pdfdoc
    import sheet_image
    import wall_openings
    monkeypatch.setattr(pdfdoc, "engine_name", lambda: "pymupdf")
    ink = {"page_pt": (200.0, 100.0), "segs": [0.0, 0.0, 0.5, 0.5, 0.1, 0.1, 0.2, 0.2], "flags": [0, 4]}
    monkeypatch.setattr(sheet_image, "extract_sheet_ink", lambda source_dir, sheet: ink)
    segs, size = wall_openings._tag_segments_pt("unused", "A101.pdf")
    assert size == (200.0, 100.0)
    assert segs.tolist() == [[0.0, 0.0, 100.0, 50.0]]          # the fill-only figure is left out, fractions to points


def _save_one_room(tmp_path, monkeypatch, engine):
    """PUT one measured room through the real canvas save, with the quantity engine's subprocess answered by engine()."""
    import subprocess

    import canvas_metrics
    import main
    import store
    from tests import oss_fixtures as fx
    from fastapi.testclient import TestClient
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    pid = store.create_project("Ruler", "Acme Builders", "K-12", "2026-11-20")["id"]
    (store.PROJECTS_DIR / pid / "source" / "A101.pdf").write_bytes(fx.pdf("A101"))
    real = subprocess.run
    monkeypatch.setattr(canvas_metrics.subprocess, "run",
                        lambda cmd, *a, **k: engine(cmd) if "quantity-preview" in cmd else real(cmd, *a, **k))
    body = {"sheets": [{"sheet_id": "A101.pdf", "units_per_px": 0.05}],
            "conditions": [{"id": "c1", "finish_tag": "PT-1"}],
            "shapes": [{"id": "s1", "sheet_id": "A101.pdf", "condition_id": "c1", "measure_role": "floor_area",
                        "verts_norm": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]]}]}
    return TestClient(main.app).put(f"/api/projects/{pid}/canvas/annotations", json=body)


def test_a_save_without_the_ruler_packages_says_so_and_logs_why(tmp_path, monkeypatch, caplog):
    import subprocess
    missing = lambda cmd: subprocess.CompletedProcess(cmd, 1, "", "node:internal/...\nError [ERR_MODULE_NOT_FOUND]: "  # noqa: E731
                                                      "Cannot find package 'flatbush' imported from occlusion.ts")
    with caplog.at_level("WARNING", logger="spline.canvas"):
        r = _save_one_room(tmp_path, monkeypatch, missing)
    assert r.status_code == 503
    assert "quantity ruler is not installed" in r.json()["detail"] and "not saved" in r.json()["detail"]
    assert any("ERR_MODULE_NOT_FOUND" in m and "exit 1" in m for m in caplog.messages)


def test_any_other_ruler_failure_keeps_the_generic_refusal_with_its_cause_logged(tmp_path, monkeypatch, caplog):
    import subprocess
    with caplog.at_level("WARNING", logger="spline.canvas"):
        r = _save_one_room(tmp_path, monkeypatch, lambda cmd: subprocess.CompletedProcess(cmd, 0, '{"ok": false}', ""))
    assert r.status_code == 503 and r.json()["detail"].startswith("Quantity calculation did not complete")
    assert any("quantity ruler failed: KeyError" in m for m in caplog.messages)
