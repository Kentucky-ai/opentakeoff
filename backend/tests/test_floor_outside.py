"""Floor stops at the inside face of the building's exterior walls (floor_outside.py).

Pinned here, each from a live sheet (2026-10-19, owner: "dont count grey band outside"):
- a long band of an outline no wider than a wall is the wall's body and goes; a doorway's short seal strip stays
  (Office A801: the lobby outline wrapped the exterior wall over the offices, 76 SF);
- an edge on the outside face of an exterior wall moves to the wall's inside face, the line most of the edge's samples
  cross, never a furniture or tag line only a few cross (Office A801 west storefront: 0.33 / 0.42 / 0.72 ft);
- a wedge of the outline hanging past that wall goes with it (Office A801 by the ITM);
- a wall with another wall standing past it is a partition with a room nobody has taken off yet, never the outside
  (Office AE-102: Print 200.17.2 against Management Analyst 200.18);
- an edge not parallel to the wall finds no inside face and is left (Set G A130's slanted north wall);
- a cut that would take more than a wall band is not made.
"""
import numpy as np
from shapely.geometry import Polygon

import floor_edges
import floor_outside as O


class FakeReader:
    """Every sample on or below y = `outside_y` reads 'outside' (nothing past the wall); the wall's inside face is at
    `face` ft into the room, crossed by every sample, plus a stray line at `stray` crossed by the first sample only."""

    def __init__(self, outside_y=10.55, face=0.6, stray=None, axis_only=True):
        self.outside_y, self.face, self.stray, self.axis_only = outside_y, face, stray, axis_only
        self._first = True

    def what(self, p, u):
        return "outside" if p[1] >= self.outside_y else "wall"

    def _parallel_offsets(self, p, u, n, lo, hi):
        if self.axis_only and abs(u[1]) > 1e-6:
            return []
        out = [-self.face]
        if self.stray is not None and self._first:
            out.append(-self.stray)
            self._first = False
        return sorted(out)


def _beyond(*segs):
    b = O.Beyond.__new__(O.Beyond)
    b.segs = np.array(segs, dtype=float).reshape(-1, 4)
    return b


def test_a_long_wall_thin_band_goes_and_a_doorway_strip_stays():
    room = Polygon([(0, 0), (20, 0), (20, 10), (0, 10)])
    band = Polygon([(20, 0), (40, 0), (40, 0.8), (20, 0.8)])               # the outline running on along a wall, 16 SF
    strip = Polygon([(8, 10), (11, 10), (11, 10.3), (8, 10.3)])            # a door's seal strip, 3 ft
    new, sf = O.drop_wall_bands(room.union(band).union(strip))
    assert round(sf, 1) == 16.0
    assert new.equals(room.union(strip)) or abs(new.area - room.union(strip).area) < 0.05


def test_an_edge_on_the_outside_face_goes_to_the_inside_face_never_a_stray_line():
    room = Polygon([(0, 0), (20, 0), (20, 10.6), (0, 10.6)])               # bottom edge on the outer face, wall 0.6 deep
    new, info = O.pull_in_polygon(FakeReader(face=0.6, stray=0.9), room, beyond=_beyond())
    assert info is not None and abs(new.area - 200.0) < 0.5
    assert abs(new.bounds[3] - 10.0) < 0.02


def test_a_wedge_hanging_past_the_exterior_wall_goes_with_it():
    room = Polygon([(0, 0), (20, 0), (20, 10.6), (16, 10.6), (14, 13), (12, 10.6), (0, 10.6)])
    strokes = floor_edges.Strokes([(10.6, 0.0, 20.0), (10.0, 0.0, 20.0)], [])
    new, info = O.pull_in_polygon(FakeReader(face=0.6), room, strokes=strokes, beyond=_beyond())
    assert info is not None and new.bounds[3] <= 10.01 and abs(new.area - 200.0) < 0.5


def test_a_wall_with_another_wall_past_it_is_a_partition_not_the_outside():
    room = Polygon([(0, 0), (20, 0), (20, 10.6), (0, 10.6)])
    across = _beyond((-5, 18.0, 25, 18.0))                                # the far wall of the room next door
    new, info = O.pull_in_polygon(FakeReader(face=0.6), room, beyond=across)
    assert info is None and new.equals(room)


def test_an_edge_not_parallel_to_the_wall_finds_no_inside_face_and_stays():
    room = Polygon([(0, 0), (20, 0), (20, 12), (0, 10.6)])                 # slanted bottom edge
    new, info = O.pull_in_polygon(FakeReader(outside_y=10.55, face=0.6), room, beyond=_beyond())
    assert info is None and new.equals(room)


def test_inside_face_is_the_deepest_line_most_samples_cross():
    assert O._inside_face([[0.33, 0.72], [0.33], [0.33, 0.42], [0.33]]) == 0.33
    assert O._inside_face([[0.6, 0.3], [0.6, 0.3], [0.6], [0.3]]) == 0.6
    assert O._inside_face([[0.2], [0.5], [0.8]]) is None


def test_a_cut_bigger_than_a_wall_band_is_not_made():
    room = Polygon([(0, 0), (20, 0), (20, 3), (0, 3)])                     # a 3 ft deep room whose whole depth would go
    new, info = O.pull_in_polygon(FakeReader(outside_y=2.95, face=2.5), room, beyond=_beyond())
    assert info is None and new.equals(room)
