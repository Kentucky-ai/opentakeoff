"""Sizes followed along a drain the way a drafter writes them (field test 2026-12-04, an underground waste plan): the
building drain tagged 4" at both ends, a 3" branch and a 1-1/2" branch tagged by leader arrows off the pipe. The
3" branch's size ran out along the 4" main past its wye, and the 1-1/2" branch took the main's 4"."""
import linear_networks as ln

# main along y=0 from x=0 to x=400 in four pieces, a 3" branch leaving at x=300 at 45 deg, a 1.5" branch at x=100
NODES = [(0, 0), (100, 0), (200, 0), (300, 0), (400, 0), (340, -40), (380, -80), (100, -60)]
EDGES = [(0, 1, 100, ("seg", 0)), (1, 2, 100, ("seg", 1)), (2, 3, 100, ("seg", 2)), (3, 4, 100, ("seg", 3)),
         (3, 5, 56.6, ("seg", 4)), (5, 6, 56.6, ("seg", 5)), (1, 7, 60, ("seg", 6))]


def _tag(word, nps, at, seg=None, leader=False, system="W"):
    return {"word": word, "size": {"kind": "pipe", "nps_in": nps}, "system": system, "at": at, "seg": seg,
            "leader": leader, "in_run": False}


def _sizes(tags):
    got = ln._followed_tags({"nodes": NODES, "edges": EDGES}, tags)
    return {k: got[k]["size"]["nps_in"] if k in got else None for k in range(len(EDGES))}


def test_a_branch_tag_stays_on_its_branch_and_the_main_keeps_its_own_size():
    tags = [_tag('4" W', 4.0, (50, 2)),                                   # in the main's line at its west end
            _tag('3" W', 3.0, (300, -70), seg=5, leader=True),             # leader arrow on the branch
            _tag('1 1/2" W', 1.5, (60, -40), seg=6, leader=True)]          # leader arrow on the small branch
    s = _sizes(tags)
    assert [s[k] for k in range(4)] == [4.0, 4.0, 4.0, 4.0], s           # the main past both branches stays 4"
    assert s[4] == s[5] == 3.0 and s[6] == 1.5, s


def test_a_leader_tag_off_the_pipe_seeds_the_pipe_it_points_at():
    # read by text position alone the 1-1/2" tag is 40 pt off its branch and seeded nothing: the branch took 4"
    s = _sizes([_tag('4" W', 4.0, (50, 2)), _tag('1 1/2" W', 1.5, (60, -40), seg=6, leader=True)])
    assert s[6] == 1.5, s


def test_a_bare_size_with_a_leader_does_not_seed_by_its_arrow():
    # P2.0: '3"' written by a floor drain whose 'leader' lands on the 4" main is the drain's connection, not the main's
    s = _sizes([_tag('4" W', 4.0, (50, 2)), _tag('3"', 3.0, (250, 30), seg=2, leader=True, system=None)])
    assert s[2] == 4.0, s


def test_an_untagged_drop_takes_the_size_of_the_pipe_it_leaves():
    s = _sizes([_tag('4" W', 4.0, (50, 2))])
    assert s[6] == 4.0 and s[4] == 4.0, s
