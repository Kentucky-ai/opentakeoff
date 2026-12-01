"""The Teams client against the real relay (relay/relay.py of Kentuck-AI-Train), not the stand-in.

Skipped unless TEAMS_RELAY_DIR names the folder holding relay.py (see real_relay_harness.py). Same scenarios as test_teams_live_relay.py
that matter on the real protocol, plus the ones the real relay's limits make interesting: message size, replay size, numbering a
resend twice, the 30-day prune (resync), snapshots from a non-sharer, seats and Teams lapsing."""
import copy
import json
import os
import time

import pytest

pytest.importorskip("websockets")
RELAY_DIR = os.getenv("TEAMS_RELAY_DIR", "")
pytestmark = pytest.mark.skipif(not RELAY_DIR, reason="TEAMS_RELAY_DIR is not set (the real relay is not here)")

import teams_sync as T
from test_teams_live_relay import Person, converged, stop, strip, until

if RELAY_DIR:
    from real_relay_harness import RealRelay

PROJECT = "proj-1"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(T.Link, "REFUSED_WAIT", 1.0)
    monkeypatch.setattr(T.Link, "REJOIN_WAIT", 0.5)


@pytest.fixture
def relay(tmp_path):
    r = RealRelay(RELAY_DIR, tmp_path / "relay").start()
    yield r
    r.kill()


def team(tmp_path, relay, n=3):
    people = [Person(tmp_path, f"u{i}", relay, key="ka_test_signin_token_") for i in range(n)]
    for p in people:
        p.link.start()
    assert until(lambda: all(p.p.status == "live" for p in people), 30), [p.p.status for p in people]
    return people


def test_three_people_edit_at_once_and_converge(tmp_path, relay):
    a, b, c = people = team(tmp_path, relay)
    try:
        for i in range(10):
            a.save("annotations", lambda d, i=i: d["shapes"].append({"id": f"a{i}", "condition_id": "c1", "points": [[i, 0], [i, 1]]}))
            b.save("model", lambda d, i=i: d["estimate_lines"].append({"id": f"b{i}", "item": f"Line {i}", "qty": 3, "unit_cost": 0.1 * (i + 1)}))
            c.save("annotations", lambda d, i=i: d["conditions"].append({"id": f"k{i}", "name": f"Cond {i}", "uom": "EA"}))
        assert until(lambda: converged(people), 40)
        assert len(a.docs["annotations"]["shapes"]) == 11 and len(a.docs["model"]["estimate_lines"]) == 11
    finally:
        stop(people)


def test_relay_restart_and_an_offline_user_converge(tmp_path, relay):
    a, b, c = people = team(tmp_path, relay)
    try:
        c.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 1))
        assert until(lambda: converged(people), 30)
        relay.kill()
        assert until(lambda: all(p.p.status != "live" for p in people), 20)
        for i in range(4):
            [a, b, c][i % 3].save("annotations", lambda d, i=i: d["shapes"].append({"id": f"t{i}", "condition_id": "c1", "points": [[i, 0]]}))
        relay.start()
        assert until(lambda: converged(people), 60), [p.p.status for p in people]
        assert len(a.docs["annotations"]["shapes"]) == 5
    finally:
        stop(people)


def test_each_reconnect_presents_the_current_token(tmp_path, relay):
    (a,) = people = team(tmp_path, relay, 1)
    try:
        n = {"i": 0}

        def fresh():
            n["i"] += 1
            return f"ka_rotated_signin_token_{n['i']}"
        a.link.key = fresh
        relay.tokens.update({"ka_rotated_signin_token_1", "ka_rotated_signin_token_2", "ka_rotated_signin_token_3"})
        relay.tokens.discard(a.key)
        relay.drop_connections()
        assert until(lambda: a.p.status == "live" and any(k.startswith("ka_rotated_signin_token_") for k in relay.asked), 40)
    finally:
        stop(people)


def test_teams_lapsing_stops_every_connection_listeners_included_keeps_edits_then_resumes(tmp_path, relay):
    """The relay re-checks open connections on a timer (shortened here): a lapsed company's people are all told teams_required, a silent
    listener included, and the app keeps what they type until Teams is back."""
    a, b = people = team(tmp_path, relay, 2)
    try:
        relay.teams_paid = False
        assert until(lambda: a.p.status == "teams_required" and b.p.status == "teams_required", 20), (a.p.status, b.p.status)   # nobody sent anything
        b.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 9))
        assert len(b.p.state["pending"]) >= 1
        relay.teams_paid = True
        assert until(lambda: converged(people), 40)
        assert a.docs["model"]["estimate_lines"][0]["qty"] == 9
    finally:
        stop(people)


def test_a_member_beyond_the_seats_is_refused_and_an_active_one_is_not_cut_off_when_seats_drop(tmp_path, relay):
    relay.seats = 2
    a, b = people = team(tmp_path, relay, 2)
    extra = Person(tmp_path, "u9", relay, key="ka_test_signin_token_")
    try:
        extra.link.start()
        assert until(lambda: extra.p.status == "seats_full", 20)
        relay.seats = 1                                       # the company drops to one seat: the two people already seen stay
        a.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 5))
        assert until(lambda: converged(people), 30)
        assert a.p.status == "live" and b.p.status == "live"
    finally:
        extra.link.stop()
        stop(people)


def test_a_big_import_and_a_big_replay_reach_a_late_teammate(tmp_path, relay):
    """Messages are limited to 256 KiB (a batch plus its envelope) and one replay message can hold 200 of them."""
    a, late = Person(tmp_path, "u0", relay, key="ka_test_signin_token_"), Person(tmp_path, "u1", relay, key="ka_test_signin_token_")
    a.link.start()
    assert until(lambda: a.p.status == "live", 20)
    try:
        pts = [[i * 1.5, i * 0.25] for i in range(500)]
        for chunk in range(6):                                  # ~ 6 x 150 shapes x ~12 KB
            a.save("annotations", lambda d, chunk=chunk: d["shapes"].extend(
                {"id": f"big{chunk}-{i}", "condition_id": "c1", "points": pts} for i in range(150)))
        assert until(lambda: not a.p.state["pending"], 60)
        assert len(relay.log[PROJECT]) >= 6
        late.link.start()                                       # replays everything in one go
        assert until(lambda: converged([a, late]), 90), (late.p.status, late.p.state["last_seq"])
        assert len(late.docs["annotations"]["shapes"]) == 901
    finally:
        a.link.stop()
        late.link.stop()


def test_a_batch_sent_twice_is_numbered_once_and_the_sender_is_told(tmp_path, relay):
    """The relay de-duplicates by client id: a resend gets {"t":"ops","duplicate":true} with the first number, to the sender only. A
    client that gets that acknowledgement clears its outbox; no copy goes back to an older value."""
    from websockets.sync.client import connect
    a, b = people = team(tmp_path, relay, 2)
    try:
        a.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 5))
        assert until(lambda: converged(people), 20)
        first = relay.log[PROJECT][-1]
        b.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 6))                     # a newer value
        assert until(lambda: converged(people), 20)
        with connect(relay.url + f"/v1/live?project={PROJECT}", additional_headers={"Authorization": f"Bearer {a.key}", "X-KA-Member": "u0@example.test"}) as ws:
            ws.recv()
            ws.send(json.dumps({"t": "ops", "id": first["id"], "ops": first["ops"]}))               # the old batch again
            reply = json.loads(ws.recv(timeout=5))
        assert reply["duplicate"] is True and reply["items"][0]["seq"] == first["seq"]
        assert [i["seq"] for i in relay.log[PROJECT] if i["id"] == first["id"]] == [first["seq"]]
        assert until(lambda: converged(people), 20) and a.docs["model"]["estimate_lines"][0]["qty"] == 6
    finally:
        stop(people)


def test_our_own_resend_gets_the_duplicate_acknowledgement_and_clears_the_outbox(tmp_path, relay):
    """A batch the relay already numbered but whose broadcast the app never saw: the app sends it again, the relay answers
    duplicate:true with the first number, and the batch leaves the outbox once."""
    (a,) = people = team(tmp_path, relay, 1)
    try:
        a.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 5))
        assert until(lambda: not a.p.state["pending"], 20)
        item = relay.log[PROJECT][-1]
        a.p.state["pending"].append({"id": item["id"], "ops": item["ops"]})        # as if the acknowledgement had been lost
        a.p.state["last_seq"] -= 1                                                 # ...and the numbered copy never seen
        a.p.state["seen_ids"] = [i for i in a.p.state.get("seen_ids", []) if i != item["id"]]
        a.p.flush()
        assert until(lambda: not a.p.state["pending"], 20), a.p.state["pending"]
        assert len([i for i in relay.log[PROJECT] if i["id"] == item["id"]]) == 1
        assert a.docs["model"]["estimate_lines"][0]["qty"] == 5
    finally:
        stop(people)


def test_too_far_behind_rejoins_from_a_snapshot_sent_by_a_non_sharer(tmp_path, relay, monkeypatch):
    a, b, c = people = team(tmp_path, relay)
    try:
        c.link.stop()                                            # c goes away before the team's edits
        assert until(lambda: c.p.status != "live", 10)
        a.save("model", lambda d: d["estimate_lines"][0].__setitem__("unit_cost", 9.0))
        a.save("model", lambda d: d["estimate_lines"].append({"id": "e2", "item": "Base", "qty": 20, "unit_cost": 1.5}))
        assert until(lambda: converged([a, b]), 30)
        a.save("model", lambda d: d["estimate_lines"][0].__setitem__("qty", 77))
        b.save("model", lambda d: d["estimate_lines"].append({"id": "e3", "item": "Tile", "qty": 5, "unit_cost": 2.0}))
        assert until(lambda: converged([a, b]), 30)
        c.save("model", lambda d: d["estimate_lines"][0].__setitem__("unit_cost", 7.0))              # held by c
        # b (not the sharer) uploads a snapshot of the team's state at its number
        seq = b.p.state["last_seq"]
        blob = relay.upload_blob(PROJECT, b.key, "u1@example.test", json.dumps({"annotations": b.docs["annotations"], "model": b.docs["model"]}).encode())
        b.link._send({"t": "snapshot", "blob": blob["id"], "seq": seq})
        assert until(lambda: relay.head(PROJECT)["snapshot_seq"] == seq, 10)
        relay.forget_before(seq)                                 # the 30-day prune: only the newest edit is kept
        state = {}

        def rejoin():
            head = relay.head(PROJECT)
            state["head"] = head
            data = json.loads(relay.http("GET", f"/v1/blobs/{PROJECT}/{head['snapshot']}", c.key, "u2@example.test"))
            c.p.adopt_snapshot({n: data.get(n) for n in T.DOCS}, head["snapshot_seq"])
        c.p.rejoin = rejoin
        c.link = T.Link(c.p, c.key, "u2@example.test", "u2", url=relay.url).start()
        assert until(lambda: converged(people), 60), [p.p.status for p in people]
        assert state["head"]["snapshot_seq"] == seq
        line = a.docs["model"]["estimate_lines"][0]
        assert line["unit_cost"] == 7.0 and line["qty"] == 77 and {l["id"] for l in a.docs["model"]["estimate_lines"]} == {"e1", "e2", "e3"}
        assert [n["field"] for n in a.p.state.get("notices", [])] == ["unit_cost"]
    finally:
        stop(people)


def test_one_row_larger_than_a_message_is_flagged_and_does_not_wedge_the_rest(tmp_path, relay):
    """The relay refuses a message over 256 KiB (and says too_large). A single row that big used to sit first in the outbox forever,
    holding every later edit back."""
    a, b = people = team(tmp_path, relay, 2)
    try:
        a.save("annotations", lambda d: d["shapes"].append({"id": "huge", "condition_id": "c1", "points": [[i, 0.5] for i in range(30000)]}))
        assert any(n.get("kind") == "too_large" for n in a.p.state["notices"]) and not a.p.state["pending"]
        a.save("annotations", lambda d: d["shapes"].append({"id": "small", "condition_id": "c1", "points": [[0, 0]]}))
        assert until(lambda: any(s["id"] == "small" for s in b.docs["annotations"]["shapes"]), 20)
        assert a.p.status == "live" and not any(s["id"] == "huge" for s in b.docs["annotations"]["shapes"])
    finally:
        stop(people)


def test_blobs_roundtrip_expire_to_404_and_survive_a_relay_blip(tmp_path, relay, monkeypatch):
    """The app's HTTP side against the real relay: upload and fetch a plan, a vanished blob is a 404 the app reads as 'expired', and
    an upload that meets a restarting relay is retried."""
    import hashlib
    import threading

    import teams_api
    from fastapi import HTTPException
    monkeypatch.setattr(T, "RELAY_URL", relay.url)
    key, member = "ka_test_blob_signin_token", "u0@example.test"
    relay.tokens.add(key)
    data = os.urandom(3_000_000)
    blob = json.loads(teams_api._http("POST", f"/v1/blobs/{PROJECT}?name=plan.pdf", key, member, data, timeout=60))
    assert blob["sha256"] == hashlib.sha256(data).hexdigest()
    assert teams_api._http("GET", f"/v1/blobs/{PROJECT}/{blob['id']}", key, member) == data
    db = relay._db()
    db.execute("DELETE FROM blobs WHERE id=?", (blob["id"],))      # what the 14-day sweep does
    db.commit()
    db.close()
    with pytest.raises(HTTPException) as e:
        teams_api._http("GET", f"/v1/blobs/{PROJECT}/{blob['id']}", key, member)
    assert e.value.status_code == 404
    monkeypatch.setattr(teams_api, "RETRY_WAITS", (0.5, 1, 2, 3, 5))
    relay.kill()
    threading.Timer(2.0, relay.start).start()
    again = json.loads(teams_api._http_retry("POST", f"/v1/blobs/{PROJECT}?name=plan.pdf", key, member, data, timeout=60))
    assert teams_api._http("GET", f"/v1/blobs/{PROJECT}/{again['id']}", key, member) == data


# ------------------------------------------------------------------------------------------------ the app's routes against the real relay
@pytest.fixture
def app_world(tmp_path, monkeypatch, relay):
    from fastapi.testclient import TestClient

    import config
    import kentucky_ai
    import main
    import store
    import teams_api
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "WORKSPACE_DIR", str(tmp_path / "ws"))
    monkeypatch.setattr(T, "RELAY_URL", relay.url)
    monkeypatch.setattr(teams_api, "_links", {})
    monkeypatch.setattr(teams_api, "_projects", {})
    pid = "p1"
    (tmp_path / "projects" / pid).mkdir(parents=True)
    (tmp_path / "projects" / pid / "project.json").write_text(json.dumps({"id": pid, "name": "Maple Court"}))
    relay.tokens.add("ka_app_signin_token_0001")
    state = {"on": True}

    def view(force=False):
        on = state["on"]
        return {"signed_in": True, "account": {"email": "pat@example.test", "name": "Pat"},
                "features": {n: (on if n == "teams" else False) for n in kentucky_ai.FEATURES},
                "teams": {"seats": 3, "seats_used": 1} if on else None, "error": None}
    monkeypatch.setattr(kentucky_ai, "me", view)
    monkeypatch.setattr(kentucky_ai, "access_token", lambda: "ka_app_signin_token_0001")
    client = TestClient(main.app)
    client.put("/api/teams/me", json={"email": "pat@example.test", "name": "Pat"})
    from test_teams_api_sweep import add_plan
    add_plan(client, pid)
    yield client, relay, state, pid
    for link in list(teams_api._links.values()):
        link.stop()


def _team(client, pid):
    return client.get(f"/api/projects/{pid}/team").json()


def test_storage_is_reported_and_over_quota_blocks_nothing(app_world):
    import teams_api
    client, relay, state, pid = app_world
    relay.storage = {"state": "active", "quota_bytes": 10_000_000_000}
    teams_api._storage.update(at=0.0, value=None)
    assert client.post(f"/api/projects/{pid}/team/share").status_code == 200       # uploads the plans and a snapshot
    teams_api._storage.update(at=0.0, value=None)
    t = client.get("/api/teams").json()
    assert t["storage"]["state"] == "active" and t["storage"]["used_bytes"] > 0 and t["storage"]["text"].endswith("of 10.0 GB used")
    relay.storage = {"state": "active", "quota_bytes": 1000}                       # far over what is included
    time.sleep(1.5)                                                                # the relay caches the platform's answer (shortened to 1 s here)
    teams_api._storage.update(at=0.0, value=None)
    t = client.get("/api/teams").json()
    assert t["storage"]["text"].startswith("Over by ") and "billed $1 per extra 25 GB" in t["storage"]["text"]
    assert until(lambda: _team(client, pid)["status"] == "live", 20)               # nothing is blocked


def test_read_only_closes_live_editing_keeps_local_work_and_still_downloads(app_world, tmp_path, monkeypatch):
    import store
    import teams_api
    client, relay, state, pid = app_world
    monkeypatch.setattr(T.Link, "REFUSED_WAIT", 1.0)
    relay.storage = {"state": "active", "quota_bytes": 25_000_000_000}
    assert client.post(f"/api/projects/{pid}/team/share").status_code == 200
    assert until(lambda: _team(client, pid)["status"] == "live", 20)
    # a teammate's plan, in the team's snapshot manifest
    from test_teams_api_sweep import _teammate_pdf
    data = _teammate_pdf()
    blob = relay.upload_blob(pid, "ka_app_signin_token_0001", "sam@example.test", data)
    snap0 = relay.head(pid)
    old = json.loads(relay.http("GET", f"/v1/blobs/{pid}/{snap0['snapshot']}", "ka_app_signin_token_0001", "pat@example.test"))
    snap = relay.upload_blob(pid, "ka_app_signin_token_0001", "sam@example.test", json.dumps({**old, "files": [
        {"name": "A-201.pdf", "sha256": blob["sha256"], "blob": blob["id"], "document_type": "drawing", "by_name": "Sam"}]}).encode())
    from websockets.sync.client import connect
    with connect(relay.url + f"/v1/live?project={pid}", additional_headers={"Authorization": "Bearer ka_app_signin_token_0001", "X-KA-Member": "sam@example.test"}) as ws:
        ws.recv()
        ws.send(json.dumps({"t": "snapshot", "blob": snap["id"], "seq": relay.head(pid)["seq"]}))
        time.sleep(0.5)
    # the company cancels: read-only for 30 days
    relay.storage = {"state": "read_only", "deletes_at": "2026-12-20T00:00:00Z"}
    state["on"] = False
    assert until(lambda: _team(client, pid)["status"] == "teams_required", 20)       # closed by the relay's timer, the app sent nothing
    teams_api._storage.update(at=0.0, value=None)
    off = client.get("/api/teams").json()
    assert off["on"] is False and off["storage"]["state"] == "read_only" and "read-only until 2026-12-20" in off["storage"]["text"]
    from conftest import put_ann
    assert put_ann(client, {"conditions": [{"id": "c1", "name": "Carpet", "uom": "SF"}], "shapes": [{"id": "s9", "condition_id": "c1", "points": [[0, 0], [1, 1]]}]}, pid).status_code == 200
    assert _team(client, pid)["pending"] >= 1                                         # kept here
    src = tmp_path / "src"
    src.mkdir()
    (src / "later.pdf").write_bytes(_teammate_pdf() + b"\n%later")
    (store.PROJECTS_DIR / pid / "source").mkdir(parents=True, exist_ok=True)
    (store.PROJECTS_DIR / pid / "source" / "later.pdf").write_bytes((src / "later.pdf").read_bytes())
    teams_api.note_plans(pid, [{"name": "later.pdf", "document_type": "drawing"}], store.PROJECTS_DIR / pid / "source")
    assert until(lambda: [f["name"] for f in teams_api._project(pid).state.get("unshared", [])] == ["later.pdf"], 20)   # the real 403 read_only
    r = client.post(f"/api/projects/{pid}/team/plans/download")
    assert r.status_code == 200 and r.json()["downloaded"] == ["A-201.pdf"], r.text
    # Teams is back
    relay.storage = {"state": "active", "quota_bytes": 25_000_000_000}
    state["on"] = True
    assert until(lambda: _team(client, pid)["status"] == "live" and _team(client, pid)["pending"] == 0, 60), _team(client, pid)
    assert any(o.get("id") == "s9" for i in relay.log[pid] for o in i["ops"])
    teams_api._retry_unshared(pid)
    assert until(lambda: any((o.get("add") or {}).get("name") == "later.pdf" for i in relay.log[pid] for o in i["ops"]), 30)
