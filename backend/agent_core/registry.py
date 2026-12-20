"""The one tool registry: the app's own tools (``agent_tools.TOOLS``) and the company's Kentucky AI catalogue (every model
in My models and every extension) as one list, searched by capability, validated, repaired and run the same way for
the in-app agent and for outside agents (the MCP server reads ``export()`` and calls ``execute``).

Nothing here names a model. A catalogue entry becomes a tool by its own name, description, classes and input schema;
running one goes through ``run_model`` (price shown and confirmed first, "Ask <owner> to add" when it is not in My
models) and its answer becomes canvas suggestions through ``adapter``.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from agent_core import adapter, catalogue
from agent_core.repair import repair_arguments

# Asked often enough to be offered on every turn; everything else is found by search (BM25 over the registry) or by
# the model calling find_tools. Chosen by measurement (agent_eval): these answer most questions in one call.
CORE = ("lookup_mark", "room_facts", "door_facts", "schedule_facts", "count_facts", "spec_facts", "sheet_facts",
        "project_facts", "search_record", "estimate_summary", "list_sheet_revisions", "read_project_info", "takeoff")
PRESELECT = 5           # tools added per turn from a search of the person's words
# A takeoff ask gets the whole hand-trace kit from its first step (live walkthrough 2026-12-03: "do a floor takeoff"
# spent its rounds finding tools and stopped before tracing). Never auto-detect: trace_room / one_click stay off.
TAKEOFF_KIT = ("takeoff_method", "get_sheet_vectors", "get_sheet_image", "propose_takeoff", "withdraw_proposal",
               "revise_proposal", "add_condition", "derive_base", "derive_transitions", "elevation_wall_area",
               "symbol_sweep", "propose_symbol_count", "find_text", "get_wall_model", "set_condition_height", "propose_missed_items",
               "propose_candidates", "propose_floor_from_walls", "trace_line",
               "sheet_facts", "search_record", "spec_facts")
_TAKEOFF_ASK = re.compile(r"\b(take ?off|trace|floor|flooring|base|cove|tile|carpet|lvt|vct|wall finish|electrical|"
                          r"outlets?|receptacles?|devices?|fixtures?|walls?|doors?|frames?|lighting|power)\b", re.I)


# A sheet-scale ask always gets the scale tools, whatever the search ranks (customer 2026-12-05: the Assistant answered
# "I can't set or change scales" — set_scale exists, and the person can confirm or change it on the scale chip).
_SCALE_ASK = re.compile(r"\b(scales?|scaled|calibrat\w*|1/\d+\s*(\"|in(ch)?)\s*=)", re.I)
SCALE_KIT = ("read_printed_scale", "set_scale")


def scale_ask(message: str) -> bool:
    return bool(_SCALE_ASK.search(message or ""))


def takeoff_ask(message: str) -> bool:
    return bool(_TAKEOFF_ASK.search(message or ""))


# "trace everything", "do all the sheets", "take off every room", "finish the rest": the person approved the whole job.
# Live walkthrough 2026-12-04 (owner): "trace everything" was answered "I'll do it in batches ... unless you want a
# different order", and asked again when he repeated it. An approved job runs to the end without asking at every step.
_WHOLE_JOB = re.compile(r"\b(?:trace|do|run|take ?off|measure|count|finish|draw|propose|fill|keep going|go|carry on|continue)\b"
                        r"[^.?!\n]{0,80}?\b(?:everything|all|every|whole|entire|rest|remaining)\b"
                        r"|\b(?:everything|all (?:of )?(?:it|them|the (?:sheets|rooms|units|pages|floors)))\b"
                        r"[^.?!\n]{0,20}?\b(?:traced|done|taken off)\b"
                        r"|\b(?:keep going|carry on|finish (?:the )?(?:rest|sheet|rooms|take ?off))\b", re.I)


def whole_job_ask(message: str) -> bool:
    """The person told the Assistant to do the whole job ("trace everything", "do all the sheets"): that is the approval
    to run it to the end. A refusal in the same message ("don't trace everything") never is."""
    text = message or ""
    return bool(_WHOLE_JOB.search(text)) and not refuses(text)

FIND_TOOLS = {
    "name": "find_tools",
    "description": ("Search every tool this project can use, including the company's AI models (detectors, graph "
                    "models) in My models, by what you need done: e.g. 'count sprinkler heads', 'export proposal', "
                    "'curb length'. Matching tools become callable on your next step. Use it whenever the tools you "
                    "have do not fit the request; it also tells you each model's price and whether it is added."),
    "input_schema": {"type": "object", "properties": {"query": {"type": "string", "minLength": 1, "maxLength": 200}},
                     "required": ["query"]},
}
RUN_MODEL = {
    "name": "run_model",
    "description": ("Run one of the company's AI models (from find_tools) on sheets, to find or count things outside a "
                    "takeoff. A takeoff of what a model reads (doors, walls, windows, any takeoff model) is takeoff(what): "
                    "it runs the model on the sheet and ties every find to its schedule or type. A model under the company's auto-approve "
                    "amount just runs, without asking; only a costlier one returns its price for you to tell the person. Results are placed on the canvas as pending "
                    "suggestions and totalled by class."),
    "input_schema": {"type": "object", "properties": {
        "model": {"type": "string", "description": "the model's name from find_tools"},
        "input": {"type": "object", "description": ("the model's own inputs, per its input_schema. For a model that reads a "
                                                     "picture of a sheet, just name the project's sheets: {\"sheets\": "
                                                     "[\"A101\"]} (the app draws each sheet at its set scale and sends it)")},
        "confirmed": {"type": "boolean", "description": "true only after the person agreed to the price"}},
        "required": ["model", "input"]},
}

def _names_sheets(inputs: dict) -> bool:
    """The run names project sheets (A101, a sheet key, the one on screen), not a picture or PDF of its own."""
    from . import sheet_input
    return sheet_input._refs(inputs) is not None


# local tools that call one of the company's paid models; they ask for its cost first (Registry._paid_local_ask)
PAID_LOCAL_TOOLS = {"find_doors": "kai-door-detector"}
# one takeoff tool (owner 2026-12-03): the chat sees takeoff(what) for any trade or object, never the older tools that each
# did part of it (the six E2E runs each picked a different one by the words of the ask). They stay for the procedures,
# the MCP server and the panels. The models it runs come from the one registry (plan_models.takeoff_objects).
HIDDEN_FROM_CHAT = frozenset({"doors_windows_takeoff", "framing_takeoff", "find_doors", "read_drawn_doors", "run_takeoff",
                              "trade_takeoff", "ceiling_takeoff", "wall_finish_takeoff",
                              "painter_trim_takeoff", "floor_takeoff"})


def takeoff_models() -> dict:
    """{model slug: takeoff object} for every model in the registry (a new model is in it with no change here)."""
    try:
        import plan_models
        return {o["slug"]: obj for obj, o in plan_models.takeoff_objects().items()}
    except Exception:  # noqa: BLE001
        return {}


_APPROVAL = re.compile(r"\b(yes|yep|yeah|sure|ok(ay)?|go ahead|go for it|do it|run it|proceed|approved?|confirm(ed)?|"
                       r"cost is (fine|ok(ay)?|approved)|price is (fine|ok(ay)?)|that'?s fine)\b", re.I)


_PRICE_QUESTION = re.compile(r"\b(cost|costs|price|priced|charge|how much)\b[^.!]*\?", re.I)
_FIRM = re.compile(r"\b(approved?|go ahead|confirm(ed)?|cost is (fine|ok(ay)?|approved)|price is (fine|ok(ay)?))\b", re.I)


# a refusal anywhere in the message wins over any approval word in it ("No, don't run it" holds "run it"; architecture
# review 2026-12-03: it read as approval). "stop" is only a refusal as a command ("stop", "please stop it"), never inside
# a question asking why the assistant stopped ("keep going why did you stop", live 2026-12-07).
_REFUSAL = re.compile(r"^\s*(no(?!\s+(problem|worries))|nope|nah|stop|cancel|wait|hold on)\b|\b(don'?t|do not|dont|never|not now|no need|"
                      r"hold off|skip (it|that|the model)|cancel( it| that)?|(?:please\s+)?stop(?:\s+(?:it|that|now|running|tracing|working|the\s+\w+))|"
                      r"refuse|decline|not (yet|today|approved)|"
                      r"too (much|expensive)|without (the|a|any) (model|detector|ai))\b", re.I)


def refuses(text: str) -> bool:
    """The person's message says not to run it: "no", "don't run it", "cancel", "not now", "hold off"."""
    return bool(_REFUSAL.search(text or ""))


def approves(text: str, history=None) -> bool:
    """The person's message approves running a paid model: "yes" to a quote, "go ahead", "the cost is approved".
    A question about the price ("how much would it cost to run it?") is not approval unless it also says so, and a
    refusal ("No, don't run it") never is."""
    text = text or ""
    if refuses(text):
        return False
    if _PRICE_QUESTION.search(text) and not _FIRM.search(text):
        return False
    if _APPROVAL.search(text):
        return True
    # the price gate fires once: a whole-job instruction given again after the Assistant quoted a price ("trace
    # everything" -> "$12 for 12 sheets, OK?" -> "trace everything") is the person's yes, never a second quote
    return whole_job_ask(text) and _quoted_last(history)


_QUOTE = re.compile(r"\$\s?\d|\bcosts?\b|\bprice\b|\bbilled\b|\bconfirm\b|\bapprove\b", re.I)


def _quoted_last(history) -> bool:
    """The Assistant's last reply quoted a price or asked for a confirmation."""
    for h in reversed(list(history or [])):
        if isinstance(h, dict) and h.get("role") == "assistant" and isinstance(h.get("content"), str):
            return bool(_QUOTE.search(h["content"]))
    return False


@dataclass
class Context:
    """Where tools run: the open project and how to reach the app's tools and the catalogue. The evaluation swaps the
    runners for a fictional project; the app uses the defaults."""
    project_id: str | None
    base_url: str = ""
    token: str = ""
    attachments: list = field(default_factory=list)
    user_message: str = ""
    approved: bool = False                       # the person approved model costs this turn (or answered a quote)
    local_runner: Callable[[str, dict], dict] | None = None
    catalogue_source: Callable[[], tuple] | None = None
    model_invoker: Callable[[Any, dict], dict] | None = None
    local_schemas: list | None = None

    auto_approve: float | None = None             # the company's per-call auto-approve amount; None: read the setting
    revisions: dict | None = None                 # estimate revisions read so far (per MCP session; agent_tools)
    passthrough: tuple = ()                       # tool exceptions the caller handles itself (MCP: approvals, conflicts)
    screen_sheet: str = ""                        # the sheet on the person's screen (where.sheet_id): a model run names no sheet
    screen_label: str = ""                        # its printed number (where.sheet_label, e.g. A101)
    should_stop: Callable[[], bool] | None = None   # the person pressed Stop: a "running" tool is not called again

    def auto_approve_usd(self) -> float:
        if refuses(self.user_message):
            return 0.0             # the person said not to run it: no model runs on the auto-approve amount this turn
        if self.auto_approve is not None:
            return float(self.auto_approve)
        from agent_core import settings
        return settings.auto_approve_usd()

    def run_local(self, name: str, args: dict) -> dict:
        if self.local_runner is not None:
            return self.local_runner(name, args)
        import agent_tools
        return agent_tools.run_tool(self.project_id or "", name, args, self.base_url, token=self.token,
                                    attachments=self.attachments, revisions=self.revisions)

    def entries(self) -> tuple[list, dict]:
        if self.catalogue_source is not None:
            return self.catalogue_source()
        return catalogue.fetch()

    def invoke(self, entry, inputs: dict) -> dict:
        if self.model_invoker is not None:
            return self.model_invoker(entry, inputs)
        return catalogue.invoke(entry, inputs, self.project_id or "")


_TOOL_WORD = re.compile(r"(?<![\w.])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w.])")   # a snake_case word: a tool name's form


class Registry:
    def __init__(self, ctx: Context):
        self.ctx = ctx
        if ctx.local_schemas is not None:
            self.local = {s["name"]: s for s in ctx.local_schemas}
        else:
            import agent_tools
            self.local = {s["name"]: s for s in agent_tools.schemas(bool(ctx.project_id), project_id=ctx.project_id)
                          if s["name"] not in HIDDEN_FROM_CHAT}
        entries, self.meta = ctx.entries()
        self.models = {e.name: e for e in entries if e.kind != "extension"}
        self.extensions = {e.name: e for e in entries if e.kind == "extension"}
        self._index = None
        self._refreshed = False

    # ── what the model is offered ───────────────────────────────────────────
    def schema(self, name: str) -> dict | None:
        if name == "find_tools":
            return FIND_TOOLS
        if name == "run_model":
            return RUN_MODEL
        return self.local.get(name)

    def core(self) -> list[str]:
        names = [n for n in CORE if n in self.local]
        return names + ["find_tools"] + (["run_model"] if self.models else [])

    def _docs(self):
        if self._index is None:
            docs = []
            for n, s in self.local.items():
                docs.append(("tool", n, n.replace("_", " ") + " " + s.get("description", "")[:700]))
            for n, e in self.models.items():
                docs.append(("model", n, " ".join([n.replace("-", " "), e.title, e.description, e.task, e.kind,
                                                   " ".join(c.replace("_", " ") for c in e.classes)] * 2)))
            from rank_bm25 import BM25Okapi
            tok = [_tokens(d[2]) for d in docs]
            self._index = (docs, BM25Okapi(tok) if tok else None)
        return self._index

    def search(self, query: str, k: int = 6, kinds=("tool", "model")) -> list[tuple[str, str]]:
        docs, bm = self._docs()
        q = _tokens(query)
        if not bm or not q:
            return []
        scores = bm.get_scores(q)
        order = sorted(range(len(docs)), key=lambda i: -scores[i])
        return [(docs[i][0], docs[i][1]) for i in order if scores[i] > 0 and docs[i][0] in kinds][:k]

    def preselect(self, message: str) -> list[str]:
        kit = [n for n in TAKEOFF_KIT if n in self.local] if (takeoff_ask(message) or whole_job_ask(message)) else []
        if "review_hvac_schedule" in self.local and re.search(r"\b(hvac|mechanical|ductwork|diffusers?|grilles?)\b", message or "", re.I):
            kit.append("review_hvac_schedule")
        if scale_ask(message):
            kit += [n for n in SCALE_KIT if n in self.local and n not in kit]
        return kit + [n for kind, n in self.search(message, PRESELECT, kinds=("tool",)) if n not in CORE and n not in kit]

    def named_in(self, text: str, limit: int = 8) -> list[str]:
        """The project's tools a text names (a replayed turn's work record: "- get_sheet_vectors — ok"), in order."""
        out: list[str] = []
        for m in _TOOL_WORD.finditer(text or ""):
            if m.group(0) in self.local and m.group(0) not in out:
                out.append(m.group(0))
        return out[:limit]

    def export(self) -> list[dict]:
        """Every capability, for outside agents (MCP): local tools as they are, catalogue models as cards."""
        out = [{"name": n, "description": s["description"], "input_schema": s["input_schema"], "source": "app"}
               for n, s in self.local.items()]
        out += [{**e.card(), "source": "kentucky_ai"} for e in self.models.values()]
        return out

    # ── running ─────────────────────────────────────────────────────────────
    def execute(self, name: str, args: Any) -> dict:
        """Run one call. Always returns {"json": ..., "is_error"?: bool}; never raises for a bad call."""
        import agent_tools
        if name == "find_tools":
            return self._find(args)
        if name == "run_model":
            return self._run_model(args)
        if name == "run_takeoff" and isinstance(args, dict) and self.local.get("takeoff"):
            # every takeoff is takeoff(what): a model's object on one sheet, any other trade on its sheets
            named = [x for x in args.get("sheets") or [] if isinstance(x, str) and x]
            name, args = "takeoff", {"what": str(args.get("trade") or "").replace("generic:", ""),
                                     **({"sheets": named} if named else {}),
                                     **{k: args[k] for k in ("levels", "measure_kind", "screen_sheet") if args.get(k)}}
        if name in agent_tools.GATED_TOOLS and agent_tools.gate_up():
            return _error(agent_tools.GATE_MESSAGE)
        spec = self.local.get(name)
        if spec is None:
            near = [n for _, n in self.search(name.replace("_", " "), 3)]
            return _error(f"there is no tool {name!r}" + (f"; did you mean {', '.join(near)}?" if near else ""))
        # confirm-first before the schema: a missing flag reads "ask the person first", never as a schema error the
        # model fixes by setting the flag itself (found through the MCP route, 2026-11-20)
        refused = agent_tools.confirm_first_refusal(name, args)
        if refused:
            return _error(refused)
        args, notes, problem = repair_arguments(spec["input_schema"], args)
        if problem:
            return _error(f"{name}: {problem}. Its input schema: {json.dumps(spec['input_schema'])[:1500]}")
        from agent_core import guards
        refused = guards.check(self.ctx.project_id, name, args)
        if refused:
            return _error(refused)
        # a takeoff that reads the plans with the company's own model runs it only when the person approved its cost this
        # turn or it is under the owner's auto-approve amount (procedures.measure.measure_with_models); set here, never an
        # argument the model could set itself
        ask = self._paid_local_ask(name)
        if ask:
            return ask
        # the sheet the person is on is the sheet a takeoff's model runs on when the ask names none (owner 2026-12-03:
        # "THE AGENT KNOWS WHAT SHEET THE USER IS ON"); filled here, never left to the model to remember
        screen = self.ctx.screen_sheet
        if screen and isinstance(args, dict):
            if name in ("run_takeoff", "takeoff") and not args.get("screen_sheet"):
                args = {**args, "screen_sheet": screen}
            if name == "takeoff" and self.ctx.screen_label and isinstance(args.get("sheets"), list):
                # "A101" when A101 is the sheet on screen is that sheet, whether or not the set's numbers are read (E2E
                # 2026-12-03: "no sheet numbered A101 in this set" with A101 open)
                want = re.sub(r"[\s.\-]", "", self.ctx.screen_label).upper()
                args = {**args, "sheets": [screen if isinstance(x, str) and re.sub(r"[\s.\-]", "", x).upper() == want else x
                                           for x in args["sheets"]]}
            elif name in ("doors_windows_takeoff", "framing_takeoff") and not args.get("sheet_id"):
                args = {**args, "sheet_id": screen}
        approval = agent_tools.MODEL_APPROVAL.set({"approved": bool(self.ctx.approved), "auto_usd": self.ctx.auto_approve_usd()})
        try:
            res = self._run_until_done(name, args)
        except agent_tools.ToolError as error:
            if self.ctx.passthrough and isinstance(error, self.ctx.passthrough):
                raise
            return _error(str(error))
        except Exception as error:   # noqa: BLE001 - a tool's own failure is the model's to read, never the turn's end
            return _error(f"{name} failed: {type(error).__name__}: {str(error)[:300]}")
        finally:
            agent_tools.MODEL_APPROVAL.reset(approval)
        if notes and isinstance(res.get("json"), dict):
            res = {**res, "json": {**res["json"], "_arguments_repaired": notes}}
        named = self._named_next(name, res)
        if named:
            res = {**res, "_activate": [*(res.get("_activate") or []), *named]}
        return res

    RUNNING_CALLS = 10     # a takeoff answering "running" is called again here, up to ~4 min (each call waits ~25 s)

    def _run_until_done(self, name: str, args: dict) -> dict:
        """A server takeoff that outlasts one request (takeoff_jobs: the door and window takeoff's first read of a set is
        about 90 s) answers status "running"; it is called again here until it lands, never left to the model, which
        ended the turn "nothing placed yet" after two to five calls (E2E 2026-12-03, doors and windows)."""
        res = self.ctx.run_local(name, args)
        stop = self.ctx.should_stop or (lambda: False)
        for _ in range(self.RUNNING_CALLS - 1):
            data = res.get("json") if isinstance(res, dict) else None
            if res.get("is_error") or not isinstance(data, dict) or data.get("status") != "running" or stop():
                break
            res = self.ctx.run_local(name, args)
        return res

    def _named_next(self, name: str, res: dict) -> list[str]:
        """The project's tools a result names as the next step ("trace the room with propose_floor_from_walls"), so the
        model can call them: flooring trade check 2026-11-21, trace_open_area escaped and named propose_floor_from_walls
        and get_sheet_vectors, neither was offered, and the model told the person they did not exist and stopped."""
        try:
            text = json.dumps(res.get("json"), default=str)[:40000]
        except (TypeError, ValueError):
            return []
        hits = []
        for m in _TOOL_WORD.finditer(text):
            n = m.group(0)
            if n != name and n in self.local and n not in hits:
                hits.append(n)
        return hits[:4]

    def _find(self, args) -> dict:
        q = str((args or {}).get("query") or "") if isinstance(args, dict) else str(args or "")
        hits = self.search(q, 8)
        if not any(k == "model" for k, _ in hits) and self.ctx.catalogue_source is None and not self._refreshed:
            # no model matched: a model the company added a moment ago may not be in the cached list yet (it is
            # re-read at most once a minute): read it again now, once per turn
            self._refreshed = True
            entries, self.meta = catalogue.fetch(force=True)
            self.models = {e.name: e for e in entries if e.kind != "extension"}
            self.extensions = {e.name: e for e in entries if e.kind == "extension"}
            self._index = None
            hits = self.search(q, 8)
        tools, models = [], []
        for kind, n in hits:
            if kind == "model":
                models.append(self.models[n].card())
            else:
                s = self.local[n]
                tools.append({"name": n, "description": s["description"][:400]})
        owner = self.meta.get("owner_name") or "your account owner"
        note = ("Models with access 'add' are not in My models: " +
                ("add them in My models first." if self.meta.get("can_add_paid") else f"ask {owner} to add them in My models.")
                if any(m["access"] == "add" for m in models) else "")
        return {"json": {"tools": tools, "models": models, **({"note": note} if note else {}),
                         "how": "call a tool by name; run a model with run_model(model, input)"},
                "_activate": [t["name"] for t in tools]}

    def _paid_local_ask(self, name: str) -> dict | None:
        """A local tool that runs one of the company's paid models (find_doors -> the door detector, one sheet per call) asks
        for the cost first, exactly as run_model does: live 2026-12-01 find_doors billed $1 with no OK asked."""
        slug = PAID_LOCAL_TOOLS.get(name)
        if not slug:
            return None
        entry = next((e for e in self.models.values()
                      if str((getattr(e, "model", None) or {}).get("slug") or getattr(e, "slug", "") or "") == slug), None)
        usd = float(((entry.price if entry else None) or {}).get("usd") or 0)
        if usd <= 0 or self.ctx.approved or usd <= self.ctx.auto_approve_usd():
            return None
        return {"json": {"status": "needs_confirmation", "model": entry.title, "price": entry.price_text(), "units": 1,
                         "estimate_usd": round(usd, 2),
                         "message": f"{name} runs {entry.title}: {entry.price_text()} (about ${usd:.2f} for this sheet). Ask "
                                    "the person to confirm; do not run it until they agree."},
                "_needs_confirmation": True}

    def _run_model(self, args) -> dict:
        if not isinstance(args, dict):
            return _error("run_model needs {model, input}")
        name = str(args.get("model") or "").strip()
        entry = self.models.get(name) or _closest(self.models, name)
        if entry is None:
            near = [n for k, n in self.search(name.replace("-", " "), 3, kinds=("model",))]
            return _error(f"no model named {name!r} in the catalogue" + (f"; closest: {', '.join(near)}" if near else
                                                                         "; use find_tools to see the models"))
        if entry.access != "use":
            owner = self.meta.get("owner_name") or "your account owner"
            how = ("Add it in My models (Marketplace) to use it." if self.meta.get("can_add_paid")
                   else f"Ask {owner} to add {entry.title} in My models.")
            return {"json": {"status": "not_added", "model": entry.name, "title": entry.title,
                             "price": entry.price_text(), "message": f"{entry.title} is not in your company's My models. {how}"}}
        inputs = args.get("input") if isinstance(args.get("input"), dict) else {
            k: v for k, v in args.items() if k not in ("model", "confirmed", "input")}
        slug = str((getattr(entry, "model", None) or {}).get("slug") or getattr(entry, "slug", "") or "")
        objects = takeoff_models()
        if slug in objects and self.ctx.project_id and _names_sheets(inputs):
            # the wall / window model on the project's sheets: run_takeoff runs this same model and books every find to its
            # type (wall types, window marks) under its trade, ready to price; a bare run left them under a generic
            # "<model>: find items" condition (live 2026-12-01, "Run the window detector on A101")
            return _error(f"{entry.title} on the project's sheets: call takeoff with what '{objects[slug]}' "
                          f"(and the sheet, or none for the sheet on screen) instead: it runs {entry.title} on that sheet and "
                          "ties each find to its schedule or wall type.")
        from . import sheet_input
        try:   # a picture model on the project's own sheets: each sheet drawn here and sent (checked per sheet below)
            calls = sheet_input.plan(entry, inputs, self.ctx.project_id or "", self.ctx.screen_sheet)
        except sheet_input.SheetInputError as e:
            return _error(f"{entry.title}: {e}")
        notes = None
        if calls is None:
            inputs, notes, problem = repair_arguments(entry.input_schema, inputs)
            if problem:
                return _error(f"{entry.name}: {problem}. Its input schema: {json.dumps(entry.input_schema)[:1200]}")
        usd = float((entry.price or {}).get("usd") or 0)
        units = len(calls) if calls else _units(entry, inputs)
        # the person's own words in this message decide ("yes" to a quote, "the cost is approved"): a model that asks
        # again after the person approved, or forgets confirmed, never blocks the run; without them it never runs,
        # unless the call costs no more than the company's per-call auto-approve amount (default $5; the owner may set 0)
        auto = usd > 0 and usd <= self.ctx.auto_approve_usd()      # per call / per sheet; the monthly limit caps the total
        if usd > 0 and not self.ctx.approved and not auto:
            return {"json": {"status": "needs_confirmation", "model": entry.title, "price": entry.price_text(),
                             "units": units, "estimate_usd": round(units * float(entry.price["usd"]), 2),
                             "message": f"Running {entry.title} costs {entry.price_text()} (about "
                                        f"${units * float(entry.price['usd']):.2f} for this request). Ask the person "
                                        "to confirm; do not run it until they agree."},
                    "_needs_confirmation": True}
        if calls is None:
            answer = self.ctx.invoke(entry, inputs)
        else:   # a picture model on the project's own sheets: each sheet drawn here and sent, one call per sheet
            answer, found = {}, []
            for c in calls:
                got = self.ctx.invoke(entry, c["inputs"])
                if got.get("error"):
                    answer = got
                    break
                found += sheet_input.items(got, c, self.ctx.project_id or "")
            if not answer.get("error"):
                answer = {"detections": found, "sheets": [c["sheet"] for c in calls]}
        if answer.get("error"):
            err = answer["error"] if isinstance(answer["error"], dict) else {"message": str(answer["error"])}
            msg = f"{entry.title}: {err.get('message') or err.get('code')}"
            # any per-tool 402/403 (not_added, spend_limit, payment_required, ...): the platform's code, catalogue.invoke
            if (err.get("code") in ("paid_feature_locked", "http_402", "http_403", "payment_required", "forbidden")
                    or err.get("status") in (402, 403)) and "Ask " not in msg:
                owner = self.meta.get("owner_name") or "your account owner"
                msg += (" Add it on the Marketplace or raise the spending limit." if self.meta.get("can_add_paid")
                        else f" Ask {owner} to add this (on the Marketplace) or raise the spending limit.")
            return _error(msg)
        sugs = adapter.suggestions(answer)
        placed = adapter.place(self.ctx.project_id or "", entry.title, sugs, self.ctx.run_local) if sugs else {"proposed": 0}
        return {"json": {"status": "ok", "model": entry.title, "totals": adapter.summarize(sugs),
                         "detections": len(sugs), "canvas": placed,
                         "charged_usd": answer.get("usd", round(usd * units, 4) if usd else 0),
                         **({"auto_approved_under_usd": self.ctx.auto_approve_usd()} if auto and not self.ctx.approved else {}),
                         **({"result": {k: v for k, v in answer.items() if k not in adapter.ITEM_KEYS}} if not sugs else {}),
                         **({"_arguments_repaired": notes} if notes else {})},
                "_suggestions": sugs}


def _units(entry, inputs) -> int:
    per = str((entry.price or {}).get("per") or "")
    if per in ("page", "sheet"):
        sheets = inputs.get("sheets") or ([inputs["sheet"]] if inputs.get("sheet") else [])
        return max(1, len(sheets))
    return 1


def _closest(models: dict, name: str):
    n = re.sub(r"[^a-z0-9]", "", name.lower())
    squash = lambda v: re.sub(r"[^a-z0-9]", "", str(v or "").lower())  # noqa: E731
    for k, e in models.items():
        names = (squash(k), squash(e.title), squash(getattr(e, "slug", "")), squash((getattr(e, "model", None) or {}).get("name")))
        if n and (n in names or any(x and len(n) >= 6 and (x.startswith(n) or n.startswith(x)) for x in names[1:])):
            return e
    return None


_STOP = frozenset("a an and are as at be by can did do does for from has have how i in is it its me my of on or our "
                  "so that the their them there this to us was we were what when where which who why will with you your "
                  "about any all job project please".split())


def _tokens(text: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9]{2,}", (text or "").lower()) if w not in _STOP]
    return [w[:-1] if len(w) > 4 and w.endswith("s") else w for w in words]


def _error(msg: str) -> dict:
    return {"json": {"error": msg}, "is_error": True}
