"""The plan index's routed answer reaches the model before its first call (platform verification 2026-11-30: a note the
index held word for word was searched in the drawings' text eight times and answered "not found")."""
from agent_core import loop


def test_a_note_ask_hands_the_index_answer_over(monkeypatch):
    from agent_v2 import record
    monkeypatch.setattr(record, "vocab", lambda pid: [])
    monkeypatch.setattr(record, "classify", lambda m, v, project_id=None: {"class": "lookup", "op": "note_facts", "arg": m})
    monkeypatch.setattr(record, "_answer", lambda pid, op, arg, args: {"status": "ok", "notes": [{"number": "5", "text": "5. ALL NEW LIGHT FIXTURES"}]})
    name, res = loop._index_first("p1", "What does note 5 under General Notes on E0.01 say?")
    assert name == "index_note_facts" and res["json"]["notes"][0]["number"] == "5" and "plan index" in res["json"]["from"]


def test_a_looser_fallback_or_a_miss_is_left_to_the_model(monkeypatch):
    from agent_v2 import record
    monkeypatch.setattr(record, "vocab", lambda pid: [])
    monkeypatch.setattr(record, "classify", lambda m, v, project_id=None: {"class": "lookup", "op": "schedule_facts", "arg": m})
    monkeypatch.setattr(record, "_answer", lambda pid, op, arg, args: {"status": "ok", "_op": "product_facts", "mentions": []})
    assert loop._index_first("p1", "the fixture basis of design 10.15") is None
    monkeypatch.setattr(record, "_answer", lambda pid, op, arg, args: {"status": "not_in_record"})
    assert loop._index_first("p1", "the fixture basis of design 10.15") is None
    monkeypatch.setattr(record, "classify", lambda m, v, project_id=None: {"class": "action", "op": "run_takeoff"})
    assert loop._index_first("p1", "take off the doors") is None
    assert loop._index_first("", "what does note 5 say") is None


def test_a_failing_router_never_fails_the_turn(monkeypatch):
    from agent_v2 import record

    def boom(*a, **k):
        raise RuntimeError("no record")
    monkeypatch.setattr(record, "vocab", boom)
    assert loop._index_first("p1", "what does note 5 say") is None
