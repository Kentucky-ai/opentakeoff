"""scale_labels (formerly plan_scale): the printed scale of a sheet's main plan, offered as one click (live 2026-10-19: Bank A-1.0, USDA
A1.1 with its plan turned on a portrait page and outlined lettering, Restaurant A110 with three scale notes all stalled at
"set the scale first")."""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import main
import scale_labels as ps                     # the printed-scale reader itself runs in the Plan Indexer's service
from test_agent_shapes import HDR, _read_doc, ws  # noqa: F401  (fixture)

Q = '1/4" = 1\'-0"'
E = '1/8" = 1\'-0"'
D = '1-1/2" = 1\'-0"'


@pytest.fixture(autouse=True)
def _plan_pdf(request):
    """The sheets these tests scale are pages of a real document (set_scale 404s a sheet that is not: QA)."""
    if "ws" in request.fixturenames:
        import io
        import pypdf
        w = pypdf.PdfWriter()
        for _ in range(20):
            w.add_blank_page(width=612, height=792)
        buf = io.BytesIO()
        w.write(buf)
        src = request.getfixturevalue("ws")[1] / "p1" / "source"
        src.mkdir(exist_ok=True)
        (src / "plan.pdf").write_bytes(buf.getvalue())


def test_scale_labels_are_boundary_guarded():
    assert ps.scales_in('SCALE: 1/8" = 1\'-0"') == [E]
    assert ps.scales_in("1/4\"=1'") == [Q]
    assert ps.scales_in('SCALE: 1 1/2" = 1\'-0"') == [D]          # a mixed number, never 1/2"
    assert ps.scales_in('A-121 1/4" = 1\'-0"') == [Q]             # the callout's number stays apart
    assert ps.scales_in('11/8" = 1\'-0"') == []
    assert ps.scales_in('1" = 20\'-0"') == ['1" = 20\'']
    assert ps.label_upp(Q) == 1 / 36 and ps.label_upp("1:50") == pytest.approx(50 / 12 / 144) and ps.label_upp("1:49") is None   # metric ratios are note scales now (service fix 6)


def _note(label, plan, detail=False, title=""):
    return {"label": label, "plan": plan, "detail": detail, "title": title, "text": label, "box": (0, 0, 1, 1)}


def _dims_page():
    """A 1/4" plan: a 40'-0" overall line, and a chain of 10'-0" + 30'-0" on one line with extension ticks."""
    f = 72 / 4 / 1                    # points per foot at 1/4" = 1'-0": 18
    lines = []
    segs = [(100, 100, 100 + 40 * f, 100)]                                    # overall, its own line
    lines.append({"text": "40'-0\"", "box": (100 + 20 * f - 12, 90, 100 + 20 * f + 12, 97), "h": 7})
    segs.append((100, 200, 100 + 40 * f, 200))                                # one chained line
    for x in (100, 100 + 10 * f, 100 + 40 * f):
        segs.append((x - 3, 203, x + 3, 197))                                 # ticks at the extension lines
    lines.append({"text": "10'-0\"", "box": (100 + 5 * f - 12, 190, 100 + 5 * f + 12, 197), "h": 7})
    lines.append({"text": "30'-0\"", "box": (100 + 25 * f - 12, 190, 100 + 25 * f + 12, 197), "h": 7})
    return lines, segs


def test_a_person_confirms_the_scale_in_one_click(ws, monkeypatch):  # noqa: F811
    client, root = ws
    import floor_auto
    started = []
    monkeypatch.setattr(floor_auto, "on_scale_confirmed", lambda pid, sheets: started.append((pid, sheets)))
    url = "/api/projects/p1/canvas/confirm-scale"
    person = TestClient(main.app)
    assert person.post(url, json={"sheet_id": "plan.pdf#3", "label": "1:49"}).status_code == 422
    r = person.post(url, json={"sheet_id": "plan.pdf#3", "label": Q})
    assert r.status_code == 200, r.text
    entry = next(s for s in _read_doc(root)["sheets"] if s["sheet_id"] == "plan.pdf#3")
    assert entry["units_per_px"] == 1 / 36
    assert entry["scale_origin"]["confirmed"] is True and entry["scale_origin"]["via"] == "chat"
    assert started == [("p1", ["plan.pdf#3"])]
    # page one keeps the canvas's bare file name
    person.post(url, json={"sheet_id": "plan.pdf#1", "label": E})
    assert any(s["sheet_id"] == "plan.pdf" and abs(s["units_per_px"] - 1 / 18) < 1e-12 for s in _read_doc(root)["sheets"])
    # the canvas's metric ratio scales confirm too (1:50 answered 422 "not a standard scale" while the canvas offered it)
    m = person.post(url, json={"sheet_id": "plan.pdf#4", "label": "1:50"})
    assert m.status_code == 200, m.text
    assert m.json()["units_per_px"] == pytest.approx(50 / 12 / 144)


def test_one_confirmation_confirms_the_other_floor_plans_that_print_the_same_scale(ws, monkeypatch):  # noqa: F811
    """Live 2026-11-05: floors 2 and 3 each had to be scaled by hand after floor 1. Sheets printing the same scale on a
    page of the same size take the person's confirmation (stamped with the sheet it came from); an AI read, another
    scale, another page size or a sheet already confirmed are left alone."""
    client, root = ws
    import floor_auto
    import plan_index
    import scale_reads
    import sheet_image
    started = []
    monkeypatch.setattr(floor_auto, "on_scale_confirmed", lambda pid, sheets: started.append(sheets))
    sheets = ["plan.pdf#5", "plan.pdf#6", "plan.pdf#7", "plan.pdf#8", "plan.pdf#9", "plan.pdf#16"]
    monkeypatch.setattr(plan_index, "summary", lambda pid, sheets_=True, **k: {"sheets": [{"sheet_id": s} for s in sheets]})
    reads = {"plan.pdf#6": {"label": E}, "plan.pdf#7": {"label": E}, "plan.pdf#8": {"label": E, "ai": True},
             "plan.pdf#9": {"label": Q}, "plan.pdf#16": {"label": E}}
    monkeypatch.setattr(scale_reads, "lookup", lambda pid, sid: (sid in reads, reads.get(sid)))
    monkeypatch.setattr(sheet_image, "sheet_page_pt",
                        lambda src, sid: (2592.0, 1728.0, 0) if sid != "plan.pdf#7" else (1728.0, 1296.0, 0))
    person = TestClient(main.app)
    r = person.post("/api/projects/p1/canvas/confirm-scale", json={"sheet_id": "plan.pdf#5", "label": E})
    assert r.status_code == 200, r.text
    # plan.pdf#16 carries a scale of its own in the seeded doc (set before origins were recorded): it keeps it
    assert r.json()["also_confirmed"] == ["plan.pdf#6"]
    doc = {s["sheet_id"]: s for s in _read_doc(root)["sheets"]}
    assert doc["plan.pdf#6"]["scale_origin"]["from_sheet"] == "plan.pdf#5" and doc["plan.pdf#6"]["scale_origin"]["confirmed"]
    assert "plan.pdf#7" not in doc and "plan.pdf#8" not in doc and "plan.pdf#9" not in doc
    assert doc["plan.pdf#16"]["units_per_px"] == 0.05 and "scale_origin" not in doc["plan.pdf#16"]
    assert started == [["plan.pdf#5", "plan.pdf#6"]]
    one = person.post("/api/projects/p1/canvas/confirm-scale", json={"sheet_id": "plan.pdf#9", "label": E,
                                                                       "same_scale": False}).json()
    assert "also_confirmed" not in one


def test_the_saved_turn_keeps_its_scale_offer():
    import assistant_history
    turn = assistant_history._clean_turn({"id": "t", "ask": "x", "reply": "y", "scale_offers": [
        {"sheet_id": "a.pdf#13", "sheet": "A110", "label": Q, "why": "printed under FLOOR PLAN (EAST)", "source": "plan"}]})
    assert turn["scale_offers"][0]["label"] == Q and turn["scale_offers"][0]["sheet"] == "A110"
    assert json.dumps(turn)


def test_a_sheet_whose_text_states_no_scale_gets_an_ai_read_offer(tmp_path, monkeypatch):
    """Live 2026-10-19, AU Associates finish plans (rotated, outlined lettering) and Church (scanned): no scale in
    the text, and the chat asked the person to calibrate by hand. The sheet image is read by the vision model instead."""
    import types
    import main
    import claude
    import sheet_image
    seen = {}

    class Msgs:
        def create(self, **kw):
            seen["images"] = sum(1 for b in kw["messages"][0]["content"] if b["type"] == "image")
            return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text='3/16" = 1\'-0"')], usage=None)
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(claude, "get_client", lambda: types.SimpleNamespace(messages=Msgs()))
    monkeypatch.setattr(main, "_ai_settings", lambda rec: {"scale_read": True})
    monkeypatch.setattr(main.store, "get_project", lambda pid: {"id": pid})
    monkeypatch.setattr(sheet_image, "render_sheet_image", lambda *a, **k: (b"\x89PNG fake", {}))
    got = main._ai_scale_offer("p1", "a.pdf#9")
    assert got["label"] == '3/16" = 1\'-0"' and got["source"] == "ai" and "check one dimension" in got["why"]
    assert seen["images"] == 4
    monkeypatch.setattr(main, "_ai_settings", lambda rec: {"scale_read": False})      # the project's switch is respected
    assert main._ai_scale_offer("p1", "a.pdf#9") is None


def test_a_stacked_scale_fraction_reads_as_the_fraction():
    """Live 2026-10-20, Theater ID-2.0: the plan's "SCALE: 1/8" = 1'-0"" is drawn stacked and its text reads 1 8"."""
    assert ps.scales_in('SCALE: 1 8" = 1\'-0"') == [E]
    assert ps.scales_in('SCALE: 3 16" = 1\'0"') == ['3/16" = 1\'-0"']
    assert ps.scales_in('SCALE: 1 1/2" = 1\'-0"') == [D]
    assert ps.scales_in('12 16" = 1\'-0"') == [] and ps.scales_in('ROOM 1 8" WIDE') == []


@pytest.mark.parametrize("mod", ["scale_labels"])
def test_site_and_civil_engineering_scales_read_as_their_scale(mod):
    """Pass 2 landscaping: a site, grading or landscape sheet at 1" = 100', 1" = 25' or "1 INCH = 20 FEET" read as no
    scale (the list stopped at 1" = 60' and knew no word form)."""
    import importlib
    try:
        scale_labels = importlib.import_module(mod)
    except ImportError:
        pytest.skip(f"{mod} is private")
    for text, label in [('SCALE: 1"=100\'', '1" = 100\''), ('1" = 200\'-0"', '1" = 200\''), ("1\"=25'", '1" = 25\''),
                        ('1"=15\'', '1" = 15\''), ("1\"=80'", '1" = 80\''), ('1 INCH = 20 FEET', '1" = 20\''),
                        ('GRAPHIC SCALE 1 in = 50 ft', '1" = 50\''), ('1"=500\'', '1" = 500\'')]:
        assert scale_labels.scales_in(text) == [label], text
    # a longer scale never reads as its prefix, and one inch to a hundred feet is 100 ft per 72 pt
    assert scale_labels.scales_in('1"=100\'') == ['1" = 100\'']
    assert scale_labels.SCALES['1" = 100\''] == pytest.approx(100 / 72.0)
    assert scale_labels.label_upp('1" = 25\'') * 2 * 72 == pytest.approx(25.0)


# ── a site plan's own scale (Plan Indexer fix 14) ────────────────────────────────────────────────────────────────────
S20 = '1" = 20\''
S40 = '1" = 40\''


def _line(text, y):
    return {"text": text, "box": (0, y, 200, y + 10), "h": 10.0}


def _site_notes(*pairs):
    """(title, scale text) pairs stacked far apart, each scale line right under its own title."""
    lines = []
    for i, (title, scale) in enumerate(pairs):
        lines += [_line(title, i * 400), _line(scale, i * 400 + 12)]
    return ps.notes(lines)


def test_a_sentence_that_names_the_site_plan_is_not_a_title():
    assert not ps._is_title("SEE SITE PLAN FOR TRUE NORTH")


def test_the_persons_own_agent_sets_a_scale_and_never_replaces_a_person_s(ws, monkeypatch):  # noqa: F811
    # Test 2026-11-21 ISSUE-06: the person's own agent read 1/8" off the sheet image and had no tool to apply it. Every
    # action is allowed through the person's own subscription; the scale still needs the person's confirmation (owner 2026-11-21).
    client, root = ws
    url = "/api/projects/p1/canvas/agent-scale"
    assert client.post(url, json={"sheet_id": "plan.pdf#3", "label": "1:49"}, headers=HDR).status_code == 422
    r = client.post(url, json={"sheet_id": "plan.pdf#3", "label": E}, headers=HDR)
    assert r.status_code == 200, r.text
    entry = next(s for s in _read_doc(root)["sheets"] if s["sheet_id"] == "plan.pdf#3")
    assert entry["units_per_px"] == pytest.approx(1 / 18)
    assert entry["scale_origin"]["confirmed"] is False and entry["scale_origin"]["via"] == "agent_mcp"   # the person confirms
    # the agent may correct its own scale
    assert client.post(url, json={"sheet_id": "plan.pdf#3", "label": Q}, headers=HDR).json().get("kept") is None
    person = TestClient(main.app)
    monkeypatch.setattr(__import__("floor_auto"), "on_scale_confirmed", lambda *a, **k: None)
    assert person.post("/api/projects/p1/canvas/confirm-scale", json={"sheet_id": "plan.pdf#3", "label": Q}).status_code == 200
    kept = client.post(url, json={"sheet_id": "plan.pdf#3", "label": E}, headers=HDR).json()
    assert kept["kept"] is True
    assert next(s for s in _read_doc(root)["sheets"] if s["sheet_id"] == "plan.pdf#3")["units_per_px"] == pytest.approx(1 / 36)
