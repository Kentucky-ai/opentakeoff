"""Without the Plan Indexer, a sheet named by its printed number ("take off A101", "set the scale on A101") resolves from
the free reader's sheet numbers, the same ones name_sheets lists (walk of the full path on a public set, 2026-12-05: the
Assistant's takeoff answered "no sheet numbered A101"). Fictional sheets."""
import main
import os_reading


def test_free_reader_numbers_name_the_sheets(monkeypatch):
    def locked(*a, **k):
        raise RuntimeError("Plan Indexer locked")
    monkeypatch.setattr(main.plan_index, "plan_files", locked)
    monkeypatch.setattr(os_reading, "use", lambda project_id="": True)
    monkeypatch.setattr(os_reading, "pages", lambda project_id: [
        {"key": "set.pdf#1", "sheet_number": "G001"}, {"key": "set.pdf#13", "sheet_number": "A101"},
        {"key": "set.pdf#14", "sheet_number": None}])
    assert main._sheet_numbers_by_key("fictional") == {"set.pdf": "G001", "set.pdf#13": "A101"}
    import agent_tools
    assert agent_tools._sheet_by_number("fictional", "A-101") == "set.pdf#13"


def test_indexed_numbers_still_win(monkeypatch):
    monkeypatch.setattr(main.plan_index, "plan_files", lambda pdir, rec: [{"name": "set.pdf", "sha256": "x"}])
    monkeypatch.setattr(main.plan_index, "sheet_numbers", lambda pdir, sha: {2: "A102"})
    monkeypatch.setattr(os_reading, "pages", lambda project_id: (_ for _ in ()).throw(AssertionError("not asked")))
    assert main._sheet_numbers_by_key("fictional") == {"set.pdf#2": "A102"}
