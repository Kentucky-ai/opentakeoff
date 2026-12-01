"""Riser diagrams (riser_diagrams.py): the vertical pipe a plumbing riser diagram draws, by system and size. Fictional
set: a legend page (cold water long-short, hot water long-short-short) and a water riser diagram with a CW and an HW
riser side by side across the second floor line, each sized by a tag whose leader ends on a filled tick - the 2" tag
set right of the HW riser, its leader running past it to the CW riser - a branch's tag, and a note's leader drawn
down across the first floor line."""
import pdf_fixtures as fitz

import linear_networks as ln
import riser_diagrams as rd
from test_agent_shapes import HDR, ws  # noqa: F401 — ws is a fixture

LONG_SHORT = (30.0, 5.0, 6.0, 5.0)
LONG_SHORT_SHORT = (30.0, 5.0, 6.0, 5.0, 6.0, 5.0)


def _broken(p, a, b, pattern):
    """a line drawn as separate dashes in ``pattern`` (dash, gap, dash, gap ...), vertical or horizontal"""
    (x0, y0), (x1, y1) = a, b
    horiz = y0 == y1
    L = abs(x1 - x0) if horiz else abs(y1 - y0)
    t, k = 0.0, 0
    while t < L:
        step = pattern[k % len(pattern)]
        if k % 2 == 0:
            lo, hi = t, min(L, t + step)
            if horiz:
                p.draw_line((x0 + lo, y0), (x0 + hi, y0), width=0.24)
            else:
                p.draw_line((x0, y0 + lo), (x0, y0 + hi), width=0.24)
        t += step
        k += 1


def _tick(p, x, y):
    p.draw_rect(fitz.Rect(x - 2.5, y - 2.5, x + 2.5, y + 2.5), color=(0, 0, 0), fill=(0, 0, 0), width=0)


def _set(path):
    doc = fitz.open()
    leg = doc.new_page(width=1200, height=800)
    _broken(leg, (600, 300), (720, 300), LONG_SHORT)
    leg.insert_text((730, 303), "COLD WATER PIPING", fontsize=8)
    _broken(leg, (600, 330), (720, 330), LONG_SHORT_SHORT)
    leg.insert_text((730, 333), "HOT WATER PIPING", fontsize=8)
    p = doc.new_page(width=1200, height=800)
    for y, name in ((200, "ROOF"), (400, "SECOND FLOOR"), (600, "FIRST FLOOR")):
        p.draw_line((100, y), (900, y), width=0.24)
        p.insert_text((110, y - 4), name, fontsize=8)
    p.insert_text((120, 690), "WATER RISER DIAGRAM", fontsize=14)
    _broken(p, (500, 250), (500, 560), LONG_SHORT)                  # CW riser
    _broken(p, (510, 250), (510, 560), LONG_SHORT_SHORT)            # HW riser
    p.draw_line((510, 300), (528, 300), width=0.24)                 # 1" tag on the HW riser
    _tick(p, 510, 300)
    p.insert_text((530, 303), '1"', fontsize=7)
    p.draw_line((500, 450), (528, 450), width=0.24)                 # 2" tag right of HW, its leader to the CW riser
    _tick(p, 500, 450)
    p.insert_text((530, 453), '2"', fontsize=7)
    p.draw_line((510, 350), (600, 350), width=0.24)                 # a branch off the HW riser...
    p.draw_line((590, 340), (590, 350), width=0.24)                 # ...its 3/4" tag's leader ends on the branch
    _tick(p, 590, 350)
    p.insert_text((585, 336), '3/4"', fontsize=7)
    p.insert_text((300, 520), "WATER SERVICE BELOW GRADE", fontsize=7)
    p.draw_line((305, 523), (305, 640), width=0.24)                 # the note's leader across the first floor line
    doc.save(path)


def _read(path, heights=None):
    lt = rd.legend_linetypes(ln.read_page(path, 0))
    return lt, rd.read(ln.read_page(path, 1), heights, lt, rd.page_ticks(path, 1))


def test_the_legend_names_each_linetype(tmp_path):
    _set(tmp_path / "set.pdf")
    lt, _ = _read(tmp_path / "set.pdf")
    assert lt == {"long+1": "CW", "long+2": "HW"}


def test_risers_are_read_by_system_and_size_in_storeys(tmp_path):
    _set(tmp_path / "set.pdf")
    _, (d,) = _read(tmp_path / "set.pdf")
    assert d["title"] == "WATER RISER DIAGRAM" and [lv["key"] for lv in d["levels"]] == ["ROOF", "L2", "L1"]
    by_x = {round(r["x"]): r["pieces"] for r in d["risers"]}
    assert set(by_x) == {500, 510}                                  # the note's leader is no riser
    (cw,), (hw,) = by_x[500], by_x[510]
    assert (cw["system"], cw["size"]) == ("CW", "pipe:2")             # the 2" tag's leader passes the HW riser
    assert (hw["system"], hw["size"]) == ("HW", "pipe:1")             # the branch's 3/4" sizes no riser
    assert abs(cw["storeys"]["L2"] - 0.75) < 0.03 and abs(cw["storeys"]["L1"] - 0.8) < 0.03
    assert cw["lf"] is None and cw["lf_basis"] == "no heights: storeys only"


def test_feet_come_from_the_sets_levels(tmp_path):
    _set(tmp_path / "set.pdf")
    heights = rd.floor_heights({"levels": [{"level": "L1", "elevation_ft": 0.0}, {"level": "L2", "elevation_ft": 12.0},
                                           {"level": "ROOF", "elevation_ft": 22.0}], "floor_to_floor_ft": 12.0})
    assert heights["L1"] == 12.0 and heights["L2"] == 10.0
    _, (d,) = _read(tmp_path / "set.pdf", heights)
    cw = next(r for r in d["risers"] if round(r["x"]) == 500)["pieces"][0]
    assert abs(cw["lf"] - (0.8 * 12 + 0.75 * 10)) < 0.4 and cw["lf_basis"] == "the set's level elevations"
    assert abs(d["totals"]["CW pipe:2"]["lf"] - cw["lf"]) < 1e-6


def test_the_route_reads_the_sheet(ws):
    client, root = ws
    (root / "p1" / "source").mkdir()
    _set(root / "p1" / "source" / "set.pdf")
    out = client.get("/api/projects/p1/canvas/riser-diagram", params={"sheet": "set.pdf#2"}, headers=HDR).json()
    assert set(out["totals"]) == {"CW pipe:2", "HW pipe:1"} and "storeys" in out["note"]
    none = client.get("/api/projects/p1/canvas/riser-diagram", params={"sheet": "set.pdf#1"}, headers=HDR).json()
    assert none["status"] == "no_riser_diagram"
