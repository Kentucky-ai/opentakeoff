"""Trade check 2026-11-21 (painting, local full stack): a traced room could not be proposed ("I have no
propose_candidates tool in this session"), a result's own "next" named tools the model could not call, and a text-only
model was handed image tools and its turn refused by the platform ("This model does not take images.")."""
from __future__ import annotations

from types import SimpleNamespace

from agent_core import loop, vision
from agent_core.registry import Context

SCHEMAS = [{"name": n, "description": d, "input_schema": {"type": "object", "properties": {}}} for n, d in (
    ("room_facts", "One room by number."),
    ("trace_room", "Trace one room from a seed; returns a candidate id."),
    ("propose_candidates", "Place candidate ids on the canvas as pending proposals."),
    ("get_candidates_image", "A picture of candidates."),
    ("wall_finish_takeoff", "Wall finishes of one sheet."),
    ("elevation_wall_area", "Faces on an elevation sheet."))]


class Scripted:
    def __init__(self, steps, model="scripted"):
        self.steps, self.requests, self.messages, self.model = list(steps), [], self, model

    def create(self, **kwargs):
        self.requests.append(kwargs)
        step = self.steps.pop(0) if self.steps else [("text", "done")]
        blocks = [SimpleNamespace(type="tool_use", id=f"c{len(self.requests)}_{i}", name=p[1], input=p[2]) if p[0] == "tool"
                  else SimpleNamespace(type="text", text=p[1]) for i, p in enumerate(step)]
        return SimpleNamespace(content=blocks, usage=SimpleNamespace(input_tokens=1, output_tokens=1))


def _ctx(results, calls):
    def run(name, args):
        calls.append(name)
        return {"json": results.get(name, {"ok": True})}
    return Context(project_id="p1", user_message="", approved=False, local_runner=run,
                   catalogue_source=lambda: ([], {}), model_invoker=lambda e, i: {}, local_schemas=SCHEMAS)


def _offered(model, i):
    return {t["name"] for t in model.requests[i]["tools"]}


def test_a_traced_room_can_be_proposed_in_the_same_turn(monkeypatch):
    monkeypatch.setattr(vision, "sees_images", lambda m: True)
    calls = []
    model = Scripted([[("tool", "trace_room", {})], [("tool", "propose_candidates", {})], [("text", "Proposed C102.")]])
    loop.run("trace C102", [], _ctx({"trace_room": {"status": "ok", "candidate_id": "cand_1"}}, calls), client=model)
    # a takeoff ask ("trace C102") gets the whole hand-trace kit from step 1 (live walkthrough 2026-12-03)
    assert "propose_candidates" in _offered(model, 1)
    assert calls == ["trace_room", "propose_candidates"]


def test_a_tool_a_result_names_next_is_callable(monkeypatch):
    monkeypatch.setattr(vision, "sees_images", lambda m: True)
    calls = []
    model = Scripted([[("tool", "wall_finish_takeoff", {})], [("text", "ok")]])
    loop.run("walls", [], _ctx({"wall_finish_takeoff": {"status": "no_rooms", "next": "Call elevation_wall_area on it."}}, calls),
             client=model)
    assert "elevation_wall_area" in _offered(model, 1)


def test_a_text_only_model_is_never_handed_image_tools(monkeypatch):
    monkeypatch.setattr(vision, "_platform_models", lambda: {"deepseek-chat": {"vision": False}, "seer": {"vision": True}})
    assert vision.sees_images("deepseek-chat") is False and vision.sees_images("seer") is True
    calls = []
    model = Scripted([[("tool", "trace_room", {})], [("tool", "get_candidates_image", {})], [("text", "ok")]], model="deepseek-chat")
    loop.run("look at the candidates", [], _ctx({"trace_room": {"status": "ok"}}, calls), client=model)
    assert all("get_candidates_image" not in _offered(model, i) for i in range(len(model.requests)))
    assert calls == ["trace_room"]            # the image call was answered with the note, never run
    sent = model.requests[2]["messages"][-1]["content"]
    assert any("reads text only" in str(b.get("content")) for b in sent)


def test_without_a_platform_answer_the_local_list_decides(monkeypatch):
    monkeypatch.setattr(vision, "_platform_models", lambda: {})
    assert vision.sees_images("deepseek-chat") is False
    assert vision.sees_images("claude-sonnet-5-5") is True
    assert vision.sees_images("") is True


def test_a_refused_request_is_not_called_an_outage():
    # live 2026-11-21: the platform's 400 "This model does not take images." read "the model provider did not complete"
    import httpx
    import chat_runtime
    from agent_runtime.cerebras_provider import provider_failure

    def failure(status, body):
        e = Exception()
        e.status_code = status
        e.response = httpx.Response(status, json=body, request=httpx.Request("POST", "http://ka.invalid/v1/chat/completions"))
        return provider_failure(e, "request failed; no tool calls from this response ran")

    code, msg = chat_runtime.classify_error(failure(400, {"error": {"code": "vision_not_supported", "message": "x"}}))
    assert code == "model_cannot_see_images" and "can't read images" in msg
    code, msg = chat_runtime.classify_error(failure(400, {"error": {"code": "something_new", "message": "<b>secret</b>"}}))
    # the canonical refusal code and words (flooring 675579b2), with its status; the body's text is never shown
    assert code == "error" and "refused this model request (400)" in msg and "secret" not in msg
    assert chat_runtime.classify_error(failure(429, {}))[0] == "rate_limited"
    assert chat_runtime.classify_error(failure(500, {}))[0] == "service_error"   # QA 2026-11-30: "Kentucky AI had a problem, try again"



def test_a_reply_that_claims_a_change_no_tool_made_is_corrected(monkeypatch):
    # live 2026-11-21: "Done — the duplicate C102 ring is on the canvas as pencil, ready for you to dismiss" with no tool
    # call in the turn; the canvas was unchanged
    monkeypatch.setattr(vision, "sees_images", lambda m: True)
    claim = "Done — the duplicate C102 ring is on the canvas as pencil, ready for you to dismiss."
    model = Scripted([[("text", claim)], [("text", "I have not traced or proposed anything in this turn. Shall I run it now?")]])
    out = loop.run("propose it again", [], _ctx({}, []), client=model)
    assert out["reply"].startswith("I have not traced") and len(model.requests) == 2
    stubborn = Scripted([[("text", claim)], [("text", claim)]])
    out = loop.run("propose it again", [], _ctx({}, []), client=stubborn)
    assert out["reply"].startswith("I didn't change anything in this turn")
    assert not loop.claims_action("Nothing was proposed and nothing was written.")
    assert loop.claims_action("Proposal: 1 shape under RM-FLOOR.")


def test_a_real_write_is_not_second_guessed(monkeypatch):
    monkeypatch.setattr(vision, "sees_images", lambda m: True)
    model = Scripted([[("tool", "propose_candidates", {})], [("text", "C102 is on the canvas as pencil for your review.")]])
    out = loop.run("propose C102", [], _ctx({"propose_candidates": {"proposed_count": 1}}, []), client=model)
    assert out["reply"].startswith("C102 is on the canvas") and len(model.requests) == 2
