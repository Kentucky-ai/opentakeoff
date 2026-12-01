"""Planset upload: a zip's PDFs must all land — no silent 'first PDF only' drop.

Regression for the Mammoth Cave report (only the first PDF in the zip loaded). The
root cause class: basename-based dedup dropped same-named sheets. _store_pdf now
dedups by CONTENT and de-collides names.
"""
import main


def test_store_pdf_keeps_same_named_different_content(tmp_path):
    saved, names = [], set()
    a = main._store_pdf(tmp_path, saved, names, "A101.pdf", b"%PDF-sheet-one")
    b = main._store_pdf(tmp_path, saved, names, "A101.pdf", b"%PDF-sheet-two")  # same name, different bytes
    assert a is True and b is True                       # BOTH kept, not dropped
    assert len(saved) == 2
    stored = sorted(s["name"] for s in saved)
    assert stored == ["A101-2.pdf", "A101.pdf"]          # de-collided
    assert (tmp_path / "A101.pdf").exists() and (tmp_path / "A101-2.pdf").exists()


def test_store_pdf_dedups_true_duplicate(tmp_path):
    saved, names = [], set()
    assert main._store_pdf(tmp_path, saved, names, "A101.pdf", b"%PDF-same") is True
    assert main._store_pdf(tmp_path, saved, names, "copy/A101.pdf", b"%PDF-same") is False  # identical bytes
    assert len(saved) == 1


def test_store_pdf_skips_non_pdf(tmp_path):
    saved, names = [], set()
    assert main._store_pdf(tmp_path, saved, names, "notes.txt", b"hi") is False
    assert saved == []


def test_store_pdf_full_planset_all_land(tmp_path):
    # 5 distinct sheets that happen to share a basename → all 5 stored, none lost
    saved, names = [], set()
    for i in range(5):
        assert main._store_pdf(tmp_path, saved, names, "Sheet.pdf", f"%PDF-{i}".encode()) is True
    assert len(saved) == 5
    assert len({s["name"] for s in saved}) == 5          # all unique names on disk
