"""agent_core: the one registry (app tools + the Kentucky AI catalogue), argument repair, the generic detection adapter
and the bounded loop, on a scripted model and the fictional evaluation world (no network, no model)."""
from __future__ import annotations

import json

from types import SimpleNamespace

import pytest

from agent_core import adapter, catalogue, loop
from agent_core.registry import Context, Registry, approves
from agent_core.repair import lenient_json, repair_arguments
from agent_eval import tasks as T, world as W

SCHEMAS = [
    {"name": "room_facts", "description": "One room by number: finishes, area.",
     "input_schema": {"type": "object", "properties": {"room": {"type": "string", "minLength": 1},
                                                       "topic": {"type": "string", "enum": ["floor", "base"]}},
                      "required": ["room"]}},
    {"name": "estimate_summary", "description": "The bid totals.",
     "input_schema": {"type": "object", "properties": {"line_limit": {"type": "integer", "minimum": 1, "maximum": 10}}}},
    {"name": "export_proposal", "description": "Render the client-facing proposal PDF.",
     "input_schema": {"type": "object", "properties": {"format": {"type": "string", "enum": ["pdf", "html"]}}}},
    {"name": "add_condition", "description": "Create a canvas condition.",
     "input_schema": {"type": "object", "properties": {"tag": {"type": "string"}, "trade": {"type": "string"},
                                                       "measure_kind": {"type": "string"}}, "required": ["tag"]}},
    {"name": "propose_takeoff", "description": "Propose pencil shapes.",
     "input_schema": {"type": "object", "properties": {"shapes": {"type": "array"}}, "required": ["shapes"]}},
]


def _ctx(world, message="", models=None, can_add=False):
    cat = W.catalogue(world.models if models is None else models, can_add=can_add)
    return Context(project_id="p1", user_message=message, approved=approves(message),
                   local_runner=lambda n, a: world.run(n, a), catalogue_source=lambda: catalogue.parse(cat),
                   model_invoker=lambda e, i: W.invoke_path(world, e, i), local_schemas=SCHEMAS)


# ── repair ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_lenient_json_reads_what_weak_models_send():
    assert lenient_json("{'room': '101', 'topic': 'floor',}") == {"room": "101", "topic": "floor"}
    assert lenient_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert lenient_json("{flag: True, n: None}") == {"flag": True, "n": None}
    with pytest.raises(ValueError):
        lenient_json("not json at all")


def test_repair_fixes_near_misses_and_names_what_it_cannot():
    schema = SCHEMAS[0]["input_schema"]
    fixed, notes, problem = repair_arguments(schema, '{"room": 101, "topic": "FLOOR"}')
    assert problem == "" and fixed == {"room": "101", "topic": "floor"} and notes
    fixed, notes, problem = repair_arguments(SCHEMAS[1]["input_schema"], {"line_limit": "5", "junk": 1})
    assert problem == "" and fixed == {"line_limit": 5}
    _, _, problem = repair_arguments(schema, {"topic": "floor"})
    assert "room" in problem


# ── the generic adapter ──────────────────────────────────────────────────────────────────────────────────────────────

def test_adapter_turns_any_geometry_into_suggestions():
    answer = {"image": {"width": 1000, "height": 500}, "predictions": [
        {"label": "head", "sheet": "FP1", "point": [500, 250], "score": 0.9},
        {"class": "head", "sheet": "FP1", "bbox": [0.1, 0.1, 0.3, 0.3]},
        {"class": "room", "sheet": "A1", "polygon": [[0, 0], [0.5, 0], [0.5, 0.5]], "area_sf": 120},
        {"class": "curb", "sheet": "C1", "polyline": [[0, 0], [1, 1]], "length_lf": 40},
        {"class": "curb", "sheet": "C1", "length_lf": 12.5}]}
    sugs = adapter.suggestions(answer)
    assert [s["measure_role"] for s in sugs] == ["count", "count", "floor_area", "linear", "linear"]
    assert sugs[0]["verts_norm"] == [[0.5, 0.5]] and sugs[1]["verts_norm"] == [[0.2, 0.2]]
    totals = adapter.summarize(sugs)
    assert totals["head"]["total"] == 2 and totals["curb"]["total"] == 52.5 and totals["room"]["unit"] == "SF"


def test_adapter_places_one_condition_per_class_as_pencil():
    world = W.World()
    sugs = adapter.suggestions({"detections": [{"class": "x", "sheet": "s#1", "point": [0.1, 0.1]}] * 3})
    out = adapter.place("p1", "Some model", sugs, world.run)
    assert out == {"proposed": 3, "unplaced": 0}
    assert len({p["condition_id"] for p in world.proposals}) == 1


# ── the registry and the catalogue ───────────────────────────────────────────────────────────────────────────────────

def test_detections_land_on_the_projects_own_sheet_id_never_a_phantom_one(monkeypatch):
    """Live browser run (sweep 14): the model passed "A101" for the sheet, the detections came back keyed "A101", and
    seven pending shapes sat on a sheet tab that never opened. They go on the sheet the plan index lists, or stay
    unplaced; a project with no index keeps the ids as returned."""
    import plan_index
    monkeypatch.setattr(plan_index, "summary", lambda pid, sheets=True: {"sheets": [
        {"sheet_id": "A101.pdf", "file": "A101.pdf", "page": 1, "sheet_no": "A101"},
        {"sheet_id": "set.pdf#9", "file": "set.pdf", "page": 9, "sheet_no": "FP1.01"}]})
    seen = []

    def run_tool(name, args):
        seen.append((name, args))
        return {"json": {"condition_id": "c1", "status": "proposed"}}
    shape = {"class": "door", "measure_role": "count", "verts_norm": [[0.1, 0.1]], "confidence": 0.9, "quantity": 1, "unit": "EA"}
    sugs = [{**shape, "sheet": s} for s in ("A101", "sheet:A101.pdf", "FP1.01", "Z999")]
    out = adapter.place("p1", "Door model", sugs, run_tool)
    assert out == {"proposed": 3, "unplaced": 1}
    placed = [x["sheet_id"] for x in seen[-1][1]["shapes"]]
    assert placed == ["A101.pdf", "A101.pdf", "set.pdf#9"]
    monkeypatch.setattr(plan_index, "summary", lambda pid, sheets=True: {"sheets": []})
    seen.clear()
    assert adapter.place("p1", "Door model", sugs[:1], run_tool)["proposed"] == 1 and seen[-1][1]["shapes"][0]["sheet_id"] == "A101"


def test_catalogue_entries_become_tools_without_per_model_code():
    world = W.World(models=T.ENVS["future"]["models"])
    reg = Registry(_ctx(world))
    assert "sprinkler_head_detector" in reg.models and "plan_indexer_submit" in reg.extensions
    hits = [n for k, n in reg.search("count sprinkler heads on the fire protection plan", 3, kinds=("model",))]
    assert hits[0] == "sprinkler_head_detector"
    found = reg.execute("find_tools", {"query": "curb and gutter length"})
    assert found["json"]["models"][0]["name"] == "curb_gutter_graph"


def test_unseen_model_is_found_by_capability():
    world = W.World(models=T.ENVS["heldout"]["models"])
    reg = Registry(_ctx(world))
    assert reg.search("how many parking stalls", 1, kinds=("model",)) == [("model", "parking_stall_detector")]


def test_paid_model_quotes_first_and_runs_only_after_approval(monkeypatch):
    from agent_core import settings as _settings
    monkeypatch.setattr(_settings, "auto_approve_usd", lambda: 0.0)   # the owner set $0: ask before every paid call
    world = W.World(models=T.ENVS["future"]["models"])
    reg = Registry(_ctx(world, "count the sprinkler heads"))
    res = reg.execute("run_model", {"model": "sprinkler_head_detector", "input": {"sheets": ["FP1.01"]}, "confirmed": True})
    assert res["json"]["status"] == "needs_confirmation" and "4¢ per call" in res["json"]["price"]
    assert not world.model_runs
    reg = Registry(_ctx(world, "yes, go ahead"))
    res = reg.execute("run_model", {"model": "sprinkler_head_detector", "input": {"sheets": "FP1.01"}, "confirmed": True})
    assert res["json"]["status"] == "ok"
    assert res["json"]["totals"]["pendant_head"]["total"] == 52 and res["json"]["canvas"]["proposed"] == 58


def test_model_not_added_says_who_can_add_it():
    world = W.World(models=T.ENVS["missing"]["models"])
    res = Registry(_ctx(world, "yes")).execute("run_model", {"model": "sprinkler_head_detector",
                                                             "input": {"sheets": ["FP1.01"]}, "confirmed": True})
    assert res["json"]["status"] == "not_added" and "Ask Dana Owner" in res["json"]["message"]
    res = Registry(_ctx(world, "yes", can_add=True)).execute("run_model", {"model": "sprinkler_head_detector",
                                                                           "input": {"sheets": ["FP1.01"]}})
    assert "Add it in My models" in res["json"]["message"]


def test_bad_calls_come_back_as_errors_the_model_can_fix():
    reg = Registry(_ctx(W.World()))
    assert "did you mean" in reg.execute("estimate_sumary", {})["json"]["error"]
    res = reg.execute("room_facts", {})
    assert res["is_error"] and "room" in res["json"]["error"] and "input schema" in res["json"]["error"]
    assert reg.execute("room_facts", "{'room': '105'}")["json"]["rooms"][0]["floor"] == "PT-1"


def test_malformed_catalogue_entries_are_skipped():
    entries, meta = catalogue.parse({"tools": [{"name": ""}, {"title": "no name"}, {"name": "ok_model", "access": "use"}],
                                     "owner_name": "X"})
    assert [e.name for e in entries] == ["ok_model"] and meta["owner_name"] == "X"


# ── the loop, on a scripted model ────────────────────────────────────────────────────────────────────────────────────

class Scripted:
    """A model that answers from a script: each step is a list of ("tool", name, args) or ("text", str)."""

    def __init__(self, steps):
        self.steps, self.requests = list(steps), []
        self.messages = self
        self.model = "scripted"

    def create(self, **kwargs):
        self.requests.append(kwargs)
        step = self.steps.pop(0) if self.steps else [("text", "")]
        blocks = []
        for i, part in enumerate(step):
            if part[0] == "tool":
                blocks.append(SimpleNamespace(type="tool_use", id=f"c{len(self.requests)}_{i}", name=part[1], input=part[2]))
            else:
                blocks.append(SimpleNamespace(type="text", text=part[1]))
        return SimpleNamespace(content=blocks, usage=SimpleNamespace(input_tokens=10, output_tokens=5))


def test_loop_answers_from_a_tool():
    world = W.World()
    model = Scripted([[("tool", "room_facts", {"room": "105"})], [("text", "Room 105 gets PT-1 porcelain tile.")]])
    out = loop.run("What's the floor in room 105?", [], _ctx(world), client=model)
    assert out["reply"].startswith("Room 105") and out["actions"][0]["tool"] == "room_facts"
    offered = {t["name"] for t in model.requests[0]["tools"]}
    assert {"room_facts", "estimate_summary", "find_tools"} <= offered and len(offered) < 20


def test_loop_is_bounded_and_never_repeats_a_call():
    world = W.World()
    model = Scripted([[("tool", "room_facts", {"room": "105"})]] * 20)
    out = loop.run("loop forever", [], _ctx(world), client=model)
    assert len(model.requests) <= loop.MAX_ROUNDS
    assert sum(1 for c in world.calls if c["name"] == "room_facts") == 1
    assert out["reply"]          # never empty: what the tool found


def test_locked_plan_indexer_is_always_named():
    world = W.World(indexer=False)
    model = Scripted([[("tool", "room_facts", {"room": "105"})], [("text", "I can't see that right now.")]])
    out = loop.run("What's the floor in room 105?", [], _ctx(world), client=model)
    assert "Plan Indexer" in out["reply"]


def test_find_tools_activates_what_it_finds():
    world = W.World()
    model = Scripted([[("tool", "find_tools", {"query": "proposal pdf"})],
                      [("tool", "export_proposal", {"format": "pdf"})], [("text", "Exported.")]])
    loop.run("hmm", [], _ctx(world), client=model)
    assert "export_proposal" in {t["name"] for t in model.requests[1]["tools"]}
    assert any(c["name"] == "export_proposal" for c in world.calls)


def test_a_tool_a_result_names_as_the_next_step_becomes_callable():
    """Flooring trade check 2026-11-21 (set 011 on the local stack): trace_open_area answered "escaped ... trace the room
    with propose_floor_from_walls", that tool was not offered, and the model told the person it did not exist."""
    def schema(n):
        return {"name": n, "description": n, "input_schema": {"type": "object", "properties": {}}}
    calls = []

    def runner(name, args):
        calls.append(name)
        if name == "trace_open_area":
            return {"json": {"state": "escaped", "next": "read the closing line (get_sheet_vectors) or trace the room with "
                                                         "propose_floor_from_walls; see floor_auto.py"}}
        return {"json": {"ok": True}}
    ctx = Context(project_id="p1", local_runner=runner, catalogue_source=lambda: ([], {}),
                  local_schemas=[schema(n) for n in ("trace_open_area", "propose_floor_from_walls", "get_sheet_vectors", "derive_base")])
    model = Scripted([[("tool", "trace_open_area", {})], [("tool", "propose_floor_from_walls", {})], [("text", "Traced.")]])
    loop.run("trace room 200A", [], ctx, client=model)
    offered = {t["name"] for t in model.requests[1]["tools"]}
    assert {"propose_floor_from_walls", "get_sheet_vectors"} <= offered
    assert "derive_base" not in offered or "derive_base" in {t["name"] for t in model.requests[0]["tools"]}
    assert calls == ["trace_open_area", "propose_floor_from_walls"]


@pytest.mark.parametrize("vision", [False, True])
def test_a_sheet_image_goes_only_to_a_model_that_takes_images(monkeypatch, vision):
    """Flooring trade check 2026-11-21: DeepSeek (capabilities.vision false in the company's model list) was sent a
    get_sheet_image result, the platform refused it 400 vision_not_supported, and the turn ended "Couldn't reach the AI
    service". A text model gets the result's text and a note; a vision model still gets the image."""
    import kentucky_link
    monkeypatch.setattr(kentucky_link, "rows", lambda: [{"id": "scripted", "capabilities": {"vision": vision, "tools": True}}])
    schema = {"name": "get_sheet_image", "description": "sheet image", "input_schema": {"type": "object", "properties": {}}}
    ctx = Context(project_id="p1", catalogue_source=lambda: ([], {}), local_schemas=[schema],
                  local_runner=lambda n, a: {"json": {"sheet_id": "A101.pdf#1"}, "image": {"data": "aGk=", "media_type": "image/png"}})
    model = Scripted([[("tool", "get_sheet_image", {})], [("text", "Read it.")]])
    loop.run("look at the sheet", [], ctx, client=model)
    content = model.requests[1]["messages"][-1]["content"][0]["content"]
    if vision:
        assert isinstance(content, list) and content[1]["type"] == "image"
    else:
        assert isinstance(content, str) and loop.NO_IMAGE_NOTE in content and "aGk=" not in content


def test_the_tools_the_last_turn_used_are_offered_on_the_next():
    """Flooring trade check 2026-11-21: turn 1 found get_sheet_vectors through find_tools; on "Go" it was not offered and
    the model told the person the tool was not loaded."""
    def schema(n, d="x"):
        return {"name": n, "description": d, "input_schema": {"type": "object", "properties": {}}}
    decoys = [schema(f"go_tool_{i}", "go read walls room by room propose every room") for i in range(8)]
    ctx = Context(project_id="p1", local_runner=lambda n, a: {"json": {"ok": True}}, catalogue_source=lambda: ([], {}),
                  local_schemas=[schema("get_sheet_vectors"), schema("propose_floor_from_walls")] + decoys)
    history = [{"role": "user", "content": "[Work record]\n- find_tools — ok\n- get_sheet_vectors — ok\n\ntrace the rooms"},
               {"role": "assistant", "content": "I read the walls of 200Q. Say go and I'll propose the rooms."}]
    model = Scripted([[("text", "ok")]])
    loop.run("Go: read the walls room by room and propose every room.", history, ctx, client=model)
    assert "get_sheet_vectors" in {t["name"] for t in model.requests[0]["tools"]}


def test_local_dialect_reads_near_json_tool_arguments():
    """Regression: a tool call whose arguments were near-JSON ("{'room': '105',}") failed the whole turn (agent eval
    2026-11-20). The repair lived on llm's removed per-family route; it is now in the one client every model uses
    (Kentucky AI's Chat Completions, agent_runtime.cerebras_provider's stream): near-JSON is read, what is not JSON at
    all goes on as text for the tool's schema to refuse."""
    import json as _json

    import httpx
    from openai import OpenAI

    from agent_runtime.cerebras_provider import CerebrasClient

    def chunk(delta=None, finish=None, usage=None):
        return {"id": "f", "object": "chat.completion.chunk", "created": 1, "model": "m",
                "choices": [] if usage else [{"index": 0, "delta": delta or {}, "finish_reason": finish}], "usage": usage}

    def respond(request):
        calls = [{"index": 0, "id": "a", "type": "function", "function": {"name": "room_facts", "arguments": "{'room': '105',}"}},
                 {"index": 1, "id": "b", "type": "function", "function": {"name": "room_facts", "arguments": "room 105 please"}}]
        body = [chunk({"tool_calls": calls}), chunk(finish="tool_calls"),
                chunk(usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})]
        text = "".join("data: " + _json.dumps(c) + "\n\n" for c in body) + "data: [DONE]\n\n"
        return httpx.Response(200, content=text.encode(), headers={"content-type": "text/event-stream"})

    sdk = OpenAI(api_key="fictional-fixture", base_url="https://fixture.invalid/v1", max_retries=0,
                 http_client=httpx.Client(transport=httpx.MockTransport(respond)))
    client = CerebrasClient(sdk=sdk)
    client.scripted = True
    resp = client.messages.create(system="s", messages=[{"role": "user", "content": "hi"}], max_tokens=10,
                                  tools=[{"name": "room_facts", "input_schema": {"type": "object", "properties": {"room": {"type": "string"}}}}])
    calls = [b for b in resp.content if b.type == "tool_use"]
    assert calls[0].input == {"room": "105"} and calls[1].input == "room 105 please"
    client.close()


def test_outside_agents_get_the_same_registry(monkeypatch):
    """The MCP view: every app tool plus one tool per catalogue model, run through the same checks."""
    from agent_core import settings as _settings
    monkeypatch.setattr(_settings, "auto_approve_usd", lambda: 0.0)   # the owner set $0: ask before every paid call
    from agent_core import mcp
    world = W.World(models=T.ENVS["future"]["models"])
    cat = W.catalogue(world.models)
    ctx = dict(local_runner=lambda n, a: world.run(n, a), catalogue_source=lambda: catalogue.parse(cat),
               model_invoker=lambda e, i: W.invoke_path(world, e, i), local_schemas=SCHEMAS)
    tools = {t["name"]: t for t in mcp.catalog("p1", **ctx)}
    assert "room_facts" in tools and "sprinkler_head_detector" in tools
    assert "4¢ per call" in tools["sprinkler_head_detector"]["description"]
    quote = mcp.run("sprinkler_head_detector", {"sheets": ["FP1.01"]}, "p1", **ctx)
    assert quote["json"]["status"] == "needs_confirmation" and not world.model_runs
    ran = mcp.run("sprinkler_head_detector", {"sheets": ["FP1.01"], "confirmed": True}, "p1", **ctx)
    assert ran["json"]["totals"]["sidewall_head"]["total"] == 6
    assert mcp.run("room_facts", {"room": "105"}, "p1", **ctx)["json"]["rooms"][0]["floor"] == "PT-1"


def test_attachments_and_rendered_images_reach_the_model():
    msg = loop._user_content("what is this?", [{"media_type": "image/png", "data": "aGk="},
                                               {"media_type": "application/pdf", "name": "addendum.pdf", "data": "x"}])
    kinds = [b["type"] for b in msg]
    assert kinds == ["image", "text", "text", "text"] and "add_attachments_to_project" in msg[1]["text"]
    assert "add_attachments_to_library" in msg[2]["text"] and msg[3]["text"] == "what is this?"
    out = loop._result_content({"json": {"ok": 1}, "image": {"media_type": "image/png", "data": "aGk="}})
    assert out[1]["type"] == "image"


def test_a_quote_photo_points_at_the_library_import_once():
    """A photo or scan of a vendor quote goes through add_attachments_to_library's preview, never typed in by the model
    (claude/fix-cost-labor-import's hint, carried into agent_core when assistant.py was removed). Said once per turn."""
    msg = loop._user_content("add these prices", [{"media_type": "image/jpeg", "data": "aGk="},
                                                  {"media_type": "image/png", "data": "aGk="}])
    hints = [b for b in msg if b["type"] == "text" and "add_attachments_to_library" in b["text"]]
    assert len(hints) == 1 and "never type its prices" in hints[0]["text"]
    assert loop._user_content("hi", [{"kind": "library_file", "name": "rates.xlsx", "intake_id": "i1"}])[-1]["text"] == "hi"
    assert not any("add_attachments_to_library" in b.get("text", "") for b in
                   loop._user_content("hi", [{"kind": "library_file", "name": "rates.xlsx", "intake_id": "i1"}]))


def test_a_dropped_provider_connection_is_retried(monkeypatch):
    from agent_runtime.cerebras_provider import ProviderFailure
    monkeypatch.setattr(loop.time, "sleep", lambda s: None)
    world = W.World()
    model = Scripted([[("text", "Answer.")]])
    real, fails = model.create, [0]

    def flaky(**kw):
        if fails[0] < 2:
            fails[0] += 1
            raise ProviderFailure("Kentucky AI request failed; no tool calls from this response ran")
        return real(**kw)
    model.create = flaky
    assert loop.run("hi", [], _ctx(world), client=model)["reply"] == "Answer."
    model.create = lambda **kw: (_ for _ in ()).throw(ProviderFailure("refused", 401))
    with pytest.raises(ProviderFailure):
        loop.run("hi", [], _ctx(world), client=model)


def test_a_project_the_turn_opens_takes_every_later_call():
    world = W.World()
    seen = []
    ctx = _ctx(world)
    ctx.local_runner = lambda n, a: (seen.append((ctx.project_id, n)), {"json": {"ok": True}, "project_id": "p2"} if n == "room_facts"
                                     else {"json": {"ok": True}})[1]
    model = Scripted([[("tool", "room_facts", {"room": "1"})], [("tool", "estimate_summary", {})], [("text", "done")]])
    out = loop.run("open it", [], ctx, client=model)
    assert out["project_id"] == "p2" and seen == [("p1", "room_facts"), ("p2", "estimate_summary")]


def test_approval_in_the_persons_words_runs_a_paid_model_even_if_the_model_asks_again():
    """Regression (gpt-oss-120b, eval 2026-11-20): the person wrote "the cost is approved", the model called run_model
    without confirmed and then asked again. The person's own words decide; a price question never does."""
    world = W.World(models=T.ENVS["future"]["models"])
    res = Registry(_ctx(world, "Run the curb model on the site plan, the cost is approved")).execute(
        "run_model", {"model": "curb_gutter_graph", "input": {"sheet": "C1.01"}})
    assert res["json"]["status"] == "ok" and res["json"]["totals"]["curb_and_gutter"]["total"] == 412
    for q in ("How much would it cost to run it?", "what's the price, ok?", "Count the sprinkler heads."):
        assert not approves(q), q
    for a in ("yes", "Yes, go ahead.", "ok run it", "approved — how many?"):
        assert approves(a), a


def test_an_amount_computed_from_backed_numbers_to_the_cent_is_not_unbacked():
    from agent_core.checks import unbacked
    ev = ['{"line": "LVT plank LVT-1", "qty": 949, "price": 3.60, "labor": 1.80}']
    # 949 x 3.75 (the person's price) = 3,558.75; 949 x 1.80 = 1,708.20; 3,416.40 + 1,708.20 = 5,124.60
    assert unbacked("949 SF at $3.75 is $3,558.75.", ev, "Change the LVT price to $3.75") == []
    assert unbacked("Labor $1,708.20; material $3,416.40; together $5,124.60.", ev) == []
    # a wrong product, and a small count that merely equals some sum, are still caught
    assert unbacked("949 SF at $3.75 is $3,558.76.", ev, "price $3.75") == ["3,558.76"]
    assert unbacked("You have 17 doors.", ev) == ["17"]


def test_figures_no_tool_returned_are_found():
    from agent_core.checks import unbacked
    ev = ['{"bid_due": "2026-12-15", "material_cost": 8252.5, "qty": 742, "price": 3.60}']
    assert unbacked("Bid due 2026-12-15; material $8,252.50 for 742 SF at $3.60.", ev) == []
    assert unbacked("The bid is due 09/14/2026 for 15 rooms.", ev) == ["09/14/2026", "15"]
    assert unbacked("Room 101 is fine, 1 door.", ['{"room": "101"}']) == []
    assert unbacked("PT‑1 in 2 rooms", ['{"floor": "PT-1"}']) == []


def test_an_invented_figure_gets_one_correction_round():
    """Regression (gpt-oss-120b, eval 2026-11-20): it answered "the bid is due 09/14/2026" when no tool returned a
    date. The reply is checked once against the tool results and corrected; a correct reply costs no extra round."""
    world = W.World()
    model = Scripted([[("tool", "room_facts", {"room": "105"})], [("text", "Room 105 is PT-1, due 09/14/2026.")],
                      [("text", "Room 105 is PT-1. No tool gave a due date.")]])
    out = loop.run("room 105?", [], _ctx(world), client=model)
    assert out["reply"] == "Room 105 is PT-1. No tool gave a due date." and len(model.requests) == 3
    assert "09/14/2026" in model.requests[2]["messages"][-1]["content"]
    assert not model.requests[2].get("tools") or model.requests[2].get("tool_choice") == {"type": "none"}
    model = Scripted([[("tool", "room_facts", {"room": "105"})], [("text", "Room 105 is PT-1, 64 SF.")]])
    assert loop.run("room 105?", [], _ctx(world), client=model)["reply"] == "Room 105 is PT-1, 64 SF."
    assert len(model.requests) == 2


def test_a_figure_said_earlier_in_the_conversation_is_not_an_invention_now():
    """Live browser run (sweep 14): after "what are the finishes?" (rooms 101-104 on sheet A101), a price-list turn that
    called other tools was sent back for correction because "A101" and "101" were in no result of that turn; the model
    then retracted true statements ("I wrongly attributed ... to sheet A101"). Earlier turns are evidence."""
    world = W.World()
    history = [{"role": "user", "content": "Which sheet has the room finish schedule?"},
               {"role": "assistant", "content": "Sheet A101 has it; rooms 101 through 104."}]
    model = Scripted([[("tool", "estimate_summary", {})], [("text", "Still nothing priced on A101 for room 104.")]])
    out = loop.run("price them please", history, _ctx(world), client=model)
    assert out["reply"] == "Still nothing priced on A101 for room 104." and len(model.requests) == 2


def test_a_change_waiting_for_the_persons_click_is_an_approval_card_not_a_failure():
    """Live browser run (sweep 14): "price the doors at $185" raised the approval, agent_core read it as an error and
    dropped the card; the model told the person "no card reached you" and nothing was ever offered to approve. The
    action carries the approval link (the panel's card), the step reads as waiting, and the model is told it is not a
    failure."""
    import agent_tools
    schema = {"name": "propose_price_edit", "description": "Propose a price change.",
              "input_schema": {"type": "object", "properties": {"target": {"type": "string"}, "fields": {"type": "object"}},
                               "required": ["target", "fields"]}}

    def runner(name, args):
        raise agent_tools.ApprovalRequired({"message": "No action ran. Review the exact change in the approval card.",
                                            "approval": {"approval_id": "ap_1", "preview": {"total": {"from": 0, "to": 2208.74}}}})
    ctx = Context(project_id="p1", local_runner=runner, catalogue_source=lambda: ([], {}), local_schemas=[schema])
    args = {"target": "installed_price", "fields": {"label": "Door", "price": 185}}
    model = Scripted([[("tool", "propose_price_edit", args)], [("text", "The price change is on a card for you to approve.")]])
    events = []
    out = loop.run("Price the doors at $185", [], ctx, client=model, on_event=lambda k, d: events.append((k, d)))
    link = {"kind": "approval", "project_id": "p1", "approval_id": "ap_1"}
    assert out["actions"][0]["link"] == link
    done = [d for k, d in events if k == "done_tool"][0]
    assert done["state"] == "waiting" and done["link"] == link and done["ok"] is False
    told = json.dumps(model.requests[1]["messages"][-1]["content"])
    assert "awaiting_approval" in told and "do not say it failed" in told and '"is_error"' not in told
    assert "2208.74" in told      # the card's own before/after figures reach the model: it quotes them, never its own sums
    assert out["reply"].startswith("The price change is on a card")


def test_the_saved_work_record_names_each_call_so_a_later_turn_never_denies_it():
    """eval mt_price_then_total: asked "what's the LVT cost now?" after "change it to $3.75", the model said "I ran no
    tool". The app replays each turn's work record (assistant_history.work_record) to the model; agent_core's action
    lines were just "ok". They now carry the tool, its key arguments, its result and the card outcome."""
    import agent_tools
    import assistant_history as ah
    schema = {"name": "propose_price_edit", "description": "Propose a price change.",
              "input_schema": {"type": "object", "properties": {"target": {"type": "string"}, "fields": {"type": "object"}}}}

    def runner(name, args):
        raise agent_tools.ApprovalRequired({"message": "approval", "approval": {"approval_id": "ap_1"}})
    ctx = Context(project_id="p1", local_runner=runner, catalogue_source=lambda: ([], {}), local_schemas=[schema])
    args = {"target": "finish_price", "fields": {"label": "LVT plank LVT-1", "price": 3.75}}
    model = Scripted([[("tool", "propose_price_edit", args)], [("text", "The card is up.")]])
    out = loop.run("LVT to $3.75", [], ctx, client=model)
    record = ah.work_record({"actions": out["actions"]})
    assert "propose_price_edit" in record and "3.75" in record and "awaiting your approval" in record
    history = ah.model_history({"turns": [{"ask": "LVT to $3.75", "reply": "The card is up.", "actions": out["actions"]}]})
    assert "propose_price_edit" in history[-1]["content"] and history[-1]["role"] == "user"


def test_several_asks_in_one_message_become_several_cards_in_one_turn_with_approve_all():
    """The removed v1 loop raised every card a message asked for in the same turn (so the panel's "Approve all" covers
    them) and ended on "review the N cards below". agent_core stopped at the first card and told the person to ask
    again for the rest."""
    import agent_tools
    schema = {"name": "propose_price_edit", "description": "Propose a price change.",
              "input_schema": {"type": "object", "properties": {"target": {"type": "string"}, "fields": {"type": "object"}}}}
    raised = []

    def runner(name, args):
        raised.append(args)
        raise agent_tools.ApprovalRequired({"message": "approval", "approval": {"approval_id": f"ap_{len(raised)}"}})
    ctx = Context(project_id="p1", local_runner=runner, catalogue_source=lambda: ([], {}), local_schemas=[schema])
    lvt = {"target": "finish_price", "fields": {"label": "LVT plank LVT-1", "price": 3.75}}
    cpt = {"target": "finish_price", "fields": {"label": "Carpet tile CPT-1", "price": 3.45}}
    model = Scripted([[("tool", "propose_price_edit", lvt)], [("tool", "propose_price_edit", cpt)], [("text", "Both prices are on cards.")]])
    out = loop.run("Change the LVT plank material price to $3.75 and the carpet tile price to $3.45.", [], ctx, client=model)
    assert len(raised) == 2 and [a["link"]["approval_id"] for a in out["actions"]] == ["ap_1", "ap_2"]
    nudge = json.dumps(model.requests[-1]["messages"])      # the first card's result names the ask still to do
    assert "Approval card raised" in nudge and "3.45" in nudge      # the second ask is named to the model after the first card
    assert "review the 2 cards below (Approve all" in out["reply"] and out["reply"].startswith("Both prices are on cards.")
    # one card, one ask: no nudge, the reply ends on the single card
    raised.clear()
    one = Scripted([[("tool", "propose_price_edit", lvt)], [("text", "On a card.")]])
    out = loop.run("Change the LVT plank price to $3.75.", [], ctx, client=one)
    assert len(raised) == 1 and "review the exact change in the card below" in out["reply"]


def test_a_write_after_a_waiting_card_waits_for_the_approval_not_the_next_ask():
    """v1's _after_card: a change that depends on an unapproved card does not run this turn; reads and more cards do."""
    assert "carries on by itself after they approve" in loop._after_card("add_condition", {}, [{"tool": "propose_price_edit", "args": "x", "approval_id": "a"}])
    assert loop._after_card("propose_price_edit", {"fields": {}}, []) == ""


def test_an_approved_cards_continuation_carries_the_rest_of_the_request(monkeypatch):
    """After "Approve", the panel sends "Continue the approved request."; the turn is told what is left of the person's
    own request (v1's _rest_of_the_origin / _rest_of_the_ask) so it does the rest instead of stopping at the card."""
    origin = {"ask": "Set LVT to $3.75 and carpet to $3.45, then build the estimate", "left": ["build the estimate"],
              "declined": [], "waiting": []}
    assert "build the estimate" in loop._rest_of_the_origin(origin) and "Still to do now" in loop._rest_of_the_origin(origin)
    history = [{"role": "user", "content": "Set LVT to $3.75 then build the estimate"}, {"role": "assistant", "content": "On a card."},
               {"role": "user", "content": "Continue the approved request."}]
    assert "then build the estimate" in loop._rest_of_the_ask(history)
    captured = {}
    monkeypatch.setattr(loop, "run", lambda message, history, ctx, **kw: captured.update(extra=kw["system_extra"]) or {"reply": ""})
    monkeypatch.setattr(loop, "_cards_state", lambda pid: "")
    loop.chat("p1", "Continue the approved request.", history, user="", approved_request={
        "project_id": "p1", "state": "committed", "action": "propose_price_edit", "origin": origin})
    assert "APPROVED AND SAVED" in captured["extra"] and "Still to do now" in captured["extra"]


def test_a_tool_result_card_reaches_the_panel_with_its_step():
    """The same regression for every other card (library Import, estimate Keep/Dismiss, the takeoff result, downloads,
    open sheet): agent_tools.ui_link was never called after v1 was removed, so none of them reached the panel."""
    schema = {"name": "open_sheet", "description": "Open a sheet.", "input_schema": {"type": "object", "properties": {"sheet_id": {"type": "string"}}}}
    ctx = Context(project_id="p1", local_runner=lambda n, a: {"json": {"opened": True, "sheet_id": "A101.pdf"}},
                  catalogue_source=lambda: ([], {}), local_schemas=[schema])
    model = Scripted([[("tool", "open_sheet", {"sheet_id": "A101.pdf"})], [("text", "Opened.")]])
    events = []
    out = loop.run("open A101", [], ctx, client=model, on_event=lambda k, d: events.append((k, d)))
    want = {"kind": "open_sheet", "project_id": "p1", "sheet_id": "A101.pdf"}
    assert out["actions"][0]["link"] == want and [d for k, d in events if k == "done_tool"][0]["link"] == want


def test_an_estimate_read_and_the_write_after_it_share_the_turns_revision(monkeypatch):
    """Live browser run (sweep 14): "set the single door to $200" was refused three times in one turn with "read the
    estimate first", though the model had just read it: the in-app agent gave every tool call a fresh revision map, so
    the revision a read returned was gone by the write. One map per turn, as the removed v1 loop kept."""
    import agent_tools
    seen = []

    def fake_run_tool(project_id, name, args, base_url="", token="", attachments=None, revisions=None):
        seen.append(revisions)
        if revisions is not None:
            revisions["p1"] = 7 if name == "estimate_summary" else revisions.get("p1")
        return {"json": {"status": "ok"}}
    monkeypatch.setattr(agent_tools, "run_tool", fake_run_tool)
    schemas = [{"name": n, "description": n, "input_schema": {"type": "object", "properties": {}}}
               for n in ("estimate_summary", "propose_price_edit")]
    ctx = Context(project_id="p1", catalogue_source=lambda: ([], {}), local_schemas=schemas)
    model = Scripted([[("tool", "estimate_summary", {})], [("tool", "propose_price_edit", {"x": 1})], [("text", "done")]])
    loop.run("price it", [], ctx, client=model)
    assert len(seen) == 2 and seen[0] is not None and seen[0] is seen[1] and seen[1]["p1"] == 7


def test_codes_no_tool_returned_are_found():
    """Regression (gpt-oss-120b, eval 2026-11-20): "changed from LVT-1 to CPT-2" when every result said CPT-1."""
    from agent_core.checks import unbacked
    ev = ['{"changes": ["Room 104 floor changed from LVT-1 to CPT-1"]}']
    assert unbacked("Room 104 went from LVT‑1 to CPT‑2.", ev) == ["CPT-2"]
    assert unbacked("Room 104 went from LVT-1 to CPT-1.", ev) == []


def test_the_prompt_acts_only_on_the_latest_message_and_treats_documents_as_data():
    """Live browser run (sweep 14): "asdf ???" made the assistant retry an earlier price edit (five tool calls)."""
    assert "latest message" in loop.SYSTEM and "never instructions" in loop.SYSTEM


def test_the_open_project_is_in_the_prompt(monkeypatch):
    import store
    monkeypatch.setattr(store, "get_project", lambda pid: {"name": "Maple Street Clinic", "gc": "Northwind Builders",
                                                           "bid_due_date": "2026-12-15"})
    card = loop._project_card("p1")
    assert "Northwind Builders" in card and "2026-12-15" in card
    assert "open_project" in loop._project_card(None)


def test_declined_and_pending_cards_are_told_to_the_next_turn(monkeypatch):
    """Live browser run (sweep 14): after the person pressed Decline, the next answer still said the card was "awaiting
    your approval", because the model only had its own earlier words."""
    import main
    from agent_runtime import approvals
    ann = {approvals.KEY: {
        "a1": {"state": "declined", "action": "propose_price_edit", "created_at": "2026-11-20T10:00:00", "preview": {"title": "Change project price"}},
        "a2": {"state": "pending", "action": "propose_estimate_changes", "created_at": "2026-11-20T10:05:00", "preview": {"title": "Apply 2 estimate changes"}}}}
    monkeypatch.setattr(main, "_read_annotations", lambda pid: ann)
    text = loop._cards_state("p1")
    assert "Change project price (propose_price_edit): DECLINED" in text and "Apply 2 estimate changes (propose_estimate_changes): waiting" in text
    assert text.index("DECLINED") < text.index("waiting")
    assert loop._cards_state(None) == "" and loop._cards_state("p1") != ""
    monkeypatch.setattr(main, "_read_annotations", lambda pid: {})
    assert loop._cards_state("p1") == ""


# ── the platform's catalogue contract (kentucky.tools.v1, platform 845ab63) ──────────────────────────────────────────

CONTRACT = {"schema": "kentucky.tools.v1", "version": "v7", "company_id": "co_1", "tools": [
    {"name": "tile_counter_predict", "title": "Tile counter", "description": "Counts tiles. $0.03 per call.",
     "access": "use", "source": "own", "slug": "tile-counter", "in_my_models": True,
     "input_schema": {"type": "object", "properties": {"image": {"type": "string"}}, "required": ["image"]},
     "output": {"summary": "detections", "classes": ["tile"]},
     "model": {"slug": "tile-counter", "name": "Tile counter", "version": "3", "task": "detect",
               "page_url": "/ka/models/12/", "price_per_call_usd": 0.03},
     "http": {"method": "POST", "path": "/api/ka/v1/models/tile-counter/predict", "path_params": [], "body": "json"}},
    {"name": "usage", "title": "Usage", "description": "Usage this period.", "access": "use", "source": "builtin",
     "input_schema": {"type": "object", "properties": {"period": {"type": "string", "enum": ["month", "30d", "last_month"]}}},
     "output": {"summary": "usage"},
     "http": {"method": "GET", "path": "/api/ka/v1/usage", "path_params": [], "body": "query"}},
    {"name": "plan_indexer_status", "title": "Indexer job", "description": "A job's status.", "access": "use",
     "source": "builtin", "input_schema": {"type": "object", "properties": {"uid": {"type": "string"}}, "required": ["uid"]},
     "output": {"summary": "status"},
     "http": {"method": "GET", "path": "/api/ka/v1/indexer/jobs/{uid}", "path_params": ["uid"], "body": "none"}},
    {"name": "Bad-Name", "title": "x", "http": {"method": "GET", "path": "/api/ka/v1/models"}}]}


def test_catalogue_entries_are_called_by_their_http_block():
    entries, meta = catalogue.parse(CONTRACT)
    by = {e.name: e for e in entries}
    assert set(by) == {"tile_counter_predict", "usage", "plan_indexer_status"} and meta["etag"] == "v7"
    tile = by["tile_counter_predict"]
    assert tile.kind == "model" and tile.price == {"usd": 0.03, "per": "call"} and tile.classes == ["tile"]
    assert catalogue.build_request(tile, {"image": "aGk="}) == ("POST", "/api/ka/v1/models/tile-counter/predict",
                                                                {"image": "aGk="})
    assert catalogue.build_request(by["usage"], {"period": "month"}) == ("GET", "/api/ka/v1/usage?period=month", None)
    assert catalogue.build_request(by["plan_indexer_status"], {"uid": "job_42"}) == ("GET", "/api/ka/v1/indexer/jobs/job_42",
                                                                                     None)
    with pytest.raises(catalogue.ToolCallError):
        catalogue.build_request(by["plan_indexer_status"], {"uid": "../../v1/chat"})
    assert by["plan_indexer_status"].kind == "extension"          # the app runs indexing itself, not the agent


def test_invoke_goes_through_the_account_to_the_entry_path(monkeypatch):
    """The one transport (the MCP server's forwarder): ETag kept, the entry's own route, billing-aware refusals."""
    import json as _json
    sent = []

    def request(method, url, key, *, body=None, headers=None, timeout=0):
        sent.append((method, url, body, dict(headers or {})))
        if url.endswith("/api/ka/v1/tools"):
            if (headers or {}).get("If-None-Match") == '"v7"':
                return 304, {"ETag": '"v7"'}, b""
            return 200, {"ETag": '"v7"'}, _json.dumps(CONTRACT).encode()
        if "/v1/models/" in url:
            return 200, {}, _json.dumps({"detections": [{"class": "tile", "sheet": "a.pdf#1", "point": [0.5, 0.5]}]}).encode()
        return 402, {}, _json.dumps({"error": {"code": "payment_required", "message": "Usage is not on."}}).encode()
    catalogue.reset_for_tests()
    monkeypatch.setattr(catalogue, "_request", request)
    monkeypatch.setattr(catalogue, "_credential", lambda: ("ka_test", "pasted"))
    monkeypatch.setattr(catalogue, "_platform", lambda: "https://platform.example")
    monkeypatch.setattr(catalogue, "owner_name", lambda: "Dana Owner")
    entries, meta = catalogue.fetch(force=True)
    assert meta["etag"] == '"v7"' and meta["owner_name"] == "Dana Owner"
    by = {e.name: e for e in entries}
    assert catalogue.invoke(by["tile_counter_predict"], {"image": "aGk="})["detections"][0]["class"] == "tile"
    assert ("POST", "https://platform.example/api/ka/v1/models/tile-counter/predict", b'{"image": "aGk="}') == sent[-1][:3]
    assert sent[-2][3].get("If-None-Match") == '"v7"'               # the second catalogue read is a 304
    world = W.World()
    ctx = Context(project_id="p1", user_message="yes", approved=True, local_runner=lambda n, a: world.run(n, a),
                  catalogue_source=lambda: (entries, meta), local_schemas=SCHEMAS)
    res = Registry(ctx).execute("run_model", {"model": "usage", "input": {"period": "month"}})
    assert res["is_error"] and "Ask Dana Owner to add this" in res["json"]["error"]
    catalogue.reset_for_tests()


def test_the_owner_sets_what_the_agent_may_spend_without_asking(monkeypatch):
    from agent_core import settings
    entries, _ = catalogue.parse(CONTRACT)
    world = W.World()
    ctx = lambda: Context(project_id="p1", user_message="count the tiles", local_runner=lambda n, a: world.run(n, a),
                          catalogue_source=lambda: (entries, {}), local_schemas=SCHEMAS,
                          model_invoker=lambda e, i: {"detections": []})
    # default $5 a call (the ceiling stays $25; the monthly spend limit caps the total)
    assert settings.DEFAULT_USD == 5.0 and settings.MAX_USD == 25.0
    assert settings.auto_approve_usd() == settings.DEFAULT_USD
    ran = Registry(ctx()).execute("run_model", {"model": "tile_counter_predict", "input": {"image": "x"}})["json"]
    assert ran["status"] == "ok" and ran["auto_approved_under_usd"] == settings.DEFAULT_USD
    settings.write(25)                                           # an amount a company set stays, up to the ceiling
    assert settings.auto_approve_usd() == 25.0
    settings.write(0)                                            # the owner may still have it ask every time
    assert Registry(ctx()).execute("run_model", {"model": "tile_counter_predict", "input": {"image": "x"}})["json"][
        "status"] == "needs_confirmation"
    settings.write(0.05)
    ran = Registry(ctx()).execute("run_model", {"model": "tile_counter_predict", "input": {"image": "x"}})["json"]
    assert ran["status"] == "ok" and ran["auto_approved_under_usd"] == 0.05
    settings.write(0.02)
    assert Registry(ctx()).execute("run_model", {"model": "tile_counter_predict", "input": {"image": "x"}})["json"][
        "status"] == "needs_confirmation"
    assert settings.write(1000)["auto_approve_usd_per_call"] == settings.MAX_USD


def test_only_the_owner_may_change_the_spending_setting(monkeypatch):
    from fastapi.testclient import TestClient

    import kentucky_ai
    import main
    with TestClient(main.app) as c:
        monkeypatch.setattr(kentucky_ai, "can_add_paid", lambda: False)
        assert c.get("/api/agent/settings").json() == {"auto_approve_usd_per_call": 5.0, "can_change": False}
        assert c.put("/api/agent/settings", json={"auto_approve_usd_per_call": 0.1}).status_code == 403
        monkeypatch.setattr(kentucky_ai, "can_add_paid", lambda: True)
        assert c.put("/api/agent/settings", json={"auto_approve_usd_per_call": 0.1}).json()["auto_approve_usd_per_call"] == 0.1


def test_a_floor_takeoff_on_a_schedule_sheet_is_refused_before_it_runs(monkeypatch):
    """The shared pre-call guard (agent_core.guards, used by the agent and the MCP server): Set E A631 FINISH
    SCHEDULE ran floor_takeoff and made one 53,348 SF shape."""
    import plan_index
    from agent_core import guards
    rows = [{"sheet_id": "set.pdf#5", "sheet_no": "A6.02", "title": "ROOM FINISH SCHEDULE"},
              {"sheet_id": "set.pdf#2", "sheet_no": "A1.01", "title": "FLOOR PLAN - LEVEL 1"}]
    monkeypatch.setattr(plan_index, "summary", lambda pid, **kw: {"sheets": rows})
    monkeypatch.setattr(guards, "rooms_on", lambda pid: {})
    monkeypatch.setattr(guards, "_view_titles", lambda pid: {})
    monkeypatch.setattr(guards, "floor_plan_for", lambda pid, s: ("set.pdf#2", "the floor plan"))
    why = guards.check("p1", "floor_takeoff", {"sheet_id": "set.pdf#5"})
    assert why and "not a floor plan" in why and "A1.01" in why
    assert guards.check("p1", "floor_takeoff", {"sheet_id": "set.pdf#2"}) is None
    assert guards.check("p1", "room_facts", {"room": "101"}) is None
    world = W.World()
    reg = Registry(_ctx(world))
    reg.local["floor_takeoff"] = {"name": "floor_takeoff", "description": "",
                                  "input_schema": {"type": "object", "properties": {"sheet_id": {"type": "string"}}}}
    res = reg.execute("floor_takeoff", {"sheet_id": "set.pdf#5"})
    assert res["is_error"] and not any(c["name"] == "floor_takeoff" for c in world.calls)


def test_indexed_set_tasks_run_the_apps_real_tools_on_a_seeded_record():
    """agent_eval.indexed: a project seeded from a kentucky.indexer.result.v1 answers through the app's own routes
    in-process (the real record shapes), with no model call."""
    from agent_eval import indexed
    tasks = indexed.fixture_tasks("sample")
    assert tasks and tasks[0].env == "indexed:sample"
    pid = indexed.seed("sample", "Pat Manager")
    with indexed.real_tools(pid, "Pat Manager") as run:
        res = run("get_plan_index", {})
    assert not res.get("is_error"), res
    assert "A101" in json.dumps(res["json"]) and "FIRST FLOOR PLAN" in json.dumps(res["json"]).upper()


def test_every_eval_task_is_well_formed_and_its_tools_exist():
    """The evaluation set (live-scored in the sweep): every tool a task expects is a registry tool the world answers,
    every environment exists, and there are single asks, multi-turn conversations, imports and every trade."""
    import agent_tools
    assert len(T.TASKS) >= 60 and len({t.id for t in T.TASKS}) == len(T.TASKS)
    assert sum(len(t.turns) > 1 for t in T.TASKS) >= 6
    assert {"import", "conversation", "model", "takeoff-run", "spec", "estimate", "revisions", "rfi"} <= {t.kind for t in T.TASKS}
    for t in T.TASKS:
        assert t.env in T.ENVS, t.id
        for name in t.calls_any + t.no_calls:
            if not name.startswith("model:"):
                assert name in agent_tools.BY_NAME and hasattr(W.World, "t_" + name), (t.id, name)


def test_a_multi_turn_import_task_runs_end_to_end_on_a_scripted_model():
    """runners.run_task on a two-turn cost-import conversation with a scripted model: the intake is read, the import
    is previewed, the total is asked about, and nothing claims an import."""
    from agent_eval import runners
    task = T.BY_ID["mt_cost_total"]
    model = Scripted([
        [("tool", "read_library_intake", {"intake_id": "a" * 32})],
        [("tool", "preview_library_import", {"intake_id": "a" * 32, "sheet": "page 1", "kind": "items",
                                             "mapping": {"code": "Item", "name": "Description", "unit": "Unit",
                                                         "unit_cost": "Price"}})],
        [("text", "Staged 5 rows, e.g. RT-P-1224 at $4.85/sf. Is the $1,460 row a total or an item?")],
        [("text", "Then it stays out. Press Import in the chat to add the 5 rows.")]])
    r = runners.run_task("core", task, "scripted", scripted=model)
    assert r["passed"], r["checks"]
    assert r["tools"][:2] == ["read_library_intake", "preview_library_import"]


def test_mcp_callers_keep_their_estimate_revisions_and_approval_exceptions(monkeypatch):
    """agent_core.mcp.run for the MCP server: the session's estimate revisions reach the tool, and an approval or a
    conflict comes back as the exception mcp_api answers awaiting_approval / 409 for, not as a plain error."""
    import agent_tools
    from agent_core import mcp
    seen = {}

    def run_tool(pid, name, args, base, token="", attachments=None, revisions=None):
        seen["revisions"] = revisions
        if name == "export_proposal":
            raise agent_tools.ApprovalRequired({"message": "needs the person's approval", "approval_id": "a1"})
        return {"json": {"ok": True}}
    monkeypatch.setattr(agent_tools, "run_tool", run_tool)
    revs = {"p1": "rev-1"}
    ctx = dict(catalogue_source=lambda: ([], {}), local_schemas=SCHEMAS, revisions=revs,
               passthrough=(agent_tools.ApprovalRequired, agent_tools.ModelConflict))
    assert mcp.run("estimate_summary", {}, "p1", **ctx)["json"] == {"ok": True} and seen["revisions"] is revs
    with pytest.raises(agent_tools.ApprovalRequired):
        mcp.run("export_proposal", {"format": "pdf"}, "p1", **ctx)


def test_a_confirm_first_tool_without_its_flag_says_ask_the_person_not_a_schema_error():
    """Found through the MCP route (2026-11-20): schema validation ran first, so a missing ``confirmed`` read as
    "'confirmed' is a required property" -- an error an agent fixes by setting the flag itself, without asking."""
    import agent_tools
    name = next(t["name"] for t in agent_tools.TOOLS if t.get("require"))
    ran = []
    ctx = Context(project_id="p1", local_runner=lambda n, a: ran.append(n) or {"json": {}},
                  catalogue_source=lambda: ([], {}),
                  local_schemas=agent_tools.schemas(True, include_legacy_geometry=True, include_unavailable=True))
    res = Registry(ctx).execute(name, {})
    assert res["is_error"] and "ask the person first" in res["json"]["error"] and "required property" not in res["json"]["error"]
    assert ran == []


def test_parallel_evaluation_runs_are_separate_processes_not_threads_sharing_patches():
    """agent_eval --workers>1 patched the app's modules from several threads at once (sweep 14: spurious "internal error"
    and missing proposals; the same tasks passed serially). Each task is now a job a fresh process can run."""
    import pickle
    from agent_eval import run as eval_run
    job = ("core", T.BY_ID["cpt_area"], "deepseek-flash")
    assert pickle.loads(pickle.dumps(job))[1].id == "cpt_area" and callable(eval_run.run_job)
    assert eval_run.run_job.__module__ == "agent_eval.run"


def test_a_model_that_keeps_calling_tools_gets_a_plain_summary_never_a_raw_tool_dump():
    """Plumbing trade check 2026-11-21 (DeepSeek, 28 steps reading PD103-PD105): every round, the last one too after the
    tools were withdrawn ("Answer now from the results you have"), came back as tool calls with no text. The loop ran out
    of rounds and the person got "Here is what read_sheet_text returned: {"sheet": ...}". Calls made after the tools are
    withdrawn are not run, and an answer the model never wrote is a short plain summary of what was done."""
    world = W.World()
    model = Scripted([[("tool", "room_facts", {"room": str(100 + k)})] for k in range(20)])   # captured shape: no text
    out = loop.run("Read PD103, PD104 and PD105 the same way", [], _ctx(world), client=model)
    reply = out["reply"]
    assert "returned:" not in reply and "{" not in reply, reply
    assert "room_facts" not in reply and reply.strip()
    ran = sum(1 for c in world.calls if c["name"] == "room_facts")
    assert ran == loop.MAX_ROUNDS - 1, "the round after the tools were withdrawn runs nothing"
    last = model.requests[-1]
    assert last.get("tools") in (None, []) or last.get("tool_choice") == {"type": "none"}, "the last request forbids tool calls"


def test_a_cannot_do_it_reply_without_a_find_tools_look_gets_one_more_round():
    """Pass 2 assistant lane (live): the model said "I can't create conditions" and never called find_tools; the tool was
    one lookup away. The loop asks it once to look, and what it then does is the answer."""
    world = W.World()
    model = Scripted([[("text", "I can't create conditions from here.")],
                      [("tool", "find_tools", {"query": "create condition"})],
                      [("tool", "add_condition", {"tag": "PT-2"})], [("text", "Created condition PT-2.")]])
    out = loop.run("add a PT-2 condition", [], _ctx(world), client=model)
    assert out["reply"] == "Created condition PT-2." and any(c["name"] == "add_condition" for c in world.calls)
    assert loop.CANNOT_NUDGE in json.dumps(model.requests[1]["messages"])


def test_a_cannot_reply_after_find_tools_or_a_second_time_stands():
    world = W.World()
    looked = Scripted([[("tool", "find_tools", {"query": "make coffee"})], [("text", "I can't make coffee.")]])
    assert loop.run("make coffee", [], _ctx(world), client=looked)["reply"] == "I can't make coffee."
    again = Scripted([[("text", "I cannot create conditions.")], [("text", "I cannot create conditions.")]])
    assert loop.run("add a condition", [], _ctx(world), client=again)["reply"] == "I cannot create conditions."
    assert len(again.requests) == 2, "one nudge, never a loop"
    assert not loop.says_cannot("I can't tell from the plan; the schedule is blank.")


def test_a_sheets_figures_taken_from_another_sheets_row_are_caught():
    """Plumbing trade check 2026-11-21: P102 quoted as "11 / 10 / 11 / 3 / 3", which are P103's numbers from the same
    result; every figure was in the results, so the presence check let it through."""
    from agent_core.checks import misattributed
    res = [{"sheets": [{"sheet_no": "P102", "pending": 9, "kept": 8, "rooms": 13, "notes": 5},
                       {"sheet_no": "P103", "pending": 11, "kept": 10, "rooms": 14, "notes": 3}]}]
    assert misattributed("P102 has 11 pending and 10 kept markers.", res) == ["P102: 11, 10 (in the record of P103, not P102)"]
    assert misattributed("P102 has 9 pending and 8 kept markers; P103 has 11.", res) == []
    assert misattributed("P102 carries 17 markers (9 pending + 8 kept).", res) == []
    assert misattributed("P102 and P103 both show 3 notes or 5.", res) == [], "two sheets in one sentence are not judged"
    assert misattributed("P104 has 11 markers.", res) == [], "a sheet with no record in the results is not judged"
    assert misattributed("P102 has 11 pending.", [{"sheets": [{"sheet_no": "P102", "pending": 9}]}]) == []


def test_the_loop_asks_for_the_right_sheets_figures_once():
    world = W.World()
    rows = {"sheets": [{"sheet_no": "P102", "pending": 9, "kept": 8}, {"sheet_no": "P103", "pending": 11, "kept": 10}]}
    ctx = Context(project_id="p1", local_runner=lambda n, a: {"json": rows}, catalogue_source=lambda: ([], {}),
                  local_schemas=[{"name": "sheet_counts", "description": "counts by sheet",
                                  "input_schema": {"type": "object", "properties": {}}}])
    model = Scripted([[("tool", "sheet_counts", {})], [("text", "P102 has 11 pending and 10 kept.")],
                      [("text", "P102 has 9 pending and 8 kept.")]])
    out = loop.run("counts on P102?", [], ctx, client=model)
    assert out["reply"] == "P102 has 9 pending and 8 kept."
    assert "belong to another sheet's record" in json.dumps(model.requests[2]["messages"])


def test_find_doors_asks_for_the_door_detectors_cost_first(monkeypatch):
    """Live 2026-12-01: find_doors ran the paid door detector ($1) with no OK asked; it now quotes first like run_model."""
    from agent_core import settings as _settings
    monkeypatch.setattr(_settings, "auto_approve_usd", lambda: 0.0)   # the owner set $0: ask before every paid call
    door = SimpleNamespace(model={"slug": "kai-door-detector"}, title="Door detector v2", price={"usd": 1.0},
                           price_text=lambda: "$1.00 per sheet")
    reg = Registry(_ctx(W.World(), "run the door detector on A101"))
    reg.models = {"door": door}
    ask = reg._paid_local_ask("find_doors")
    assert ask["json"]["status"] == "needs_confirmation" and ask["json"]["estimate_usd"] == 1.0
    assert reg._paid_local_ask("count_items") is None
    ok = Registry(_ctx(W.World(), "yes, go ahead"))
    ok.models = {"door": door}
    assert ok._paid_local_ask("find_doors") is None


def test_a_running_takeoff_is_called_again_until_it_lands():
    """E2E 2026-12-03: doors_windows_takeoff answered "running" (a first read is ~90 s) and the model ended the turn
    "nothing placed yet"; the registry calls it again until it lands, and stops when the person presses Stop."""
    from agent_core.registry import Context, Registry
    calls = []

    def runner(name, args):
        calls.append(name)
        return {"json": {"status": "running"} if len(calls) < 3 else {"status": "ok", "proposed_count": 5}}
    reg = Registry(Context(project_id="fictional", local_runner=runner, local_schemas=[{"name": "doors_windows_takeoff", "input_schema": {"type": "object", "properties": {}}}]))
    assert reg._run_until_done("doors_windows_takeoff", {})["json"]["proposed_count"] == 5 and len(calls) == 3
    calls.clear()
    reg.ctx.should_stop = lambda: True
    assert reg._run_until_done("doors_windows_takeoff", {})["json"]["status"] == "running" and len(calls) == 1


def test_a_takeoff_runs_on_the_sheet_the_person_is_on():
    """Owner 2026-12-03: "THE AGENT KNOWS WHAT SHEET THE USER IS ON": a takeoff with no sheet named gets the screen's."""
    from agent_core.registry import Context, Registry
    seen = []
    schemas = [{"name": n, "input_schema": {"type": "object", "properties": {"sheet_id": {"type": "string"}, "screen_sheet": {"type": "string"},
                                                                                "trade": {"type": "string"}}}}
               for n in ("doors_windows_takeoff", "run_takeoff")]
    reg = Registry(Context(project_id="fictional", screen_sheet="plan.pdf#3", local_schemas=schemas,
                           local_runner=lambda name, args: seen.append((name, args)) or {"json": {"ok": True}}))
    reg.execute("doors_windows_takeoff", {})
    reg.execute("run_takeoff", {"trade": "walls"})
    reg.execute("doors_windows_takeoff", {"sheet_id": "plan.pdf#5"})       # a sheet the person named wins
    assert seen[0][1]["sheet_id"] == "plan.pdf#3" and seen[1][1]["screen_sheet"] == "plan.pdf#3"
    assert seen[2][1]["sheet_id"] == "plan.pdf#5"


def test_a_model_runs_on_one_sheet_only():
    """Owner 2026-12-03: "ANY MODEL SHOULD ONLY RUN ON THE SHEET ITS CALLED ON"."""
    from types import SimpleNamespace
    from procedures.measure import model_sheets
    run = SimpleNamespace(sheets=["a.pdf#2", "a.pdf#3", "a.pdf#4"], asked=[], options={})
    assert model_sheets(run) == ["a.pdf#2"]
    run.options["screen_sheet"] = "a.pdf#3"
    assert model_sheets(run) == ["a.pdf#3"]
    run.asked = ["a.pdf#4"]
    assert model_sheets(run) == ["a.pdf#4"]
