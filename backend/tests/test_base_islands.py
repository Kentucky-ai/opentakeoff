"""Base on every wall face of a room, none on a finish split (live 2026-11-06, Coffee Shop A601: FTB-1 166 LF against the
estimator's 204). Pinned with hand-placed geometry, no plan PDF:

- a free-standing column enclosure inside the room gets its own closed run around the enclosure's face, not the
  column's poché; a pier attached to the room's wall, a fill bigger than a column, or nothing solid inside, get none;
  a floor hole drawn around the column is the outline used;
- a split between two floor finishes with only the floor's own linework on it (a hatch edge, tile grid lines, all on one
  side) reads open; a partition traced on its centreline still reads wall;
- a ring a hair inside a poché wall's face is not on the outside of the building;
- derive_base proposes the island runs beside the room's runs, carrying none of its stated openings.
"""
import json
import math

import numpy as np
import pytest
import shapely
from fastapi.testclient import TestClient
from shapely.geometry import Polygon, box
from shapely.prepared import prep

import base_islands
import config
import glazing
import main
import store

ROOM = [(0, 0), (30, 0), (30, 20), (0, 20)]
COLUMN = box(14.5, 9.0, 15.1, 11.4)                       # Coffee Shops PT-3 column poché, 0.64 x 2.36 ft


def _enclosure(x0=13.0, y0=8.6, x1=15.4, y1=11.8, t=0.3):
    """Furring drawn as four thin (white) fill bands round the column: what A601 draws."""
    return [box(x0, y0, x1, y0 + t), box(x0, y1 - t, x1, y1), box(x0, y0, x0 + t, y1), box(x1 - t, y0, x1, y1)]


def _figs(dark, shells, poche=None):
    poche = list(dark) if poche is None else poche
    return {"dark": dark, "dark_tree": shapely.STRtree(dark) if dark else None,
            "poche": poche, "poche_tree": shapely.STRtree(poche) if poche else None,
            "shells": shells, "shell_tree": shapely.STRtree(shells) if shells else None}


def _lf(ring):
    return sum(math.dist(ring[i], ring[i + 1]) for i in range(len(ring) - 1))


def test_a_free_standing_column_enclosure_gets_a_closed_run_round_its_face():
    rings = base_islands.islands(_figs([COLUMN], _enclosure() + [COLUMN]), ROOM)
    assert len(rings) == 1
    assert rings[0][0] == rings[0][-1]                               # closed
    assert _lf(rings[0]) == pytest.approx(2 * (2.4 + 3.2), abs=0.1)  # the furring's face, not the column's 6 LF


def test_an_attached_pier_a_room_sized_fill_and_an_empty_room_get_none():
    at_wall = box(29.6, 9.0, 30.0, 11.0)                            # poché touching the room's outline: the ring has it
    assert base_islands.islands(_figs([at_wall], [at_wall]), ROOM) == []
    big = box(5, 5, 12, 12)                                         # 49 SF of poché: not a column
    assert base_islands.islands(_figs([big], [big]), ROOM) == []
    assert base_islands.islands(_figs([], []), ROOM) == []
    # the enclosure reaching the wall makes it an attached pier too
    reach = _enclosure(x0=13.0, y0=8.7, x1=29.8)                     # its bottom band touching the column
    assert base_islands.islands(_figs([COLUMN], reach + [COLUMN]), ROOM) == []


def test_a_floor_hole_round_the_column_is_the_outline_used():
    hole = [(14, 8.5), (15.6, 8.5), (15.6, 12), (14, 12)]
    rings = base_islands.islands(_figs([COLUMN], [COLUMN]), ROOM, [hole])
    assert len(rings) == 1 and _lf(rings[0]) == pytest.approx(2 * (1.6 + 3.5), abs=0.05)


def test_poche_at_reads_every_solid_fill():
    figs = _figs([], [], poche=[box(0, 20, 30, 21.2)])               # a 1.2 ft exterior wall the text test would drop
    assert base_islands.poche_at(figs, 10, 20.3) and not base_islands.poche_at(figs, 10, 19.7)
    assert not base_islands.poche_at(None, 0, 0) and not base_islands.poche_at({}, 0, 0)


# ── the glazing reader: a split is not a wall, a poché wall is not the outside ───────────────────────────────────

def _reader(lines, room=((0, 0), (20, 0), (20, 10), (0, 10)), wall_w=0.24):
    r = glazing.Reader.__new__(glazing.Reader)
    r._sf_pts = np.zeros((0, 2))
    r.fx = r.fy = 1.0
    segs = np.array([w[:4] for w in lines], dtype=float)
    r.segs, r.widths, r.flags = segs, np.array([w[4] for w in lines]), np.array([w[5] for w in lines], dtype=int)
    d = segs[:, 2:] - segs[:, :2]
    r.len = np.hypot(d[:, 0], d[:, 1])
    r.dir = d / r.len[:, None]
    r.wall_w, r.room = wall_w, Polygon(room)
    r.white = np.zeros(len(lines), dtype=bool)
    r._figs = {}
    return r


def _east(offsets, width=0.24, flags=0):
    return [(20 + o, -5, 20 + o, 15, width, flags) for o in offsets]


def test_a_finish_split_with_only_floor_linework_on_it_reads_open():
    service = prep(Polygon([(20, 0), (40, 0), (40, 10), (20, 10)]))   # the other finish's floor right at the edge
    # A601's dining/service split: hatch edge at 0.07 ft, tile grid lines at 0.15, 0.30, 0.44 ft, all hairlines
    split = _reader(_east([0.069, 0.151, 0.303, 0.44]))
    split.neighbours = [service]
    assert split.what((20, 5), (0, 1)) == "open"
    # a partition traced on its centreline, faces astride the edge: base on both sides
    partition = _reader(_east([-0.17, 0.17]))
    partition.neighbours = [service]
    assert partition.what((20, 5), (0, 1)) == "wall"
    # a poché wall right behind the edge, with the next floor beyond: a wall
    filled = _reader(_east([0.069, 0.151]))
    filled.neighbours = [service]
    filled._figs = _figs([], [], poche=[box(20.05, -5, 20.5, 15)])
    assert filled.what((20, 5), (0, 1)) == "wall"


def test_a_ring_a_hair_inside_a_poche_wall_is_not_outside_the_building():
    # A601's south wall: the ring 1.5" in from the face, the 1.2 ft poché beyond the probe, tile grid inside the room
    lines = _east([0.126], width=0.36) + _east([0.126], width=0.0, flags=glazing.SEG_FILLONLY) + _east([-0.4, -0.9])
    bare = _reader(lines)
    assert bare.what((20, 5), (0, 1)) == "outside"                    # what the reader said before it saw the poché
    walled = _reader(lines)
    walled._figs = _figs([], [], poche=[box(20.126, -5, 21.35, 15)])
    assert walled.what((20, 5), (0, 1)) == "wall"


# ── derive_base proposes the islands ──────────────────────────────────────────────────────────────────────────

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    import pdf_fixtures
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1" / "source").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Island Cafe"}))
    doc = pdf_fixtures.open()          # the suite's PDF writer, not PyMuPDF (test_pdf_engine_confinement)
    doc.new_page(width=200, height=100)
    doc.save(tmp_path / "p1" / "source" / "plan.pdf")
    doc.close()
    ring = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]]           # 0.05 upp: 0.1 ft/pt, page 20 x 10 ft; room 8 x 4 ft
    ann = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "rev": 1,
           "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.05}],
           "conditions": [{"id": "cf", "finish_tag": "FT-1"}, {"id": "cb", "finish_tag": "FTB-1", "flooring_type": "base"}],
           "shapes": [{"id": "dining", "sheet_id": "plan.pdf", "condition_id": "cf", "measure_role": "floor_area",
                       "verts_norm": ring, "origin": {"reviewed": True}, "computed": {"perimeter_lf": 24.0}}]}
    (tmp_path / "p1" / "takeoff_canvas").mkdir()
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(ann))
    col = box(5.7, 2.7, 6.3, 3.3)                                   # feet; the room spans 2..10 x 1..5 ft
    monkeypatch.setattr(base_islands, "sheet_figures",
                        lambda *a, **k: _figs([col], _enclosure(5.5, 2.5, 6.5, 3.5, 0.2) + [col]))
    return tmp_path


def test_derive_base_proposes_the_column_run_beside_the_rooms(ws):
    c = TestClient(main.app)
    c.cookies.clear()
    body = {"source_condition": "cf", "condition": "cb", "glazing": False,
            "openings": [{"shape_id": "dining", "lf": 3.0}]}
    measured = c.post("/api/projects/p1/canvas/derive-base", json=body, headers=HDR).json()["rooms"][0]
    assert measured["island_lf"] == pytest.approx(4.0, abs=0.05)     # the 1 x 1 ft enclosure
    assert measured["net_lf"] == pytest.approx(24.0 - 3.0 + 4.0, abs=0.05)
    made = c.post("/api/projects/p1/canvas/derive-base", json={**body, "propose": True}, headers=HDR).json()
    runs = [s for s in main._read_annotations("p1")["shapes"] if s["id"] in made["shape_ids"]]
    assert len(runs) == 2
    island = next(r for r in runs if r["origin"]["derived"].get("island"))
    ring = next(r for r in runs if not r["origin"]["derived"].get("island"))
    assert island["origin"]["derived"]["openings_lf"] == 0.0           # the door is the room's, not the column's
    assert ring["origin"]["derived"]["openings_lf"] == 3.0
    assert island["verts_norm"][0] == island["verts_norm"][-1]
