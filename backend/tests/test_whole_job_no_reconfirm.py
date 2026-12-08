"""An approved job runs to the end (owner, live walkthrough 2026-12-04): "trace everything" was answered "I'll do it in
batches ... unless you want a different order", and asked again when he repeated it. A whole-job instruction is the
approval; a reply that stops to ask whether to keep going goes back once to keep going; the paid-model price gate
fires once, never twice."""
from __future__ import annotations

from agent_core import loop
from agent_core.registry import Context, approves, whole_job_ask
from tests.test_agent_core import Scripted


def _schema(n):
    return {"name": n, "description": n, "input_schema": {"type": "object", "properties": {}}}


def test_whole_job_words():
    for said in ("trace everything", "trace everything ill assign finish later", "do all the sheets",
                 "take off every room", "keep going with the rest", "Trace the whole building"):
        assert whole_job_ask(said), said
    for said in ("trace room 101", "what is the floor in 105?", "don't trace everything", "do a floor takeoff"):
        assert not whole_job_ask(said), said


def test_price_gate_fires_once_then_the_repeated_instruction_is_the_yes():
    quote = [{"role": "user", "content": "trace everything"},
             {"role": "assistant", "content": "Running the floor model costs $1.00 a sheet (about $12.00). OK to run it?"}]
    assert not approves("trace everything")                      # first time: the gate quotes the price
    assert approves("trace everything", quote)                   # said again after the quote: approved, no second ask
    assert not approves("trace everything", [{"role": "assistant", "content": "Traced 4 rooms on A100."}])
    assert not approves("no, don't trace everything", quote)


def test_trace_everything_keeps_going_instead_of_asking():
    calls = []

    def runner(name, args):
        calls.append(name)
        return {"json": {"ok": True, "proposed": 1}}
    ctx = Context(project_id="p1", local_runner=runner, catalogue_source=lambda: ([], {}),
                  local_schemas=[_schema(n) for n in ("takeoff_method", "propose_takeoff", "get_sheet_vectors")])
    model = Scripted([
        [("tool", "propose_takeoff", {"batch": 1})],
        [("text", "Traced 4 units. That's a lot of rooms, so I'll do it in batches. Should I keep going with the north "
                  "row, or wait until you have the finishes?")],
        [("tool", "propose_takeoff", {"batch": 2})],
        [("text", "Traced every room on A100 (12 rooms). Open question: patio closets carried as unit floor.")]])
    out = loop.run("trace everything ill assign finish later", [], ctx, client=model)
    assert calls == ["propose_takeoff", "propose_takeoff"]
    assert any(loop.CONTINUE_NUDGE in str(m.get("content")) for m in model.requests[2]["messages"])
    assert loop.asks_to_continue("**Still to do:** trace each unit room by room.")
    assert out["reply"].startswith("Traced every room")
    assert "should i keep going" not in out["reply"].lower()


def test_a_whole_job_ask_gets_the_bigger_round_budget():
    model = Scripted([[("tool", "takeoff_method", {"n": i})] for i in range(100)])
    ctx = Context(project_id="p1", local_runner=lambda n, a: {"json": {"ok": True}}, catalogue_source=lambda: ([], {}),
                  local_schemas=[_schema("takeoff_method")])
    loop.run("trace everything", [], ctx, client=model)
    assert loop.TAKEOFF_ROUNDS < len(model.requests) <= loop.WHOLE_JOB_ROUNDS


def test_a_plain_question_is_not_nudged():
    ctx = Context(project_id="p1", local_runner=lambda n, a: {"json": {"ok": True}}, catalogue_source=lambda: ([], {}),
                  local_schemas=[_schema("propose_takeoff")])
    model = Scripted([[("text", "Should I keep going with the north row?")]])
    out = loop.run("trace room 101", [], ctx, client=model)
    assert len(model.requests) == 1 and out["reply"].startswith("Should I")


def test_a_scoped_takeoff_that_stops_mid_sheet_is_sent_back_once():
    # 2026-12-07 AC102: a takeoff turn that ends "Still to place ... Say continue" finishes the sheet without a second
    # prompt, even when the person did not ask for the whole job
    ctx = Context(project_id="p1", local_runner=lambda n, a: {"json": {"ok": True}}, catalogue_source=lambda: ([], {}),
                  local_schemas=[_schema("propose_takeoff")])
    model = Scripted([[("text", 'Still to place on AC102: 100 Lobby, 102, 103. Say "continue" and I will trace them.')],
                      [("text", "Placed rooms 100, 102 and 103 on AC102.")]])
    out = loop.run("trace the rooms on AC102", [], ctx, client=model)
    assert len(model.requests) == 2 and out["reply"].startswith("Placed")
