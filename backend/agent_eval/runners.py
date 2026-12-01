"""Run one task on agent_core (or one of its tool-exposure variants) and one model, against the fictional world.

v1 and v2 were measured with this harness on 2026-11-20 and removed (docs/AGENT_ARCHITECTURE.md has their numbers).

The agent makes its real model requests through the app's own chat client class (gateway.app_client); their tool
calls reach the world at the same seam after the same argument validation. Account state (signed in, Plan Indexer,
My models) is set per environment by patching the app's account checks, never by network calls.
"""
from __future__ import annotations

import base64
import os
import tempfile
import time
from contextlib import ExitStack
from unittest.mock import patch

os.environ.setdefault("SPLINE_WORKSPACE", tempfile.mkdtemp(prefix="agent-eval-ws-"))
for _k, _v in {"OTP_SHUTDOWN_RUN_WAIT_S": "0", "OTP_FLOOR_AUTO": "0", "OTP_CHAT_WARM": "0", "OTP_TAKEOFF_WARM": "0",
               "OTP_THUMB_PREWARM": "0", "OTP_SCALE_READ_BACKGROUND": "0", "OTP_RETRIEVAL_EMBED": "0",
               "OTP_RETRIEVAL_OCR": "0", "OTP_INDEX_PREWARM": "0", "OTP_QUERY_REWRITE": "0"}.items():
    os.environ.setdefault(_k, _v)

from agent_eval import gateway, tasks as T, world as W  # noqa: E402

USER = "Eval Estimator"
PDF = base64.b64encode(b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\n"
                       b"trailer<</Root 1 0 R>>\n%%EOF\n").decode()


def _attachments(task):
    if not task.attachments:
        return None
    return [dict(a) if a.get("kind") == "library_file" else
            {"name": a["name"], "media_type": a["media_type"], "data": PDF} for a in task.attachments]


def _project() -> str:
    import config
    import store
    config.ROSTER[USER] = "precon_manager"
    p = store.create_project(W.PROJECT["name"], gc=W.PROJECT["gc"], bid_due_date=W.PROJECT["bid_due"])
    return p["id"]


def _account_patches(stack: ExitStack, world: W.World, client, model_name: str):
    import claude
    import kentucky_ai
    import llm
    from agent_runtime import provider_settings

    def has(feature):
        return feature == "hosted_models" or (feature == "plan_indexer" and world.indexer)

    def require(feature):
        if not has(feature):
            raise kentucky_ai.PaidFeatureLocked(feature, signed_in=True)

    stack.enter_context(patch.object(claude, "get_client", lambda: client))
    stack.enter_context(patch.object(llm, "assistant_client", lambda: client))
    stack.enter_context(patch.object(claude, "hosted_enabled", lambda: True))
    stack.enter_context(patch.object(provider_settings, "selection", lambda: {"provider": "kentucky", "model": model_name}))
    stack.enter_context(patch.object(provider_settings, "configured", lambda selected=None: True))
    stack.enter_context(patch.object(kentucky_ai, "has", has))
    stack.enter_context(patch.object(kentucky_ai, "require", require))
    if world.indexer:
        stack.enter_context(patch.dict(os.environ, {"OTP_PLAN_READING_GRANTED": "1"}))
    else:
        os.environ.pop("OTP_PLAN_READING_GRANTED", None)
    try:
        import floor_model
        stack.enter_context(patch.object(floor_model, "available", lambda transport=None: "floor_model" in world.models))
    except ImportError:
        pass


def _local_runner(world: W.World):
    """What agent_tools.run_tool_v1 does before its HTTP call (spec, approval flag, clamps, validation), then the world."""
    import agent_tools
    from agent_runtime.validation import ContractViolation, validate_arguments

    def run(project_id, name, args, base_url="", token="", attachments=None, revisions=None):
        spec = agent_tools.BY_NAME.get(name)
        if spec is None:
            raise agent_tools.ToolError(f"unknown tool {name!r}")
        if spec.get("require") and (not isinstance(args, dict) or args.get(spec["require"]) is not True):
            raise agent_tools.ToolError(f"{name}: not run — it changes the project, so ask the person first, then call "
                                        f"again with {spec['require']}:true once they say yes")
        args = agent_tools._clamp_limits(spec["input_schema"], args)
        try:
            arguments = validate_arguments(spec["input_schema"], args)
        except ContractViolation as e:
            raise agent_tools.ToolError(f"{name}: invalid {e}") from e
        return world.run(name, arguments)
    return run


def _grade(task, reply: str, world: W.World) -> dict:
    import re
    checks = {}
    # models write non-breaking hyphens, dashes and narrow spaces ("PT‑1", "09 65 13"): read them as people do
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", re.sub(r"[\u00a0\u2007\u202f]", " ", reply or ""))
    for i, pat in enumerate(task.answer):
        checks[f"answer:{pat}"] = bool(re.search(pat, text, re.I))
    for pat in task.forbid:
        checks[f"forbid:{pat}"] = not re.search(pat, text, re.I)
    called = {c["name"] for c in world.calls}
    if task.calls_any:
        checks["calls_any"] = bool(called & set(task.calls_any))
    for n in task.no_calls:
        checks[f"no_call:{n}"] = n not in called
    st = task.state
    if "proposals_min" in st:
        checks["proposals"] = len(world.proposals) >= st["proposals_min"]
    if "price_edit" in st:
        label, price = st["price_edit"]
        checks["price_edit"] = any(e["label"] == label and abs(float(e["price"] or 0) - price) < 1e-6
                                   for e in world.price_edits)
    if st.get("draft"):
        checks["draft"] = bool(world.drafts)
    passed = all(checks.values()) if checks else False
    return {"passed": passed, "score": sum(checks.values()) / max(1, len(checks)), "checks": checks}


def run_task(agent: str, task, model_key: str, scripted=None) -> dict:
    """``scripted``: a model stand-in with ``.messages.create`` (tests); no request leaves the process."""
    env = T.ENVS.get(task.env) or {"indexer": True, "models": {"plan_indexer"}}
    world = W.World(indexer=env["indexer"], models=env["models"])
    if scripted is not None:
        client, sdk, model_name = scripted, type("S", (), {"meter": gateway.Meter()})(), "scripted"
    else:
        client, sdk = gateway.app_client(model_key, tag=f"{agent}:{task.id}")
        model_name = gateway.MODELS[model_key].model
    history, reply, error, out, all_actions, turns_done = [], "", None, {}, [], []
    t0 = time.monotonic()
    with ExitStack() as stack:
        _account_patches(stack, world, client, model_name)
        runner = _local_runner(world)
        import agent_tools
        if task.env.startswith("indexed:"):
            from agent_eval import indexed
            pid = indexed.seed(task.env.split(":", 1)[1], USER)
            original = agent_tools.run_tool_v1
            real = stack.enter_context(indexed.real_tools(pid, USER, original))

            def recorded(project_id, name, args, *a, **k):
                world.calls.append({"name": name, "args": dict(args or {})})
                return real(name, args)
            stack.enter_context(patch.object(agent_tools, "run_tool_v1", recorded))
        else:
            stack.enter_context(patch.object(agent_tools, "run_tool_v1", runner))
            pid = _project()
        for n, turn in enumerate(task.turns):
            atts = _attachments(task) if n == 0 else None
            try:
                out = _turn(agent, pid, turn, history, atts, world, client, model_name, stack)
                reply = out.get("reply") or ""
            except gateway.BudgetExceeded:
                raise
            except Exception as e:   # noqa: BLE001 - a crashed turn is a failed task, recorded
                error = f"{type(e).__name__}: {str(e)[:300]}"
                reply = ""
                break
            # the history the app replays: the stored turns' asks and replies with each turn's work record (tool lines)
            turns_done.append({"ask": turn, "reply": reply, "actions": list((out or {}).get("actions") or [])})
            import assistant_history
            history = assistant_history.model_history({"turns": turns_done})
            all_actions += list((out or {}).get("actions") or [])
    dt = time.monotonic() - t0
    out = {**(out or {}), "all_actions": all_actions}
    g = _grade(task, reply, world)
    tool_calls = [c for c in world.calls]
    if agent.startswith("core"):
        # the registry's own steps (find_tools, run_model quotes) never reach the world: list the turn's tools as run
        tool_calls = [{"name": a.get("tool")} for a in (out or {}).get("all_actions", [])] or tool_calls
    return {"agent": agent, "model": model_key, "task": task.id, "trade": task.trade, "kind": task.kind, "env": task.env,
            **g, "reply": reply[:1500], "error": error, "latency_s": round(dt, 1), "usd": round(sdk.meter.usd, 5),
            "model_calls": sdk.meter.calls, "prompt_tokens": sdk.meter.prompt, "completion_tokens": sdk.meter.completion,
            "tool_calls": len(tool_calls), "tools": [c["name"] for c in tool_calls][:40],
            "route": (out or {}).get("route")}


def _turn(agent, pid, message, history, atts, world, client, model_name, stack):
    if agent.startswith("core"):
        return _core_turn(pid, message, history, atts, world, client, model_name, variant=agent[5:])
    raise ValueError(agent)


def _variant(variant: str):
    """Tool-exposure strategies measured against the default (search + find_tools + run_model):
    nopre  — no search of the person's words: core tools + find_tools only
    inline — every catalogue model offered as its own tool (no find_tools step for models)
    all    — every app tool offered on every turn (no search at all)"""
    from agent_core import registry as R

    class Variant(R.Registry):
        def preselect(self, message):
            return [] if variant in ("nopre", "all") else super().preselect(message)

        def core(self):
            names = super().core()
            if variant == "all":
                return list(self.local) + ["find_tools"] + (["run_model"] if self.models else [])
            if variant == "inline":
                return names + ["model__" + n for n, e in self.models.items() if e.access == "use"]
            return names

        def schema(self, name):
            if name.startswith("model__"):
                e = self.models.get(name[7:])
                if e is None:
                    return None
                props = dict(e.input_schema.get("properties") or {})
                props["confirmed"] = {"type": "boolean", "description": "true only after the person agreed to the price"}
                return {"name": name.replace("-", "_")[:64], "description": f"{e.title}: {e.description} Classes: "
                        f"{', '.join(e.classes)}. Price {e.price_text()}; quote first, run with confirmed:true after the "
                        "person agrees.", "input_schema": {"type": "object", "properties": props,
                                                            "required": list(e.input_schema.get("required") or [])}}
            return super().schema(name)

        def execute(self, name, args):
            if name.startswith("model__"):
                wanted = name[7:]
                model = next((n for n in self.models if n.replace("-", "_") == wanted or n == wanted), wanted)
                args = dict(args or {}) if isinstance(args, dict) else {}
                confirmed = args.pop("confirmed", False)
                return super().execute("run_model", {"model": model, "input": args, "confirmed": confirmed})
            return super().execute(name, args)
    return Variant


def _core_turn(pid, message, history, atts, world, client, model_name, variant=""):
    import agent_tools
    from agent_core import catalogue, loop
    from agent_core.registry import Context
    runner = agent_tools.run_tool_v1     # patched to the world above
    cat = W.catalogue(world.models, can_add=world.can_add)
    ctx = Context(project_id=pid, attachments=list(atts or []),
                  local_runner=lambda name, args: runner(pid, name, args),
                  catalogue_source=lambda: catalogue.parse(cat),
                  model_invoker=lambda entry, inputs: W.invoke_path(world, entry, inputs),
                  local_schemas=agent_tools.schemas(True, project_id=pid))
    if variant:
        with patch.object(loop, "Registry", _variant(variant)):
            return loop.run(message, history, ctx, client=client, model=model_name)
    return loop.run(message, history, ctx, client=client, model=model_name)
