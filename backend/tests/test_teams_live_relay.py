"""Three teammates' copies over a real WebSocket relay (fake_teams_relay.py): real Link, Project, encode/decode.

Covers what the in-process sequencer in test_teams_sync.py cannot: reconnecting after the relay restarts, an expired sign-in token
at reconnect time, a seat removed mid-session, Teams lapsing and coming back, and quantities converging to the cent."""
import copy
import json
import threading
import time
from decimal import Decimal

import pytest

pytest.importorskip("websockets")

import teams_sync as T
from fake_teams_relay import FakeRelay


@pytest.fixture(autouse=True)
def _terms_accepted(monkeypatch):
    # A Teams key is the signed-in Kentucky AI account's token, and each teammate here has accepted the Terms (their own
    # workspace folders hold no Terms record). The upload gate itself (ka_terms.require_accepted) is tested in
    # test_terms_gate.py, the Teams relay included.
    import ka_terms
    monkeypatch.setattr(ka_terms, "needs_acceptance", lambda: False)


ANN = {"schema": "spline.takeoff_canvas.v1", "project_id": "proj-1", "rev": 1,
       "sheets": [{"sheet_id": "A-101", "scale": 48}],
       "conditions": [{"id": "c1", "name": "Carpet", "uom": "SF"}, {"id": "c2", "name": "Base", "uom": "LF"}],
       "shapes": [{"id": "s1", "condition_id": "c1", "points": [[0, 0], [10, 0], [10, 10]]}],
       "markups": [], "approvals": []}
MODEL = {"project_id": "proj-1", "rev": 1, "estimate_lines": [{"id": "e1", "item": "Carpet", "qty": 100, "unit_cost": 3.5}],
         "rfis": []}


class Person:
    def __init__(self, tmp, who, relay, key="tok-"):
        self.mu = threading.RLock()   # the app's project write lock: a save and a teammate's edit never interleave
        self.who, self.docs = who, {"annotations": copy.deepcopy(ANN), "model": copy.deepcopy(MODEL)}
        io = {n: T.DocIO(read=lambda n=n: copy.deepcopy(self.docs.get(n)),
                         write_raw=lambda d, n=n: self.docs.__setitem__(n, copy.deepcopy(d)), lock=lambda: self.mu) for n in T.DOCS}
        self.p = T.Project("proj-1", tmp / who, io)
        for n in T.DOCS:
            self.p._remember_order(n, T.encode(n, self.docs[n], {}))
        self.key = key + who
        relay.tokens.add(self.key)
        self.link = T.Link(self.p, self.key, f"{who}@example.test", who, url=relay.url)

    def save(self, name, mutate):
        with self.mu:
            doc = copy.deepcopy(self.docs[name])
            mutate(doc)
            self.p.local_write(name, self.docs[name], doc)
            self.docs[name] = doc


def until(cond, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def strip(d):
    return {k: v for k, v in d.items() if k != "rev"}


def report(people, relay) -> str:
    """What each copy holds when a team has not converged: the number it has applied up to, its outbox, its shapes."""
    rows = []
    for p in people:
        st = p.p.state
        rows.append({"member": p.link.member, "status": p.p.status, "applied_seq": st["last_seq"],
                     "outbox": [q["id"][:6] for q in st["pending"]], "gap": p.p.gap, "gap_open": p.link.gap_open,
                     "gap_rounds": p.link.gap_rounds, "hello_out": p.link.hello_out,
                     "shapes": sorted(s["id"] for s in p.docs["annotations"].get("shapes", []))})
    return json.dumps({"relay_log": len(relay.log.get(people[0].p.project_id, [])), "hellos": relay.hellos, "copies": rows})


def converged(people):
    return all(strip(p.docs[n]) == strip(people[0].docs[n]) for p in people for n in T.DOCS) and all(not p.p.state["pending"] for p in people)


@pytest.fixture(autouse=True)
def quick_retries(monkeypatch):
    monkeypatch.setattr(T.Link, "REFUSED_WAIT", 0.5)


@pytest.fixture
def relay():
    r = FakeRelay().start()
    yield r
    r.kill()


def team(tmp_path, relay, n=3):
    people = [Person(tmp_path, f"u{i}", relay) for i in range(n)]
    for p in people:
        p.link.start()
    assert until(lambda: all(p.p.status == "live" for p in people))
    return people


def stop(people):
    for p in people:
        p.link.stop()


def test_three_people_edit_at_once_and_totals_match_to_the_cent(tmp_path, relay):
    a, b, c = people = team(tmp_path, relay)
    try:
        for i in range(10):
            a.save("annotations", lambda d, i=i: d["shapes"].append({"id": f"a{i}", "condition_id": "c1", "points": [[i, 0], [i, 1]]}))
            b.save("model", lambda d, i=i: d["estimate_lines"].append({"id": f"b{i}", "item": f"Line {i}", "qty": 3, "unit_cost": 0.1 * (i + 1)}))
            c.save("annotations", lambda d, i=i: d["conditions"].append({"id": f"k{i}", "name": f"Cond {i}", "uom": "EA"}))
        assert until(lambda: converged(people))
        for p in people:
            assert len(p.docs["annotations"]["shapes"]) == 11 and len(p.docs["annotations"]["conditions"]) == 12
        totals = {sum(Decimal(str(l["qty"])) * Decimal(str(round(l["unit_cost"], 2))) for l in p.docs["model"]["estimate_lines"]) for p in people}
        assert len(totals) == 1
    finally:
        stop(people)


def test_one_person_offline_then_back_everyone_converges(tmp_path, relay):
    a, b, c = people = team(tmp_path, relay)
    try:
        relay.tokens.discard(c.key)           # c's link drops and cannot come back for now
        relay.drop_connections()
        assert until(lambda: c.p.status != "live")
        for i in range(5):
            c.save("model", lambda d, i=i: d["estimate_lines"][0].__setitem__("qty", 200 + i))
            a.save("annotations", lambda d, i=i: d["shapes"].append({"id": f"a{i}", "condition_id": "c1", "points": [[i, 0]]}))
        assert len(c.p.state["pending"]) == 5
        relay.tokens.add(c.key)
        assert until(lambda: converged(people), 40)
        assert a.docs["model"]["estimate_lines"][0]["qty"] == 204
    finally:
        stop(people)


def test_relay_restart_keeps_every_edit(tmp_path, relay):
    people = team(tmp_path, relay)
    a, b, c = people
    try:
        a.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 1))
        assert until(lambda: converged(people))
        port = relay.port
        relay.kill()
        assert until(lambda: all(p.p.status != "live" for p in people))
        b.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 2))     # while the relay is down
        relay.port = port
        relay.start()
        assert until(lambda: converged(people), 40)
        assert all(p.docs["model"]["estimate_lines"][0]["qty"] == 2 for p in people)
    finally:
        stop(people)


def test_a_reconnect_uses_the_current_sign_in_token_not_the_one_from_the_first_connect(tmp_path, relay):
    """Access tokens last 15 minutes: a link that reconnects later (relay restart, wifi drop) must present a fresh one."""
    (a,) = people = team(tmp_path, relay, 1)
    try:
        calls = {"n": 0}

        def fresh():
            calls["n"] += 1
            return f"rotated-{calls['n']}"
        a.link.key = fresh            # the link is given the means to ask for the current token
        relay.tokens.discard(a.key)
        relay.tokens.update({"rotated-1", "rotated-2", "rotated-3"})
        relay.drop_connections()
        assert until(lambda: a.p.status == "live" and relay.connects[-1]["token"].startswith("rotated"), 30), relay.connects[-3:]
    finally:
        stop(people)


def test_teams_turned_on_after_the_app_started_connects_without_a_restart(tmp_path, relay, monkeypatch):
    """A shared project whose link starts while Teams is locked keeps its edits and connects once the company has Teams."""
    a = Person(tmp_path, "u0", relay)
    state = {"on": False}
    a.link.key = lambda: a.key if state["on"] else ""
    monkeypatch.setattr(T.Link, "_run", T.Link._run)
    a.link.start()
    try:
        assert until(lambda: a.p.status == "teams_required")
        a.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 42))    # edits made while locked are kept
        assert len(a.p.state["pending"]) == 1
        state["on"] = True
        assert until(lambda: a.p.status == "live" and not a.p.state["pending"], 40)
        assert relay.log["proj-1"][-1]["ops"][0]["put"]["data"]["qty"] == 42
    finally:
        a.link.stop()


def test_a_seat_removed_mid_session_stops_the_link_but_keeps_the_edits_then_resumes(tmp_path, relay):
    a, b = people = team(tmp_path, relay, 2)
    try:
        relay.seats = {"u0@example.test"}          # u1's seat is taken away
        relay.drop_connections()
        assert until(lambda: b.p.status == "seats_full", 30)
        b.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 7))
        a.save("model", lambda d: d["estimate_lines"].append({"id": "e2", "item": "Base", "qty": 50, "unit_cost": 4.25}))
        assert len(b.p.state["pending"]) == 1 and a.docs["model"]["estimate_lines"][0]["qty"] == 100
        relay.seats = None                          # the seat is given back
        assert until(lambda: converged(people), 90)
        assert a.docs["model"]["estimate_lines"][0]["qty"] == 7 and b.docs["model"]["estimate_lines"][1]["unit_cost"] == 4.25
    finally:
        stop(people)


def test_a_big_import_of_shapes_reaches_teammates(tmp_path, relay):
    """Hundreds of detailed shapes saved at once (a pasted takeoff, a re-read of a big plan) must not wedge the link: a message
    over the socket's size limit used to drop the connection and the same batch was sent again, forever."""
    a, b = people = team(tmp_path, relay, 2)
    try:
        pts = [[i * 1.5, i * 0.25] for i in range(260)]
        a.save("annotations", lambda d: d["shapes"].extend({"id": f"big{i}", "condition_id": "c1", "points": pts} for i in range(500)))
        # ~1.5 MB of points is split, sent and applied on both sides: on a loaded CI box (pytest -n 8) that alone has taken
        # over 40 s, so the deadline is about convergence, not speed; the size bound below is what this test pins
        assert until(lambda: converged(people), 180), report(people, relay)
        assert len(b.docs["annotations"]["shapes"]) == 501
        assert relay.max_size_seen < 2 ** 20
    finally:
        stop(people)


def test_live_edits_that_overtake_a_slow_catch_up_are_not_lost(tmp_path, relay):
    """A teammate reconnects while others keep editing: the relay's live edits reach it before the catch-up does. Everything in
    between used to be skipped for good (the numbers were already 'passed')."""
    a, b, c = people = team(tmp_path, relay)
    try:
        relay.tokens.discard(c.key)
        relay.drop_connections()
        assert until(lambda: c.p.status != "live")
        for i in range(6):
            a.save("annotations", lambda d, i=i: d["shapes"].append({"id": f"a{i}", "condition_id": "c1", "points": [[i, 0]]}))
        relay.hello_delay = 1.0
        seen = len(relay.connects)
        relay.tokens.add(c.key)
        assert until(lambda: any(x["member"] == "u2@example.test" and x["err"] is None for x in relay.connects[seen:]), 20)
        for i in range(6, 16):                       # live edits while c's catch-up is still being prepared
            b.save("annotations", lambda d, i=i: d["shapes"].append({"id": f"b{i}", "condition_id": "c1", "points": [[i, 0]]}))
        assert until(lambda: converged(people), 40), report(people, relay)
        assert len(c.docs["annotations"]["shapes"]) == 1 + 6 + 10
    finally:
        stop(people)


def test_edits_numbered_after_the_catch_up_was_cut_are_fetched_without_waiting_for_another_edit(tmp_path, relay):
    """The relay cuts a reconnecting teammate's catch-up when it reads the hello, then sends it late. Edits numbered after that
    cut reach the teammate live, first, and are held back as a gap. The catch-up then moved the copy forward, which closed the
    gap's request, and "synced" asked for nothing more: the held-back edits waited for some later edit to reopen it (none came
    in the full-suite run where test_live_edits_that_overtake_a_slow_catch_up_are_not_lost never converged). Here b saves
    only after the relay has read c's hello, every time."""
    a, b, c = people = team(tmp_path, relay)
    try:
        relay.tokens.discard(c.key)
        relay.drop_connections("u2@example.test")      # c alone: a and b stay live, so b's edits are numbered at once
        assert until(lambda: c.p.status != "live")
        for i in range(3):
            a.save("annotations", lambda d, i=i: d["shapes"].append({"id": f"a{i}", "condition_id": "c1", "points": [[i, 0]]}))
        relay.hello_delay = 1.5
        cut = len(relay.hellos)
        relay.tokens.add(c.key)
        assert until(lambda: any(h["member"] == "u2@example.test" for h in relay.hellos[cut:]), 20)
        for i in range(3, 8):                        # numbered after c's catch-up was cut: they reach c live, ahead of it
            b.save("annotations", lambda d, i=i: d["shapes"].append({"id": f"b{i}", "condition_id": "c1", "points": [[i, 0]]}))
        assert until(lambda: converged(people), 20), report(people, relay)
        assert len(c.docs["annotations"]["shapes"]) == 1 + 3 + 5
    finally:
        stop(people)


def test_a_rejoin_that_cannot_happen_yet_shows_catching_up_and_the_edits_wait(tmp_path, relay):
    """The relay says resync and the snapshot cannot be fetched (no handler here): the person sees 'catching up', never a manual
    step, and what they hold is kept while the link keeps trying."""
    (a,) = people = team(tmp_path, relay, 1)
    try:
        relay.backlog_floor = 10 ** 6
        relay.drop_connections()
        assert until(lambda: a.p.status == "catching_up", 20)
        a.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 3))
        assert len(a.p.state["pending"]) == 1          # kept, never silently dropped
    finally:
        stop(people)


def test_the_relays_ping_is_answered(tmp_path, relay):
    (a,) = people = team(tmp_path, relay, 1)
    try:
        conn = next(iter(relay.conns.values()))["ws"]
        relay._send(conn, {"t": "ping"})
        assert until(lambda: relay.pongs == 1)
    finally:
        stop(people)


def test_offline_past_the_backlog_rejoins_from_the_snapshot_and_no_held_edit_is_lost(tmp_path, relay, monkeypatch):
    """b and c are away longer than the relay keeps edits, each holding edits of its own. They rejoin from the team's snapshot on
    their own (the pill reads 'catching up'), their held edits go back on top as field changes and still produce the normal
    notices, and every copy ends identical with nothing dropped."""
    monkeypatch.setattr(T.Link, "REJOIN_WAIT", 0.3)
    a, b, c = people = team(tmp_path, relay)
    try:
        for p in (b, c):
            relay.tokens.discard(p.key)
        relay.drop_connections()
        assert until(lambda: b.p.status != "live" and c.p.status != "live")
        a.save("model", lambda d: d["estimate_lines"][0].__setitem__("unit_cost", 9.0))                       # numbered 1
        a.save("model", lambda d: d["estimate_lines"].append({"id": "e2", "item": "Base", "qty": 20, "unit_cost": 1.5}))   # numbered 2
        assert until(lambda: len(relay.log.get("proj-1", [])) == 2)
        snapshot = (copy.deepcopy({n: a.docs[n] for n in T.DOCS}), 2)             # the team's snapshot at number 2
        # b and c each hold edits made while away
        b.save("model", lambda d: d["estimate_lines"][0].update(unit_cost=7.0, qty=111))
        c.save("model", lambda d: (d["estimate_lines"][0].__setitem__("qty", 222), d["estimate_lines"].append({"id": "e3", "item": "Tile", "qty": 5, "unit_cost": 2.0})))
        taken = []
        for p in (b, c):
            p.p.rejoin = lambda p=p: (taken.append(p.who), p.p.adopt_snapshot(*snapshot))
        relay.backlog_floor = 2                    # anything before number 2 is gone: hello since 0 -> resync
        for p in (b, c):
            relay.tokens.add(p.key)
        assert until(lambda: converged(people), 60), [p.p.status for p in people]
        assert sorted(taken) == ["u1", "u2"]
        lines = {l["id"]: l for l in a.docs["model"]["estimate_lines"]}
        assert set(lines) == {"e1", "e2", "e3"} and lines["e1"]["unit_cost"] == 7.0           # b's later number beats a's 9.0 on every copy
        assert lines["e1"]["qty"] in (111, 222)
        assert [n["field"] for n in a.p.state.get("notices", [])] == ["unit_cost"]            # a's value was replaced by b's, which had not seen it
        qty_losers = [p for p in (b, c) if any(n["field"] == "qty" for n in p.p.state.get("notices", []))]
        assert len(qty_losers) == 1 and qty_losers[0].docs["model"]["estimate_lines"][0]["qty"] != (111 if qty_losers[0] is b else 222)
    finally:
        stop(people)


def test_a_token_the_relay_refuses_as_unauthorized_is_refreshed_and_the_link_reconnects_at_once(tmp_path, relay, monkeypatch):
    """The sign-in token expired before the app's clock said so: the relay answers "unauthorized". The link asks for a fresh
    token and reconnects at once (not after REFUSED_WAIT); only a second refusal waits."""
    monkeypatch.setattr(T.Link, "REFUSED_WAIT", 30.0)
    current = {"t": "tok-old"}
    relay.tokens.add("tok-new")
    p = Person(tmp_path, "u0", relay)
    refreshed = []

    def refresh():
        refreshed.append(1)
        current["t"] = "tok-new"
        return current["t"]
    p.link = T.Link(p.p, lambda: current["t"], "u0@example.test", "u0", url=relay.url, refresh_key=refresh)
    try:
        t0 = time.time()
        p.link.start()
        assert until(lambda: p.p.status == "live", 10), p.p.status
        assert time.time() - t0 < 10 and refreshed == [1]
        tokens = [c["token"] for c in relay.connects if c["member"] == "u0@example.test"]
        assert tokens[:2] == ["tok-old", "tok-new"]
    finally:
        p.link.stop()
