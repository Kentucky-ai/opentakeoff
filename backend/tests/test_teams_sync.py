"""Teams sync between teammates' copies: every copy ends up the same, in the relay's order (teams_sync.py).

A small in-process sequencer stands in for the relay (it numbers batches and delivers them to everyone in order); the documents are
real canvas and estimate shapes run through the real encode/decode."""
import copy
import json
import threading
from contextlib import nullcontext

import teams_sync as T


class Copy:
    """One person's app: its documents in memory, its sync state on disk."""

    def __init__(self, tmp, who, docs):
        self.docs = copy.deepcopy(docs)
        io = {name: T.DocIO(read=lambda n=name: copy.deepcopy(self.docs.get(n)),
                            write_raw=lambda d, n=name: self.docs.__setitem__(n, copy.deepcopy(d)), lock=nullcontext)
              for name in T.DOCS}
        self.p = T.Project("proj-1", tmp / who, io)
        self.p.me = (f"{who}@example.test", who.title())

    def save(self, name, doc):
        """What the app's save seam does: queue the edits, then write the document."""
        self.p.local_write(name, self.docs.get(name), doc)
        self.docs[name] = copy.deepcopy(doc)

    def same(self, other, name):
        strip = lambda d: {k: v for k, v in (d or {}).items() if k != "rev"}
        return strip(self.docs.get(name)) == strip(other.docs.get(name))


class Relay:
    """Numbers batches in arrival order and delivers them to every connected copy (the sender too)."""

    def __init__(self, *copies):
        self.seq, self.log, self.copies, self.online = 0, [], list(copies), set(copies)
        for c in copies:
            c.p.send = self.sender(c)

    def sender(self, c):
        def send(msg):
            if c not in self.online:
                return False
            self.seq += 1
            item = {"seq": self.seq, "by": id(c), "id": msg["id"], "ops": msg["ops"]}
            self.log.append(item)
            for other in self.online:
                other.p.remote([item])
            return True
        return send

    def offline(self, c):
        self.online.discard(c)
        c.p.send = None

    def back(self, c):
        self.online.add(c)
        c.p.remote([i for i in self.log if i["seq"] > c.p.state["last_seq"]])   # hello since last_seq
        c.p.send = self.sender(c)
        for q in c.p.state["pending"]:
            q.pop("sent", None)
        c.p.flush()


ANN = {"schema": "spline.takeoff_canvas.v1", "project_id": "proj-1", "rev": 3,
       "sheets": [{"sheet_id": "A-101", "scale": 48}],
       "conditions": [{"id": "c1", "name": "Carpet", "uom": "SF"}, {"id": "c2", "name": "Base", "uom": "LF"}],
       "shapes": [{"id": "s1", "condition_id": "c1", "points": [[0, 0], [10, 0], [10, 10]]}],
       "markups": [], "approvals": []}
MODEL = {"project_id": "proj-1", "rev": 7, "estimate_lines": [{"id": "e1", "item": "Carpet", "qty": 100, "unit_cost": 3.5}],
         "rfis": [], "settings_note": "hello"}


def start(tmp_path):
    docs = {"annotations": ANN, "model": MODEL}
    pat, sam = Copy(tmp_path, "pat", docs), Copy(tmp_path, "sam", docs)
    for c in (pat, sam):   # both start from the shared snapshot: they know its row order
        for name in T.DOCS:
            c.p._remember_order(name, T.encode(name, c.docs[name], {}))
    return pat, sam, Relay(pat, sam)


def test_an_edit_reaches_the_teammate_as_a_row_change_not_a_whole_document(tmp_path):
    pat, sam, relay = start(tmp_path)
    doc = copy.deepcopy(pat.docs["annotations"])
    doc["shapes"].append({"id": "s2", "condition_id": "c2", "points": [[0, 0], [5, 0]]})
    pat.save("annotations", doc)
    assert len(relay.log) == 1 and [o["id"] for o in relay.log[0]["ops"]] == ["s2"]          # one row, not the document
    assert pat.same(sam, "annotations") and [s["id"] for s in sam.docs["annotations"]["shapes"]] == ["s1", "s2"]
    assert sam.docs["annotations"]["rev"] == 4                                                 # sam's screen reloads


def test_order_is_kept_and_an_insert_moves_one_row(tmp_path):
    pat, sam, relay = start(tmp_path)
    doc = copy.deepcopy(pat.docs["annotations"])
    doc["conditions"].insert(1, {"id": "c3", "name": "Tile", "uom": "SF"})
    pat.save("annotations", doc)
    assert [o["id"] for o in relay.log[-1]["ops"]] == ["c3"]
    assert [c["id"] for c in sam.docs["annotations"]["conditions"]] == ["c1", "c3", "c2"]


def test_deletes_and_estimate_edits_sync(tmp_path):
    pat, sam, _ = start(tmp_path)
    m = copy.deepcopy(sam.docs["model"])
    m["estimate_lines"][0]["qty"] = 140
    m["rfis"].append({"id": "r1", "question": "Which carpet?"})
    sam.save("model", m)
    a = copy.deepcopy(sam.docs["annotations"])
    a["shapes"] = []
    sam.save("annotations", a)
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 140 and pat.docs["model"]["rfis"][0]["id"] == "r1"
    assert pat.docs["annotations"]["shapes"] == [] and pat.same(sam, "model") and pat.same(sam, "annotations")
    assert pat.docs["model"]["rev"] == 8 and sam.docs["model"]["rev"] == 7   # each copy keeps its own revision


def test_both_edit_the_same_row_and_every_copy_ends_with_the_later_number(tmp_path):
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)                                    # pat's edit is not numbered yet when sam's arrives
    p = copy.deepcopy(pat.docs["model"]); p["estimate_lines"][0]["qty"] = 111
    pat.save("model", p)
    s = copy.deepcopy(sam.docs["model"]); s["estimate_lines"][0]["qty"] = 222
    sam.save("model", s)                                  # numbered 1
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 111
    relay.back(pat)                                       # pat catches up (sam's #1 is skipped: pat's own edit to that row waits), then sends #2
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 111 == sam.docs["model"]["estimate_lines"][0]["qty"]
    assert pat.same(sam, "model")


def test_offline_edits_wait_and_go_out_in_order_on_reconnect(tmp_path):
    pat, sam, relay = start(tmp_path)
    relay.offline(sam)
    for qty in (1, 2, 3):
        m = copy.deepcopy(sam.docs["model"]); m["estimate_lines"][0]["qty"] = qty
        sam.save("model", m)
    a = copy.deepcopy(pat.docs["annotations"]); a["conditions"][0]["name"] = "Broadloom"
    pat.save("annotations", a)
    assert len(sam.p.state["pending"]) == 3 and pat.docs["model"]["estimate_lines"][0]["qty"] == 100
    relay.back(sam)
    assert sam.p.state["pending"] == [] and pat.docs["model"]["estimate_lines"][0]["qty"] == 3
    assert sam.docs["annotations"]["conditions"][0]["name"] == "Broadloom"
    assert pat.same(sam, "model") and pat.same(sam, "annotations")


def test_state_survives_a_restart(tmp_path):
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)
    m = copy.deepcopy(pat.docs["model"]); m["estimate_lines"][0]["qty"] = 9
    pat.save("model", m)
    again = T.Project("proj-1", tmp_path / "pat", pat.p.docs)    # the app restarted: the unsent edit is still queued
    assert len(again.state["pending"]) == 1 and again.state["last_seq"] == 0


def test_many_people_many_edits_converge(tmp_path):
    docs = {"annotations": ANN, "model": MODEL}
    team = [Copy(tmp_path, f"p{i}", docs) for i in range(4)]
    for c in team:
        for name in T.DOCS:
            c.p._remember_order(name, T.encode(name, c.docs[name], {}))
    relay = Relay(*team)
    lock = threading.Lock()
    for step in range(40):
        c = team[step % 4]
        if step % 7 == 3:
            relay.offline(c)
        with lock:
            a = copy.deepcopy(c.docs["annotations"])
            a["shapes"].append({"id": f"s{step}x{id(c) % 97}", "condition_id": "c1", "points": [[step, 0]]})
            if a["shapes"] and step % 5 == 0:
                a["shapes"].pop(0)
            c.save("annotations", a)
        if step % 7 == 5:
            for o in team:
                if o not in relay.online:
                    relay.back(o)
    for o in team:
        if o not in relay.online:
            relay.back(o)
    for o in team[1:]:
        assert o.same(team[0], "annotations"), o.p.dir


def _qty(c, qty):
    m = copy.deepcopy(c.docs["model"]); m["estimate_lines"][0]["qty"] = qty
    c.save("model", m)


def test_a_batch_handed_to_a_socket_that_dies_is_sent_again(tmp_path):
    """The relay restarted while a save was going out: the socket accepted the batch and died before the relay numbered it. The
    batch used to stay marked 'sent' forever: never numbered, never resent, and teammates never saw the edit."""
    pat, _, _ = start(tmp_path)
    got = []
    pat.p.send = None

    def dying(msg):
        got.append(("dying", msg["id"]))
        pat.p.disconnected()          # the link drops while the save's flush is still sending
        return True                   # send() itself had returned fine
    pat.p.connected(dying)
    _qty(pat, 5)
    assert got and len(pat.p.state["pending"]) == 1
    pat.p.connected(lambda msg: (got.append(("second", msg["id"])), True)[1])
    assert [g[0] for g in got] == ["dying", "second"] and got[0][1] == got[1][1]


def test_unacknowledged_edits_are_sent_again_after_the_app_restarts(tmp_path):
    pat, _, _ = start(tmp_path)
    got = []
    pat.p.connected(lambda msg: (got.append(msg["id"]), True)[1])
    _qty(pat, 6)                       # sent on the connection, never numbered; the app is closed
    again = T.Project("proj-1", tmp_path / "pat", pat.p.docs)
    assert len(again.state["pending"]) == 1
    again.connected(lambda msg: (got.append(msg["id"]), True)[1])
    assert len(got) == 2 and got[0] == got[1]


def test_a_batch_the_relay_numbers_twice_is_not_applied_back_onto_its_author(tmp_path):
    pat, sam, relay = start(tmp_path)
    _qty(pat, 11)
    first = relay.log[-1]
    _qty(pat, 12)                      # a later edit of the same row
    dup = {"seq": relay.seq + 1, "id": first["id"], "ops": first["ops"]}
    pat.p.remote([dup])
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 12 and pat.p.state["last_seq"] == dup["seq"]


def test_a_live_edit_that_overtakes_the_catch_up_does_not_skip_the_numbers_in_between(tmp_path):
    """Sam reconnects just as Pat's new edit is numbered: the relay can deliver #3 before the catch-up's #1 and #2. Taking #3 first
    moved last_seq past #1 and #2, which were then dropped as old: Sam lost two edits for good."""
    pat, sam, relay = start(tmp_path)
    relay.offline(sam)
    for qty in (31, 32, 33):
        m = copy.deepcopy(pat.docs["model"]); m["estimate_lines"][0]["qty"] = qty
        m["estimate_lines"].append({"id": f"e{qty}", "item": f"Line {qty}", "qty": qty, "unit_cost": 1})
        pat.save("model", m)
    items = list(relay.log)
    assert [i["seq"] for i in items] == [1, 2, 3]
    assert sam.p.remote([items[2]]) == 0 and sam.p.gap and sam.p.state["last_seq"] == 0   # held back: the link asks the relay again
    sam.p.gap = False
    assert sam.p.remote(items) == 6 and sam.docs["model"]["estimate_lines"][0]["qty"] == 33   # 3 edits, 2 rows each
    assert sam.p.state["last_seq"] == 3 and sam.same(pat, "model")


def test_a_resent_batch_the_relay_numbers_once_still_clears_the_outbox(tmp_path):
    """The relay answers a resend with the number it already gave. If that number is behind us (we caught up past it first) the
    batch used to stay in the outbox forever, and its rows stayed protected from every teammate's edit."""
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)
    m = copy.deepcopy(pat.docs["model"]); m["estimate_lines"][0]["qty"] = 77
    pat.save("model", m)
    pending = pat.p.state["pending"][0]
    s = copy.deepcopy(sam.docs["model"]); s["estimate_lines"].append({"id": "e9", "item": "Base", "qty": 1, "unit_cost": 1})
    sam.save("model", s)                                                      # #1, numbered while pat was away
    pat.p.remote([relay.log[0]])                                              # pat catches up to #1 first
    pat.p.state["last_seq"] = 2                                               # ...and past the number its own batch gets
    pat.p.remote([{"seq": 2, "id": pending["id"], "ops": pending["ops"]}])
    assert pat.p.state["pending"] == []


def _field(c, field, value, line=0):
    m = copy.deepcopy(c.docs["model"]); m["estimate_lines"][line][field] = value
    c.save("model", m)


def test_different_fields_of_the_same_row_both_survive(tmp_path):
    """Pat changes the quantity while Sam, at the same time, changes the unit cost of the same estimate line."""
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)
    _field(pat, "qty", 111)
    _field(sam, "unit_cost", 4.25)                        # numbered 1
    relay.back(pat)                                       # pat's edit is numbered 2
    for c in (pat, sam):
        line = c.docs["model"]["estimate_lines"][0]
        assert (line["qty"], line["unit_cost"]) == (111, 4.25)
    assert pat.same(sam, "model") and not pat.p.state.get("notices") and not sam.p.state.get("notices")


def test_the_same_field_changed_by_two_people_keeps_the_later_number_and_tells_the_loser_once(tmp_path):
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)
    _field(pat, "qty", 111)
    _field(sam, "qty", 222)                               # numbered 1: Sam's value loses to Pat's, numbered 2
    relay.back(pat)
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 111 == sam.docs["model"]["estimate_lines"][0]["qty"]
    assert pat.p.state.get("notices") in (None, [])       # the winner is told nothing
    notes = sam.p.state["notices"]
    assert len(notes) == 1 and notes[0]["field"] == "qty" and notes[0]["lost"] == 222 and notes[0]["kept"] == 111
    assert notes[0]["text"].startswith("Pat also changed qty on ") and "their value was kept" in notes[0]["text"] and "222" in notes[0]["text"]


def test_the_same_field_when_the_relay_numbers_the_other_way_round_tells_the_other_person(tmp_path):
    pat, sam, relay = start(tmp_path)
    relay.offline(pat); relay.offline(sam)
    _field(pat, "qty", 111)
    _field(sam, "qty", 222)
    relay.back(sam)                                       # Sam's edit is numbered first, then Pat's: Pat's value wins
    relay.back(pat)
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 111 == sam.docs["model"]["estimate_lines"][0]["qty"]
    assert len(sam.p.state["notices"]) == 1 and not pat.p.state.get("notices")


def test_edits_in_turn_are_not_conflicts(tmp_path):
    pat, sam, relay = start(tmp_path)
    _field(pat, "qty", 5)
    _field(sam, "qty", 6)                                 # Sam had Pat's 5 on screen
    _field(pat, "qty", 7)
    assert not pat.p.state.get("notices") and not sam.p.state.get("notices")
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 7 == sam.docs["model"]["estimate_lines"][0]["qty"]


def test_a_removed_field_and_an_edit_of_another_field_both_apply(tmp_path):
    pat, sam, relay = start(tmp_path)
    m = copy.deepcopy(pat.docs["model"]); m["estimate_lines"][0]["note"] = "x"
    pat.save("model", m)
    relay.offline(pat)
    m = copy.deepcopy(pat.docs["model"]); del m["estimate_lines"][0]["note"]
    pat.save("model", m)
    _field(sam, "qty", 12)
    relay.back(pat)
    for c in (pat, sam):
        line = c.docs["model"]["estimate_lines"][0]
        assert "note" not in line and line["qty"] == 12


def test_both_setting_the_same_value_is_not_a_conflict(tmp_path):
    """The app fills in defaults when it saves (a work package on a new condition): both copies set the same value, nobody is told."""
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)
    _field(pat, "qty", 50)
    _field(sam, "qty", 50)
    relay.back(pat)
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 50 == sam.docs["model"]["estimate_lines"][0]["qty"]
    assert not pat.p.state.get("notices") and not sam.p.state.get("notices")


def test_a_held_batch_already_inside_the_snapshot_is_not_numbered_a_second_time(tmp_path):
    """We were away past the backlog; our last batch had been numbered (it is in the team's snapshot) but we never saw the
    acknowledgement. Rejoining must not send it again: the relay would number it twice and re-apply our older value over a newer one."""
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)
    _field(pat, "qty", 41)
    held = pat.p.state["pending"][0]["id"]
    snapshot = copy.deepcopy(sam.docs)                                       # the team's state, with Pat's edit in it
    snapshot["model"]["estimate_lines"][0]["qty"] = 41
    pat.p.adopt_snapshot(snapshot, 9, batch_ids=[held])
    assert pat.p.state["pending"] == [] and pat.p.state["last_seq"] == 9
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 41


def test_batches_stay_under_the_relays_message_limit(tmp_path):
    ops = [{"doc": "annotations", "kind": "shape", "id": f"s{i}", "put": {"data": {"points": [[i, j] for j in range(400)]}, "order_key": None}}
           for i in range(300)]
    for batch in T._batches(ops):
        assert len(json.dumps({"t": "ops", "id": "x" * 32, "ops": batch})) < 256 * 1024


def test_a_batch_numbered_twice_is_applied_once_on_every_copy(tmp_path):
    """The real relay does not de-duplicate resends: the same batch id can arrive under two numbers. Applying the second would put
    the older value back over a newer one on every copy that did not author it."""
    pat, sam, relay = start(tmp_path)
    _field(pat, "qty", 5)
    first = relay.log[0]
    _field(sam, "qty", 6)                                         # newer
    dup = {"seq": relay.seq + 1, "id": first["id"], "by": "pat@example.test", "ops": first["ops"]}
    for c in (pat, sam):
        c.p.remote([dup])
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 6 == sam.docs["model"]["estimate_lines"][0]["qty"]
    assert pat.p.state["last_seq"] == sam.p.state["last_seq"] == dup["seq"]


def _with_big_shape():
    docs = {"annotations": copy.deepcopy(ANN), "model": copy.deepcopy(MODEL)}
    docs["annotations"]["shapes"].append({"id": "big", "condition_id": "c1", "points": [[i, 0.5] for i in range(30000)]})
    return docs


def test_a_row_too_big_for_a_relay_message_is_kept_here_with_a_notice_and_does_not_hold_up_other_edits(tmp_path):
    pat, sam, relay = start(tmp_path)
    a = copy.deepcopy(pat.docs["annotations"])
    a["shapes"].append({"id": "huge", "condition_id": "c1", "points": [[i, 0.5] for i in range(30000)]})     # ~ 500 KB
    pat.save("annotations", a)
    note = pat.p.state["notices"][0]
    assert note["kind"] == "too_large" and "huge" in note["text"] and "too large to share" in note["text"]
    assert pat.p.state["pending"] == [] and not any(s["id"] == "huge" for s in sam.docs["annotations"]["shapes"])
    _qty(pat, 3)                                                       # the next edit goes through as usual
    assert sam.docs["model"]["estimate_lines"][0]["qty"] == 3


def test_a_small_change_to_a_big_row_travels_as_the_changed_fields_only(tmp_path):
    docs = _with_big_shape()
    pat, sam = Copy(tmp_path, "pat", docs), Copy(tmp_path, "sam", docs)
    for c in (pat, sam):
        for name in T.DOCS:
            c.p._remember_order(name, T.encode(name, c.docs[name], {}))
    relay = Relay(pat, sam)
    a = copy.deepcopy(pat.docs["annotations"])
    next(s for s in a["shapes"] if s["id"] == "big")["note"] = "check this one"
    pat.save("annotations", a)
    assert len(json.dumps(relay.log[-1])) < 2000                       # the 500 KB of points did not go with it
    shape = next(s for s in sam.docs["annotations"]["shapes"] if s["id"] == "big")
    assert shape["note"] == "check this one" and len(shape["points"]) == 30000


def test_applying_a_teammates_edit_changes_nothing_it_was_read_from(tmp_path):
    """Applying teammates' edits shares the read document's values instead of copying it twice per batch (a big import
    spent most of a teammate's time in those copies). The edit is written out; the object the read returned (here the
    same one every time, as a cache would) is never changed in place. (The app's reads are fresh parses and its writes
    serialize at once: teams_api.py.)"""
    pat, sam = Copy(tmp_path, "pat", {"annotations": ANN, "model": MODEL}), Copy(tmp_path, "sam", {"annotations": ANN, "model": MODEL})
    source = copy.deepcopy(ANN)
    frozen = copy.deepcopy(source)
    written = []
    sam.p.docs["annotations"] = T.DocIO(read=lambda: source, write_raw=written.append, lock=nullcontext)
    Relay(pat, sam)
    doc = copy.deepcopy(ANN)
    doc["shapes"][0]["points"].append([0, 10])
    doc["shapes"][0]["label"] = "Room 101"
    doc["shapes"].append({"id": "s2", "condition_id": "c2", "points": [[1, 1], [2, 2]]})
    doc["conditions"][1]["name"] = "Base 4in"
    pat.save("annotations", doc)
    assert source == frozen                          # nothing it was read from changed
    out = written[-1]
    assert out["shapes"][0]["points"][-1] == [0, 10] and out["shapes"][0]["label"] == "Room 101"
    assert [s["id"] for s in out["shapes"]] == ["s1", "s2"] and out["conditions"][1]["name"] == "Base 4in"
    out["shapes"][0]["points"].append([9, 9])           # a changed row is its own; unchanged rows are shared, which is
    assert source == frozen                              # safe because the app's write_raw serializes them to disk at once


def test_each_canvas_keeps_its_own_session_stamp_and_two_people_saving_at_once_get_no_conflict_notice(tmp_path):
    """The canvas stamps every save with its own ``session`` ({id, started_ts, client}); it describes one person's sitting, not the
    project. Shared, two people saving together were told "X also changed value on annotation_setting session" with the raw JSON."""
    pat, sam, relay = start(tmp_path)
    mine = {"id": "ses_pat", "started_ts": "2026-11-21T10:00:00Z", "client": "spline-canvas/2"}
    theirs = {"id": "ses_sam", "started_ts": "2026-11-21T10:00:05Z", "client": "spline-canvas/2"}
    relay.offline(pat)
    a = copy.deepcopy(pat.docs["annotations"]); a["session"] = mine; a["shapes"].append({"id": "p1", "condition_id": "c1", "points": [[1, 1]]})
    b = copy.deepcopy(sam.docs["annotations"]); b["session"] = theirs; b["shapes"].append({"id": "s9", "condition_id": "c1", "points": [[2, 2]]})
    pat.save("annotations", a)
    sam.save("annotations", b)
    relay.back(pat)
    assert pat.docs["annotations"]["session"] == mine and sam.docs["annotations"]["session"] == theirs   # each copy keeps its own
    assert {s["id"] for s in pat.docs["annotations"]["shapes"]} == {"s1", "p1", "s9"} == {s["id"] for s in sam.docs["annotations"]["shapes"]}
    assert not pat.p.state.get("notices") and not sam.p.state.get("notices")
    stripped = lambda d: {k: v for k, v in d.items() if k not in ("rev", "session")}
    assert stripped(pat.docs["annotations"]) == stripped(sam.docs["annotations"])


def test_two_people_adding_different_top_level_settings_at_once_both_keep_theirs_and_no_notice(tmp_path):
    """The document's list of top-level settings is one row field; the later number used to replace the other person's list, so the
    setting they had just added vanished on every copy (and they were shown the raw list as a "conflict")."""
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)
    a = copy.deepcopy(pat.docs["annotations"]); a["units"] = "imperial"; pat.save("annotations", a)
    b = copy.deepcopy(sam.docs["annotations"]); b["last_group"] = "g1"; b["sheet_tabs"] = ["A-101"]; sam.save("annotations", b)
    relay.back(pat)
    for c in (pat, sam):
        d = c.docs["annotations"]
        assert d.get("units") == "imperial" and d.get("last_group") == "g1" and d.get("sheet_tabs") == ["A-101"], sorted(d)
        assert not c.p.state.get("notices")
    assert pat.same(sam, "annotations")
    # and removing one of them on one copy still removes it everywhere
    c2 = copy.deepcopy(pat.docs["annotations"]); del c2["units"]; pat.save("annotations", c2)
    assert "units" not in pat.docs["annotations"] and "units" not in sam.docs["annotations"]


def test_two_people_editing_different_keys_of_one_estimate_setting_both_keep_theirs(tmp_path):
    """``general`` (and travel, vendor_rfq, site_walk…) is one setting holding several keys. It was one row field, so the later number
    replaced the whole thing: of three people each filling one box, two boxes were emptied on every copy, with a raw-JSON notice."""
    docs = {"annotations": ANN, "model": {**MODEL, "general": {"unit_count": None, "building_count": None, "notes": "", "substrate_type": ""}}}
    pat, sam = Copy(tmp_path, "pat", docs), Copy(tmp_path, "sam", docs)
    for c in (pat, sam):
        for name in T.DOCS:
            c.p._remember_order(name, T.encode(name, c.docs[name], {}))
    relay = Relay(pat, sam)
    relay.offline(pat)
    a = copy.deepcopy(pat.docs["model"]); a["general"]["unit_count"] = 12; a["general"]["substrate_type"] = "concrete"; pat.save("model", a)
    b = copy.deepcopy(sam.docs["model"]); b["general"]["notes"] = "corridor"; b["general"]["substrate_type"] = "plywood"; sam.save("model", b)
    relay.back(pat)                                    # Sam's edit is numbered first, Pat's second
    for c in (pat, sam):
        g = c.docs["model"]["general"]
        assert g["unit_count"] == 12 and g["notes"] == "corridor", g            # different keys: both kept
        assert g["substrate_type"] == "concrete"                                # the same key: the later number
    assert pat.same(sam, "model")
    notes = sam.p.state["notices"]                                              # the loser of the one real conflict is told, in plain words
    assert len(notes) == 1 and "substrate_type" in notes[0]["text"] and "general" in notes[0]["text"]
    assert "model_setting" not in notes[0]["text"] and '"' not in notes[0]["text"].split("(yours")[0]
    # a key removed on one copy goes everywhere; a setting that was a plain value and becomes a mapping (and back) also converges
    c3 = copy.deepcopy(pat.docs["model"]); del c3["general"]["notes"]; c3["margin_pct"] = {"labor": 30.0}; pat.save("model", c3)
    assert "notes" not in sam.docs["model"]["general"] and sam.docs["model"]["margin_pct"] == {"labor": 30.0}
    c4 = copy.deepcopy(sam.docs["model"]); c4["margin_pct"] = 25.0; sam.save("model", c4)
    assert pat.docs["model"]["margin_pct"] == 25.0 and pat.same(sam, "model")


def test_a_conflict_on_a_list_or_a_save_stamp_never_shows_raw_data(tmp_path):
    """A conflict on a list (a condition's buildup) says so in words; the model's updated_at / updated_by stamps (rewritten by every
    save) never raise a notice at all."""
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)
    for c, who in ((pat, "pat"), (sam, "sam")):
        m = copy.deepcopy(c.docs["model"]); m["updated_at"] = f"2026-11-21T10:00:0{len(who)}Z"; m["updated_by"] = who
        c.save("model", m)
        a = copy.deepcopy(c.docs["annotations"]); a["conditions"][0]["buildup"] = [{"key": who, "item": f"{who} adhesive"}]
        c.save("annotations", a)
    relay.back(pat)
    notes = sam.p.state["notices"]
    assert len(notes) == 1, [n["text"] for n in notes]
    assert "buildup" in notes[0]["text"] and "their version was kept" in notes[0]["text"] and "{" not in notes[0]["text"] and "[" not in notes[0]["text"]



def test_two_shapes_drawn_at_once_do_not_set_two_canvases_swapping_their_order_forever(tmp_path):
    """Each canvas holds its own shape before the teammate's, and re-saves that order whenever a teammate's edit lands. The row order was
    synced, so the two copies sent each other swapped order keys for ever (the relay log grew while nobody drew, each canvas stayed at
    "Saving…" and never sent the takeoff to the estimate). Shape order is only drawing order: it is not shared."""
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)
    a = copy.deepcopy(pat.docs["annotations"]); a["shapes"].append({"id": "p1", "condition_id": "c1", "points": [[1, 1]]}); pat.save("annotations", a)
    b = copy.deepcopy(sam.docs["annotations"]); b["shapes"].append({"id": "s9", "condition_id": "c1", "points": [[2, 2]]}); sam.save("annotations", b)
    relay.back(pat)
    mine = {pat: "p1", sam: "s9"}

    def echo(c):   # what the canvas does after a teammate's change lands: save its own arrangement again (own shape first)
        d = copy.deepcopy(c.docs["annotations"])
        d["shapes"].sort(key=lambda s: (s["id"] != mine[c], s["id"]))
        c.save("annotations", d)
    for _ in range(3):
        for c in (pat, sam):
            echo(c)
    settled = len(relay.log)
    for _ in range(5):
        for c in (pat, sam):
            echo(c)
    assert len(relay.log) == settled, f"{len(relay.log) - settled} more batches while nobody drew"
    ids = lambda c: sorted(s["id"] for s in c.docs["annotations"]["shapes"])
    assert ids(pat) == ids(sam) == ["p1", "s1", "s9"]


def test_saving_the_same_document_with_its_keys_in_another_order_sends_nothing(tmp_path):
    """The document's settings list follows the order of its keys, which differs per copy (each canvas builds its own payload). Two
    copies saving the same content in different key orders sent each other that list for ever."""
    pat, sam, relay = start(tmp_path)
    a = copy.deepcopy(pat.docs["annotations"]); a["units"] = "imperial"; a["last_group"] = "g1"; pat.save("annotations", a)
    settled = len(relay.log)
    for c, order in ((pat, ["last_group", "units"]), (sam, ["units", "last_group"])):
        for _ in range(3):
            d = copy.deepcopy(c.docs["annotations"])
            rest = {k: v for k, v in d.items() if k not in order}
            c.save("annotations", {**{k: d[k] for k in order}, **rest} if order[0] == "last_group" else {**rest, **{k: d[k] for k in order}})
    assert len(relay.log) == settled, f"{len(relay.log) - settled} batches for an unchanged document"
    assert pat.same(sam, "annotations")


def test_a_teammates_edit_still_lands_while_a_non_row_edit_of_ours_waits_in_the_outbox(tmp_path):
    """A decision record or a plan file we have queued (not a row of a document, so it has no kind or id) once made every incoming batch
    raise: the link dropped, reconnected, was sent the same batch, raised again, for ever; our copy never caught up."""
    pat, sam, relay = start(tmp_path)
    relay.offline(pat)
    pat.p.send_extra([{"doc": "_decisions", "add": [{"target": "general", "fields": {"notes": "n"}, "ts": "2026-11-21T10:00:00Z"}]}])
    pat.p.send_extra([{"doc": "_files", "add": {"name": "A101.pdf", "blob": "b1", "sha256": "x"}}])
    m = copy.deepcopy(sam.docs["model"]); m["estimate_lines"][0]["qty"] = 222; sam.save("model", m)
    a = copy.deepcopy(sam.docs["annotations"]); a["shapes"].append({"id": "s9", "condition_id": "c1", "points": [[2, 2]]}); sam.save("annotations", a)
    relay.back(pat)
    assert pat.docs["model"]["estimate_lines"][0]["qty"] == 222
    assert {s["id"] for s in pat.docs["annotations"]["shapes"]} == {"s1", "s9"}
    assert pat.p.state["last_seq"] == sam.p.state["last_seq"] and not pat.p.state["pending"]
