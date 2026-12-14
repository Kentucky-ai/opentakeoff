"""The mixed-scale warning on proposals reads the sheet's scale notes from the Plan Indexer's served text lines. It had
called plan_scale._lines / scale_labels.notes, which the app no longer has, inside a blanket except: the warning was dead
and nothing said so (found by the scale sweep, 2026-11-20). With the Plan Indexer off it is skipped cleanly."""
import pdf_fixtures as fitz
import pytest

import plan_reading
import scale_labels
import scale_warn
import served_reading
import store

QUARTER = scale_labels.label_upp('1/4" = 1\'-0"')
HALF_NOTE = '1/2" = 1\'-0"'


@pytest.fixture()
def sheet(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    doc = fitz.open()
    doc.new_page(width=1000, height=800)
    doc.save(src / "plan.pdf")
    doc.close()
    return "p1", "plan.pdf"


def _lines(*rows):
    return lambda path, page_no: [({"bbox": b, "spans": []}, t) for b, t in rows]


SHAPE = {"sheet_id": "plan.pdf", "verts_norm": [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4]]}      # region 200..400 x 160..320 pt
SHEETS = [{"sheet_id": "plan.pdf", "units_per_px": QUARTER}]


def test_a_disagreeing_note_in_reach_warns_from_the_served_lines(sheet, monkeypatch):
    pid, _ = sheet
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(served_reading, "line_texts", _lines(((250, 340, 350, 352), f"SCALE: {HALF_NOTE}")))
    got = scale_warn.shapes_warnings(pid, [SHAPE], SHEETS)
    assert len(got) == 1 and got[0]["sheet_id"] == "plan.pdf" and HALF_NOTE in got[0]["warning"], got


def test_an_agreeing_or_far_note_is_quiet(sheet, monkeypatch):
    pid, _ = sheet
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(served_reading, "line_texts", _lines(((250, 340, 350, 352), 'SCALE: 1/4" = 1\'-0"'),
                                                              ((800, 700, 900, 712), f"SCALE: {HALF_NOTE}")))
    assert scale_warn.shapes_warnings(pid, [SHAPE], SHEETS) == []


def test_with_the_plan_indexer_off_nothing_is_read_and_nothing_is_said(sheet, monkeypatch):
    pid, _ = sheet
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)

    def boom(*a, **k):
        raise AssertionError("a locked account reads nothing")
    monkeypatch.setattr(served_reading, "line_texts", boom)
    assert scale_warn.shapes_warnings(pid, [SHAPE], SHEETS) == []


def test_the_warning_path_does_not_raise_or_hide_a_failure(sheet, monkeypatch):
    pid, _ = sheet
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(served_reading, "line_texts", lambda p, n: (_ for _ in ()).throw(RuntimeError("a real bug")))
    with pytest.raises(RuntimeError):          # nothing swallows it: a dead warning cannot hide
        scale_warn.shapes_warnings(pid, [SHAPE], SHEETS)
    # an unreadable sheet is just no warning
    monkeypatch.setattr(served_reading, "line_texts", _lines())
    assert scale_warn.shapes_warnings(pid, [{**SHAPE, "sheet_id": "gone.pdf"}], [{"sheet_id": "gone.pdf", "units_per_px": QUARTER}]) == []


def test_the_proposal_tools_attach_it(sheet, monkeypatch):
    pid, _ = sheet
    import mcp_api
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(served_reading, "line_texts", _lines(((250, 340, 350, 352), HALF_NOTE)))
    import main
    monkeypatch.setattr(main, "_read_annotations", lambda project_id: {"sheets": SHEETS})
    got = mcp_api._scale_warnings(pid, {"shapes": [SHAPE]})
    assert got and HALF_NOTE in got[0]["warning"]


# ── NOT TO SCALE ──────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("text", ["NOT TO SCALE", "Not to scale", "NTS", "N.T.S.", "PLAN - N.T.S", "ALL DETAILS NTS"])
def test_a_sheet_marked_not_to_scale_is_flagged(sheet, monkeypatch, text):
    pid, _ = sheet
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(served_reading, "line_texts", _lines(((10, 10, 90, 20), text)))
    assert scale_warn.not_to_scale(pid, "plan.pdf") is True


def test_not_flagged_when_it_prints_a_scale_says_nothing_or_the_indexer_is_off(sheet, monkeypatch):
    pid, _ = sheet
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(served_reading, "line_texts", _lines(((10, 10, 90, 20), "DETAIL NTS"), ((10, 30, 90, 40), 'SCALE: 1/4" = 1\'-0"')))
    assert scale_warn.not_to_scale(pid, "plan.pdf") is False            # a detail marked NTS on a scaled plan is not the plan
    monkeypatch.setattr(served_reading, "line_texts", _lines(((10, 10, 90, 20), "UNITS AND POINTS, ANTS")))
    assert scale_warn.not_to_scale(pid, "plan.pdf") is False            # words that merely contain the letters
    monkeypatch.setattr(served_reading, "line_texts", _lines(((10, 10, 90, 20), "NOT TO SCALE")))
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)
    assert scale_warn.not_to_scale(pid, "plan.pdf") is False            # Plan Indexer off: nothing read, nothing said
    assert scale_warn.not_to_scale(pid, "gone.pdf") is False


def test_the_plan_scale_answer_carries_the_flag(sheet, monkeypatch):
    from fastapi.testclient import TestClient

    import main
    import scale_reads
    pid, _ = sheet
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(served_reading, "line_texts", _lines(((10, 10, 90, 20), "NOT TO SCALE")))
    monkeypatch.setattr(scale_reads, "lookup", lambda p, s: (True, None))
    monkeypatch.setattr(store, "get_project", lambda p: {"id": p})
    monkeypatch.setattr(main, "require_auth", lambda: None, raising=False)
    client = TestClient(main.app)
    r = client.get(f"/api/projects/{pid}/canvas/plan-scale", params={"sheet_id": "plan.pdf"})
    assert r.status_code == 200, r.text
    assert r.json() == {"sheet_id": "plan.pdf", "suggestion": None, "not_to_scale": True}
    monkeypatch.setattr(scale_reads, "lookup", lambda p, s: (True, {"label": '1/4" = 1\'-0"'}))
    assert client.get(f"/api/projects/{pid}/canvas/plan-scale", params={"sheet_id": "plan.pdf"}).json() == {"sheet_id": "plan.pdf", "suggestion": {"label": '1/4" = 1\'-0"'}}   # the key only appears when true


def test_the_plan_scale_answer_says_when_the_sheet_prints_several_scales_and_only_with_the_indexer(sheet, monkeypatch):
    """Pass 2 siding: A-202 prints 1/8" elevations beside 3/16" and 1/4" views; the scale card says so (the distinct labels,
    in reading order). A printed-scale read is the Plan Indexer's: with it off nothing is read and the key is absent."""
    from fastapi.testclient import TestClient

    import main
    import scale_reads
    pid, _ = sheet
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(served_reading, "line_texts", _lines(((10, 10, 90, 20), 'SCALE: 1/8" = 1\'-0"'), ((10, 30, 90, 40), 'SCALE: 3/16" = 1\'-0"'),
                                                              ((10, 50, 90, 60), 'SCALE: 1/8" = 1\'-0"'), ((10, 70, 90, 80), 'SCALE: 1/4" = 1\'-0"')))
    monkeypatch.setattr(scale_reads, "lookup", lambda p, s: (True, None))
    monkeypatch.setattr(store, "get_project", lambda p: {"id": p})
    monkeypatch.setattr(main, "require_auth", lambda: None, raising=False)
    client = TestClient(main.app)
    got = client.get(f"/api/projects/{pid}/canvas/plan-scale", params={"sheet_id": "plan.pdf"}).json()
    assert got["printed_scales"] == ['1/8" = 1\'-0"', '3/16" = 1\'-0"', '1/4" = 1\'-0"']
    monkeypatch.setattr(served_reading, "line_texts", _lines(((10, 10, 90, 20), 'SCALE: 1/8" = 1\'-0"'), ((10, 50, 90, 60), 'SCALE: 1/8" = 1\'-0"')))
    assert "printed_scales" not in client.get(f"/api/projects/{pid}/canvas/plan-scale", params={"sheet_id": "plan.pdf"}).json()   # one scale: no hint
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)
    monkeypatch.setattr(served_reading, "line_texts", _lines(((10, 10, 90, 20), 'SCALE: 1/8" = 1\'-0"'), ((10, 30, 90, 40), 'SCALE: 1/4" = 1\'-0"')))
    assert "printed_scales" not in client.get(f"/api/projects/{pid}/canvas/plan-scale", params={"sheet_id": "plan.pdf"}).json()   # Plan Indexer off


def test_a_set_not_indexed_yet_skips_the_check_and_never_fails_the_saved_proposal(sheet, monkeypatch):
    """Live 2026-12-03: a hand proposal on a set the Plan Indexer had not read yet was saved, then the after-write scale
    check raised NotIndexed and the MCP route answered 503; the agent retried and duplicated its shapes."""
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(served_reading, "line_texts",
                        lambda p, n: (_ for _ in ()).throw(served_reading.NotIndexed("This plan set is not indexed yet.")))
    pid, _ = sheet
    assert scale_warn.served_notes(pid, "plan.pdf") is None
    assert scale_warn.shapes_warnings(pid, [SHAPE], SHEETS) == []
