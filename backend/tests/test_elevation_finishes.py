"""Interior elevations give a room's wall tile, its height and the paint above it (Office Building A261A, 2026-10-27).
Words are drawn in code: fictional room and codes."""
import elevation_finishes as EF


_N = iter(range(10**6))


def _w(x, y, text):
    # (x0, y0, x1, y1, text, block, line) as the page reader gives them: each label its own block
    return (x, y, x + 6 * len(text), y + 8, text, next(_N), 0)


def _view(x, room, wall, extra=()):
    return [_w(x + 10, 400, f"INTER. ELEV. - MEN {room} - ({wall})"), _w(x + 10, 412, '1/4" = 1\'-0"'),
            _w(x + 120, 300, "PAINT"), _w(x + 160, 300, "PTL-9"), _w(x + 120, 340, "PWT-9"), _w(x + 120, 330, "SCHULTER"),
            _w(x + 170, 332, "PTB-9"), _w(x + 120, 370, "PTB-9"), _w(x, 350, "4'"), _w(x, 358, "-"), _w(x, 366, '0"'), *extra]


LEGEND = {"PTL9": {"code": "PTL-9", "role": "paint"}, "PWT9": {"code": "PWT-9", "role": "wall_tile"},
          "PWT8": {"code": "PWT-8", "role": "wall_tile"}, "PTB9": {"code": "PTB-9", "role": "base"}}


def test_a_restroom_reads_tile_to_its_dimension_on_every_wall_paint_above_and_trim():
    words = []
    for i, wall in enumerate("NESW"):
        words += _view(i * 700, "B301", wall, extra=[_w(i * 700 + 200, 320, "PWT-8")] if wall == "S" else [])
    room = EF.by_room(EF.read(words, 2800, 1000, LEGEND))["B301"]
    assert room["walls"] == set("NESW")
    assert room["tile"]["PWT-9"] == {"height": 4.0, "walls": set("NESW")}
    assert room["tile"]["PWT-8"]["walls"] == {"S"}               # one wall only: never wrapped round the room
    assert room["paint"] == {"PTL-9"} and room["trim"] == {"PTB-9"}


def test_a_scale_note_is_never_a_tile_height():
    words = [w for w in _view(0, "B302", "N") if w[4] not in ("4'", "-", '0"')]
    assert EF.by_room(EF.read(words, 1200, 1000, LEGEND))["B302"]["tile"]["PWT-9"]["height"] is None


def _titled(x, room, wall, ref):
    """A view title with its number bubble just left of it (as A261A prints "A13" beside "... MEN A102 - (N)")."""
    return [_w(x - 40, 404, ref), *_view(x, room, wall)]


def test_each_view_finds_its_plan_side_from_the_plans_callout_never_north_up():
    """Fictional set drawn with north to the LEFT: the plan's callout round room B301 prints the elevation sheet number with
    view numbers on each side (Q18 above, Q13 left, Q9 right, Q4 below); the elevation sheet titles those views (E), (N),
    (S), (W). Every wall takes the side its callout gives, so the S view is the right side, not the bottom."""
    words = []
    for i, (wall, ref) in enumerate((("E", "Q18"), ("N", "Q13"), ("S", "Q9"), ("W", "Q4"))):
        words += _titled(i * 700 + 60, "B301", wall, ref)
    rooms = EF.by_room(EF.read(words, 2800, 1000, LEGEND))
    assert rooms["B301"]["refs"] == {"E": "Q18", "N": "Q13", "S": "Q9", "W": "Q4"}
    plan = [_w(300, 300, "A9.1"), _w(306, 270, "Q18"), _w(270, 300, "Q13"), _w(340, 300, "Q9"), _w(306, 330, "Q4")]
    calls = EF.plan_callouts(plan, {"A9.1"})
    assert calls == {"Q18": (0, -1), "Q13": (-1, 0), "Q9": (1, 0), "Q4": (0, 1)}
    sides = EF.wall_directions(rooms, calls)["B301"]
    assert sides == {"E": (0, -1), "N": (-1, 0), "S": (1, 0), "W": (0, 1)}


def test_a_room_whose_callout_does_not_read_takes_the_sets_convention_and_a_mixed_set_takes_none():
    rooms = {"B301": {"walls": set("NS"), "refs": {"N": "Q13", "S": "Q9"}},
             "B302": {"walls": set("NS"), "refs": {}}}
    sides = EF.wall_directions(rooms, {"Q13": (-1, 0), "Q9": (1, 0)})
    assert sides["B302"] == {"N": (-1, 0), "S": (1, 0)}            # the set draws N left everywhere it can be read
    rooms["B303"] = {"walls": {"N"}, "refs": {"N": "Q5"}}
    sides = EF.wall_directions(rooms, {"Q13": (-1, 0), "Q9": (1, 0), "Q5": (0, -1)})
    assert "N" not in sides.get("B302", {})                         # two conventions for N: no guess
