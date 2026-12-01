"""A sheet's page size comes from one parse of the file, however many of its pages are asked for.

Every save of measured geometry asks for the size of each sheet that has shapes. The answer was cached per page in 256
slots, so a walk across a 500-page set never hit it and each page re-parsed the whole page tree: 37 s to save 3,000 shapes
on a synthetic 500-page set, 0.9 s now. The numbers are unchanged."""
import pdf_fixtures as fitz
import pdfdoc
import sheet_image


def _set(tmp_path, pages=120):
    doc = fitz.open()
    for n in range(pages):
        page = doc.new_page(width=200 + n, height=300)
        if n % 7 == 0:
            page.set_rotation(90)
    doc.save(tmp_path / "set.pdf")
    doc.close()
    return tmp_path


def test_one_parse_for_every_page_and_the_same_sizes(tmp_path, monkeypatch):
    source = _set(tmp_path)
    expected = []
    for n in range(120):
        frame = pdfdoc.page_metadata(source / "set.pdf", n)
        expected.append((float(frame.rect.width), float(frame.rect.height), int(frame.rotation or 0)))
    sheet_image._file_page_pts.cache_clear()
    parses = {"n": 0}
    real = pdfdoc.page_frames

    def counted(path):
        parses["n"] += 1
        return real(path)
    monkeypatch.setattr(pdfdoc, "page_frames", counted)
    got = [sheet_image.sheet_page_pt(source, f"set.pdf#{n + 1}") for n in range(120)]
    got += [sheet_image.sheet_page_pt(source, f"set.pdf#{n + 1}") for n in range(120)]   # a second save
    assert got[:120] == expected and got[120:] == expected
    assert parses["n"] == 1, parses


def test_a_page_outside_the_file_is_still_an_index_error(tmp_path):
    source = _set(tmp_path, pages=3)
    sheet_image._file_page_pts.cache_clear()
    try:
        sheet_image.sheet_page_pt(source, "set.pdf#4")
    except IndexError:
        return
    raise AssertionError("page 4 of a 3-page file must raise IndexError")
