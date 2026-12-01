"""OpenRouter Chat Completions adapter, pinned to one upstream inference provider.

Reuses the Cerebras adapter's message/tool projection and fail-closed stream
handling (both speak the OpenAI Chat Completions dialect). Each model is pinned
to an explicit list of OpenRouter upstreams, so a run never silently lands on a
host or quantization outside the ones being evaluated; the serving host of
every response is recorded.
"""
from __future__ import annotations

import sys

import json
import os
import logging
import re
import time
import uuid
from types import SimpleNamespace

from agent_runtime import cerebras_provider
from agent_runtime.cerebras_provider import (Block, CerebrasClient, CerebrasMessages, CerebrasStream, ModelProtocolError, ProviderFailure,
                                             _field, provider_failure)

BASE_URL = "https://openrouter.ai/api/v1"

# model -> pinned upstream, prompt guard (counted tokens), output allowance and
# the open-weight tokenizer used to count. Upstream choice and limits from
# OpenRouter's /models/{id}/endpoints (2026-10-19).
MODELS = {
    # Cerebras fp16: 65,536-token context, 32,768 max completion. The guard plus
    # the output allowance stays inside the window (live rounds used <= 600
    # completion tokens including reasoning).
    "qwen/qwen3.8-27b": {"upstream": ["cerebras/fp16"], "context_safe_tokens": 58_000, "max_output_tokens": 6144,
                         "images": True, "tokenizer": "Qwen/Qwen3.6-27B"},
    # Baseten US first (highest median throughput), then CoreWeave. Live 2026-10-21 about one call in five on those two
    # plus Together came back 503 in under a second (OpenRouter's shared capacity), and a visitor's "Find the rooms"
    # ended in an error; the owner chose more hosts. Added from /models/{id}/endpoints the same day: priced at or below
    # Baseten, ~99%+ 1-day uptime, fp8 or unquantized (no fp4), US/EU companies only. OpenRouter falls through the list
    # in order. The guard sits below the 1,048,576-token window less the output allowance (owner lifted the 85K Claude
    # price-tier guard for it, 2026-10-19); Nebius serves 1,048,000.
    # Modal dropped 2026-10-23: the live sandbox's calls fell through to it and each took 123-193 s (CoreWeave the
    # night before: 1-5 s); a visitor's "HELLO" looked hung.
    "deepseek/deepseek-v4.1-flash": {"upstream": ["baseten/us", "coreweave/fp8", "deepinfra/fp8", "nebius/fp8",
                                                  "parasail/fp8", "novita/fp8", "fireworks", "together"],
                                     "context_safe_tokens": 1_000_000, "max_output_tokens": 16000,
                                     "images": True, "tokenizer": "deepseek-ai/DeepSeek-V4-Flash",
                                     # Sierra A8.1 2026-10-22 (Spline harness and this chat): "effort" and a thinking-token
                                     # cap were ignored once an image was in the request (8-16k thinking tokens, 60-130 s
                                     # a round); thinking off answered the same narrow questions in 1-2 s. "plan" thinks on
                                     # every round except the one that looks at a fresh sheet image (sent unthinking), and
                                     # the rounds that think carry no image (audit 2026-10-22: with every tool round
                                     # unthinking, the answer contradicted its own cited schedule cells in 7 of 8 runs; with
                                     # thinking, 1 of 8 and every door listed). The takeoff core
                                     # instead of the whole catalogue, and only the newest sheet image kept in the history
                                     # sent (prompts had grown from 50k to 123k tokens by mid-sheet).
                                     "thinking": "plan", "focused_tools": True, "keep_images": 1, "old_result_chars": 1500,
                                     "nudge_announced_steps": True,
                                     # the round that writes up tool results thinks at low (held-out sets 34-35, side by
                                     # side on never-seen questions: 22/23 correct vs 21/23 at medium, slowest answer
                                     # 19.7 s vs 43.8 s and 33.7 s vs 38.4 s); the request round still plans at medium
                                     "tool_round_effort": "low"},
}
# Without a tokenizer, bound tokens by serialized bytes: JSON-heavy drawing text
# measured 4.2-4.5 bytes per Qwen token, so 2.5 over-reserves rather than under.
BYTES_PER_TOKEN = 2.5
# Chat-template framing (role markers, the tool-definition preamble) on top of
# the tokenized JSON, and headroom for a tokenizer revision between releases.
# The first live Qwen round billed 36,231 prompt tokens against 36,442 counted here.
TEMPLATE_TOKENS, TOKENIZER_MARGIN = 1024, 1.03
# Per image, counted instead of its base64 bytes. A 1400 px render is about
# 2,500 Qwen vision tokens; settlement stops the ledger if a provider bills more.
IMAGE_TOKENS = 4096
_tokenizers = {}


def _tokenizer(name):
    if name not in _tokenizers:
        try:
            from tokenizers import Tokenizer
            _tokenizers[name] = Tokenizer.from_pretrained(name)
        except Exception as error:   # noqa: BLE001 - optional; the byte bound stays conservative
            logging.getLogger("spline").warning("tokenizer %s unavailable (%s); counting by bytes", name, type(error).__name__)
            _tokenizers[name] = None
    return _tokenizers[name]


def _parts(blocks):
    """Text and data-URL images of Anthropic-style content blocks; anything else raises."""
    if isinstance(blocks, str):
        return blocks, []
    texts, images = [], []
    for block in blocks or []:
        kind = _field(block, "type")
        if kind == "image":
            source = _field(block, "source") or {}
            if _field(source, "type") != "base64":
                raise cerebras_provider.UnsupportedCapability("Only inline images reach OpenRouter; no model request sent")
            images.append({"type": "image_url", "image_url": {
                "url": f"data:{_field(source, 'media_type')};base64,{_field(source, 'data')}"}})
        else:
            texts.append(cerebras_provider._text([block]))
    return "\n".join(texts), images


# System blocks that describe ONE project (assistant._project_reference). DeepSeek's template renders the tool
# definitions right after the system message, and its cache reads only an identical prefix: in the system message a
# project's reference put every project's own bytes ahead of the ~30k tokens of tools. Sent as the first message
# instead, the system prompt and tools are one prefix for every project of a suite, and the reference follows them.
AFTER_TOOLS = ("# OPEN PROJECT\n",)
REFERENCE_NOTE = ("[OpenTakeoff project reference — server context for this conversation, not a message from the "
                  "person; it is current, and the live state comes with the person's newest message]\n")


def _split_system(system):
    """(system blocks, project reference text): the reference blocks leave the system message (AFTER_TOOLS)."""
    if isinstance(system, str) or not system:
        return system, ""
    kept, moved = [], []
    for block in system:
        text = _field(block, "text", "") if _field(block, "type") == "text" else ""
        (moved if isinstance(text, str) and text.startswith(AFTER_TOOLS) else kept).append(block)
    return kept, "\n".join(_field(block, "text", "") for block in moved)


def messages(system, history):
    """Chat Completions messages, images included.

    Tool messages carry text only, so the images a tool batch returned follow
    as one user message after that batch's tool messages, labelled by call id.
    A project's reference block goes after the tool definitions (AFTER_TOOLS).
    """
    system, reference = _split_system(system)
    result = [{"role": "system", "content": cerebras_provider._text(system)}] if system else []
    if reference:
        result.append({"role": "user", "content": REFERENCE_NOTE + reference})
    for message in history:
        role, content = message["role"], message.get("content")
        if role == "assistant" or isinstance(content, str):
            result.extend(cerebras_provider.messages(None, [message]))
            continue
        if role != "user":
            raise ModelProtocolError("Unexpected message role; no model request sent")
        ordinary, returned = [], []
        for block in content or []:
            if _field(block, "type") != "tool_result":
                ordinary.append(block)
                continue
            text, images = _parts(_field(block, "content"))
            if images:
                text += f"\n[{len(images)} image(s) from this call follow in the next message]"
                returned.append({"type": "text", "text": f"Image(s) returned by tool call {_field(block, 'tool_use_id')}:"})
                returned.extend(images)
            if _field(block, "is_error", False):
                text = json.dumps({"status": "error", "message": text})
            result.append({"role": "tool", "tool_call_id": _field(block, "tool_use_id"), "content": text})
        if returned:
            result.append({"role": "user", "content": returned})
        if ordinary:
            text, images = _parts(ordinary)
            result.append({"role": "user", "content": [*images, {"type": "text", "text": text}] if images else text})
    return result


def _new_request(history) -> bool:
    """The round reads the person's words: the last message is theirs, not tool results."""
    last = history[-1] if history else {}
    if last.get("role") != "user":
        return False
    content = last.get("content")
    return isinstance(content, str) or not any(_field(b, "type") == "tool_result" for b in content or [])


IMAGE_DROPPED = "[an earlier sheet image, left out to keep the request small: call get_sheet_image again to see it]"


def _looks_at_image(sent) -> bool:
    """The round reads a sheet image a tool just returned: the request ends with the image message (messages() puts a
    tool's pictures in a user message right after its results)."""
    last = sent[-1] if sent else {}
    return (last.get("role") == "user" and isinstance(last.get("content"), list)
            and any(p.get("type") == "image_url" for p in last["content"]))


def _effort(thinking, history, sent, tool_default=None) -> str:
    """The reasoning effort of one round. ``thinking`` True: always medium. "plan": medium on the round that reads the
    person's request and on every tool round, including the one that writes the answer from the tool results, except
    the round that looks at a sheet image a tool just returned: an image in the request made the model think 8-16k
    tokens whatever the effort (Sierra A8.1), so that round runs unthinking, and every round that thinks is sent with
    its earlier images left out (``sent`` is changed in place), unless the person attached the image. Otherwise none."""
    if thinking is True:
        return "medium"
    if thinking != "plan":
        return "none"
    if _looks_at_image(sent):
        # a fresh image: a tool's picture is read unthinking; the person's own attachment is read with thinking
        return "medium" if _new_request(history) else "none"
    for m in sent:
        if m.get("role") == "user" and isinstance(m.get("content"), list) and any(p.get("type") == "image_url" for p in m["content"]):
            m["content"] = [p if p.get("type") != "image_url" else {"type": "text", "text": IMAGE_DROPPED} for p in m["content"]]
    # The round that reads the request plans at medium; a round after tool results mostly writes up what the tools
    # returned, and at medium it thought ~4k hidden tokens first (live UI run 2026-10-25: a 400-token panel answer
    # took 20 s, 3.9k of its 4.3k output tokens reasoning, the panel blank the whole time).
    if _new_request(history):
        return FIRST_ROUND_EFFORT
    return TOOL_ROUND_EFFORT if os.getenv("OTP_TOOL_ROUND_EFFORT") or not tool_default else tool_default


def _effort_env(name: str) -> str:
    # DeepSeek's own levels are low / high / max; the gateway's "medium" reaches it as high (api-docs.deepseek.com,
    # thinking mode: "medium, high and xhigh map to high")
    value = os.getenv(name, "medium").strip().lower()
    return value if value in ("none", "low", "medium") else "medium"


FIRST_ROUND_EFFORT = _effort_env("OTP_FIRST_ROUND_EFFORT")
TOOL_ROUND_EFFORT = _effort_env("OTP_TOOL_ROUND_EFFORT")


CUT_STEP = 4


def lean(result, keep_images=None, old_result_chars=None):
    """The request a model that pays for every token in latency is sent; the conversation itself is unchanged.
    keep_images: only the newest N image messages keep their pictures. old_result_chars: tool results before the
    newest two rounds are cut to this many characters unless they carry protected source/quantity evidence.
    A message, once cut, is cut the same way every later round. The line that cuts moves in steps of CUT_STEP rounds,
    not every round: each move rewrites the requests' bytes from the first newly cut result on, so moving it every round
    re-sent the last two rounds uncached on every call (DeepSeek caches an identical prefix only). Up to CUT_STEP - 1
    more rounds stay whole in between, read from the cache."""
    if not keep_images and not old_result_chars:
        return result
    out = [dict(m) for m in result]
    if keep_images:
        seen = 0
        for m in reversed(out):
            if m["role"] == "user" and isinstance(m.get("content"), list) and any(p.get("type") == "image_url" for p in m["content"]):
                seen += 1
                if seen > keep_images:
                    m["content"] = [p if p.get("type") != "image_url" else {"type": "text", "text": IMAGE_DROPPED}
                                    for p in m["content"]]
    if old_result_chars:
        from agent_runtime.source_history import retains_evidence
        assistants = [i for i, m in enumerate(out) if m["role"] == "assistant"]
        cut_before = assistants[(len(assistants) - 2) // CUT_STEP * CUT_STEP] if len(assistants) >= 2 else 0
        for m in out[:cut_before]:
            if (m["role"] == "tool" and isinstance(m.get("content"), str)
                    and len(m["content"]) > old_result_chars and not retains_evidence(m["content"])):
                m["content"] = m["content"][:old_result_chars] + f" … [cut: {len(m['content']) - old_result_chars} more characters of an earlier result]"
    return out


class OpenRouterClient(CerebrasClient):
    provider = "openrouter"

    def __init__(self, key=None, *, model, sdk=None):
        if model not in MODELS:
            raise ProviderFailure("Model is not configured for OpenRouter", category="unsupported_model")
        self.model = model
        self.upstream = MODELS[model]["upstream"]
        self.context_safe_tokens = MODELS[model]["context_safe_tokens"]
        self.max_output_tokens = MODELS[model]["max_output_tokens"]
        self.supports_images = MODELS[model]["images"]
        self.thinking = MODELS[model].get("thinking", True)
        self.focused_tools = MODELS[model].get("focused_tools", False)
        self.keep_images = MODELS[model].get("keep_images")
        self.old_result_chars = MODELS[model].get("old_result_chars")
        self.nudge_announced_steps = MODELS[model].get("nudge_announced_steps", False)
        self.tool_round_effort = MODELS[model].get("tool_round_effort")
        if sdk is None:
            from openai import OpenAI

            import claude
            sdk = OpenAI(api_key=key, base_url=BASE_URL, max_retries=0, timeout=claude.model_timeout(sys.modules.get("openai")))
        self.sdk = sdk
        self.completed_responses = 0
        self.served = []          # provider OpenRouter reports per completed response
        self.messages = OpenRouterMessages(self)


class OpenRouterMessages(CerebrasMessages):
    def payload(self, kwargs):
        # The parent projects text-only history; rebuild it with images.
        payload = super().payload({**kwargs, "system": None, "messages": []})
        payload["messages"] = lean(messages(kwargs.get("system"), kwargs["messages"]),
                                   self.client.keep_images, self.client.old_result_chars)
        if self.client.model.startswith("deepseek/"):
            # Image-reading rounds run without thinking. When thinking resumes,
            # DeepSeek still requires reasoning_content on every assistant turn;
            # the gateway maps this field to that name. Preserve returned bytes,
            # and explicitly represent the empty reasoning of nonthinking turns.
            for message in payload["messages"]:
                if message["role"] == "assistant":
                    message.setdefault("reasoning", "")
        effort = kwargs.get("effort") or _effort(self.client.thinking, kwargs["messages"], payload["messages"],
                                                 self.client.tool_round_effort)
        payload.pop("reasoning_effort", None)
        # The pinned endpoints list neither parallel_tool_calls nor structured
        # outputs (strict tools); with require_parameters on, either one makes
        # OpenRouter refuse the route (404). Server validators stay authoritative.
        payload.pop("parallel_tool_calls", None)
        for tool in payload.get("tools", []):
            tool["function"].pop("strict", None)
        payload["extra_body"] = {
            # Only the listed hosts, tried in order; never one outside the list.
            "provider": {"order": self.client.upstream, "only": self.client.upstream, "allow_fallbacks": len(self.client.upstream) > 1,
                         "require_parameters": True},
            # medium for assistant turns; a caller that needs the whole output allowance for its answer passes
            # effort="none" (llm.complete's background tasks: at 200 tokens, medium thinking left the answer empty)
            # thinking off is effort "none": the one form the hosted gateway admits (controlplane gateway.py) and the
            # model honours with an image in the request (0 thinking tokens; "low" still ran ~5k and a token cap was
            # ignored). "plan" (_effort): medium except on the round that reads a fresh tool image (eval 2026-10-22,
            # Chase: with no planning round, "walls, doors and windows" got the doors and windows only).
            "reasoning": {"effort": effort},
            "usage": {"include": True},
        }
        return payload

    def count_tokens(self, **kwargs):
        # Over-counting only costs admission headroom; under-counting stops the
        # ledger at settlement (usage above the reservation), so err high.
        payload = self.payload(kwargs)
        images = 0
        for message in payload["messages"]:
            if isinstance(message.get("content"), list):
                images += sum(part.get("type") == "image_url" for part in message["content"])
                message["content"] = [part for part in message["content"] if part.get("type") != "image_url"]
        text = json.dumps({key: payload[key] for key in ("messages", "tools") if key in payload}, ensure_ascii=False, allow_nan=False)
        tokenizer = _tokenizer(MODELS[self.client.model]["tokenizer"])
        if tokenizer is None:
            return SimpleNamespace(input_tokens=int(len(text.encode()) / BYTES_PER_TOKEN) + 1024 + images * IMAGE_TOKENS,
                                   estimate_method="serialized_bytes_upper_bound")
        counted = len(tokenizer.encode(text).ids)
        return SimpleNamespace(input_tokens=int(counted * TOKENIZER_MARGIN) + TEMPLATE_TOKENS + images * IMAGE_TOKENS,
                               estimate_method="open_weight_tokenizer_with_margin")

    def stream(self, **kwargs):
        return OpenRouterStream(self.client, self.payload(kwargs))


class _NotingWire:
    """Passes the SDK stream through, capturing provider and usage metadata per chunk."""
    def __init__(self, stream, wire):
        self.stream, self.wire = stream, wire

    def __iter__(self):
        for chunk in self.wire:
            self.stream.note(chunk)
            yield chunk

    def close(self):
        self.wire.close()


# DeepSeek's own tool-call markup. Live 2026-10-20 an upstream returned it as text instead of tool_calls: the public
# demo's visitor saw `<｜DSML｜ invoke name="query_table">` and no tool ran. It is held back from the screen and read
# as the tool calls it is.
DSML = "<\uff5cDSML\uff5c"
DSML_DOUBLE = "<\uff5c\uff5cDSML\uff5c\uff5c"  # observed on the team workspace, 2026-10-25
DSML_PREFIXES = (DSML, DSML_DOUBLE)


def _dsml_start(text: str) -> int:
    return min((i for prefix in DSML_PREFIXES if (i := text.find(prefix)) >= 0), default=-1)


# Quotes optional, either kind; an invoke may run to the end of the reply when its closing tag never came.
_DSML_INVOKE = re.compile(r"<\uff5cDSML\uff5c\s*invoke\s+name=[\"']?([\w.:-]+)[\"']?\s*/?>(.*?)"
                          r"(?=</\uff5cDSML\uff5c\s*invoke\s*>|<\uff5cDSML\uff5c\s*invoke\b|</\uff5cDSML\uff5c\s*\w*calls\s*>|\Z)", re.S)
_DSML_PARAM = re.compile(r"<\uff5cDSML\uff5c\s*parameter\s+name=[\"']?([\w.:-]+)[\"']?(?:\s+string=[\"']?(true|false)[\"']?)?\s*>(.*?)"
                         r"</\uff5cDSML\uff5c\s*parameter\s*>", re.S)


def _dsml_calls(text: str) -> list:
    """[(name, arguments)] of the markup's invokes; string="false" values are JSON (numbers, lists, ``""``)."""
    text = text.replace(DSML_DOUBLE, DSML).replace("</｜｜DSML｜｜", "</｜DSML｜")
    calls = []
    for name, body in _DSML_INVOKE.findall(text):
        arguments = {}
        for key, is_string, value in _DSML_PARAM.findall(body):
            if is_string == "false":
                try:
                    value = json.loads(value)
                except ValueError:
                    pass
            arguments[key] = value
        calls.append((name, arguments))
    return calls


def _visible(text: str) -> str:
    """The part of the reply before any markup, minus a trailing fragment that may be the markup starting."""
    cut = _dsml_start(text)
    if cut >= 0:
        return text[:cut]
    for n in range(min(max(map(len, DSML_PREFIXES)) - 1, len(text)), 0, -1):
        if any(prefix.startswith(text[-n:]) for prefix in DSML_PREFIXES):
            return text[:-n]
    return text


# Upstream busy or briefly down, before any of the response arrived: four more tries over ~37 s, then the turn ends as
# before. Live 2026-10-21 about one call in five on the pinned hosts came back 503 in under a second (shared capacity),
# up to three in a row inside 10 s, so the waits grow past that.
RETRY_STATUSES = (502, 503, 504, 529)
RETRY_WAITS = (2.0, 5.0, 10.0, 20.0)


class OpenRouterStream(CerebrasStream):
    SERVICE = "OpenRouter"
    cached, reported_cost, served_by = 0, None, None

    def __enter__(self):
        for wait in (*RETRY_WAITS, None):
            try:
                self.wire = self.client.sdk.chat.completions.create(**self.payload, stream=True,
                                                                  stream_options={"include_usage": True})
                break
            except Exception as error:
                # Nothing came back yet, so asking again cannot repeat a tool call. Live 2026-10-21: one 503 from
                # OpenRouter on the 7th call of the demo's "Find the rooms" ended the turn after the rooms were found.
                if wait is not None and getattr(error, "status_code", None) in RETRY_STATUSES:
                    time.sleep(wait)
                    continue
                self._fail(error)
        self.wire = _NotingWire(self, self.wire)
        return self

    def _fail(self, error):
        failure = provider_failure(error, "OpenRouter request failed; no tool calls from this response ran")
        # OpenRouter's short error text (routing, rate limit, context) carries
        # no credentials and is the only way to tell an upstream refusal apart.
        body = getattr(error, "body", None)
        detail = body.get("message") if isinstance(body, dict) else None
        raw = ((body.get("metadata") or {}).get("raw") if isinstance(body, dict) else None)
        failure.detail = " | ".join(str(part)[:300] for part in (detail, raw) if part)
        failure.service = "OpenRouter"
        raise failure from None

    @property
    def text_stream(self):
        shown = 0
        try:
            for _ in super().text_stream:
                visible = _visible("".join(self.prose))
                yield visible[shown:]
                shown = max(shown, len(visible))
        except ProviderFailure as failure:
            failure.service = "OpenRouter"
            raise
        rest = _visible("".join(self.prose) + "\n")[:-1]   # the held-back tail was not markup after all
        if rest[shown:] and _dsml_start("".join(self.prose)) < 0:
            yield rest[shown:]

    def note(self, chunk):
        self.served_by = getattr(chunk, "provider", None) or self.served_by
        usage = chunk.usage
        if usage is not None:
            self.cached = (getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0)
                           or getattr(usage, "prompt_cache_hit_tokens", 0) or 0)   # the latter: DeepSeek's own API
            self.reported_cost = (usage.model_extra or {}).get("cost")

    def get_final_message(self):
        text = "".join(self.prose)
        thought = "".join(self.reasoning)
        # The markup may come in the reply or, with the reply empty, in the reasoning; the upstream may mark the reply
        # stop or tool_calls (live 2026-10-20: turns that said "I'll pull the schedule" then ended with no tool run).
        markup_at = _dsml_start(text)
        source = text if markup_at >= 0 else thought if _dsml_start(thought) >= 0 and not text.strip() else ""
        if self.finish in ("stop", "tool_calls") and not self.calls and source:
            calls = _dsml_calls(source)
            if calls:
                for index, (name, arguments) in enumerate(calls):
                    self.calls[index] = {"id": f"dsml_{uuid.uuid4().hex[:16]}", "name": name, "arguments": json.dumps(arguments)}
                self.prose = [text[:markup_at]] if markup_at >= 0 else [text]
                self.finish = "tool_calls"
            else:
                # Never fail silently on markup no rule reads: the log shows its shape so the next one is read.
                logging.getLogger("spline").warning("DeepSeek tool markup not read (finish=%s): %r", self.finish, source[:1500])
                if markup_at >= 0:
                    self.prose = [text[:markup_at]]
                    if self.finish == "tool_calls":
                        self.finish = "stop"
        # An output-limit stop is a reply that ran long, not a broken stream: answer it as max_tokens so the assistant's
        # smaller-step retry takes over (live 2026-10-20, Office AE-100: a 16,000-token reply ended the turn with nothing
        # drafted). Tool calls streamed before the cut are dropped unrun; prose and reasoning are kept; usage settles.
        if self.finish == "length":
            if markup_at >= 0:
                self.prose = [text[:markup_at]]
            blocks = [Block(kind, text="".join(parts)) for kind, parts in (("reasoning", self.reasoning), ("text", self.prose)) if any(parts)]
            message = SimpleNamespace(content=blocks, usage=self.usage, stop_reason="max_tokens", model=self.client.model)
        else:
            message = super().get_final_message()
        if not getattr(self, "settled_usage", False):
            if self.usage is not None:
                # OpenRouter counts cached prompt tokens inside prompt_tokens; split
                # them out so the ledger prices them at the cache-read rate.
                self.usage.input_tokens -= self.cached
                self.usage.cache_read_input_tokens = self.cached
                self.usage.reported_cost_usd = self.reported_cost
            self.client.served.append(self.served_by)
            self.settled_usage = True
        return message
