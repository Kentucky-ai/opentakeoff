"""wall_network — walls found by what they are CONNECTED to, not by pen weight.

Each test pins one of the three properties the corpus measurement produced
(see the module docstring): light ink joins the network when walls terminate
on it, a wall crossed straight through is not a wall, and a course sitting on
a regular-pitch lattice is hatch no matter what lands on it.
"""
import wall_boxes as W
import wall_network as N


# page 1000x800 pt at 0.1 ft/pt → 100 ft x 80 ft; norm units: x*100 ft, y*80 ft
FX, FY = 100.0, 80.0
HEAVY, LIGHT = 1.0, 0.48


def _payload(seg_list, widths, page_pt=(1000.0, 800.0), ft_per_pt=0.1):
    segs = []
    for (x0, y0, x1, y1) in seg_list:
        segs += [x0, y0, x1, y1]
    return {"segs": segs, "widths": widths, "flags": [0] * len(widths),
            "page_pt": list(page_pt), "ft_per_pt": ft_per_pt}


def _heavy_shell(breaks=(), side_breaks=()):
    """A 40x32-ft heavy shell: interior faces at x .2/.6, y .2/.6.

    ``breaks`` (x) and ``side_breaks`` (y) are where a shell run is DRAWN AS
    TWO PIECES meeting a partition. That break is how CAD says the partition is
    there, and it is the whole of the evidence the network reads: a run welded
    end to end has no endpoint to offer, and a wall it merely spans is one it
    is drawn OVER, not one it meets."""
    shell = []
    xs = [0.2] + sorted(breaks) + [0.6]
    ys = [0.2] + sorted(side_breaks) + [0.6]
    for y in (0.2, 0.6):
        for a, b in zip(xs, xs[1:]):
            shell.append((a, y, b, y))
    for x in (0.2, 0.6):
        for a, b in zip(ys, ys[1:]):
            shell.append((x, a, x, b))
    return shell


def _faces(segs, widths):
    V, H, fx, fy = N.collect_faces([_payload(segs, widths)])
    return N.chain_faces(V, fy, fx), N.chain_faces(H, fx, fy), fx, fy


def test_light_partition_landing_on_heavy_walls_joins_the_network():
    """The class the weight tier cannot reach: a partition drawn at hatch
    weight, dying into the heavy shell at both ends."""
    segs = _heavy_shell(breaks=(0.4,))
    widths = [HEAVY] * len(segs) + [LIGHT]
    segs = segs + [(0.4, 0.2, 0.4, 0.6)]
    nv, nh, _, _ = N.light_wall_faces([_payload(segs, widths)])
    assert [round(f.c, 3) for f in nv] == [0.4]
    assert nh == []


def test_a_line_walls_run_through_is_not_a_wall():
    """A course spanning the whole plate, with partitions crossing it, collects
    junctions from every one of them — and is still not a wall."""
    segs = _heavy_shell(breaks=(0.3, 0.5)) + [
        (0.3, 0.2, 0.3, 0.6), (0.5, 0.2, 0.5, 0.6),     # two heavy partitions, broken at neither
        (0.2, 0.4, 0.6, 0.4),                            # the light course they cross
    ]
    widths = [HEAVY] * (len(segs) - 1) + [LIGHT]
    nv, nh, _, _ = N.light_wall_faces([_payload(segs, widths)])
    assert nh == [], "a line two walls pass straight through must not be admitted"


def test_a_course_on_a_regular_lattice_stays_hatch():
    """Plank hatch: courses at one repeating pitch, every one of them touching
    the shell it runs up to. Junctions alone would admit the lot."""
    pitch = 0.5 / FY                                   # 0.5 ft courses
    segs = _heavy_shell()
    widths = [HEAVY] * len(segs)
    y = 0.2 + pitch
    while y < 0.6 - pitch / 2:
        segs.append((0.2, y, 0.6, y))
        widths.append(LIGHT)
        y += pitch
    nv, nh, _, _ = N.light_wall_faces([_payload(segs, widths)])
    assert nh == [], "hatch courses must not become wall lines"
    assert nv == []


def test_growth_reaches_a_partition_hung_off_a_partition():
    """Light off light off heavy. The heavy shell vouches for the partition in
    round one; only then can the partition vouch for the stub hung off it."""
    segs = _heavy_shell(breaks=(0.4,)) + [
        (0.4, 0.2, 0.4, 0.4), (0.4, 0.4, 0.4, 0.6),   # light partition, drawn in two
        (0.4, 0.4, 0.5, 0.4),                          # light stub off its break
    ]
    widths = [HEAVY] * (len(segs) - 3) + [LIGHT, LIGHT, LIGHT]
    one = N.light_wall_faces([_payload(segs, widths)], rounds=1)
    many = N.light_wall_faces([_payload(segs, widths)], rounds=4)
    assert [round(f.c, 3) for f in one[1]] == [], "round one cannot see the stub yet"
    assert [round(f.c, 3) for f in many[1]] == [0.4], "the stub is reached in round two"


def test_chaining_never_promotes_a_light_run_to_wall_weight():
    """A hairline course collinear with a short heavy stub keeps its own pen —
    the bug that put a wall line down the middle of every hatched room."""
    segs = [(0.2, 0.3, 0.25, 0.3), (0.25, 0.3, 0.6, 0.3)]
    widths = [HEAVY, LIGHT]
    _, ch, _, _ = _faces(segs, widths)
    assert sorted(round(f.w, 2) for f in ch) == [LIGHT, HEAVY]


def test_the_network_is_additive_a_heavy_plan_reads_the_same():
    """Everything the weight tier already got right, it keeps: on a plan drawn
    entirely in heavy ink the network contributes nothing."""
    walls = []
    t_x, t_y = 0.004, 0.005
    for x in (0.2, 0.2 - t_x, 0.4, 0.4 + t_x):
        walls.append((x, 0.2 - t_y, x, 0.4 + t_y))
    for y in (0.2, 0.2 - t_y, 0.4, 0.4 + t_y):
        walls.append((0.2 - t_x, y, 0.4 + t_x, y))
    tiles = [_payload(walls, [1.0] * len(walls))]
    on = W.trace_box(tiles, [0.3, 0.3], network=True)
    off = W.trace_box(tiles, [0.3, 0.3], network=False)
    assert on["verts_norm"] == off["verts_norm"]
    assert on["box_ft"] == [20.0, 16.0]


def test_a_seed_level_with_a_doorway_still_finds_the_wall():
    """Kilwins 102 TOILETROOM: the east wall stops at the jamb 0.17 ft below the
    seed's row, and the exact crossing test sent the box out through SALES."""
    t_y = 0.005
    walls = [(0.2, 0.2, 0.2, 0.4), (0.2, 0.2, 0.4, 0.2), (0.2, 0.4, 0.4, 0.4)]
    # east wall present only BELOW the seed row (a doorway above it)
    walls.append((0.4, 0.302, 0.4, 0.4 + t_y))
    res = W.trace_box([_payload(walls, [1.0] * len(walls))], [0.3, 0.3])
    assert res["status"] == "ok"
    assert abs(res["verts_norm"][1][0] - 0.4) < 1e-6, "the east wall bounds the seed"


def test_no_scale_and_no_vectors_answer_without_guessing():
    assert N.light_wall_faces([_payload([(0.2, 0.2, 0.2, 0.4)], [1.0], ft_per_pt=0.0)])[0] == []
    assert N.light_wall_faces([_payload([], [])])[0] == []
