"""Compare classes and words (revisions 2.1 / 2.2; B17, B18): the plan's acceptance fixtures, drawn here.

Contract pinned here (docs/research/REVISIONS_ADDENDA_RESEARCH.md §6 items 2.1 and 2.2):
- a revision cloud (a chain of arcs, one PDF path per arc, as many PDF writers draw it) around a moved wall, with its
  delta "1": no cloud chord is counted as added, one region reads "wall moved 6'-0" east · inside cloud Δ1", the delta's
  "1" is the cloud's revision and never a text change, and there is no "misaligned" note;
- a cloud with nothing inside: one hint (empty), zero changes;
- a change outside the cloud is listed first, as "outside any cloud";
- a title-block date change is a sheet issue change only (no region);
- a sparse sheet (under 50 lines) with a cloud gets no "misaligned" note;
- a schedule: one cell retyped and a row inserted read "104 FLOOR VCT-1 → LVT-1" and "row 111 added" — exactly two
  changes, not every row below the inserted one;
- a dimension retyped on its dimension line reads "dimension 20'-0" → 26'-0"";
- the alignment's confidence is measured (matched linework length, the frame's anchors), not a constant.
"""
import json
import math

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import config
import main
import revision_classify as rcl
import revision_compare as rc
import store

W, H = 2592.0, 1728.0
FT = 9.0                    # 1/8" = 1'-0": 9 pt per foot
OX, OY = 600.0, 400.0       # the plan's origin on the page (pt)


def P(x, y):
    return (OX + x * FT, OY + y * FT)


def _cloud(pg, x0, y0, x1, y1, bump=14.0):
    """A revision cloud as many writers draw it: one Bezier path per scallop, chained end to end round a box."""
    a, b = P(x0, y0), P(x1, y1)
    corners = [(a[0], a[1]), (b[0], a[1]), (b[0], b[1]), (a[0], b[1]), (a[0], a[1])]
    for p, q in zip(corners, corners[1:]):
        L = math.hypot(q[0] - p[0], q[1] - p[1])
        n = max(2, int(round(L / bump)))
        ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
        nx, ny = uy, -ux
        for i in range(n):
            s0 = (p[0] + ux * L * i / n, p[1] + uy * L * i / n)
            s1 = (p[0] + ux * L * (i + 1) / n, p[1] + uy * L * (i + 1) / n)
            s = L / n
            c1 = (s0[0] + ux * s * .1 + nx * s * .65, s0[1] + uy * s * .1 + ny * s * .65)
            c2 = (s1[0] - ux * s * .1 + nx * s * .65, s1[1] - uy * s * .1 + ny * s * .65)
            pg.draw_bezier(s0, c1, c2, s1, width=1.2, color=(0.8, 0, 0))


def _delta(pg, x, y, label, size=22.0):
    cx, cy = P(x, y)
    p1, p2, p3 = (cx, cy - size * .8), (cx - size / 2, cy + size * .2), (cx + size / 2, cy + size * .2)
    for a, b in ((p1, p2), (p2, p3), (p3, p1)):
        pg.draw_line(a, b, width=1.2, color=(0.8, 0, 0))
    pg.insert_text((cx - 2.5, cy + 1), label, fontsize=9, color=(0.8, 0, 0))


def _title_block(pg, number="A2.1", date="2026-11-02", revs=(("0", "BID SET", "2026-11-02"),)):
    pg.draw_rect((30, 30, W - 30, H - 30), width=2)
    x0, x1 = 2262, 2562
    pg.draw_line((x0, 30), (x0, H - 30), width=2)
    pg.insert_text((x0 + 14, 222), "REVISIONS", fontsize=9)
    pg.insert_text((x0 + 16, 246), "NO.", fontsize=7)
    pg.insert_text((x0 + 50, 246), "DESCRIPTION", fontsize=7)
    pg.insert_text((x1 - 74, 246), "DATE", fontsize=7)
    for i, (no, desc, d) in enumerate(revs):
        y = 252 + 18 * i + 13
        pg.insert_text((x0 + 18, y), no, fontsize=8)
        pg.insert_text((x0 + 50, y), desc, fontsize=7)
        pg.insert_text((x1 - 74, y), d, fontsize=7)
    pg.insert_text((x0 + 14, 1466), "SCALE", fontsize=7)
    pg.insert_text((x0 + 14, 1488), '1/8" = 1\'-0"', fontsize=10)
    pg.insert_text(((x0 + x1) / 2 + 10, 1466), "DATE", fontsize=7)
    pg.insert_text(((x0 + x1) / 2 + 10, 1488), date, fontsize=10)
    pg.insert_text((x0 + 14, 1528), "SHEET NUMBER", fontsize=8)
    pg.insert_text((x0 + 60, 1610), number, fontsize=44)


def _wall(pg, x0, y0, x1, y1, t=0.5):
    """A wall as an outlined bar (two faces and its ends), world feet."""
    h = t / 2
    if y0 == y1:
        a, b = P(x0, y0 - h), P(x1, y0 + h)
    else:
        a, b = P(x0 - h, y0), P(x0 + h, y1)
    pg.draw_rect((a[0], a[1], b[0], b[1]), width=0.6)


def _plan(*, east=20.0, cloud=None, delta=None, extra=None, date="2026-11-02", revs=None, dims=True, sparse=False):
    """Two exam rooms (0..40 ft x 0..16 ft) split by a wall at ``east``; a dimension string above; a title block."""
    doc = fitz.open()
    pg = doc.new_page(width=W, height=H)
    _title_block(pg, date=date, revs=revs or (("0", "BID SET", "2026-11-02"),))
    pg.insert_text((OX, 1000), 'SCALE: 1/8" = 1\'-0"', fontsize=10)
    for w in ((0, 0, 40, 0), (0, 16, 40, 16), (0, 0, 0, 16), (40, 0, 40, 16), (east, 0, east, 16)):
        _wall(pg, *w)
    if not sparse:
        for k in range(12):          # an unchanged corridor of offices south of the rooms: real linework to match
            _wall(pg, k * 10, 24, k * 10, 34)
            pg.draw_line(P(k * 10 + 2, 30), P(k * 10 + 8, 30), width=0.5)
    if dims:
        a, b = P(0, -5), P(40, -5)
        pg.draw_line(a, b, width=0.5)
        for x in (0, east, 40):
            p = P(x, -5)
            pg.draw_line((p[0] - 3, p[1] + 3), (p[0] + 3, p[1] - 3), width=0.8)
        for x0, x1 in ((0, east), (east, 40)):
            t = f"{int(x1 - x0)}'-0\""
            m = P((x0 + x1) / 2, -5)
            pg.insert_text((m[0] - 10, m[1] - 3), t, fontsize=7)
    if cloud:
        _cloud(pg, *cloud)
    if delta:
        _delta(pg, *delta)
    if extra:
        extra(pg)
    return doc.tobytes()


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps(
        {"id": "p1", "name": "Maple", "status": "in_review", "source_files": []}))
    return TestClient(main.app), tmp_path


def _compare(c, bid: bytes, add: bytes, **params):
    for name, data in (("Bid.pdf", bid), ("ADD1.pdf", add)):
        r = c.post("/api/projects/p1/upload", files=[("files", (name, data, "application/pdf"))])
        assert r.status_code == 200, r.text
    r = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid.pdf", "incoming": "ADD1.pdf", "segments": True, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _misaligned(out):
    return any("misaligned" in n for n in out["notes"]) or out["alignment"].get("warning") == "misaligned"


# ── acceptance (2.1) ─────────────────────────────────────────────────────────

@pytest.mark.plan_reading_locked
def test_a_cloud_round_a_moved_wall_is_a_hint_and_the_wall_reads_moved(ws):
    c, _ = ws
    out = _compare(c, _plan(), _plan(east=26.0, cloud=(18, -2, 29, 18), delta=(31, -3, "1"), date="2026-11-16",
                                     revs=(("0", "BID SET", "2026-11-02"), ("1", "ADDENDUM NO. 1", "2026-11-16"))))
    st = out["stats"]
    # no cloud chord in the counts: the bar moved (its two faces and two ends) and the dimension ticks
    assert st["added_count"] <= 12 and st["annotation_count"] > 100, st
    assert st["clouds_new"] == 1 and st["delta_tags"] == 1
    assert len(out["hints"]) == 1 and out["hints"][0]["rev"] == "1" and not out["hints"][0]["empty"]
    lines = [r for r in out["regions"] if not r.get("ink")]
    assert len(lines) == 1, [r["summary"] for r in out["regions"]]
    r = lines[0]
    assert r["summary"].startswith("wall moved 6'-0\" east"), r["summary"]
    assert "dimension 20'-0\" → 26'-0\"" in r["summary"] and r["summary"].endswith("inside cloud Δ1"), r["summary"]
    assert r["in_cloud"] == {"hint": "hint-1", "rev": "1"} and r["outside_cloud"] is False
    # the delta's "1" is the cloud's revision, never a text change
    texts = [t for g in out["regions"] for t in g.get("text_changes") or []]
    assert not any((t.get("after") or t.get("before")) == "1" for t in texts), texts
    assert not _misaligned(out)
    assert out["alignment"]["quality"]["matched_length_fraction"] > 0.9 and out["alignment"]["confidence"] > 0.9
    # the title block: issue info apart
    kinds = {(i["kind"], i.get("type")) for i in out["sheet_issue_changes"]}
    assert ("revision_row", "row_added") in kinds and any(i.get("label") == "DATE" for i in out["sheet_issue_changes"])
    assert len(out["segments"]["annotation"]) > 400       # the cloud and the delta are drawn apart (4 floats a chord)


@pytest.mark.plan_reading_locked
def test_an_empty_cloud_is_one_hint_and_no_change(ws):
    c, _ = ws
    out = _compare(c, _plan(), _plan(cloud=(4, 3, 12, 12), delta=(14, 2, "1")))
    assert out["regions"] == [], [r["summary"] for r in out["regions"]]
    assert len(out["hints"]) == 1 and out["hints"][0]["empty"] is True and out["hints"][0]["rev"] == "1"
    assert out["stats"]["added_count"] == 0 and not _misaligned(out)


@pytest.mark.plan_reading_locked
def test_a_change_outside_every_cloud_is_listed_first(ws):
    c, _ = ws
    extra = lambda pg: _wall(pg, 55, 24, 55, 34)     # a new partition between two offices, nobody clouded it
    out = _compare(c, _plan(), _plan(east=26.0, cloud=(18, -2, 29, 18), delta=(31, -3, "1"), extra=extra))
    regs = [r for r in out["regions"] if not r.get("ink")]
    assert len(regs) == 2, [r["summary"] for r in regs]
    assert regs[0]["outside_cloud"] is True and regs[0]["summary"].endswith("outside any cloud"), regs[0]["summary"]
    assert regs[1]["in_cloud"]["rev"] == "1"
    assert out["stats"]["regions_outside_cloud"] == 1


@pytest.mark.plan_reading_locked
def test_a_title_block_date_change_is_sheet_issue_info_only(ws):
    c, _ = ws
    out = _compare(c, _plan(), _plan(date="2026-12-01"))
    assert out["regions"] == [], [r["summary"] for r in out["regions"]]
    assert [(i["label"], i["before"], i["after"]) for i in out["sheet_issue_changes"]] == [("DATE", "2026-11-02", "2026-12-01")]


@pytest.mark.plan_reading_locked
def test_a_sparse_sheet_with_a_cloud_is_not_called_misaligned(ws):
    c, _ = ws
    bid, add = _plan(sparse=True, dims=False), _plan(sparse=True, dims=False, east=26.0, cloud=(18, -2, 29, 18), delta=(31, -3, "1"))
    out = _compare(c, bid, add)
    assert out["stats"]["base_count"] < 50
    assert not _misaligned(out), out["notes"]
    assert [r["summary"].split(" · ")[0] for r in out["regions"] if not r.get("ink")] == ["wall moved 6'-0\" east"]


def _schedule(rows, cloud_rows=()):
    doc = fitz.open()
    pg = doc.new_page(width=W, height=H)
    _title_block(pg, number="A5.1")
    x, y, rh = 200, 260, 26
    cols = ["ROOM NO.", "ROOM NAME", "FLOOR", "BASE", "WALLS"]
    widths = [90, 220, 90, 90, 90]
    total = sum(widths)
    pg.draw_rect((x, y, x + total, y + rh * (len(rows) + 1)), width=1.2)
    cx = x
    for col, w in zip(cols, widths):
        pg.insert_text((cx + 6, y + 17), col, fontsize=10)
        cx += w
        pg.draw_line((cx, y), (cx, y + rh * (len(rows) + 1)), width=0.6)
    for i, r in enumerate(rows):
        yy = y + rh * (i + 1)
        pg.draw_line((x, yy), (x + total, yy), width=0.6)
        cx = x
        for v, w in zip(r, widths):
            pg.insert_text((cx + 6, yy + 17), v, fontsize=10)
            cx += w
    pg.insert_text((x, y + rh * (len(rows) + 1) + 60), "FINISH LEGEND", fontsize=14)
    for i, (k, v) in enumerate((("LVT-1", "LUXURY VINYL TILE"), ("VCT-1", "VINYL COMPOSITION TILE"), ("RB-1", "RUBBER BASE"))):
        pg.insert_text((x, y + rh * (len(rows) + 1) + 82 + 16 * i), k, fontsize=10)
        pg.insert_text((x + 90, y + rh * (len(rows) + 1) + 82 + 16 * i), v, fontsize=10)
    return doc.tobytes()


ROWS = [["101", "WAITING", "LVT-1", "RB-1", "PT-1"], ["102", "RECEPTION", "LVT-1", "RB-1", "PT-1"],
        ["104", "EXAM 1", "VCT-1", "RB-1", "PT-2"], ["105", "EXAM 2", "VCT-1", "RB-1", "PT-2"],
        ["109", "STORAGE", "SC-1", "RB-1", "PT-1"], ["110", "CORRIDOR", "VCT-1", "RB-1", "PT-1"],
        ["112", "CONFERENCE", "CPT-1", "RB-1", "PT-1"]]


@pytest.mark.plan_reading_locked
def test_a_schedule_is_diffed_row_by_row(ws):
    c, _ = ws
    rev = [list(r) for r in ROWS]
    rev[2][2] = "LVT-1"
    rev.insert(5, ["111", "IT", "SC-1", "RB-1", "PT-1"])
    out = _compare(c, _schedule(ROWS), _schedule(rev))
    got = sorted(r["summary"] for r in out["regions"])
    assert got == ["104 FLOOR VCT-1 → LVT-1", "row 111 added"], [(r["summary"], r["bounds"]) for r in out["regions"]]
    assert out["stats"]["schedule_changes"] == 2
    # the legend pushed down by the new row is a re-flow (minor text), not a list of retyped lines
    assert all(m.get("reflow") for m in out["minor_text"] if m["type"] == "moved")


@pytest.mark.plan_reading_locked
def test_the_ledger_names_each_change_as_the_region_list_does(ws):
    c, tmp = ws
    out = _compare(c, _plan(), _plan(east=26.0, cloud=(18, -2, 29, 18), delta=(31, -3, "1")))
    led = out["ledger"]
    by = {r["id"]: r for r in out["regions"]}
    for e in led["entries"]:
        if e["id"] in by:
            assert e["summary"] == by[e["id"]]["summary"] and e["words"] == by[e["id"]]["words"]


# ── units ────────────────────────────────────────────────────────────────────

def _arc(cx, cy, r, a0, a1, n=8):
    pts = [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * k / n)), cy + r * math.sin(math.radians(a0 + (a1 - a0) * k / n)))
           for k in range(n + 1)]
    return [(p[0], p[1], q[0], q[1]) for p, q in zip(pts, pts[1:])]


def test_a_circle_and_a_door_swing_are_not_clouds():
    circle = _arc(500, 500, 30, 0, 360, 32)
    door = _arc(800, 500, 60, 0, 90, 8) + [(800, 500, 860, 500)]
    segs = circle + door
    flags = [1] * len(circle) + [1] * 8 + [0]
    drawing = [0] * len(circle) + [1] * 9
    assert rcl.find_clouds(segs, flags, drawing) == []


def test_a_cloud_drawn_one_arc_per_path_is_chained_and_found():
    segs, drawing = [], []
    k = 0
    for side in range(4):
        for i in range(8):
            # scallops along a 200 x 200 box, each one Bezier-ish half circle flattened to 8 chords, its own path
            if side == 0:
                x0, y0, x1, y1, nx, ny = 100 + 25 * i, 100, 125 + 25 * i, 100, 0, -1
            elif side == 1:
                x0, y0, x1, y1, nx, ny = 300, 100 + 25 * i, 300, 125 + 25 * i, 1, 0
            elif side == 2:
                x0, y0, x1, y1, nx, ny = 300 - 25 * i, 300, 275 - 25 * i, 300, 0, 1
            else:
                x0, y0, x1, y1, nx, ny = 100, 300 - 25 * i, 100, 275 - 25 * i, -1, 0
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            pts = []
            for j in range(9):
                t = math.pi * j / 8
                ux, uy = (x1 - x0) / 25, (y1 - y0) / 25
                pts.append((mx - ux * 12.5 * math.cos(t) + nx * 12.5 * math.sin(t), my - uy * 12.5 * math.cos(t) + ny * 12.5 * math.sin(t)))
            for p, q in zip(pts, pts[1:]):
                segs.append((p[0], p[1], q[0], q[1]))
                drawing.append(k)
            k += 1
    clouds = rcl.find_clouds(segs, [1] * len(segs), drawing)
    assert len(clouds) == 1 and len(clouds[0]["chords"]) == len(segs) and clouds[0]["cusps"] >= 28


def test_a_move_is_found_when_a_re_export_split_the_line():
    removed = [(100, 100, 100, 400)]
    added = [(190, 100, 190, 250), (190, 250, 190, 400)]
    m = rcl.detect_moves(removed, added)
    assert len(m) == 1 and abs(m[0]["dx"] - 90) < 0.01 and abs(m[0]["dy"]) < 0.01 and len(m[0]["added"]) == 2


def test_alignment_quality_says_misaligned_only_when_the_anchors_disagree():
    q = rcl.alignment_quality(base_len=1000, inc_len=1000, matched_len=100, residual=0.0, anchors=12, refine_ratio=None,
                              user_aligned=False, refined=False)
    assert q["warning"] == "redrawn"
    q = rcl.alignment_quality(base_len=1000, inc_len=1000, matched_len=100, residual=12.0, anchors=12, refine_ratio=None,
                              user_aligned=False, refined=False)
    assert q["warning"] == "misaligned" and q["confidence"] < 0.3
    q = rcl.alignment_quality(base_len=1000, inc_len=5000, matched_len=950, residual=None, anchors=0, refine_ratio=0.9,
                              user_aligned=False, refined=True)
    assert q["warning"] is None and q["confidence"] > 0.9


def test_words_for_lengths_and_directions():
    assert rcl.fmt_length(108, 1 / 18) == "6'-0\""
    assert rcl.fmt_length(108, None) == "0.75 in on the sheet"
    assert rcl.direction(10, 0) == "east" and rcl.direction(0, 10) == "south" and rcl.direction(-5, -5) == "northwest"


def test_a_schedule_row_inserted_is_one_change_not_every_row_below():
    def lines(rows, y0=100):
        out = []
        for i, r in enumerate(rows):
            for k, v in enumerate(r):
                out.append({"text": v, "x0": 100 + 150 * k, "y0": y0 + 40 * i, "x1": 100 + 150 * k + 10 * len(v), "y1": y0 + 40 * i + 18, "rot": 0})
        return out
    hdr = [["ROOM", "NAME", "FLOOR"]]
    base = hdr + [["101", "A", "VCT"], ["102", "B", "VCT"], ["103", "C", "VCT"]]
    inc = hdr + [["101", "A", "VCT"], ["101A", "D", "LVT"], ["102", "B", "CPT"], ["103", "C", "VCT"]]
    ch, ub, ui = rcl.diff_tables(rcl.find_tables(lines(base)), rcl.find_tables(lines(inc)))
    got = sorted((c["type"], c["key"], c.get("column"), c.get("before"), c.get("after")) for c in ch)
    assert got == [("cell", "102", "FLOOR", "VCT", "CPT"), ("row_added", "101A", None, None, "D LVT")], got
