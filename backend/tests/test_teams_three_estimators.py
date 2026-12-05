"""Owner, admin and member on one project through the relay stand-in: a seeded storm of everything a real week throws at it.

Rounds of concurrent takeoff (same and different sheets), simultaneous edits to one condition (same and different fields), estimate
edits, big batches, a person offline, the relay dropping everyone, the sign-in token expiring mid-session (relay answers
"unauthorized" -> refresh), a member's seat removed and given back. At the end every copy holds the identical documents, every shape
and line that was added and never deleted is present exactly once, and the estimate total agrees to the cent."""
import random
from decimal import Decimal

import pytest

pytest.importorskip("websockets")

import teams_sync as T
from test_teams_live_relay import Person, converged, relay, report, stop, until  # noqa: F401 (relay is the fixture)


@pytest.fixture(autouse=True)
def _terms_accepted(monkeypatch):
    # A Teams key is the signed-in Kentucky AI account's token, and each teammate here has accepted the Terms (their own
    # workspace folders hold no Terms record). The upload gate itself (ka_terms.require_accepted) is tested in
    # test_terms_gate.py, the Teams relay included.
    import ka_terms
    monkeypatch.setattr(ka_terms, "needs_acceptance", lambda: False)


CENTS = Decimal("0.01")


def total(doc):
    return sum((Decimal(str(l["qty"])) * Decimal(str(l["unit_cost"]))).quantize(CENTS) for l in doc["estimate_lines"])


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(T.Link, "REFUSED_WAIT", 0.5)


def with_refreshing_tokens(person, relay):
    """The app signs in again when the relay says "unauthorized": the person's token is whatever ``cur`` holds."""
    cur = {"t": person.key, "n": 0}

    def refresh():
        cur["n"] += 1
        cur["t"] = f"{person.key}-r{cur['n']}"
        relay.tokens.add(cur["t"])
        return cur["t"]
    person.link.stop()
    person.link = T.Link(person.p, lambda: cur["t"], f"{person.who}@example.test", person.who, url=relay.url, refresh_key=refresh)
    person.cur = cur
    return person


@pytest.mark.parametrize("seed", list(range(1, 9)))
def test_owner_admin_member_storm_converges_with_nothing_lost_or_doubled(tmp_path, relay, seed):
    rng = random.Random(seed)
    people = [Person(tmp_path, w, relay) for w in ("owner", "admin", "member")]
    for p in people:
        with_refreshing_tokens(p, relay)
        p.link.start()
    assert until(lambda: all(p.p.status == "live" for p in people), 20)
    added_shapes: set[str] = set()
    removed_shapes: set[str] = set()
    added_lines: dict[str, tuple[int, str]] = {}
    n = {"i": 0}

    def nid(prefix):
        n["i"] += 1
        return f"{prefix}{n['i']}"

    try:
        for rnd in range(40):
            who = rng.choice(people)
            act = rng.choice(["shape", "shape", "bigshape", "cond_same", "cond_diff", "line", "line_edit", "del_shape", "chaos"])
            if act == "shape":
                sid = nid("sh")
                sheet = rng.choice(["A-101", "A-102"])
                who.save("annotations", lambda d, sid=sid, sheet=sheet: d["shapes"].append({"id": sid, "condition_id": "c1", "sheet_id": sheet, "points": [[1, 2], [3, 4]]}))
                added_shapes.add(sid)
            elif act == "bigshape":
                ids = [nid("big") for _ in range(120)]
                who.save("annotations", lambda d, ids=ids: d["shapes"].extend({"id": i, "condition_id": "c2", "points": [[k, 0], [k, 1]]} for k, i in enumerate(ids)))
                added_shapes.update(ids)
            elif act == "cond_same":      # all three change the same field of one condition: any one value wins everywhere
                for p in people:
                    p.save("annotations", lambda d, p=p: d["conditions"][0].__setitem__("name", f"Carpet by {p.who} {rnd}"))
            elif act == "cond_diff":      # different fields of one condition: both survive
                a, b = rng.sample(people, 2)
                a.save("annotations", lambda d, rnd=rnd: d["conditions"][1].__setitem__("uom", f"U{rnd}"))
                b.save("annotations", lambda d, rnd=rnd: d["conditions"][1].__setitem__("color", f"#{rnd:06x}"))
            elif act == "line":
                lid = nid("ln")
                qty, cost = rng.randint(1, 500), round(rng.uniform(0.01, 99.99), 2)
                who.save("model", lambda d, lid=lid, qty=qty, cost=cost: d["estimate_lines"].append({"id": lid, "item": lid, "qty": qty, "unit_cost": cost}))
                added_lines[lid] = (qty, cost)
            elif act == "line_edit":
                who.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", rng.randint(1, 999)))
            elif act == "del_shape":
                with who.mu:
                    mine = [s["id"] for s in who.docs["annotations"]["shapes"] if s["id"] in added_shapes - removed_shapes]
                if mine:
                    sid = rng.choice(mine)
                    who.save("annotations", lambda d, sid=sid: d.__setitem__("shapes", [s for s in d["shapes"] if s["id"] != sid]))
                    removed_shapes.add(sid)
            elif act == "chaos":
                kind = rng.choice(["drop", "expire", "offline", "seat"])
                victim = rng.choice(people)
                if kind == "drop":
                    relay.drop_connections()
                elif kind == "expire":        # the token dies mid-session; the relay answers "unauthorized" on the next connect
                    relay.tokens.discard(victim.cur["t"])
                    relay.drop_connections(f"{victim.who}@example.test")
                elif kind == "offline":
                    relay.tokens.discard(victim.cur["t"])
                    relay.drop_connections(f"{victim.who}@example.test")
                    relay.tokens.add(victim.cur["t"])
                else:
                    relay.seats = {f"{p.who}@example.test" for p in people if p is not victim}
                    relay.drop_connections(f"{victim.who}@example.test")
                    until(lambda: victim.p.status == "seats_full", 5)
                    relay.seats = None
        relay.seats = None
        ok = until(lambda: converged(people) and all(p.p.status == "live" for p in people), 90)
        assert ok, report(people, relay)
        want = added_shapes - removed_shapes
        for p in people:
            ids = [s["id"] for s in p.docs["annotations"]["shapes"]]
            assert len(ids) == len(set(ids)), "a shape was doubled"
            assert {i for i in ids if i != "s1"} == want, f"{p.who}: lost {want - set(ids)} extra {set(ids) - want - {'s1'}}"
            lines = {l["id"]: l for l in p.docs["model"]["estimate_lines"]}
            for lid, (qty, cost) in added_lines.items():
                assert lines[lid]["qty"] == qty and lines[lid]["unit_cost"] == cost, f"{p.who}: line {lid} changed or lost"
            assert len(lines) == len(p.docs["model"]["estimate_lines"])
        assert len({total(p.docs["model"]) for p in people}) == 1
        if seed == 1:   # the storm really exercised the hard paths, it did not just sit connected
            assert sum(p.cur["n"] for p in people) >= 1, "no token was ever refreshed"
    finally:
        stop(people)


def test_one_deletes_a_row_while_another_edits_it_and_a_third_adds_beside_it_offline(tmp_path, relay):
    """Edit-versus-delete of one estimate line and one condition, all three offline together, then back: every copy ends identical and
    the row added beside them is there once."""
    people = [Person(tmp_path, w, relay) for w in ("owner", "admin", "member")]
    owner, admin, member = people
    for p in people:
        with_refreshing_tokens(p, relay)
        p.link.start()
    try:
        assert until(lambda: all(p.p.status == "live" for p in people), 20)
        for p in people:
            relay.tokens.discard(p.cur["t"])
        relay.drop_connections()
        assert until(lambda: all(p.p.status != "live" for p in people), 20)
        owner.save("model", lambda d: d.__setitem__("estimate_lines", []))
        admin.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 250))
        member.save("model", lambda d: d["estimate_lines"].append({"id": "e9", "item": "Trim", "qty": 12, "unit_cost": 1.15}))
        owner.save("annotations", lambda d: d.__setitem__("conditions", [c for c in d["conditions"] if c["id"] != "c2"]))
        admin.save("annotations", lambda d: d["conditions"][1].__setitem__("name", "Cove base"))
        member.save("annotations", lambda d: d["conditions"].append({"id": "c3", "name": "Paint", "uom": "SF"}))
        for p in people:
            relay.tokens.add(p.cur["t"])
        assert until(lambda: converged(people), 60), report(people, relay)
        for p in people:
            assert [l["id"] for l in p.docs["model"]["estimate_lines"]].count("e9") == 1
            assert [c["id"] for c in p.docs["annotations"]["conditions"]].count("c3") == 1
        assert len({total(p.docs["model"]) for p in people}) == 1
    finally:
        stop(people)
