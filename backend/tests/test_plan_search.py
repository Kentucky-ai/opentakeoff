"""Plan-set text search (plan_search.py, GET /canvas/plan-search).

Contract pinned here:
- every non-attachment PDF source is searched, every page, in upload order;
  attachments and missing files are not;
- matches come back in the canvas frame: sheet key "file.pdf#page" (page 1 =
  bare name), bbox in VISUAL page fractions — a rotated page reports the box
  where the canvas draws it;
- each match carries the text of its line, so a schedule row reads apart
  from a room tag;
- a page with no text layer (a scan) is named in no_text_pages, never folded
  into "no match";
- limit truncates honestly (truncated: true); empty / over-long q is a 400.
"""
import json
from urllib.parse import urlencode

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import main
import plan_search
import store

W, H = 400, 200


def _page(doc, lines, rotate=0):
    page = doc.new_page(width=W, height=H)
    for (x, y, text) in lines:
        page.insert_text((x, y), text, fontsize=10)
    if rotate:
        page.set_rotation(rotate)
    return page


def _make_set(src):
    doc = fitz.open()
    _page(doc, [(20, 40, "FLOOR FINISH PLAN"), (60, 120, "OFFICE 101  CPT-2"), (300, 180, "A-101")])
    _page(doc, [(20, 40, "FINISH SCHEDULE"), (20, 80, "CPT-2 BROADLOOM CARPET 12 FT"), (20, 100, "LVT-1 PLANK")])
    _page(doc, [], rotate=0)                      # a "scan": no text layer at all
    _page(doc, [(100, 60, "CPT-2 AT STAIR")], rotate=90)
    doc.save(src / "plans.pdf")
    doc.close()
    spec = fitz.open()
    _page(spec, [(20, 40, "CPT-2 SPECIFICATION")])
    spec.save(src / "spec.pdf")
    spec.close()


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    _make_set(src)
    record = {"id": "p1", "name": "Sample Office Building", "source_files": [
        {"name": "plans.pdf", "sha256": "", "kind": ""},
        {"name": "spec.pdf", "sha256": "", "kind": "attachment"},
        {"name": "gone.pdf", "sha256": "", "kind": ""},
    ]}
    (tmp_path / "p1" / "project.json").write_text(json.dumps(record))
    return TestClient(main.app), tmp_path


def _search(client, **params):
    return client.get(f"/api/projects/p1/canvas/plan-search?{urlencode(params)}")


def test_finds_every_sheet_in_plan_order(ws):
    client, _ = ws
    r = _search(client, q="cpt-2")
    assert r.status_code == 200, r.text
    body = r.json()
    keys = [h["sheet_id"] for h in body["hits"]]
    # case-insensitive; page 1 is the bare file name; the attachment is not searched
    assert keys == ["plans.pdf", "plans.pdf#2", "plans.pdf#4"]
    assert [s["sheet_id"] for s in body["sheets"]] == keys
    assert body["files_total"] == 1 and body["pages_total"] == 4 and body["pages_searched"] == 4
    assert body["partial"] is False and body["truncated"] is False


def test_match_carries_its_line(ws):
    client, _ = ws
    hits = _search(client, q="CPT-2").json()["hits"]
    assert "BROADLOOM" in hits[1]["text"]
    assert "OFFICE 101" in hits[0]["text"]


def test_bbox_is_visual_page_fraction(ws):
    client, _ = ws
    hits = _search(client, q="CPT-2").json()["hits"]
    x0, y0, x1, y1 = hits[0]["bbox_norm"]
    # "CPT-2" starts right of x=60 on an unrotated 400×200 page, baseline y=120
    assert 0.15 < x0 < x1 < 0.6 and 0.45 < y0 < y1 < 0.65
    # the rotated page: visual frame is 200 wide × 400 tall; every box stays in [0,1]
    rx0, ry0, rx1, ry1 = hits[2]["bbox_norm"]
    assert 0 <= rx0 < rx1 <= 1 and 0 <= ry0 < ry1 <= 1
    page = fitz.open(store.PROJECTS_DIR / "p1" / "source" / "plans.pdf")[3]
    assert page.rect.width == H and page.rect.height == W   # PyMuPDF reports visual dims
    # a horizontal word on an unrotated page reads as a TALL box after a quarter turn
    assert (ry1 - ry0) * W > (rx1 - rx0) * H


def test_scan_pages_are_named_not_hidden(ws):
    client, _ = ws
    body = _search(client, q="NOTHING-LIKE-THIS").json()
    assert body["count"] == 0
    assert body["no_text_pages"] == ["plans.pdf#3"]


def test_limit_truncates_honestly(ws):
    client, _ = ws
    body = _search(client, q="CPT-2", limit=2).json()
    assert body["count"] == 2 and body["truncated"] is True


def test_bad_queries(ws):
    client, _ = ws
    assert _search(client, q="   ").status_code == 400
    assert _search(client, q="x" * 200).status_code == 400
    assert client.get("/api/projects/nope/canvas/plan-search?q=a").status_code == 404


def test_time_budget_reports_partial(ws, monkeypatch):
    client, _ = ws
    monkeypatch.setattr(plan_search, "TIME_BUDGET_S", -1.0)
    body = _search(client, q="CPT-2").json()
    assert body["partial"] is True and body["pages_searched"] < body["pages_total"] + 1
    assert body["count"] == 0


@pytest.mark.anonymous
def test_requires_a_seat(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "source_files": []}))
    r = TestClient(main.app).get("/api/projects/p1/canvas/plan-search?q=a")
    assert r.status_code in (401, 403)


def test_snippet_is_whole_line_windowed_around_the_match():
    # words: (x0, y0, x1, y1, text, block, line, word_no)
    words = [(10 + 40 * k, 10, 45 + 40 * k, 20, f"W{k:02d}", 0, 0, k) for k in range(60)]
    words[50] = (10 + 40 * 50, 10, 45 + 40 * 50, 20, "CPT-2", 0, 0, 50)
    words.append((10, 40, 60, 50, "OTHER", 0, 1, 0))      # another line: never pulled in
    txt = plan_search._snippet(words, fitz.Rect(10 + 40 * 50, 10, 45 + 40 * 50, 20), "cpt-2")
    assert "CPT-2" in txt and "OTHER" not in txt
    assert txt.startswith("…") and len(txt) <= plan_search.SNIPPET_MAX + 2
    body = txt.strip("…").split(" ")
    assert all(w == "CPT-2" or (len(w) == 3 and w[0] == "W") for w in body)   # whole words, none cut
    short = plan_search._snippet(words[:3], fitz.Rect(10, 10, 45, 20), "W00")
    assert short == "W00 W01 W02"


def test_agent_drawing_scope_excludes_classified_books_without_changing_legacy_search(ws):
    client,root=ws
    record=store.get_project('p1')
    record['source_files'][1].update(kind='',document_role='specification')
    (root/'p1/project.json').write_text(json.dumps(record))
    all_sources=_search(client,q='CPT-2').json()
    drawings=_search(client,q='CPT-2',drawings_only='true').json()
    assert any(hit['sheet_id']=='spec.pdf'for hit in all_sources['hits'])
    assert all(hit['sheet_id']!='spec.pdf'for hit in drawings['hits'])
    assert drawings['search_scope']=='drawing_sources'
    assert drawings['excluded_sources']==[{'file':'spec.pdf','reason':'classified_specification'}]
    assert drawings['files_total']==1 and drawings['pages_searched']==4
    # A human drawing classification takes precedence over an old file hint.
    record['source_files'][1]['document_role']='drawing'
    (root/'p1/project.json').write_text(json.dumps(record))
    override=_search(client,q='CPT-2',drawings_only='true').json()
    assert any(hit['sheet_id']=='spec.pdf'for hit in override['hits'])
    assert override['excluded_sources']==[]


def test_in_app_search_tool_fixes_drawing_scope_without_model_override():
    import agent_tools
    _,query,_=agent_tools._build(agent_tools.BY_NAME['search_drawings'],'p1',{'q':'108'})
    assert query=={'drawings_only':'true','q':'108'}


def test_a_hit_carries_the_lines_printed_under_it():
    from plan_search import _then
    lines = [["FIRE SPRINKLER NOTE: ADJUST AND SUPPLEMENT EXISTING", [], 1], ["SYSTEM AS REQUIRED BY CODE.", [], 2],
             ["FIELD VERIFY.", [], 3], ["NOT THIS ONE", [], -1]]
    assert _then(lines, lines[0][0]) == "SYSTEM AS REQUIRED BY CODE. / FIELD VERIFY."
    assert _then(lines, "NOT THIS ONE") == "" and _then([], "x") == ""


def test_the_last_word_is_searched_by_its_stem():
    from plan_search import word_stem
    assert word_stem("INSULATION") == "INSULAT"           # finds INSULATED CONCRETE FORMS too
    assert word_stem("exterior insulation") == "exterior insulat"
    assert word_stem("sprinklers") == "sprinkl" and word_stem("FINISHED") == "FINISH"
    for kept in ("CPT-2", "RTU-1", "DOORS", "SHOWER", "3000 PSI", "INSULATION 2"):
        assert word_stem(kept) == kept


def test_a_hit_with_nothing_under_it_carries_the_lines_beside_it():
    from plan_search import _near
    # items: (index, x0, y0, x1, y1); lines: (text, [(item, start, end)], next)
    page = {"items": [(0, 0.10, 0.10, 0.16, 0.11), (1, 0.18, 0.10, 0.30, 0.11), (2, 0.18, 0.115, 0.30, 0.125),
                      (3, 0.80, 0.80, 0.90, 0.81)],
            "lines": [["RATING: 2 HR", [(0, 0, 12)], -1], ["S6A", [(1, 0, 3)], -1], ["6\" STEEL STUDS", [(2, 0, 14)], -1],
                      ["TITLE BLOCK", [(3, 0, 11)], -1]]}
    near = _near(page, [0.10, 0.10, 0.16, 0.11], "RATING: 2 HR", {})
    assert "S6A" in near and "STEEL STUDS" in near and "TITLE BLOCK" not in near


def test_a_tag_alone_on_its_line_carries_its_legend_cell_and_not_the_notes_beside_it():
    from plan_search import _cell
    # C8A over its assembly text; a notes column past an empty gap; C8B further down the same column
    items = [(0, .60, .10, .62, .11), (1, .66, .14, .70, .15), (2, .66, .155, .71, .165), (3, .75, .14, .85, .15),
             (4, .60, .30, .62, .31)]
    page = {"items": items, "lines": [["C8A", [(0, 0, 3)], -1], ["EXTERIOR STUCCO", [(1, 0, 15)], -1],
                                       ["(R-22) INSULATED CONCRETE FORMS", [(2, 0, 30)], -1],
                                       ["A. ALL WALLS TO DECK", [(3, 0, 20)], -1], ["C8B", [(4, 0, 3)], -1]]}
    cell = _cell(page, [.60, .10, .62, .11], "C8A", {})
    assert "EXTERIOR STUCCO" in cell and "INSULATED CONCRETE FORMS" in cell
    assert "ALL WALLS" not in cell and "C8B" not in cell
    assert _cell(page, [.66, .14, .70, .15], "EXTERIOR STUCCO", {}) == ""      # not a tag


def test_a_row_legend_code_gets_its_own_row_not_the_next_rows():
    from plan_search import _cell, _row_text
    # GL-1 / GL-2 stacked in one column, each description on its own row
    items = [(0, .50, .10, .52, .11), (1, .55, .10, .70, .11), (2, .50, .12, .52, .13), (3, .55, .12, .70, .13)]
    page = {"items": items, "lines": [["GL-1", [(0, 0, 4)], -1], ["1/4 SINGLE PANE, CLEAR GLASS", [(1, 0, 28)], -1],
                                       ["GL-2", [(2, 0, 4)], -1], ["1/4 TINTED GLASS", [(3, 0, 16)], -1]]}
    assert _row_text(page, [.50, .10, .52, .11], "GL-1", {}) == "1/4 SINGLE PANE, CLEAR GLASS"
    assert _cell(page, [.50, .10, .52, .11], "GL-1", {}) == ""
