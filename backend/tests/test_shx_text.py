"""Text AutoCAD drew as linework (shx_text.py).

A sheet lettered in an SHX font has strokes where its labels are and the
words in hidden "AutoCAD SHX Text" comments over them. Pinned here:
- search_sheet_text and extract_sheet_text find those labels, in the same
  visual frame as the page's own text (a rotated page included);
- a comment over a paragraph is left out (not placeable line by line);
- a label the page's own text already carries there counts once;
- the set-wide plan search finds them, and a page whose only text is SHX
  labels is not reported as a scan.
"""
import pdf_fixtures as fitz
import pytest

import plan_search
import sheet_image
import shx_text

W, H = 600, 400


def _shx(page, rect, text, title=shx_text.SHX_TITLE):
    a = page.add_rect_annot(fitz.Rect(*rect))
    a.set_info(title=title, content=text)
    a.set_border(width=0)
    a.update()


def _sheet(path, rotate=0, own=()):
    doc = fitz.open()
    p = doc.new_page(width=W, height=H)
    for (x, y, t) in own:
        p.insert_text((x, y), t, fontsize=10)
    p.draw_line((100, 60), (160, 60))                       # the strokes the font drew
    _shx(p, (100, 50, 160, 62), "AHU-1")                     # one line, across
    _shx(p, (300, 100, 312, 180), "24x12 SA")                # on end, along a riser
    _shx(p, (400, 200, 470, 228), "EXHAUST FAN & LOUVRE(E) TYP OF 2")   # a paragraph: two lines tall
    _shx(p, (50, 300, 120, 312), "ROOM 101", title="Some other comment")  # not an SHX comment
    if rotate:
        p.set_rotation(rotate)
    doc.save(path)
    return path


def test_labels_read_one_line_and_turned_skip_paragraphs(tmp_path):
    doc = fitz.open(_sheet(tmp_path / "m.pdf"))
    texts = [t for _, t in shx_text.shx_labels(doc[0])]
    assert texts == ["AHU-1", "24x12 SA"]


def test_search_sheet_text_finds_shx_labels(tmp_path):
    _sheet(tmp_path / "m.pdf")
    r = sheet_image.search_sheet_text(tmp_path, "m.pdf", "ahu-1")
    assert r["count"] == 1
    x0, y0, x1, y1 = r["hits"][0]["bbox_norm"]
    assert abs(x0 - 100 / W) < 0.01 and abs(y1 - 62 / H) < 0.01


def test_search_on_a_rotated_page_lands_where_the_canvas_draws_it(tmp_path):
    _sheet(tmp_path / "m.pdf", rotate=90)
    r = sheet_image.search_sheet_text(tmp_path, "m.pdf", "AHU-1")
    assert r["count"] == 1
    plain = fitz.Rect(100, 50, 160, 62)
    doc = fitz.open(tmp_path / "m.pdf")
    vis = (plain * doc[0].rotation_matrix).normalize()
    vw, vh = doc[0].rect.width, doc[0].rect.height
    cx, cy = r["hits"][0]["center_norm"]
    assert abs(cx - (vis.x0 + vis.x1) / 2 / vw) < 0.01 and abs(cy - (vis.y0 + vis.y1) / 2 / vh) < 0.01


def test_extract_sheet_text_reads_shx_lines(tmp_path):
    _sheet(tmp_path / "m.pdf")
    r = sheet_image.extract_sheet_text(tmp_path, "m.pdf")
    texts = [ln["text"] for ln in r["lines"]]
    assert "AHU-1" in texts and "24x12 SA" in texts
    assert not any("EXHAUST" in t for t in texts)


def test_a_label_the_page_already_carries_counts_once(tmp_path):
    _sheet(tmp_path / "m.pdf", own=[(102, 60, "AHU-1")])
    r = sheet_image.search_sheet_text(tmp_path, "m.pdf", "AHU-1")
    assert r["count"] == 1


def test_plan_search_finds_shx_and_an_shx_only_page_is_not_a_scan(tmp_path):
    proj = tmp_path / "p"
    (proj / "source").mkdir(parents=True)
    _sheet(proj / "source" / "m.pdf")
    record = {"source_files": [{"name": "m.pdf", "sha256": "x", "kind": ""}]}
    r = plan_search.search_plan_set(proj, record, "24x12")
    assert r["no_text_pages"] == []
    assert len(r["hits"]) == 1 and r["hits"][0]["sheet_id"].startswith("m.pdf")
