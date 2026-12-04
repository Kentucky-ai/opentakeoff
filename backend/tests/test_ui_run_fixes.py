"""Four bugs from driving the Assistant chat through six takeoffs (UI run 2026-12-03; small fictional fixtures, no customer
data):

1. a multifamily A-101 doors: the door schedule's mark "A" was "found" in the column grid bubbles A at both ends of grid line A, so
   the doors takeoff placed its only two markers on grid bubbles; the drawn doors and the door model were never read.
2. Windows read by the company's catalogue window model were booked to a trade named after the model ("Window
   detector"), not to Doors & windows.
3. Walls the wall model found untyped sat under EXTERIOR / INTERIOR WALL - NO TYPE with their LF on the canvas while the
   reply said they had no quantity, and their questions offered only "Not this trade".
4. The reply said the scale was "set now at 1/4\" and confirmed" without saying it was the scale printed on the sheet,
   confirmed by the Assistant."""
from __future__ import annotations



import doors_windows_takeoff as dwt
from test_agent_shapes import HDR, ws  # noqa: F401 - ws is a fixture
from test_procedures import FakePlatform, _fixture, item, run
from test_wall_openings import plan  # noqa: F401 - plan is a fixture


# ── 1. grid bubbles are no door tags; one sheet reads its drawn doors ────────────────────────────────────────────────────

W, H = 1200.0, 900.0
GRID_X = (300.0, 600.0, 900.0)


def _grid_pdf(path):
    """A plan page with three column grids A, B, C: a long vertical line each, ballooned at both ends."""
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=(W, H))
    for x, label in zip(GRID_X, "ABC"):
        c.setDash(12, 4)
        c.line(x, 115, x, 785)              # the grid line, bubble to bubble
        c.setDash()
        for y in (100.0, 800.0):            # bubbles, 30 pt across, at both ends (reportlab y is up)
            c.circle(x, y, 15)
            c.setFont("Helvetica", 14)
            c.drawCentredString(x, y - 5, label)
    c.rect(500, 400, 30, 20)                # a boxed door tag "A" inside the plan
    c.setFont("Helvetica", 10)
    c.drawCentredString(515, 406, "A")
    c.showPage()
    c.save()


def test_the_column_grid_bubbles_are_read_with_their_labels(tmp_path):
    _grid_pdf(tmp_path / "plan.pdf")
    got = dwt.grid_bubbles(tmp_path, "plan.pdf")
    a = sorted((round(x, 3), round(y, 3)) for label, x, y, _rx, _ry in got if label == "A")
    assert a == [(0.25, round(100 / H, 3)), (0.25, round(800 / H, 3))], got      # top and bottom bubble of grid A
    assert {label for label, *_ in got} == {"A", "B", "C"}


def test_a_door_mark_found_in_a_grid_bubble_is_never_a_door_tag(tmp_path):
    _grid_pdf(tmp_path / "plan.pdf")
    bubbles = dwt.grid_bubbles(tmp_path, "plan.pdf")
    top, bottom, tag = [0.25, 100 / H], [0.25, 800 / H], [515 / W, 1 - 410 / H]
    assert dwt.on_grid_bubble(top, "A", bubbles) and dwt.on_grid_bubble(bottom, "A", bubbles)
    assert not dwt.on_grid_bubble(tag, "A", bubbles), "the boxed door tag A inside the plan stands"
    assert not dwt.on_grid_bubble(top, "D-01", bubbles), "a mark the bubble does not hold is not that bubble"
    found = {"rows": [{"mark": "A", "at": top, "symbol": "circle", "room": False},
                      {"mark": "A", "at": bottom, "symbol": "circle", "room": False},
                      {"mark": "A", "at": tag, "symbol": "box", "room": False}],
             "tags": [{"mark": "A", "at": top, "symbol": "circle"}], "unscheduled": []}
    out = dwt.drop_grid_bubbles(found, bubbles)
    assert [r["at"] for r in out["rows"]] == [tag] and out["tags"] == [] and out["grid_bubbles_dropped"] == 2
    tags, symbol = dwt.pick_tags(out, {"A": 3})
    assert [t["at"] for t in tags] == [tag] and symbol == "box"


def test_locate_drops_grid_bubbles_before_choosing_the_tag_class(tmp_path, monkeypatch):
    """a multifamily A-101: mark "A" (three rows of a DOOR SCHEDULE) hit grid A's two bubbles, the only circles on the sheet, and the
    takeoff placed both as doors. Now no door is located on the bubbles."""
    (tmp_path / "source").mkdir()
    _grid_pdf(tmp_path / "source" / "plan.pdf")
    top, bottom = [0.25, 100 / H], [0.25, 800 / H]
    monkeypatch.setattr(dwt, "sheet_candidates", lambda *a, **k: [{"sheet_id": "plan.pdf", "number": "A-101", "marks": 1, "tagged": 1}])
    monkeypatch.setattr(dwt.wo, "door_tags", lambda *a, **k: {
        "rows": [{"mark": "A", "at": top, "symbol": "circle", "room": False},
                 {"mark": "A", "at": bottom, "symbol": "circle", "room": False}],
        "tags": [], "unscheduled": [], "room_symbol": None})
    monkeypatch.setattr(dwt, "main_plan_boxes", lambda *a, **k: [])
    got = dwt.locate(tmp_path, {}, ["A"], {"A": 3}, {"plan.pdf": "A-101"}, ["plan.pdf"], with_unscheduled=False)
    assert got["located"] == {}, got


def test_one_sheet_reads_the_doors_drawn_on_it_though_the_schedule_tags_others_elsewhere(monkeypatch):
    """A takeoff on one sheet: the schedule's doors tagged on other sheets (the unit plans) no longer stop the drawn doors
    of this sheet from being read (a multifamily A-101: none were, the reply showed only the two grid-bubble markers)."""
    read = []

    def plan_doors(project_dir, numbers, prefer, **k):
        read.append(prefer)
        return {"doors": [{"sheet_id": "s.pdf#10", "at": [0.4, 0.4], "leaves": 1, "width_in": 36, "tag": "", "kind": "swing",
                           "page_ft": [100.0, 70.0]}], "untagged": [], "sheets": ["s.pdf#10"], "skipped": []}
    monkeypatch.setattr(dwt, "plan_doors", plan_doors)
    monkeypatch.setattr(dwt, "_screened_ends", lambda *a: [])
    doors = {"located": {}, "sheets": [], "unscheduled": []}
    token = dwt.ONE_SHEET.set("s.pdf#10")
    try:
        got = dwt._drawn_not_scheduled("/nowhere", {}, doors, {}, {"C-01", "D-01"}, ["C-01", "D-01"])
    finally:
        dwt.ONE_SHEET.reset(token)
    assert read == [["s.pdf#10"]] and got["sheet"] == "s.pdf#10" and [d["mark"] for d in got["doors"]] == ["drawn 1"]
    # the whole set read (no one sheet): a door tagged nowhere may swing here, so nothing is read, as before
    assert dwt._drawn_not_scheduled("/nowhere", {}, doors, {}, {"C-01"}, ["C-01"])["doors"] == []


def test_a_doors_takeoff_sets_the_printed_scale_the_door_model_needs():
    """takeoff(doors): the tag count needs no scale, but the door model does; the run sets the sheet's printed scale (and
    says where it came from) instead of skipping the scale step."""
    rec, sheet, code, label, _ = _fixture("doors_windows")

    class P(FakePlatform):
        def scale(self, s):
            self.calls.append(("scale", s))
            return {"state": "set_now", "label": '1/4" = 1\'-0"', "confirmed": True, "printed": True,
                    "confirmed_by": "assistant", "why": "printed under A-101 GROUND FLOOR PLAN; 29 of 50 dimension lines agree"}
    p = P()
    out = run("doors_windows", rec, p, lambda r: [], sheets=[sheet], object="doors", company_models="off")
    step = next(s for s in out["steps"] if s["step"] == 2)
    assert step["status"] == "done" and ("scale", sheet) in p.calls, step
    assert '1/4" = 1\'-0", printed on A101, confirmed by the Assistant (29 of 50 dimension lines agree)' in out["text"]
    # a windows takeoff runs no door model: no scale is set for it
    p = P()
    out = run("doors_windows", rec, p, lambda r: [], sheets=[sheet], object="windows", company_models="off")
    assert next(s for s in out["steps"] if s["step"] == 2)["status"] == "skipped" and not p.named("scale")


# ── 2. a catalogue window model books to Doors & windows ─────────────────────────────────────────────────────────────────

def test_a_catalogue_window_model_books_its_finds_to_the_doors_and_windows_trade(monkeypatch):
    import plan_models
    from procedures import trades

    built_in = plan_models.spec

    def spec(kind):
        nouns = {"window-detector": ("Window & storefront detector", ["window", "storefront"]),
                 "hvac-diffuser-detector": ("HVAC diffuser detector", ["supply_diffuser", "return_grille"])}
        if kind not in nouns:
            return built_in(kind)
        noun, classes = nouns[kind]
        return {"slug": kind, "noun": noun, "classes": classes, "generic": True, "trade": "model:" + kind, "words": ()}
    monkeypatch.setattr(plan_models, "spec", spec)
    s = trades.resolve("model:window-detector")
    assert s.name == "model:window-detector" and s.condition_trade == "doors_windows" and s.package_trade == "doors"
    h = trades.resolve("model:hvac-diffuser-detector")
    assert h.condition_trade == "hvac_diffuser_detector", "a model of an object no trade owns keeps its own trade"


def test_the_window_finds_land_under_a_doors_and_windows_condition(monkeypatch):
    import plan_models
    from procedures import measure as M
    from procedures import trades
    built_in = plan_models.spec
    monkeypatch.setattr(plan_models, "spec", lambda kind: built_in(kind) if kind in plan_models.MODELS else {
        "slug": kind, "noun": "Window & storefront detector", "classes": ["window"], "generic": True,
        "trade": "model:" + kind, "words": ()})
    spec = trades.resolve("model:window-detector")
    rec, sheet, code, label, _ = _fixture("doors_windows")
    monkeypatch.setattr(M, "company_model", lambda r: ("window-detector", {"available": True, "title": "Window detector",
                                                                            "price_usd": "1.0", "model": "window-detector"}))

    def read(r, kind):
        r.read_by_model = kind
        return [item("count", r.sheets[0], id="win1", code="window", via="window detector", model_kind="window")]
    monkeypatch.setattr(M, "m_plan_model", read)
    p = FakePlatform()
    run(spec, rec, p, None, sheets=[sheet], models_ok=True)
    adds = p.named("add_condition")
    assert adds and all(a["trade"] == "doors_windows" for a in adds), adds
    assert all(a.get("work_package_id") == "pkg-doors" for a in adds), adds


# ── 3. untyped walls: the reply carries their LF and the question offers the real choices ────────────────────────────────

def _untyped_walls(monkeypatch):
    from procedures import measure as M
    monkeypatch.setattr(M, "company_model", lambda r: ("walls", {"available": True, "model": "wall-detector",
                                                                 "title": "Wall detector", "price_usd": "1.0000"}))

    def read(r, kind):
        r.read_by_model = kind
        return [item("linear", r.sheets[0], id="e1", code=None, qty={"lf": 120.0}, via="Wall detector", model_kind="exterior",
                     verts=[[0.1, 0.1], [0.5, 0.1]]),
                item("linear", r.sheets[0], id="e2", code=None, qty={"lf": 80.0}, via="Wall detector", model_kind="exterior",
                     verts=[[0.1, 0.2], [0.5, 0.2]]),
                item("linear", r.sheets[0], id="i1", code=None, qty={"lf": 188.0}, via="Wall detector", model_kind="interior",
                     verts=[[0.1, 0.3], [0.5, 0.3]])]
    monkeypatch.setattr(M, "m_plan_model", read)
    monkeypatch.setitem(M.ADAPTERS, "tool_sheet", lambda r, args: [])


def test_untyped_walls_are_reported_with_the_lf_the_canvas_shows(monkeypatch):
    _untyped_walls(monkeypatch)
    rec, sheet, code, label, _ = _fixture("framing")
    out = run("framing", rec, FakePlatform(), None, models_ok=True)
    rows = {r["code"]: r for r in out["quantities"]}
    assert rows["EXTERIOR WALL - NO TYPE"]["qty"] == 200.0 and rows["EXTERIOR WALL - NO TYPE"]["items"] == 2, rows
    assert rows["INTERIOR WALL - NO TYPE"]["qty"] == 188.0 and rows["INTERIOR WALL - NO TYPE"]["unit"] == "LF"
    assert "| EXTERIOR WALL - NO TYPE | 200 LF |" in out["text"] and "| INTERIOR WALL - NO TYPE | 188 LF |" in out["text"]
    assert "a question in Decisions" in out["text"]


def test_an_untyped_walls_question_offers_its_conditions_and_the_trades_codes_not_only_not_this_trade(monkeypatch):
    _untyped_walls(monkeypatch)
    rec, sheet, code, label, _ = _fixture("framing")
    p = FakePlatform()
    run("framing", rec, p, None, models_ok=True)
    raised = p.named("raise_decision")
    # one question per "no type" condition (#1075): the two exterior runs share one, the interior run has its own
    assert len(raised) == 2, raised
    assert any(q["title"].startswith("Which type are the 2 runs drawn under EXTERIOR WALL - NO TYPE") for q in raised), raised
    cid = {c["finish_tag"]: c["id"] for c in p.ann["conditions"]}
    shape_cond = {s["id"]: s["condition_id"] for s in p.ann["shapes"]}
    for q in raised:
        labels = [o["label"] for o in q["options"]]
        rel = q["relates_to"]
        assert labels[-1] == "Not this trade" and len(labels) >= 4, labels
        assert {"EXTERIOR WALL - NO TYPE", "INTERIOR WALL - NO TYPE", label} <= set(labels), labels
        # option A (recommended and carried) is the condition the find is drawn under: the canvas already carries it
        assert q["recommended"] == "A" and rel["option_conditions"][0] == shape_cond[rel["shapes"][0]]
        # each condition option books the shape to that condition when the person answers
        for lbl, code_, cond in zip(labels, rel["option_codes"], rel["option_conditions"]):
            if lbl.endswith("NO TYPE"):
                assert cond == cid[lbl] and code_ == lbl
            if lbl == "Not this trade":
                assert code_ == "-"


def test_a_doors_takeoff_on_a_sheet_sets_its_printed_scale_and_says_when_the_door_model_could_not_run(plan, monkeypatch):  # noqa: F811
    """The doors takeoff endpoint on one sheet: the printed scale is set before the door model is asked (it reads at a known
    size); a sheet still unscaled is said in the door model's note, never a silent nothing."""
    import door_detect
    import main
    import plan_index
    from test_doors_windows import _graph
    client, _root = plan
    monkeypatch.setattr(main, "TOOL_COUNT_MARKERS", True)
    monkeypatch.setattr(plan_index, "graph", lambda d: _graph([]))
    scaled = []
    monkeypatch.setattr(main, "ensure_verified_scale", lambda pid, sheet: scaled.append(sheet))
    monkeypatch.setattr(door_detect, "status", lambda: {"available": True, "model": "kai-door-detector"})
    monkeypatch.setattr(door_detect, "run_allowed", lambda headers, n: True)
    monkeypatch.setattr(door_detect, "start_model_doors", lambda pid, sheet: None)
    monkeypatch.setattr(door_detect, "model_doors", lambda pid, sheet, *a: {
        "status": "no_scale", "message": "Set this sheet's scale first: the detector reads doors at a known size."})
    out = client.post("/api/projects/p1/canvas/doors-windows-takeoff", json={"sheet_id": "plan.pdf", "only": "doors"},
                      headers=HDR).json()
    assert scaled == ["plan.pdf"], scaled
    assert out["door_model"]["sheets"][0]["status"] == "no_scale"
    assert "did not run on plan.pdf" in out["door_model"]["note"] and "did not run on plan.pdf" in out["next"]


def test_a_big_walls_receipt_reaches_the_assistant_with_every_row_and_its_scale():
    """UI run 2026-12-03, clinic A101 walls: the receipt was over the Assistant's 12,000-character allowance, the generic
    sampler kept 4 of 7 quantity rows and cut the reply text at 500 characters, so the reply said the receipt "came back
    cut down" and never said where the 1/8" scale came from."""
    import json
    import agent_tools
    from procedures import receipt
    codes = ["EXTERIOR WALL - NO TYPE", "C8B", "S6C", "S8A", "S6A", "S6B", "S8B"]
    said = "1/8\" = 1'-0\", printed on A101, confirmed by the Assistant (17 of 37 dimension lines agree)"
    r = {"procedure": "walls", "label": "walls", "status": "done", "dedicated": True, "project_id": "p",
         "sheets": [{"sheet_id": "clinic-architectural.pdf#3", "label": "A101"}],
         "steps": [{"step": 1, "name": "sheets", "status": "done", "facts": {}, "sources": [], "unresolved": []},
                   {"step": 2, "name": "scale", "status": "done", "sources": [], "unresolved": [],
                    "facts": {"by_sheet": {"clinic-architectural.pdf#3": {"state": "set", "label": "1/8\" = 1'-0\"", "said": said}}}},
                   {"step": 4, "name": "measure", "status": "done", "sources": [], "unresolved": [],
                    "facts": {"finds": [{"id": f"w{i}", "polyline": [[i, i + 0.5]] * 12, "why": "drawn wall pair " * 4}
                                        for i in range(72)]}}],
         "quantities": [{"code": c, "qty": 10.0 + i * 20, "unit": "LF", "items": i + 1, "basis": ["as measured"]}
                        for i, c in enumerate(codes)],
         "lines": [], "measured_without_shapes": {}, "per_room": {}, "assigned_by": {"model": 36}, "excluded": [],
         "decisions": [], "unresolved": [{"kind": "untyped", "why": "no type printed " * 6} for _ in range(8)],
         "reconcile": {}, "proposed_count": 36, "revised": 0, "decisions_raised": 0, "refused": [], "errors": [],
         "already_on_canvas": 0, "scale_offers": [], "items": 72, "elapsed_s": 40.0}
    r["next_actions"] = receipt.next_actions(r)
    r["text"] = receipt.render(r)
    assert len(json.dumps(r)) > 12000
    out = agent_tools.result_text(r, 12000)
    assert len(out) <= 12000
    view = json.loads(out)
    assert "summary_only" not in view and "omissions" not in view
    assert view["text"] == r["text"] and said in view["text"]
    assert view["scale"] == [said]
    assert [q["code"] for q in view["quantities"]] == codes
    for c in codes:
        assert f"| {c} |" in view["text"]
