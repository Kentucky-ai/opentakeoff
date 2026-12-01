"""Interaction event stream (capture v4, Phase 2) — the per-session JSONL sink
behind POST /api/projects/{id}/events. Best-effort semantics throughout:
malformed events are skipped (never a 500), pricing-smelling events trip the
dollar regex, session ids are path-validated, and a runaway session goes
write-only-void at 32MB. No Claude, no network."""
import json
import threading

import pytest
from fastapi.testclient import TestClient

import canvas_events
import config
import main
import store

SID = "ses_abc123_x1y2"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    return TestClient(main.app), tmp_path


def _ev(i=0, **kw):
    return {"seq": i + 1, "sid": SID, "project": "p1", "sheet": "A1.pdf",
            "ts": "2026-07-18T00:00:00.000Z", "t": 1234.5 + i, "v": 1,
            "e": "tool_select", "p": {"tool": "area", "prev": "select", "via": "key"}, **kw}


def _rows(tmp, sid=SID):
    p = tmp / "p1" / "events" / f"{sid}.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def test_append_writes_session_file_with_actor_and_srv_ts(client):
    c, tmp = client
    r = c.post("/api/projects/p1/events", json={"sid": SID, "events": [_ev(0), _ev(1)]})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["appended"] == 2 and body["dropped"] == 0
    rows = _rows(tmp)
    assert len(rows) == 2
    assert rows[0]["e"] == "tool_select" and rows[0]["seq"] == 1
    # server folds the signed-in actor + srv_ts into each event
    assert rows[0]["actor"] == "Pat Manager" and rows[0]["srv_ts"]
    assert rows[1]["srv_ts"] == rows[0]["srv_ts"]   # one batch, one stamp


def test_actor_folds_from_function_arg(client):
    _, tmp = client
    out = canvas_events.append_events("p1", SID, [_ev()], actor="sam")
    assert out["appended"] == 1
    assert _rows(tmp)[0]["actor"] == "sam"


def test_session_id_regex_rejects_traversal_and_junk(client):
    c, _ = client
    for bad in ("../../etc/passwd", "ses_abc123_x1y2/../evil", "ses_ABC123_x1y2",
                "ses_ab_x", "labels", "", "ses_abc123_", "ses__x1y2"):
        with pytest.raises(ValueError):
            canvas_events.append_events("p1", bad, [_ev()])
        r = c.post("/api/projects/p1/events", json={"sid": bad, "events": [_ev()]})
        assert r.status_code == 400, bad
    # bad project id → ValueError at the function, 404 at the endpoint
    with pytest.raises(ValueError):
        canvas_events.append_events("../p1", SID, [_ev()])
    assert c.post("/api/projects/none-such/events",
                  json={"sid": SID, "events": [_ev()]}).status_code == 404


def test_batch_event_cap_truncates_and_counts(client):
    _, tmp = client
    out = canvas_events.append_events("p1", SID, [_ev(i) for i in range(510)])
    assert out["appended"] == canvas_events.MAX_BATCH_EVENTS
    assert out["dropped"] == 10
    assert len(_rows(tmp)) == 500


def test_batch_body_cap_413(client):
    c, _ = client
    fat = [_ev(i, p={"blob": "x" * 4000}) for i in range(300)]   # >1MB serialized
    r = c.post("/api/projects/p1/events", json={"sid": SID, "events": fat})
    assert r.status_code == 413


def test_32mb_session_refuses_silently(client):
    c, tmp = client
    p = tmp / "p1" / "events" / f"{SID}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("wb") as fh:
        fh.truncate(canvas_events.MAX_SESSION_BYTES)   # sparse — st_size at the cap
    r = c.post("/api/projects/p1/events", json={"sid": SID, "events": [_ev(0), _ev(1)]})
    assert r.status_code == 200   # silent drop — never an error a runaway client retries
    body = r.json()
    assert body["ok"] is True and body["appended"] == 0 and body["dropped"] == 2
    assert p.stat().st_size == canvas_events.MAX_SESSION_BYTES   # nothing was written


def test_dollar_tripwire_skips_priced_events(client):
    _, tmp = client
    events = [
        _ev(0),
        _ev(1, p={"note": "unit price check"}),
        _ev(2, p={"amount": "$500 total"}),
        _ev(3, p={"note": "USD conversion"}),
        _ev(4, p={"note": "cost code"}),
        _ev(5, p={"note": "the crossing costs nothing"}),   # substring still trips — deliberate paranoia
        _ev(6),
    ]
    out = canvas_events.append_events("p1", SID, events)
    assert out["appended"] == 2 and out["dropped"] == 5
    assert all("price" not in json.dumps(r).lower() for r in _rows(tmp))


def test_malformed_events_skipped_never_500(client):
    c, tmp = client
    r = c.post("/api/projects/p1/events",
               json={"sid": SID, "events": [42, "junk", None, [1, 2], _ev(0)]})
    assert r.status_code == 200
    body = r.json()
    assert body["appended"] == 1 and body["dropped"] == 4
    assert len(_rows(tmp)) == 1
    # non-JSON-serializable dicts (function-level — JSON transport can't make these)
    out = canvas_events.append_events("p1", SID, [{"e": "x", "p": {"raw": b"\x00"}}, _ev(1)])
    assert out["appended"] == 1 and out["dropped"] == 1
    # events missing → 200 with nothing appended
    assert c.post("/api/projects/p1/events", json={"sid": SID}).json()["appended"] == 0


def test_append_under_lock_two_threads_interleave_cleanly(client):
    _, tmp = client
    N = 40

    def bank(tag):
        for i in range(N):
            canvas_events.append_events("p1", SID, [_ev(i, e=f"burst_{tag}"), _ev(i, e=f"burst_{tag}")])

    t1 = threading.Thread(target=bank, args=("a",))
    t2 = threading.Thread(target=bank, args=("b",))
    t1.start(); t2.start(); t1.join(); t2.join()
    rows = _rows(tmp)   # _rows json-parses every line — a torn line would raise
    assert len(rows) == 2 * N * 2
    assert sum(1 for r in rows if r["e"] == "burst_a") == 2 * N
    assert sum(1 for r in rows if r["e"] == "burst_b") == 2 * N


def test_summary_endpoint(client):
    c, _ = client
    # empty project → zeros
    r = c.get("/api/projects/p1/events/summary")
    assert r.status_code == 200
    assert r.json() == {"sessions": 0, "events": 0, "bytes": 0, "last_ts": None}
    # two sessions, three + one events
    c.post("/api/projects/p1/events", json={"sid": SID, "events": [_ev(i) for i in range(3)]})
    c.post("/api/projects/p1/events", json={"sid": "ses_zz99_abc", "events": [_ev(0)]})
    out = c.get("/api/projects/p1/events/summary").json()
    assert out["sessions"] == 2 and out["events"] == 4
    assert out["bytes"] > 0 and out["last_ts"] is not None
    # unknown project → 404
    assert c.get("/api/projects/none-such/events/summary").status_code == 404
