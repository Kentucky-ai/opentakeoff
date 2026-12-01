"""pdfdoc keeps each page's reading by the file's content: the same sheet read again (five times in one floor takeoff,
2026-10-25: ~0.4 s each on SET04 A102) is served from it. Pinned here: a cached read is the same reading, no caller can
change another's copy, a changed file is read again, and a document being drawn on is never served a cached original.
"""
import os

import pdf_fixtures
import pdfdoc


def _sheet(path, text):
    doc = pdf_fixtures.open()
    page = doc.new_page(width=600, height=400)
    page.insert_text((50, 60), text, fontsize=10)
    page.insert_text((50, 90), "SECOND LINE OF NOTES", fontsize=8)
    doc.save(path)


def _read(path):
    with pdfdoc.open_pdf(path) as doc:
        page = doc[0]
        return (page.get_text("words"), page.get_text("blocks"), page.get_text("dict"),
                [tuple(r) for r in page.search_for("NOTES")])


def test_a_second_read_is_served_from_the_cache_and_is_the_same(tmp_path, monkeypatch):
    path = tmp_path / "a.pdf"
    _sheet(path, "ALL CARPET TO RECEIVE B-1 BASE")
    first = _read(path)
    data = path.read_bytes()
    with pdfdoc.open_pdf(data) as doc:                   # bytes handed in directly are keyed by their content
        bytes_first = doc[0].get_text("words")

    def read_again(*a, **k):
        raise AssertionError("the page was read again")
    monkeypatch.setattr(pdfdoc, "_words", read_again)
    assert _read(path) == first
    with pdfdoc.open_pdf(data) as doc:
        assert doc[0].get_text("words") == bytes_first == first[0]


def test_no_caller_can_change_what_the_next_reader_gets(tmp_path):
    path = tmp_path / "b.pdf"
    _sheet(path, "SEALED CONCRETE FLOOR WITH B-3 BASE")
    words, blocks, spans, _ = _read(path)
    expected = _read(path)
    words.clear()
    blocks.append("junk")
    spans["blocks"][0]["lines"][0]["spans"][0]["text"] = "CHANGED"
    assert _read(path) == expected


def test_a_changed_file_is_read_again(tmp_path):
    path = tmp_path / "c.pdf"
    _sheet(path, "ALL CARPET TO RECEIVE B-1 BASE")
    assert any(w[4] == "B-1" for w in _read(path)[0])
    _sheet(path, "ALL TILE TO RECEIVE B-2 BASE")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    words = _read(path)[0]
    assert any(w[4] == "B-2" for w in words) and not any(w[4] == "B-1" for w in words)


def test_a_document_being_drawn_on_is_not_served_from_the_cache(tmp_path):
    path = tmp_path / "d.pdf"
    _sheet(path, "FLOOR PLAN")
    _read(path)
    doc = pdf_fixtures.open(path)
    try:
        page = doc[0]
        assert pdfdoc._reading_key(page) is None
        page.insert_text((50, 200), "ADDED LABEL", fontsize=10)
        assert "ADDED" in [w[4] for w in page.get_text("words")]
    finally:
        doc.close()


def test_the_cache_stays_within_its_byte_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(pdfdoc, "_READING_CACHE_BYTES", 1)
    monkeypatch.setattr(pdfdoc, "_READING_CACHE", {})
    for n in range(3):
        _sheet(tmp_path / f"e{n}.pdf", f"SHEET {n}")
        _read(tmp_path / f"e{n}.pdf")
    assert len(pdfdoc._READING_CACHE) == 1                 # only the most recent page is kept
