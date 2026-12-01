"""get_annotations' summary lists every page of the documents, not only the sheets opened on the canvas
(demo 2026-11-21: the MCP sheet list showed page 13 of a set whose page 26 renders)."""
import agent_tools
import store


def test_the_summary_lists_every_source_page(monkeypatch):
    monkeypatch.setattr(store, "get_project", lambda pid: {"source_files": [
        {"name": "set.pdf", "pages": 30, "kind": "plan"},
        {"name": "old.pdf", "pages": 5, "superseded_by": "set.pdf"},
        {"name": "one.pdf", "pages": 1}]})
    data = {"project_id": "p1", "sheets": [{"sheet_id": "set.pdf#13", "units_per_px": 0.05}], "shapes": [], "conditions": []}
    out = agent_tools._view_annotations(data, {"summary": True})
    pages = out["source_pages"]
    keys = [p["sheet_id"] for p in pages]
    assert "set.pdf#26" in keys and "set.pdf#13" in keys and "one.pdf" in keys and not any(k.startswith("old.pdf") for k in keys)
    assert next(p for p in pages if p["sheet_id"] == "set.pdf#13")["on_canvas"] is True
    assert next(p for p in pages if p["sheet_id"] == "set.pdf#26")["on_canvas"] is False
    assert len(pages) == 31
