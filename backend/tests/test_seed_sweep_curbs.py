"""Seed sweep on a roof plan's curbs (pass 2, specialties lane; USDA AE121 pattern, synthetic geometry only).

A marquee on one rooftop-unit curb found only itself, though the roof has three: the curbs are green equipment in a
black outline box (two pens), the CAD draws some hairlines as thin filled polygons, a double ring round the fan reads as
"solid", and one curb is drawn 1.15x the others (a bigger unit). Each of those is pinned here.
"""
import math

import numpy as np
import pytest

import electrical_symbols as es
import seed_sweep as ss

W, H = 1500.0, 1000.0          # page points; canvas px are 2x
GREEN, BLACK = 150, 0


def _circle(cx, cy, r, n=28):
    pts = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]
    return [[*pts[i], *pts[i + 1]] for i in range(n)]


def _box(x0, y0, x1, y1):
    return [[x0, y0, x1, y0], [x1, y0, x1, y1], [x1, y1, x0, y1], [x0, y1, x0, y0]]


def _curb(cx, cy, k=1.0, pens=(GREEN, BLACK)):
    """One curb: an outline box (pens[1]), a pad box with a stub on top, a fan with a double ring (pens[0])."""
    s = 60 * k
    outline = _box(cx - 1.17 * s / 2, cy - 1.17 * s / 2, cx + 1.17 * s / 2, cy + 1.17 * s / 2)
    inner = (_box(cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2) + _box(cx - s / 3, cy - s * 0.55, cx + s / 3, cy - s / 2)
             + _circle(cx, cy, 0.30 * s) + _circle(cx, cy, 0.37 * s) + _circle(cx, cy, 0.20 * s))
    return [(g, pens[0]) for g in inner] + [(b, pens[1]) for b in outline]


def _hairline_fill(x0, y0, x1):
    """A line the CAD drew as a polygon 0.5 px thick."""
    ring = np.array([[x0, y0], [x1, y0], [x1, y0 + 0.5], [x0, y0 + 0.5], [x0, y0], [x1, y0], [x0, y0]], dtype=np.float32)
    return ([ring], GREEN)


@pytest.fixture
def sheet(monkeypatch, tmp_path):
    centres = [(300, 400, 1.0), (700, 400, 1.0), (1100, 400, 1.15)]
    rows = []
    for cx, cy, k in centres:
        rows += _curb(cx * 2, cy * 2, k * 2)
    segs = np.array([r[0] for r in rows], dtype=np.float32)
    lum = np.array([r[1] for r in rows], dtype=np.uint8)
    # a roof panel rib running through all three, and the hairline-as-polygon on the first curb's black box
    ribs = [[x, 0, x, 2000] for x in range(40, 3000, 70)]
    segs = np.concatenate([segs, np.array(ribs, dtype=np.float32)])
    lum = np.concatenate([lum, np.full(len(ribs), BLACK, dtype=np.uint8)])
    fills = [_hairline_fill(300 * 2 - 40, 400 * 2 + 50, 300 * 2 + 40)]
    ink = {"segs": segs, "lum": lum, "page_pt": (W, H), "flags": np.zeros(len(segs), dtype=np.uint8), "fills": fills}
    import electrical_cache  # noqa: F401  (the sweep reads the sheet through es.sheet_ink)
    monkeypatch.setattr(es, "sheet_ink", lambda *_a, **_k: dict(ink, ext=None))
    monkeypatch.setattr(es, "sheet_words", lambda *_a, **_k: [])
    monkeypatch.setattr(ss, "_lines", lambda *_a, **_k: [])
    return centres


def _rect(cx, cy):
    return [(cx - 45) / W, (cy - 45) / H, (cx + 45) / W, (cy + 45) / H]


def _at(m):
    return (round(m["at_norm"][0] * W), round(m["at_norm"][1] * H))


def test_a_two_pen_curb_is_swept_as_all_its_ink(sheet, tmp_path):
    t = ss.seed_template(tmp_path, "x.pdf#1", {"rect": _rect(300, 400)})
    assert t["pen"] is None, "a symbol in a green pen and a black pen is read through every pen, not the median's"
    assert not t["why"]


def test_marquee_on_one_curb_counts_the_other_two_including_the_bigger_one(sheet, tmp_path):
    r = ss.sweep(tmp_path, "x.pdf#1", {"rect": _rect(300, 400)}, [])
    row = r["sheets"][0]
    found = sorted(_at(m) for m in row["matches"])
    assert [abs(a - b) < 6 for (a, _), b in zip(found, (700, 1100))] == [True, True], (found, row["withheld"])
    big = [m for m in row["matches"] if _at(m)[0] > 1000][0]
    assert big["scale"] == 1.15 or abs(big["scale"] - 1.15) <= 0.05
    assert row["withheld"] == []


def test_a_hairline_drawn_as_a_filled_polygon_is_not_a_fill_to_demand(sheet, tmp_path):
    # the marquee around the first curb takes in the hairline polygon: it must not become a "solid fill" requirement
    t = ss.seed_template(tmp_path, "x.pdf#1", {"rect": _rect(300, 400)})
    assert t["fills"] == []


def test_a_plain_circle_seed_is_not_swept_at_other_sizes(monkeypatch, tmp_path):
    ring = _circle(600, 400, 20)
    other = _circle(1200, 400, 23)     # 1.15x: another bubble on the sheet
    segs = np.array(ring + other, dtype=np.float32)
    ink = {"segs": segs, "lum": None, "page_pt": (W, H), "flags": np.zeros(len(segs), dtype=np.uint8), "fills": []}
    monkeypatch.setattr(es, "sheet_ink", lambda *_a, **_k: dict(ink, ext=None))
    monkeypatch.setattr(es, "sheet_words", lambda *_a, **_k: [])
    monkeypatch.setattr(ss, "_lines", lambda *_a, **_k: [])
    rect = [(300 - 12) / W, (200 - 12) / H, (300 + 12) / W, (200 + 12) / H]
    t = ss.seed_template(tmp_path, "x.pdf#1", {"rect": rect})
    assert t["segments"] >= 20          # the seed is the ring, found
    r = ss.sweep(tmp_path, "x.pdf#1", {"rect": rect}, [])
    assert r["totals"]["matches"] == 0


def test_server_and_browser_find_the_same_curbs_on_a_two_size_sheet(monkeypatch, tmp_path):
    """Parity with scripts/test_canvassweep.mjs ("size variants"): the SAME geometry (one pen, three curbs at canvas
    px (600,800) (1400,800) (2200,800), the third at 1.15x) and the same answer: a marquee on the first finds the others,
    the big one at ratio 1.15; sizes "off" finds neither."""
    centres = [(300, 400, 1.0), (700, 400, 1.0), (1100, 400, 1.15)]
    rows = []
    for cx, cy, k in centres:
        rows += _curb(cx * 2, cy * 2, k * 2, pens=(GREEN, GREEN))
    segs = np.array([r[0] for r in rows], dtype=np.float32)
    lum = np.array([r[1] for r in rows], dtype=np.uint8)
    ink = {"segs": segs, "lum": lum, "page_pt": (W, H), "flags": np.zeros(len(segs), dtype=np.uint8), "fills": []}
    monkeypatch.setattr(es, "sheet_ink", lambda *_a, **_k: dict(ink, ext=None))
    monkeypatch.setattr(es, "sheet_words", lambda *_a, **_k: [])
    monkeypatch.setattr(ss, "_lines", lambda *_a, **_k: [])
    rect = [(300 - 45) / W, (400 - 55) / H, (300 + 45) / W, (400 + 45) / H]
    got = sorted(round(m["at_norm"][0] * W * 2) for m in ss.sweep(tmp_path, "x.pdf#1", {"rect": rect}, [])["sheets"][0]["matches"])
    assert got == [1400, 2200] or all(abs(a - b) <= 6 for a, b in zip(got, [1400, 2200])) and len(got) == 2, got
    off = ss.sweep(tmp_path, "x.pdf#1", {"rect": rect, "sizes": "off"}, [])["sheets"][0]["matches"]
    assert not any(m.get("scale") for m in off)
