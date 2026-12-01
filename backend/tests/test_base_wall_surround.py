"""Base on every wall face the documents show (live 2026-11-06, restaurant A110 / A601 / A500: FTB-1 tile cove base came out
~15% short, 174 LF against the estimator's 204.34).

* A column's NEW WALL ASSEMBLY SURROUND (keynote 16) drawn as two-line walls with mitred corners: flat-ended bands left a
  wedge at every corner, the floor ran inside the surround and the base hugged the column. The corners are solid now
  (open_area.corner_joins, and a pen-pair band runs on with its outer face).
* SF1 / SF 2 are tagged storefront on the plan, but their type elevations stand the glass 1'-7" / 1'-8" above LEVEL 01:
  a knee wall runs under them and the base runs along it (storefront_sill; glazing keeps it as wall and puts back what
  the wall hug dropped). Glass that reaches the floor still carries no base.

Fictional geometry and words only.
"""
import math

import numpy as np
import pdf_fixtures as fitz
from shapely.geometry import Point, Polygon

import glazing
import open_area
import storefront_sill

W, H = 800, 600
FPP = 1 / 18
WALL = 0.96


def _wall(p, rect):
    p.draw_rect(rect, width=WALL, color=(0, 0, 0), fill=(1, 1, 1))


def _offset(poly_pts, d):
    return [tuple(c) for c in Polygon(poly_pts).buffer(-d, join_style=2).exterior.coords[:-1]]


def _surround_pdf(path):
    """A room with a free-standing column wrapped in a pentagon surround: two lines per face, 5 in apart, mitred."""
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    _wall(p, (100, 100, 700, 112))
    _wall(p, (100, 112, 112, 488))
    _wall(p, (688, 112, 700, 488))
    _wall(p, (100, 488, 700, 500))
    outer = [(360, 260), (420, 260), (420, 340), (360, 340), (320, 300)]
    inner = _offset(outer, 7.5)
    for ring in (outer, inner):
        for a, b in zip(ring, ring[1:] + ring[:1]):
            p.draw_line(a, b, width=WALL)
    p.draw_rect((395, 285, 412, 315), width=WALL, color=(0, 0, 0), fill=(0.5, 0.5, 0.5))     # the column inside
    p.insert_text((200, 400), "DINING", fontsize=8)
    doc.save(path)
    return outer


def test_the_floor_stops_at_a_mitred_wall_surround_not_at_the_column_inside(tmp_path):
    path = tmp_path / "plan.pdf"
    outer = _surround_pdf(path)
    open_area._sheet.cache_clear()
    r = open_area.trace(path, "plan.pdf", FPP, label="DINING")
    assert r["status"] == "ok", r
    poly = Polygon([(x * W, y * H) for x, y in r["verts_norm"]], [[(x * W, y * H) for x, y in h] for h in r["holes_norm"]])
    assert not poly.covers(Point(380, 300))                       # inside the surround, beside the column: not floor
    wrap = Polygon(outer).area * FPP * FPP
    assert r["holes_sf"] and max(r["holes_sf"]) >= 0.9 * wrap, (r["holes_sf"], wrap)


def test_corner_joins_close_a_mitre_and_never_a_doorway():
    fpp = FPP
    flat = ((40.0, 0.0), (100.0, 0.0), 3.0)
    slant = ((0.0, 40.0), (37.0, 3.5), 3.0)                         # its end a few points short of the flat band's
    joins = open_area.corner_joins([flat, slant], fpp)
    assert joins and all(j.area > 0 for j in joins)
    door = ((0.0, 0.0), (40.0, 0.0), 3.0), ((94.0, 0.0), (160.0, 0.0), 3.0)   # a 3 ft opening between two runs
    assert open_area.corner_joins(list(door), fpp) == []


def _elevation_words(tag, sill, x0):
    """The words of one storefront type elevation: its vertical dimension chain down to LEVEL 01, its title and SCALE."""
    out = [(x0 + 30, 1610, x0 + 50, 1625, "7'-7\""),                       # horizontal: wider than tall
           (x0, 1700, x0 + 13, 1719, "1'-6\""), (x0, 1820, x0 + 13, 1839, "5'-0\""),
           (x0, 1946, x0 + 13, 1965, sill),                                 # vertical: the sill, right above the datum
           (x0 + 150, 1974, x0 + 180, 1987, "LEVEL"), (x0 + 183, 1974, x0 + 195, 1987, "01")]
    words = tag.split()
    out += [(x0 + 10 + 24 * i, 2037, x0 + 30 + 24 * i, 2063, w) for i, w in enumerate(words)]
    out += [(x0 + 10, 2065, x0 + 44, 2078, "SCALE:"), (x0 + 50, 2065, x0 + 70, 2078, "1/2\"")]
    return out


def test_a_type_elevation_gives_the_storefront_sill():
    words = _elevation_words("SF 2", "1'-8\"", 1600) + _elevation_words("SF1", "1'-7\"", 1300) + \
        _elevation_words("SF3", "0'-0\"", 1900)
    got = storefront_sill.page_sills(words)
    assert got["SF2"] == round(20 / 12, 3) and got["SF1"] == round(19 / 12, 3) and got["SF3"] == 0.0
    assert storefront_sill.key("S.F. 2") == storefront_sill.key("SF-2") == "SF2" and storefront_sill.key("A601") == ""
    assert math.isclose(storefront_sill.feet("1'-8\""), 20 / 12)
    assert math.isclose(storefront_sill.feet("2'-0 1/2\""), 2 + 0.5 / 12)
    # a plan tag printed as two words is one tag
    assert [k for k, _b in storefront_sill.tags_in_words([(10, 10, 18, 18, "SF"), (20, 10, 24, 18, "2")])] == ["SF2"]


def _reader(tags_ft, raised_ft):
    r = glazing.Reader.__new__(glazing.Reader)
    r.fx = r.fy = 100.0
    r._sf_pts = np.asarray(tags_ft, dtype=float).reshape(-1, 2)
    r._sf_raised = np.asarray(raised_ft, dtype=float).reshape(-1, 2)
    return r


def test_glass_on_a_knee_wall_keeps_its_base_and_glass_to_the_floor_does_not():
    raised = _reader([(10.0, 10.0)], [(10.1, 10.0)])
    assert raised._raised_type_near((12.0, 10.0)) and not raised._storefront_tag_near((12.0, 10.0))
    floor = _reader([(10.0, 10.0)], [])
    assert not floor._raised_type_near((12.0, 10.0)) and floor._storefront_tag_near((12.0, 10.0))
    far = _reader([(10.0, 10.0)], [(10.0, 10.0)])
    assert not far._raised_type_near((40.0, 10.0))
