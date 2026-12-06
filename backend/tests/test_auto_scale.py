"""Printed scales applied by themselves where the sheet leaves no doubt (owner 2026-12-05: "the most automated ... the
most reliable"), asked once for the set where it does not, and never over a confirmed scale."""
import pytest

import auto_scale
import main
from test_agent_shapes import HDR, _read_doc, ws  # noqa: F401  (fixture)

W, H = 2592.0, 1728.0
S332 = '3/32" = 1\'-0"'
S18 = '1/8" = 1\'-0"'
S14 = '1/4" = 1\'-0"'


def line(text, x0, y0, x1, y1):
    return {"text": text, "bbox": [x0 / W, y0 / H, x1 / W, y1 / H]}


def title_block_as_noted():
    return [line("SCALE: AS NOTED", 2400, 1600, 2560, 1612), line("A-101", 2400, 1650, 2480, 1680)]


def plan_view(title, scale, x=300, y=1400):
    return [line(title, x, y, x + 260, y + 14), line(f"SCALE: {scale}", x, y + 18, x + 160, y + 28)]


def dims_at(label, n=8, feet=(12, 0)):
    """n horizontal dimension strings, each over a dimension line drawn at ``label``."""
    import scale_labels
    f = scale_labels.SCALES[label]
    lines, segs = [], []
    for i in range(n):
        ft = feet[0] + i
        L = (ft + feet[1] / 12) / f
        x0, y = 200 + (i % 2) * 900, 200 + i * 60
        cx = x0 + L / 2
        lines.append(line(f"{ft}'-{feet[1]}\"", cx - 15, y - 9, cx + 15, y - 1))
        segs.append((x0, y, x0 + L, y))
        segs += [(x0, y - 6, x0, y + 6), (x0 + L, y - 6, x0 + L, y + 6)]
    return lines, segs


def test_the_customer_case_a_printed_view_title_under_an_as_noted_title_block_is_applied():
    lines = title_block_as_noted() + plan_view("FIRST FLOOR PLAN", S332)
    d = auto_scale.decide_from(lines, [], W, H)
    assert d["decision"] == "apply" and d["label"] == S332
    assert d["title"] == "FIRST FLOOR PLAN" and d["as_noted"] is True
    assert d["single_source"] is True, "no dimension string checked it: the card says single source"
    said = auto_scale.said(d["label"], "A-101C", d)
    assert said.startswith('Scale 3/32" = 1\'-0" read from A-101C\'s view title (FIRST FLOOR PLAN)')
    assert "single source" in said


def test_dimension_strings_that_measure_the_printed_scale_make_it_two_signals():
    dl, segs = dims_at(S332)
    d = auto_scale.decide_from(title_block_as_noted() + plan_view("FIRST FLOOR PLAN", S332) + dl, segs, W, H)
    assert d["decision"] == "apply" and d["label"] == S332
    assert d["signals"] == ["printed note", "dimension strings"] and d["single_source"] is False
    assert "8 of 8 dimension lines agree" in auto_scale.said(d["label"], "A-101C", d)


def test_dimensions_that_measure_another_scale_stop_it_and_ask():
    dl, segs = dims_at(S18)
    d = auto_scale.decide_from(plan_view("FIRST FLOOR PLAN", S332) + dl, segs, W, H)
    assert d["decision"] == "ask" and d["reason"] == "conflict"
    assert {c["label"] for c in d["choices"]} == {S332, S18}


def test_as_noted_with_several_plan_views_at_different_scales_asks_with_the_views_as_choices():
    lines = title_block_as_noted() + plan_view("FIRST FLOOR PLAN", S18) + plan_view("UNIT A ENLARGED FLOOR PLAN", S14, x=1300) \
        + plan_view("MEZZANINE PLAN", S14, x=1700, y=900)
    d = auto_scale.decide_from(lines, [], W, H)
    assert d["decision"] == "ask" and d["reason"] == "several"
    assert {"label": S18, "title": "FIRST FLOOR PLAN"} in d["choices"]
    assert {"label": S14, "title": "MEZZANINE PLAN"} in d["choices"]


def test_several_scales_on_one_sheet_are_never_one_value_for_the_sheet_even_when_the_dimensions_agree():
    # a set never shares one scale, and one sheet often holds several (owner 2026-12-05)
    lines = plan_view("FIRST FLOOR PLAN", S18) + plan_view("WALL SECTION", '1/2" = 1\'-0"', x=1500)
    dl, segs = dims_at(S18, n=10)
    d = auto_scale.decide_from(lines + dl, segs, W, H)
    assert d["decision"] == "ask" and "label" not in d


def view_sheet():
    """A plan at 1/8" on the left half and an enlarged plan at 1/4" on the right half, each title under its drawing."""
    lines = plan_view("FIRST FLOOR PLAN", S18, x=150, y=1500) + plan_view("UNIT A ENLARGED PLAN", S14, x=1350, y=1500)
    segs = []
    for x0 in (150, 1350):                    # each view's line work: a grid of short walls above its title
        for i in range(30):
            segs.append((x0 + 20 * i, 500, x0 + 20 * i, 1400))
            segs.append((x0, 500 + 30 * i, x0 + 900, 500 + 30 * i))
    segs += [(2300, 20, 2300, 1700), (20, 20, 2570, 20)]   # the title block's border and the frame
    return lines, segs


def test_each_view_gets_its_own_box_at_its_own_printed_scale():
    lines, segs = view_sheet()
    d = auto_scale.decide_from(lines, segs, W, H)
    assert d["decision"] == "ask" and d["reason"] == "views"
    by = {v["label"]: v["bounds_norm"] for v in d["views"]}
    assert set(by) == {S18, S14}
    assert by[S18][2] <= by[S14][0], "the boxes do not overlap"
    assert by[S18][0] <= 150 / W and by[S18][2] >= 1050 / W - 1e-3 and by[S14][2] >= 2250 / W - 1e-3


def test_views_that_cannot_be_boxed_with_no_doubt_ask_the_person():
    lines, _segs = view_sheet()
    d = auto_scale.decide_from(lines, [], W, H)
    assert d["decision"] == "ask" and d["reason"] == "several" and not d.get("views")


def test_a_detail_sheet_with_one_scale_and_no_plan_is_not_applied_on_one_signal():
    d = auto_scale.decide_from(plan_view("TYPICAL WALL SECTION", '1-1/2" = 1\'-0"'), [], W, H)
    assert d["decision"] == "ask" and d["reason"] == "unchecked"


def test_a_note_that_names_a_plan_is_not_a_plan_title():
    lines = [line("DEEPEN FTG LOCALLY AS PER PLAN", 300, 300, 600, 312), line(S14, 300, 316, 400, 326),
             line("DETAIL", 900, 300, 980, 312), line('1" = 1\'-0"', 900, 316, 1000, 326)]
    d = auto_scale.decide_from(lines, [], W, H)
    assert d["decision"] == "ask"


@pytest.mark.parametrize("text, reason", [("NOT TO SCALE", "nts"), ("N.T.S.", "nts"), ("GENERAL NOTES", "none")])
def test_nts_or_no_scale_asks(text, reason):
    d = auto_scale.decide_from([line(text, 300, 300, 500, 312)], [], W, H)
    assert d["decision"] == "ask" and d["reason"] == reason


def test_the_set_is_asked_once():
    ask = [{"sheet": "A-501", "reason": "several", "choices": [{"label": S18}, {"label": S14}]},
           {"sheet": "A-601", "reason": "nts", "choices": []}, {"sheet": "G-001", "reason": "none", "choices": []}]
    assert auto_scale.ask_summary(ask) == "3 sheets need a scale: A-501 (2 views), A-601 (not to scale), G-001 (no scale printed)"


# ── applied through the app ─────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture(autouse=True)
def _plan_pdf(request):
    if "ws" in request.fixturenames:
        import io
        import pypdf
        w = pypdf.PdfWriter()
        for _ in range(4):
            w.add_blank_page(width=612, height=792)
        buf = io.BytesIO()
        w.write(buf)
        src = request.getfixturevalue("ws")[1] / "p1" / "source"
        src.mkdir(exist_ok=True)
        (src / "plan.pdf").write_bytes(buf.getvalue())


APPLY = {"decision": "apply", "label": S332, "units_per_px": (1.0 / (72.0 * 3 / 32)) / 2,
         "title": "FIRST FLOOR PLAN", "signals": ["printed note"], "single_source": True, "why": "read from the view title"}


def _entry(root, sheet):
    return next((s for s in _read_doc(root)["sheets"] if s["sheet_id"] == sheet), None)


def test_ensure_applies_it_as_auto_printed_and_a_confirmed_scale_is_never_overwritten(ws, monkeypatch):  # noqa: F811
    client, root = ws
    monkeypatch.setattr(auto_scale, "decide", lambda pid, sid: dict(APPLY))
    got = main.ensure_verified_scale("p1", "plan.pdf#2")
    assert got["auto"] and got["label"] == S332 and got["confirmed"] is True
    o = _entry(root, "plan.pdf#2")["scale_origin"]
    assert o["via"] == "auto_printed" and o["origin"] == "auto (printed)" and o["confirmed"] is True
    assert o["auto_read"]["view_title"] == "FIRST FLOOR PLAN" and o["auto_read"]["single_source"] is True
    # a person's pick wins and is never overwritten by auto
    main._set_sheet_scale("p1", "plan.pdf#3", (1.0 / 9.0) / 2, {"selected_label": S18, "actor": "estimator", "via": "standard_select",
                                                                   "confirmed": True})
    assert auto_scale.ensure("p1", "plan.pdf#3") is None
    assert _entry(root, "plan.pdf#3")["scale_origin"]["selected_label"] == S18
    # nor is an auto one replaced by a second auto read
    assert auto_scale.ensure("p1", "plan.pdf#2") is None


def test_an_ambiguous_sheet_is_left_for_the_person(ws, monkeypatch):  # noqa: F811
    _client, root = ws
    monkeypatch.setattr(auto_scale, "decide", lambda pid, sid: {"decision": "ask", "reason": "several", "choices": []})
    assert auto_scale.ensure("p1", "plan.pdf#2") is None
    assert _entry(root, "plan.pdf#2") is None or not _entry(root, "plan.pdf#2").get("units_per_px")


def test_confirm_all_printed_scales_applies_the_clear_ones_and_asks_once(ws, monkeypatch):  # noqa: F811
    client, root = ws
    import floor_auto
    monkeypatch.setattr(floor_auto, "on_scale_confirmed", lambda pid, sheets: None)
    answers = {"plan.pdf": dict(APPLY), "plan.pdf#2": {"decision": "ask", "reason": "several", "why": "",
                                                       "choices": [{"label": S18, "title": "FLOOR PLAN"}, {"label": S14, "title": "UNIT PLAN"}]},
               "plan.pdf#3": {"decision": "ask", "reason": "nts", "choices": []}, "plan.pdf#4": dict(APPLY)}
    monkeypatch.setattr(auto_scale, "decide", lambda pid, sid: answers[sid])
    preview = client.post("/api/projects/p1/canvas/auto-scales", json={"apply": False}, headers=HDR).json()
    assert [a["sheet_id"] for a in preview["applied"]] == ["plan.pdf", "plan.pdf#4"] and _entry(root, "plan.pdf") is None
    r = client.post("/api/projects/p1/canvas/auto-scales", json={}, headers=HDR)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["checked"] == 4 and len(out["applied"]) == 2
    assert [a["sheet_id"] for a in out["ask"]] == ["plan.pdf#2", "plan.pdf#3"]
    assert out["summary"].startswith("2 sheets need a scale: ") and "(2 views)" in out["summary"] and "(not to scale)" in out["summary"]
    assert _entry(root, "plan.pdf#4")["scale_origin"]["via"] == "auto_printed"
    again = client.post("/api/projects/p1/canvas/auto-scales", json={}, headers=HDR).json()
    assert len(again["kept"]) == 2 and not again["applied"], "applied scales are kept, never re-applied"


def test_confirm_all_boxes_each_view_and_a_measurement_in_each_uses_its_own_scale(ws, monkeypatch):  # noqa: F811
    from fastapi import HTTPException
    import floor_auto
    import scale_labels
    from agent_runtime import calibration
    _client, root = ws
    monkeypatch.setattr(floor_auto, "on_scale_confirmed", lambda pid, sheets: None)
    lines, segs = view_sheet()
    d = auto_scale.decide_from(lines, segs, W, H)
    monkeypatch.setattr(auto_scale, "decide", lambda pid, sid: d)
    # the Assistant (an agent) may not confirm per-view scales: they come back as the one question
    agent = auto_scale.survey("p1", ["plan.pdf#2"], apply=True, person=False)
    assert not agent["applied"] and agent["ask"][0]["reason"] == "views" and len(agent["ask"][0]["views"]) == 2
    # a person's one click confirms every view's own scale
    out = auto_scale.survey("p1", ["plan.pdf#2"], apply=True, person=True)
    assert len(out["applied"]) == 1 and len(out["applied"][0]["views"]) == 2
    entry = _entry(root, "plan.pdf#2")
    ctx = calibration.context(entry)
    assert ctx["support"] == "contained_regions"
    for v in d["views"]:
        b = v["bounds_norm"]
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        room = {"verts_norm": [[cx - .01, cy - .01], [cx + .01, cy - .01], [cx + .01, cy + .01], [cx - .01, cy + .01]]}
        got = calibration.require_supported({"calibration": ctx}, "floor_area", shape=room)
        assert got["upp"] == pytest.approx(scale_labels.label_upp(v["label"])), v
    # a measurement across two views, or outside every view, is refused, never measured at a guessed scale
    across = {"verts_norm": [[.2, .5], [.8, .5], [.8, .52], [.2, .52]]}
    with pytest.raises(HTTPException):
        calibration.require_supported({"calibration": ctx}, "floor_area", shape=across)
    # and a second click keeps what is there
    assert auto_scale.survey("p1", ["plan.pdf#2"], apply=True, person=True)["kept"]


def test_the_assistant_has_the_tool():
    import agent_tools
    from agent_core.registry import SCALE_KIT
    tool = next(t for t in agent_tools.TOOLS if t["name"] == "confirm_printed_scales")
    assert tool["path"].endswith("/canvas/auto-scales") and "confirm_printed_scales" in SCALE_KIT


# ── the run card and the one question ───────────────────────────────────────────────────────────────────────────────
def test_the_run_card_says_where_an_auto_scale_was_read_with_change():
    import procedures
    from test_procedures import FakePlatform, _floors, item, run

    class AutoPlatform(FakePlatform):
        def scale(self, sheet):
            return {"state": "set_now", "label": S332, "confirmed": True, "printed": True, "confirmed_by": "assistant",
                    "auto": True, "auto_said": "Scale 3/32\" = 1'-0\" read from A-101C's view title (FIRST FLOOR PLAN), 12 of 14 "
                                              "dimension lines agree"}
    rec, *_ = _floors()
    out = run("floors", rec, AutoPlatform(), lambda r: [item("area", "set.pdf#2")])
    assert out["status"] != "needs_scale"
    card = procedures.view(out)
    assert card["scale_rows"] == [{"sheet_id": "set.pdf#2", "auto": True,
                                   "said": "Scale 3/32\" = 1'-0\" read from A-101C's view title (FIRST FLOOR PLAN), 12 of 14 dimension lines agree"}]
    assert "read from A-101C's view title" in out["text"]


def test_sheets_that_need_a_person_are_asked_once_and_a_several_scale_sheet_gets_no_one_value_button():
    import procedures
    from test_procedures import FakePlatform, _floors, run

    class AskPlatform(FakePlatform):
        def scale_choices(self, sheet):
            return {"reason": "several", "why": "", "choices": [{"label": S18, "title": "FIRST FLOOR PLAN"},
                                                                {"label": S14, "title": "UNIT A ENLARGED PLAN"}]}
    rec, *_ = _floors()
    out = run("floors", rec, AskPlatform(scale="missing"), lambda r: [])
    assert out["status"] == "needs_scale"
    assert "1 sheet needs a scale: " in out["text"] and "(2 views)" in out["text"]
    assert not [a for a in out["next_actions"] if a["action"] == "confirm_scale"]

    class OnePlatform(FakePlatform):
        def scale_choices(self, sheet):
            return {"reason": "unchecked", "why": "", "choices": [{"label": S18, "title": "WALL SECTION"}]}
    out = run("floors", rec, OnePlatform(scale="missing"), lambda r: [])
    buttons = [a["button"] for a in out["next_actions"] if a["action"] == "confirm_scale"]
    assert buttons and "(WALL SECTION)" in buttons[0]


def test_a_canvas_that_saves_before_loading_the_boxed_views_does_not_drop_them(ws, monkeypatch):  # noqa: F811
    client, root = ws
    lines, segs = view_sheet()
    d = auto_scale.decide_from(lines, segs, W, H)
    assert auto_scale.apply_views("p1", "plan.pdf#2", d["views"])
    doc = _read_doc(root)
    stale = {**doc, "sheets": [{k: v for k, v in s.items() if k != "calibration_regions"} for s in doc["sheets"]],
             "base_rev": doc.get("rev", 0)}
    from fastapi.testclient import TestClient
    client = TestClient(main.app)   # a signed-in person, no agent token
    r = client.put("/api/projects/p1/canvas/annotations", json=stale)
    assert r.status_code == 200, r.text
    assert len(_entry(root, "plan.pdf#2")["calibration_regions"]) == 2
    # removing them (an empty list) still removes them
    doc = _read_doc(root)
    gone = {**doc, "sheets": [{**s, "calibration_regions": []} for s in doc["sheets"]], "base_rev": doc.get("rev", 0)}
    assert client.put("/api/projects/p1/canvas/annotations", json=gone).status_code == 200
    assert not _entry(root, "plan.pdf#2").get("calibration_regions")
