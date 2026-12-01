import store
import title_block


def test_what_the_plans_say_is_read_once_per_source_files(tmp_path, monkeypatch):
    (tmp_path / "source").mkdir()
    pdf = tmp_path / "source" / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    monkeypatch.setattr(title_block, "_FROM_PLANS", {})
    monkeypatch.setattr(title_block, "project_sheets", lambda pdir: ["a.pdf#1"])
    reads = []
    monkeypatch.setattr(title_block, "_lines", lambda source, sheet: reads.append(sheet) or [])
    first = title_block.from_plans(tmp_path)
    n = len(reads)
    assert title_block.from_plans(tmp_path) == first and len(reads) == n and n >= 1
    pdf.write_bytes(b"%PDF-1.4 changed")                 # a re-uploaded file reads again
    title_block.from_plans(tmp_path)
    assert len(reads) > n


def test_a_fresh_server_reads_what_the_plans_say_from_the_index_folder(tmp_path, monkeypatch):
    """Office Building 2026-10-27: a fresh server's first read_project_info waited 2 x 30 s on another read's PDF lock."""
    (tmp_path / "source").mkdir()
    (tmp_path / "source" / "a.pdf").write_bytes(b"%PDF-1.4 test")
    monkeypatch.setattr(title_block, "_FROM_PLANS", {})
    monkeypatch.setattr(title_block, "project_sheets", lambda pdir: ["a.pdf#1"])
    monkeypatch.setattr(title_block, "_lines", lambda source, sheet: [])
    first = title_block.from_plans(tmp_path)
    monkeypatch.setattr(title_block, "_FROM_PLANS", {})              # another process
    monkeypatch.setattr(title_block, "project_sheets", lambda pdir: (_ for _ in ()).throw(AssertionError("opened")))
    assert title_block.from_plans(tmp_path) == first
