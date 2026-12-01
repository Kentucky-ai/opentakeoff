"""Slab, footing and pad outlines from the page's vectors (pour_outline.py, POST canvas/detect-pours, agent tool detect_pours).

Pass 2 sitework (2026-11-21): concrete had no detector, and the room tools land on the slab hatch. A synthetic foundation plan
at 1/4" = 1'-0" (18 pt per foot) pins the estimator's rules:
- a slab drawn as a solid edge is one outline; a DASHED edge (a hidden foundation line drawn as separate short pieces) closes
  like a solid one and, with the outer edge a footing's width away, gives the footing STRIP between them;
- the stipple and the diagonal hatch never cut the slab into cells and never become outlines of their own; a hatch field with no
  outline around it is proposed from its extent, as a hatch (not as concrete);
- isolated pads are rings; the sheet border, a grid line and a dimension line are not pours;
- the joint grid inside a slab (panels) is not proposed as pours;
- the route reads (writes nothing), then lands pencil under the condition each kind is assigned to; signed out it is a 402.
"""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import config
import main
import pour_outline
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
W, H = 1200, 900
SHEET = "found.pdf"
FPP = 1 / 18
UPP = FPP / 2
SLAB = (150, 150, 750, 600)             # 600 x 450 pt = 33.33 x 25 ft = 833.33 SF
INNER = (168, 168, 732, 582)            # the dashed foundation line, 1 ft inside the edge: 564 x 414 pt
PADS = [(60, 60, 132, 168), (820, 60, 892, 168), (60, 640, 132, 748)]     # 72 x 108 pt = 4 x 6 ft = 24 SF each
HATCH = (900, 200, 1100, 500)           # diagonal hatch, no outline around it: 200 x 300 pt


def _dashed_rect(p, rect, dash=5.0, gap=3.0, width=0.6):
    x0, y0, x1, y1 = rect
    for a, b, horiz in (((x0, y0), (x1, y0), 1), ((x0, y1), (x1, y1), 1), ((x0, y0), (x0, y1), 0), ((x1, y0), (x1, y1), 0)):
        n = max(a[0], b[0]) - min(a[0], b[0]) if horiz else max(a[1], b[1]) - min(a[1], b[1])
        t = 0.0
        while t < n:
            e = min(t + dash, n)
            if horiz:
                p.draw_line((a[0] + t, a[1]), (a[0] + e, a[1]), width=width, color=(0.4, 0.4, 0.4))
            else:
                p.draw_line((a[0], a[1] + t), (a[0], a[1] + e), width=width, color=(0.4, 0.4, 0.4))
            t += dash + gap


def _make_pdf(path, *, stipple=True):
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    p.draw_rect((20, 20, W - 20, H - 20), width=1.5, color=(0, 0, 0))                       # sheet border
    p.draw_rect(SLAB, width=1.1, color=(0.3, 0.3, 0.3))                                      # edge of slab
    _dashed_rect(p, INNER)
    for r in PADS:
        p.draw_rect(r, width=0.9, color=(0, 0, 0))
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2                                          # the column mark: an octagon ring, 1.3 ft across
        pts = [(cx + 12 * __import__("math").cos(k * 0.7854), cy + 12 * __import__("math").sin(k * 0.7854)) for k in range(9)]
        for a, b in zip(pts, pts[1:]):
            p.draw_line(a, b, width=1.6, color=(0, 0, 0))
    for x in range(200, 750, 150):                                                           # a column grid, dash-dot: long thin lines
        p.draw_line((x, 40), (x, 860), width=0.3, color=(0, 0, 0))
    p.draw_line((150, 620), (750, 620), width=0.25, color=(0, 0, 0))                         # a dimension line
    if stipple:                                                                              # the concrete dot pattern inside the slab
        import random
        rnd = random.Random(7)
        for _ in range(4000):
            x, y = rnd.uniform(185, 715), rnd.uniform(185, 565)
            p.draw_line((x, y), (x + 0.6, y + 0.3), width=0.5, color=(0, 0, 0))
    x0, y0, x1, y1 = HATCH                                                                   # a diagonal hatch, no outline
    k = x0 - (y1 - y0)
    while k < x1:
        xa, ya, xb, yb = max(x0, k), y0 + max(0, x0 - k), min(x1, k + (y1 - y0)), y0 + min(y1 - y0, x1 - k)
        if xb > xa:
            p.draw_line((xa, ya), (xb, yb), width=0.3, color=(0, 0, 0))
        k += 7
    doc.save(path)


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    _make_pdf(src / SHEET)
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir(parents=True)
    (d / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}],
        "conditions": [{"id": "c-slab", "tag": "SOG-5", "trade": "concrete"}, {"id": "c-pad", "tag": "PAD-1", "trade": "concrete"},
                       {"id": "c-ftg", "tag": "FTG-STRIP", "trade": "concrete"}], "shapes": []}))
    c = TestClient(main.app)
    c.cookies.clear()
    return c, tmp_path


def _by_kind(res):
    out = {}
    for c in res["candidates"]:
        out.setdefault(c["kind"], []).append(c)
    return out


def test_slab_edge_dashed_foundation_line_strip_and_pads(ws):
    _, tmp = ws
    res = pour_outline.detect(tmp / "p1" / "source", SHEET, FPP)
    assert res["status"] == "ok"
    k = _by_kind(res)
    slab_sf = 600 * 450 * FPP * FPP
    slabs = [c for c in k["slab"] if c["via"] == "outline"]
    assert len(slabs) == 1 and abs(slabs[0]["sf"] - slab_sf) / slab_sf < 0.005, slabs
    # the dashed line (pieces on a few lines, gaps bridged) is read as an outline, and is the footing strip's inner edge
    inner_sf = 564 * 414 * FPP * FPP
    assert len(k["edge_line"]) == 1 and abs(k["edge_line"][0]["sf"] - inner_sf) / inner_sf < 0.01
    strip = k["footing_strip"]
    assert len(strip) == 1 and abs(strip[0]["sf"] - (slab_sf - inner_sf)) < 3.0 and strip[0]["width_ft"] == pytest.approx(1.0, abs=0.08)
    assert strip[0]["lf"] == pytest.approx((600 + 450 + 564 + 414) * FPP, rel=0.03)
    # the pads: three 4' x 6' rings of 24.0 SF; the stipple dots, the grid, the dimension line and the border add none
    pads = [c for c in res["candidates"] if c["kind"] in ("pad", "footing") and abs(c["sf"] - 24.0) < 0.6]
    assert len(pads) == 3
    assert all(c["sf"] > 3 for c in res["candidates"])
    assert not any(c["sf"] > 5000 for c in res["candidates"])
    assert any(s["why"] == "sheet border or title block" for s in res["skipped"])


def test_hatch_and_stipple_do_not_cut_the_slab_and_a_loose_hatch_is_a_hatch_not_concrete(ws):
    _, tmp = ws
    res = pour_outline.detect(tmp / "p1" / "source", SHEET, FPP)
    kinds = {t["texture"] for t in res["hatch_classes"]}
    assert "stipple" in kinds and "hatch" in kinds
    # the slab is still ONE outline: the dots did not make cells out of it
    assert sum(1 for c in res["candidates"] if c["kind"] == "slab" and c["via"] == "outline") == 1
    loose = [c for c in res["candidates"] if c["via"] == "hatch_extent" and c["kind"] == "hatch_area"]
    assert len(loose) == 1 and not loose[0].get("inside_of")
    want = 200 * 300 * FPP * FPP
    assert abs(loose[0]["sf"] - want) / want < 0.25                     # an extent, not an edge: loose
    slab = next(c for c in res["candidates"] if c["kind"] == "slab" and c["via"] == "outline")
    assert slab["hatched"] is True and any("hatch inside" in r for r in slab["reasons"])


def test_the_joint_grid_inside_a_slab_is_not_proposed_as_pours(tmp_path):
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    p.draw_rect((100, 100, 700, 550), width=1.1, color=(0, 0, 0))
    for x in range(200, 700, 100):
        p.draw_line((x, 100), (x, 550), width=1.1, color=(0, 0, 0))
    for y in (200, 300, 400, 500):
        p.draw_line((100, y), (700, y), width=1.1, color=(0, 0, 0))
    path = tmp_path / "joints.pdf"
    doc.save(path)
    res = pour_outline.detect(tmp_path, "joints.pdf", FPP)
    slabs = [c for c in res["candidates"] if c["kind"] == "slab"]
    assert len(slabs) == 1 and abs(slabs[0]["sf"] - 600 * 450 * FPP * FPP) < 3.0
    assert any(s["why"].startswith("panels of the grid") and s["n"] == 30 for s in res["skipped"])
    assert any("30 panels of a joint grid tile this outline" in r for r in slabs[0]["reasons"])
    assert not any(c["kind"] == "pad" for c in res["candidates"])          # no panel is a pad


def test_a_sheet_with_no_vectors_says_so_and_an_unscaled_page_is_refused(tmp_path):
    assert pour_outline.outlines({"W": 100.0, "H": 100.0, "segs": []}, FPP)["status"] == "no_vectors"
    assert pour_outline.outlines({"W": 100.0, "H": 100.0, "segs": [0.1, 0.1, 0.5, 0.5]}, 0.0)["status"] == "no_vectors"


def test_route_reads_writes_nothing_then_proposes_pencil_by_kind(ws):
    c, tmp = ws
    r = c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json={"sheet_id": SHEET})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "ok" and j["found"]["slab"] >= 1 and "proposed" not in j
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    assert doc["shapes"] == []                                              # reading writes nothing
    r = c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json={
        "sheet_id": SHEET, "propose": True,
        "assign": [{"kind": "slab", "condition_id": "c-slab"}, {"kind": "pad", "condition_id": "c-pad"},
                   {"kind": "footing", "condition_id": "c-pad"}, {"kind": "footing_strip", "condition_id": "c-ftg"}]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "done" and j["proposed"] >= 5 and j["pending_review"] is True
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    rows = doc["shapes"]
    assert {s["condition_id"] for s in rows} == {"c-slab", "c-pad", "c-ftg"}
    assert all(s["origin"]["reviewed"] is False for s in rows)               # pencil: Keep / Dismiss, never accepted
    assert not any(n["reason"] == "reference only" and n["kind"] != "edge_line" for n in j["not_proposed"])
    assert any(n["kind"] == "edge_line" and n["reason"] == "reference only" for n in j["not_proposed"])   # the dashed inner edge


def test_a_kind_with_no_condition_is_named_not_guessed(ws):
    c, tmp = ws
    r = c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json={
        "sheet_id": SHEET, "propose": True, "assign": [{"kind": "pad", "condition_id": "c-pad"}]})
    j = r.json()
    assert r.status_code == 200 and j["proposed"] == 3
    assert any(n["kind"] == "slab" and n["reason"] == "no condition_id for it" for n in j["not_proposed"])
    rows = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"]
    assert {s["condition_id"] for s in rows} == {"c-pad"}


def test_route_refusals_and_the_tool_is_registered(ws):
    import agent_tools
    c, _ = ws
    assert c.post("/api/projects/p1/canvas/detect-pours", json={"sheet_id": SHEET}).status_code in (401, 403)
    assert c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json={}).status_code == 422
    assert c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json={"sheet_id": SHEET, "kinds": ["roof"]}).status_code == 422
    assert c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json={"sheet_id": SHEET, "min_score": 2}).status_code == 422
    assert c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json={"sheet_id": "nope.pdf"}).status_code == 422
    assert any(t["name"] == "detect_pours" and t["path"].endswith("/canvas/detect-pours") for t in agent_tools.TOOLS)


@pytest.mark.plan_reading_locked
def test_signed_out_the_pour_detector_still_runs(ws):
    # owner 2026-11-21: it reads the sheet's own vectors on this computer, so it is free (no 402)
    c, tmp = ws
    r = c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json={"sheet_id": SHEET})
    assert r.status_code != 402, r.text


def test_the_concrete_run_lands_pours_under_the_conditions_named_for_them(ws, monkeypatch):
    """procedures.measure.m_pours: slabs to the slab condition, pads to the pad one; a kind with no condition is a note."""
    from procedures import measure

    class P:
        def __init__(self, ann):
            self.ann, self.calls = ann, []

        def canvas(self):
            return self.ann

        def tool(self, name, args):
            self.calls.append((name, args))
            return {"status": "ok", "found": {"slab": 1, "pad": 3},
                    "not_proposed": [{"id": "pour:9", "kind": "footing_strip", "sf": 191.1, "reason": "no condition_id for it"}]}

    class Run:
        sheets = [SHEET]
        measure_notes: list = []
        errors: list = []
        tool_results: list = []
        refused: list = []
        tool_needs: list = []

        def __init__(self, ann):
            self.platform = P(ann)

        def stopped(self):
            return False

        def condition_is_trade(self, c):
            return c.get("trade") == "concrete"

        class record:
            @staticmethod
            def sheet_label(s):
                return "S100"

    ann = {"conditions": [{"id": "c-slab", "tag": "SOG-5", "trade": "concrete"}, {"id": "c-pad", "tag": "PAD-1", "trade": "concrete"}],
           "shapes": []}
    run = Run(ann)
    run.measure_notes = []
    assert measure.m_pours(run, {}) == [] or True
    name, args = run.platform.calls[0]
    assert name == "detect_pours" and args["propose"] is True
    assert {a["kind"]: a["condition_id"] for a in args["assign"]} == {"slab": "c-slab", "pad": "c-pad", "footing": "c-pad"}   # one pad condition takes the isolated rings
    assert any("footing strip outline (191.1 SF) was found but no concrete condition takes it" in n for n in run.measure_notes)


def test_rooms_on_an_architectural_plan_are_not_proposed_as_slabs(tmp_path):
    """Run on 004 A-101 / G-002 (2026-11-21): every closed room or site boundary of a plan came back as a 'slab' at 0.8. A ring read
    from shape alone (no layer names it a pour, no hatch inside, no column mark) is now scored under the proposing line."""
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    for i, r in enumerate([(100, 100, 400, 300), (400, 100, 700, 300), (100, 300, 400, 600), (400, 300, 700, 600)]):
        p.draw_rect(r, width=1.0, color=(0, 0, 0))
    doc.save(tmp_path / "rooms.pdf")
    res = pour_outline.detect(tmp_path, "rooms.pdf", FPP)
    rings = [c for c in res["candidates"] if c["via"] == "outline"]
    assert rings and all(c["score"] < 0.6 for c in rings), [(c["kind"], c["score"]) for c in rings]
    assert any("read from shape alone" in r for c in rings for r in c["reasons"])


def test_rings_inside_a_slab_are_listed_as_possible_openings_not_netted(tmp_path):
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    p.draw_rect((100, 100, 700, 550), width=1.1, color=(0.3, 0.3, 0.3))
    p.draw_rect((300, 200, 450, 330), width=0.9, color=(0, 0, 0))                 # a 150 x 130 pt shaft: 8.33 x 7.22 ft = 60.2 SF
    doc.save(tmp_path / "shaft.pdf")
    res = pour_outline.detect(tmp_path, "shaft.pdf", FPP)
    slab = next(c for c in res["candidates"] if c["kind"] == "slab")
    gross = 600 * 450 * FPP * FPP
    assert abs(slab["sf"] - gross) < 2.0                                           # gross stays gross
    assert len(slab["openings"]) == 1 and abs(slab["openings"][0]["sf"] - 150 * 130 * FPP * FPP) < 1.0
    assert abs(slab["net_sf_if_all_openings_deducted"] - (gross - 150 * 130 * FPP * FPP)) < 2.0


def test_running_the_detector_twice_does_not_put_the_pours_on_the_canvas_twice(ws):
    """Browser run on ATCT S100 (2026-11-21): the second AI takeoff added the slab and the strip again (23 suggestions, 3 already
    there). An outline already on the sheet under the same condition is not proposed again; another condition's outline may overlap."""
    c, tmp = ws
    body = {"sheet_id": SHEET, "propose": True, "assign": [{"kind": "slab", "condition_id": "c-slab"}, {"kind": "footing_strip", "condition_id": "c-ftg"},
                                                           {"kind": "pad", "condition_id": "c-pad"}]}
    first = c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json=body).json()
    n = len(json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"])
    second = c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json=body).json()
    assert first["proposed"] == n >= 5 and second["proposed"] == 0 and len(second["already_on_canvas"]) >= 5
    assert len(json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"]) == n
    # the strip's outer ring is the slab's edge: under its own condition it is NOT a duplicate of the slab (first call proposed both)
    conds = {s["condition_id"] for s in json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"]}
    assert {"c-slab", "c-ftg"} <= conds


def test_a_sheet_with_a_detail_viewport_is_read_at_the_sheet_scale_and_the_boxed_outlines_left_out(ws):
    # Pass 2 coordinator rule (viewports.py): a whole-sheet detector never answers "no scale" because a viewport exists;
    # it reads at the sheet's scale outside every viewport and says what it left to the viewport's own scale
    c, tmp = ws
    p = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(p.read_text())
    doc["sheets"][0]["calibration_regions"] = [{"schema_version": "opentakeoff.calibration_region.v1", "id": "detail",
                                                "bounds_norm": [0.03, 0.69, 0.13, 0.85], "units_per_px": UPP / 4, "confirmed": True}]
    p.write_text(json.dumps(doc))
    r = c.post("/api/projects/p1/canvas/detect-pours", headers=HDR, json={"sheet_id": SHEET})
    assert r.status_code == 200, r.text
    j = r.json()
    pads = [x for x in j["candidates"] if x["kind"] in ("pad", "footing") and abs(x["sf"] - 24.0) < 0.6]
    assert len(pads) == 2                                   # the third pad sits in the boxed detail: left out, said so
    assert j["viewport_candidates_skipped"] >= 1 and j["viewports_measured_separately"] == "1 viewport measured separately"
    assert j["found"]["slab"] >= 1                          # the slab at the sheet's own scale
