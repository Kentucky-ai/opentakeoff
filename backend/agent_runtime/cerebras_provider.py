"""Cerebras Chat Completions adapter for the existing guarded agent coordinator."""
from __future__ import annotations

import sys

import copy
import json
from dataclasses import dataclass
from types import SimpleNamespace

MODEL = "gpt-oss-120b"
BASE_URL = "https://api.cerebras.ai/v1"


class ProviderFailure(RuntimeError):
    def __init__(self, message, status_code=None, category="provider_failure"):
        self.status_code = status_code
        self.category = category
        super().__init__(message)


class UnsupportedCapability(ProviderFailure):
    pass


class ModelProtocolError(ProviderFailure):
    pass


def provider_failure(error, message):
    """Expose safe diagnostics without forwarding provider bodies or headers."""
    status = getattr(error, "status_code", None)
    response = getattr(error, "response", None)
    category = "provider_failure"
    if status == 403 and response is not None and "cloudflare" in response.text.lower():
        category = "provider_edge_access_denied"
    elif status in (401, 403):
        category = "provider_access_denied"
    elif status == 429:
        category = "provider_rate_limited"
    elif status is not None and 400 <= status < 500:
        # a request the service refused (not an outage): only a known error code is read from the body, never its text
        # (live 2026-11-21: "This model does not take images." was shown as "the provider did not complete")
        code = ""
        try:
            body = response.json() if response is not None else {}
            code = str(((body or {}).get("error") or {}).get("code") or "")
        except Exception:   # noqa: BLE001 - an unreadable body is still a refused request
            code = ""
        category = f"provider_refused_request:{code}" if code in REFUSAL_CODES else "provider_refused_request"
        # the reason goes to this machine's log only (walkthrough 2026-12-03: a 400 mid floor takeoff with no reason anywhere)
        try:
            import logging
            err = (body or {}).get("error") if isinstance(body, dict) else None
            reason = (err.get("message") if isinstance(err, dict) else str(err or "")) or ""
            logging.getLogger(__name__).warning("model request refused (%s) code=%r reason=%.300s", status, code, reason)
        except Exception:   # noqa: BLE001
            pass
    failure = ProviderFailure(message, status, category)
    if status == 402 and response is not None:
        # a billing refusal (Kentucky AI's monthly spending limit, a paused model): its own code and words reach the
        # person, never the generic "the trial has ended ... Upgrade" (platform verification 2026-11-30)
        try:
            err = (response.json() or {}).get("error") or {}
        except Exception:   # noqa: BLE001 - an unreadable body keeps the generic words
            err = {}
        if isinstance(err, dict) and err.get("message"):
            failure.detail = {"code": str(err.get("code") or err.get("type") or ""), "message": str(err["message"])[:400]}
    return failure


# The refusal codes the panel explains in its own words (the platform's error.code on a 4xx).
REFUSAL_CODES = ("vision_not_supported", "context_length_exceeded", "model_not_found")


@dataclass
class Block:
    type: str
    text: str = ""
    id: str = ""
    name: str = ""
    input: object = None
    raw_arguments: str | None = None


def _field(value, key, default=None):
    return value.get(key, default) if isinstance(value, dict) else getattr(value, key, default)


def _text(blocks):
    if isinstance(blocks, str):
        return blocks
    texts = []
    for block in blocks or []:
        kind = _field(block, "type")
        if kind != "text":
            raise UnsupportedCapability(f"Cerebras {MODEL} cannot consume {kind} evidence. Use supported text/vector references or configure a separate approved vision workflow; no evidence was dropped.")
        texts.append(_field(block, "text", ""))
    return "\n".join(texts)


def messages(system, history):
    result = [{"role": "system", "content": _text(system)}] if system else []
    for message in history:
        role, content = message["role"], message.get("content")
        if isinstance(content, str):
            result.append({"role": role, "content": content})
            continue
        if role == "assistant":
            calls, prose, reasoning = [], [], []
            for block in content or []:
                kind = _field(block, "type")
                if kind == "tool_use":
                    raw = _field(block, "raw_arguments")
                    calls.append({"id": _field(block, "id"), "type": "function", "function": {
                        "name": _field(block, "name"), "arguments": raw if raw is not None else
                        json.dumps(_field(block, "input"), allow_nan=False, separators=(",", ":"))}})
                elif kind == "text":
                    prose.append(_field(block, "text", ""))
                elif kind == "reasoning":
                    reasoning.append(_field(block, "text", ""))
                else:
                    raise UnsupportedCapability("Unsupported assistant evidence block; no model request sent")
            row = {"role": role, "content": "\n".join(prose) or None}
            if calls:
                row["tool_calls"] = calls
            if reasoning:
                row["reasoning"] = "".join(reasoning)
            result.append(row)
        elif role == "user":
            ordinary = []
            for block in content or []:
                if _field(block, "type") == "tool_result":
                    text = _text(_field(block, "content"))
                    if _field(block, "is_error", False):
                        text = json.dumps({"status": "error", "message": text})
                    result.append({"role": "tool", "tool_call_id": _field(block, "tool_use_id"), "content": text})
                else:
                    ordinary.append(block)
            if ordinary:
                result.append({"role": "user", "content": _text(ordinary)})
        else:
            raise ModelProtocolError("Unexpected message role; no model request sent")
    return result


def tool_schema(schema):
    """Project decoding hints while retaining the full server validation schema.

    Cerebras does not constrain pattern/format/array bounds. Open maps cannot be
    closed without changing semantics, so those tools explicitly use nonstrict
    decoding; application validation still applies to every call.
    """
    excluded = {"pattern", "format", "minItems", "maxItems", "uniqueItems", "minLength", "maxLength"}
    supported = {"type", "properties", "required", "additionalProperties", "items", "anyOf", "enum", "const",
                 "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "description", "title", "default"}
    strict = True
    def project(node):
        nonlocal strict
        if not isinstance(node, dict):
            strict = False
            return copy.deepcopy(node)
        if any(k not in supported and k not in excluded for k in node):
            strict = False
        if node.get("type") == "object" and node.get("additionalProperties") is not False:
            strict = False
        out = {}
        for key, value in node.items():
            if key in excluded:
                continue
            if key == "properties":
                out[key] = {name: project(prop) for name, prop in value.items()}
            elif key in ("items", "additionalProperties") and isinstance(value, dict):
                out[key] = project(value)
            elif key == "anyOf":
                out[key] = [project(part) for part in value]
            else:
                out[key] = copy.deepcopy(value)
        if isinstance(out.get("type"), list):
            types = out.pop("type")
            out = {"anyOf": [{**out, "type": value} for value in types]}
        return out
    projected = project(schema)
    return projected if strict else copy.deepcopy(schema), strict


def token_expired(error) -> bool:
    """The endpoint refused the bearer token as expired: 401, or 403 {"error": {"code": "unauthorized"}} (Kentucky AI's
    answer to a 15-minute access token past its time). Any other 403 is a refusal."""
    status = getattr(error, "status_code", None)
    if status == 401:
        return True
    if status != 403:
        return False
    body = getattr(error, "body", None)
    if not isinstance(body, dict):
        try:
            body = error.response.json()
        except Exception:  # noqa: BLE001
            return False
    err = body.get("error") if isinstance(body.get("error"), dict) else body
    return str((err or {}).get("code") or "") == "unauthorized"


class CerebrasClient:
    provider = "cerebras"
    model = MODEL
    supports_images = False
    max_output_tokens = 6000  # includes reasoning; explicit finite output allowance
    on_token_expired = None   # () -> bool: get a fresh token (True when there is one); the request is then sent once more

    def __init__(self, key=None, *, sdk=None):
        if sdk is None:
            from openai import OpenAI

            import claude
            sdk = OpenAI(api_key=key, base_url=BASE_URL, max_retries=0, timeout=claude.model_timeout(sys.modules.get("openai")),
                         default_headers={"X-Cerebras-Version-Patch": "2"})
        self.sdk = sdk
        self.completed_responses = 0
        self.messages = CerebrasMessages(self)

    def close(self):
        self.sdk.close()


class CerebrasMessages:
    def __init__(self, client):
        self.client = client

    def payload(self, kwargs):
        payload = {"model": self.client.model, "messages": messages(kwargs.get("system"), kwargs["messages"]),
                   "max_completion_tokens": kwargs.get("max_tokens", self.client.max_output_tokens),
                   "reasoning_effort": "medium", "extra_body": {"reasoning_format": "parsed"}}
        if kwargs.get("tools"):
            definitions = []
            for tool in kwargs["tools"]:
                schema, strict = tool_schema(tool["input_schema"])
                definitions.append({"type": "function", "function": {"name": tool["name"],
                                    "description": tool.get("description", ""), "parameters": schema, "strict": strict}})
            # The provider rejects mixed strict/non-strict tools in one request.
            # Open maps need non-strict decoding to preserve named parameters;
            # use that mode uniformly and leave server validators authoritative.
            if not all(t["function"]["strict"] for t in definitions):
                for definition in definitions:
                    definition["function"]["strict"] = False
            payload.update(tools=definitions, parallel_tool_calls=True)
        if "timeout" in kwargs:
            payload["timeout"] = kwargs["timeout"]
        if kwargs.get("tool_choice"):
            choice = kwargs["tool_choice"]
            kind = choice.get("type")
            payload["tool_choice"] = "required" if kind == "any" else "auto" if kind == "auto" else {
                "type": "function", "function": {"name": choice["name"]}} if kind == "tool" else "none"
        return payload

    def count_tokens(self, **kwargs):
        # Conservative input reservation, not provider usage. Reserve the full
        # documented paid-tier context, also bounding bytes/framing before send.
        payload = self.payload(kwargs)
        count = len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()) + 1024 + 256 * len(payload.get("tools", []))
        # Bytes are not tokens. Large native-PDF replies can exceed 128 KiB
        # while fitting easily in the provider's 128K-token context. Reserve the
        # full accepted context; retain a separate finite serialization bound.
        # The provider rejects over-context requests; no batch can execute.
        if count > 4_000_000:
            raise ProviderFailure("Evaluation input exceeds its bounded serialization allowance; no request sent",
                                  category="evaluation_input_too_large")
        return SimpleNamespace(input_tokens=131072, estimate_method="documented_full_context_reservation")

    def stream(self, **kwargs):
        return CerebrasStream(self.client, self.payload(kwargs))

    def create(self, **kwargs):
        with self.stream(**kwargs) as stream:
            for _ in stream.text_stream:
                pass
            return stream.get_final_message()


class CerebrasStream:
    SERVICE = "Cerebras"

    def __init__(self, client, payload):
        self.client, self.payload = client, payload
        self.prose, self.reasoning, self.calls = [], [], {}
        self.finish, self.usage, self.bytes = None, None, 0

    def __enter__(self):
        def create():
            return self.client.sdk.chat.completions.create(**self.payload, stream=True, stream_options={"include_usage": True})
        try:
            self.wire = create()
        except Exception as error:
            import logging
            logging.getLogger(__name__).warning("refused payload: tools=%d tool_choice=%r msgs=%d roles=%s", len(self.payload.get("tools") or []),
                self.payload.get("tool_choice"), len(self.payload.get("messages") or []),
                ",".join(str(m.get("role")) + ("+tc" if m.get("tool_calls") else "") for m in (self.payload.get("messages") or [])[-6:]))
            refresh = getattr(self.client, "on_token_expired", None)
            if not (refresh is not None and token_expired(error) and refresh()):
                raise provider_failure(error, f"{self.SERVICE} request failed; no tool calls from this response ran") from None
            try:
                self.wire = create()     # the token expired under us: once more with the fresh one
            except Exception as again:
                raise provider_failure(again, f"{self.SERVICE} request failed; no tool calls from this response ran") from None
        return self

    def __exit__(self, *args):
        self.wire.close()

    @property
    def text_stream(self):
        try:
            for chunk in self.wire:
                if chunk.usage is not None:
                    self.usage = SimpleNamespace(input_tokens=chunk.usage.prompt_tokens, output_tokens=chunk.usage.completion_tokens,
                        cache_read_input_tokens=0, cache_creation_input_tokens=0)
                if not chunk.choices:
                    yield ""
                    continue
                if len(chunk.choices) != 1 or chunk.choices[0].index != 0:
                    raise ModelProtocolError("Unexpected completion choice count")
                choice = chunk.choices[0]
                delta = choice.delta
                text = delta.content or ""
                # OpenRouter streams thinking as `reasoning`; DeepSeek's own API (through the gateway) as `reasoning_content`
                thought = getattr(delta, "reasoning", None) or getattr(delta, "reasoning_content", None) or ""
                self.prose.append(text); self.reasoning.append(thought)
                self.bytes += len(text.encode()) + len(thought.encode())
                for fragment in delta.tool_calls or []:
                    if fragment.index < 0 or fragment.index >= 64:
                        raise ModelProtocolError("Tool-call index outside adapter limit")
                    call = self.calls.setdefault(fragment.index, {"id": "", "name": "", "arguments": ""})
                    call["id"] += fragment.id or ""
                    self.bytes += len((fragment.id or "").encode())
                    if fragment.function:
                        call["name"] += fragment.function.name or ""
                        call["arguments"] += fragment.function.arguments or ""
                        self.bytes += len((fragment.function.arguments or "").encode()) + len((fragment.function.name or "").encode())
                if self.bytes > 4_000_000:
                    raise ModelProtocolError("Provider response exceeded bounded adapter size")
                if choice.finish_reason:
                    self.finish = choice.finish_reason
                yield text  # empty deltas still allow immediate coordinator Stop checks
        except ModelProtocolError:
            raise
        except Exception as error:
            raise provider_failure(error, f"{self.SERVICE} stream failed; no tool calls from this response ran") from None

    @property
    def current_message_snapshot(self):
        # Stop must never turn a partially streamed tool request into an action.
        return SimpleNamespace(content=[Block("text", text="".join(self.prose))], usage=self.usage,
                               stop_reason="cancelled", model=self.client.model)

    def get_final_message(self):
        if self.finish not in ("stop", "tool_calls"):
            # Name the service and the finish reason: "length" is the output-token ceiling, not a lost connection
            # (live 2026-10-19: a DeepSeek-over-OpenRouter turn on T2523 M130 reported as a Cerebras failure).
            why = "hit the output-token limit" if self.finish == "length" else f"finish_reason={self.finish or 'none'}"
            raise ModelProtocolError(f"{self.SERVICE} response was truncated or incomplete ({why}); no tools from this response ran")
        if self.calls and self.finish != "tool_calls":
            raise ModelProtocolError("Tool calls arrived without a tool-call finish marker; no actions ran")
        if not self.calls and self.finish == "tool_calls":
            raise ModelProtocolError("Tool-call finish marker arrived without calls; no actions ran")
        blocks = []
        if any(self.reasoning):
            blocks.append(Block("reasoning", text="".join(self.reasoning)))
        if any(self.prose):
            blocks.append(Block("text", text="".join(self.prose)))
        identities = set()
        for index in sorted(self.calls):
            call = self.calls[index]
            if not call["id"] or not call["name"] or call["id"] in identities:
                raise ModelProtocolError("Missing or duplicate tool-call identity; no actions ran")
            identities.add(call["id"])
            try:
                arguments = json.loads(call["arguments"])
            except ValueError:
                # open models send near-JSON (single quotes, trailing commas): read it leniently; what still is not
                # JSON goes on as text, which the tool's schema refuses with a message the model can act on, instead
                # of failing the turn (agent eval 2026-11-20; it lived on llm's removed per-family route)
                from agent_core.repair import lenient_json
                try:
                    arguments = lenient_json(call["arguments"])
                except ValueError:
                    arguments = call["arguments"]  # full application schema rejects malformed/scalar inputs
            blocks.append(Block("tool_use", id=call["id"], name=call["name"], input=arguments, raw_arguments=call["arguments"]))
        if not getattr(self, "completed", False):
            self.client.completed_responses += 1
            self.client.last_completed_tool_count = len(self.calls)
            self.completed = True
        return SimpleNamespace(content=blocks, usage=self.usage, stop_reason="tool_use" if self.calls else "end_turn", model=self.client.model)
