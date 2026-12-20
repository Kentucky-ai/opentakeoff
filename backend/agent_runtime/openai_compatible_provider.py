"""The client for Kentucky AI's OpenAI-compatible Chat Completions (``/api/ka/v1``, billed to the company), which runs
every in-app AI task in the local app. The app never takes a person's own AI key or endpoint.

Reuses the Cerebras adapter's message/tool projection and its fail-closed stream handling (the same dialect the
OpenRouter adapter reuses). Only the request is made plainer: no provider-specific reasoning fields, no strict tool
decoding and ``max_tokens``; the server-side tool validators stay authoritative for every call. With
``supports_images`` inline images go as data URLs; without it an image is refused before the request, never dropped.
"""
from __future__ import annotations

import sys

import json

from agent_runtime import cerebras_provider
from agent_runtime.cerebras_provider import (CerebrasClient, CerebrasMessages, CerebrasStream, ModelProtocolError,
                                             UnsupportedCapability, _field)

NO_KEY = "not-needed"   # local servers ignore the key; the OpenAI SDK insists on one


class OpenAICompatibleClient(CerebrasClient):
    provider = "openai_compatible"
    supports_images = False
    honor_model = False      # True: a call's own model= wins (the Kentucky AI account serves several models)
    max_output_tokens = 16384  # reasoning models' thinking tokens count against max_tokens (4096 truncates multi-room tool calls)

    def __init__(self, *, base_url: str, model: str, key: str = "", token_source=None, service: str = "Your own AI endpoint",
                 provider: str | None = None, supports_images: bool | None = None, honor_model: bool = False,
                 models_source=None, vision_source=None, sdk=None, on_token_expired=None):
        """``token_source``: a callable returning the current bearer token, read on every request (the Kentucky AI
        account's access token lasts 15 minutes and rotates). ``on_token_expired``: () -> bool, a fresh token after the
        endpoint refused the current one as expired (401, or 403 "unauthorized"); the request is then sent once more."""
        self.model = model
        self.on_token_expired = on_token_expired
        self.base_url = base_url.rstrip("/")
        self.service = service
        self.honor_model = honor_model
        self._models_source = models_source
        self._vision_source = vision_source
        if provider:
            self.provider = provider
        if supports_images is not None:
            self.supports_images = supports_images
        if sdk is None:
            from openai import DefaultHttpxClient, OpenAI

            import claude
            http_client = None
            if token_source is not None:
                def stamp(request):
                    request.headers["Authorization"] = f"Bearer {token_source()}"
                    try:  # who, what kind, and which Assistant turn (ai_context.py): a free question is counted per turn
                        import ai_context
                        ai_context.stamp_request(request)
                    except Exception:  # noqa: BLE001 - the headers are bookkeeping, never a reason to fail a call
                        pass
                http_client = DefaultHttpxClient(event_hooks={"request": [stamp]})
            sdk = OpenAI(api_key=key or NO_KEY, base_url=self.base_url, max_retries=0, timeout=claude.model_timeout(sys.modules.get("openai")),
                         **({"http_client": http_client} if http_client is not None else {}))
        self.sdk = sdk
        self.completed_responses = 0
        self.messages = OpenAICompatibleMessages(self)


    def offered(self) -> set:
        """The model slugs the company has in My models (the platform refuses any other)."""
        try:
            return set(self._models_source() or ()) if self._models_source else set()
        except Exception:  # noqa: BLE001
            return set()


    def accepts_images(self, model: str) -> bool:
        """Whether ``model`` reads images: the service's own word per model (Kentucky AI's /v1/models lists
        capabilities.vision) when it gives one, else the client's ``supports_images``. Full stack 2026-11-21: DeepSeek
        (vision: false) was sent a drawing image a tool returned; the platform answered 400 and the panel said it
        "couldn't reach the AI service"."""
        if not self.supports_images:
            return False
        try:
            said = (self._vision_source() or {}).get(model) if self._vision_source else None
        except Exception:  # noqa: BLE001 - no word from the service: as before
            said = None
        return said is not False

    def target_model(self, wanted) -> str:
        """The model a call goes to: its own model= when honoured and the company has it, else the chosen one."""
        return wanted if self.honor_model and wanted and wanted in self.offered() else self.model


class OpenAICompatibleMessages(CerebrasMessages):
    def payload(self, kwargs):
        target = self.client.target_model(kwargs.get("model"))
        if self.client.accepts_images(target):
            # Kentucky AI's contract: text, image_url (data URL or https) and file (PDF) parts; tool calls in the OpenAI shape
            payload = super().payload({**kwargs, "system": None, "messages": []})
            payload["messages"] = messages(kwargs.get("system"), kwargs["messages"])
        else:
            try:
                payload = super().payload(kwargs)
            except UnsupportedCapability:
                who = f"The model {target}" if self.client.supports_images else self.client.service
                raise UnsupportedCapability(f"{who} reads text only, and this step returned a drawing image; no model "
                                            "request was sent. Choose a model that reads images in Settings, or ask for "
                                            "this without the image.") from None
        payload["model"] = target       # the task's own model when the company has it in My models; else the chosen one
        payload.pop("reasoning_effort", None)
        payload.pop("extra_body", None)
        payload.pop("parallel_tool_calls", None)
        payload["max_tokens"] = payload.pop("max_completion_tokens")
        for tool in payload.get("tools", []):
            tool["function"].pop("strict", None)
        return payload

    def stream(self, **kwargs):
        stream = CompatibleStream(self.client, self.payload(kwargs))
        stream.SERVICE = self.client.service
        return stream


_ASLEEP = None


def model_asleep(failure) -> bool:
    """The platform refused because the model's server is paused, stopped, starting or cold (not a spending limit)."""
    import re
    global _ASLEEP
    if _ASLEEP is None:
        _ASLEEP = re.compile(r"\b(paused|stopped|asleep|sleeping|starting( up)?|warming( up)?|cold start|scaled to zero|not running|"
                             r"model_(paused|stopped|starting|cold|unavailable))\b", re.I)
    detail = getattr(failure, "detail", None)
    said = " ".join(str(x or "") for x in ((detail or {}).get("code"), (detail or {}).get("message"))) if isinstance(detail, dict) else ""
    if not said and getattr(failure, "status_code", None) not in (402, 409, 503):
        return False
    said = said or str(failure)
    low = said.lower()
    if "limit" in low or "credit" in low or "card" in low or "company paused ai" in low or "workspace_ai_paused" in low:
        return False
    return bool(_ASLEEP.search(said))


class CompatibleStream(CerebrasStream):
    """DeepSeek's own tool-call markup (``<｜DSML｜ invoke ...>``) returned as text instead of tool_calls is held back
    from the screen and run as the tool calls it is, as the OpenRouter adapter does. Platform verification 2026-11-30:
    on Kentucky AI's DeepSeek V4.1 Flash Fast about one answer in sixteen showed the raw markup and ran nothing."""

    # Kentucky AI's per-company limit (60 model calls a minute per model) or a busy upstream, before any of the answer
    # arrived: wait and ask again instead of ending the turn. Platform verification 2026-11-30: one person asking
    # questions back to back got "rate limit reached" on 4 answers in 70; three at once on 74 calls in 293.
    RETRY_STATUSES = (429, 502, 503, 504, 529)
    RETRY_WAITS = (3.0, 8.0, 15.0, 25.0)

    # A hosted model whose server is paused or stopped (scaled to zero) until something wakes it. Customer report
    # 2026-12-05: card added, plan (stack) chosen, and every Assistant turn answered "paused or stopped" until the person
    # opened the model in the platform's Playground, which is what woke it. The app now wakes it itself
    # (POST /v1/models/<slug>/warm) and waits for it, as long as the platform waits for a cold model (~240 s).
    COLD_WAITS = (10.0, 20.0, 30.0, 45.0, 60.0, 75.0)

    def _model(self) -> str:
        return str((getattr(self, "payload", None) or {}).get("model") or getattr(self.client, "model", "") or "")

    def _warm(self) -> None:
        if getattr(self.client, "provider", "") != "kentucky":
            return
        try:
            import kentucky_ai
            kentucky_ai.warm_model(self._model())
        except Exception:   # noqa: BLE001 - a warm-up never fails the turn
            pass

    def __enter__(self):
        import time
        from agent_runtime.cerebras_provider import ProviderFailure
        self._warm()
        waits, cold = list(self.RETRY_WAITS), list(self.COLD_WAITS)
        while True:
            try:
                return super().__enter__()
            except ProviderFailure as failure:
                if model_asleep(failure) and cold and getattr(self.client, "provider", "") == "kentucky":
                    try:
                        import kentucky_ai
                        kentucky_ai._warm_sent.pop(self._model(), None)   # ask again now, not a minute later
                    except Exception:   # noqa: BLE001
                        pass
                    self._warm()
                    time.sleep(cold.pop(0))
                    continue
                if not waits or failure.status_code not in self.RETRY_STATUSES:
                    raise
                time.sleep(waits.pop(0))

    @property
    def text_stream(self):
        from agent_runtime.openrouter_provider import _dsml_start, _visible
        shown = 0
        for _ in super().text_stream:
            visible = _visible("".join(self.prose))
            yield visible[shown:]
            shown = max(shown, len(visible))
        rest = _visible("".join(self.prose) + "\n")[:-1]   # the held-back tail was not markup after all
        if rest[shown:] and _dsml_start("".join(self.prose)) < 0:
            yield rest[shown:]

    def get_final_message(self):
        import logging
        import uuid
        from agent_runtime.openrouter_provider import _dsml_calls, _dsml_start
        text, thought = "".join(self.prose), "".join(self.reasoning)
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
                logging.getLogger("spline").warning("DeepSeek tool markup not read (finish=%s): %r", self.finish, source[:1500])
                if markup_at >= 0:
                    self.prose = [text[:markup_at]]
                    if self.finish == "tool_calls":
                        self.finish = "stop"
        elif markup_at >= 0:
            self.prose = [text[:markup_at]]     # never show the markup, whatever the finish
        return super().get_final_message()


def _parts(blocks):
    """(text, media parts) of Anthropic-style content blocks: inline or https images as image_url, PDFs as a file part.
    Anything else is refused before the request, never dropped."""
    if isinstance(blocks, str):
        return blocks, []
    texts, media = [], []
    for block in blocks or []:
        kind = _field(block, "type")
        source = _field(block, "source") or {}
        if kind == "image":
            if _field(source, "type") == "base64":
                url = f"data:{_field(source, 'media_type')};base64,{_field(source, 'data')}"
            elif _field(source, "type") == "url" and str(_field(source, "url", "")).startswith("https://"):
                url = _field(source, "url")
            else:
                raise UnsupportedCapability("Only inline or https images reach Kentucky AI; no model request sent")
            media.append({"type": "image_url", "image_url": {"url": url}})
        elif kind == "document":
            if _field(source, "type") != "base64" or _field(source, "media_type") != "application/pdf":
                raise UnsupportedCapability("Only inline PDF documents reach Kentucky AI; no model request sent")
            media.append({"type": "file", "file": {"filename": str(_field(block, "title") or "document.pdf"),
                                                   "file_data": f"data:application/pdf;base64,{_field(source, 'data')}"}})
        else:
            texts.append(cerebras_provider._text([block]))
    return "\n".join(texts), media


def messages(system, history):
    """Chat Completions messages for Kentucky AI, images and PDFs included. Tool messages carry text only, so the media
    a tool batch returned follow as one user message after that batch's tool messages, labelled by call id."""
    result = [{"role": "system", "content": cerebras_provider._text(system)}] if system else []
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
            text, media = _parts(_field(block, "content"))
            if media:
                text += f"\n[{len(media)} attachment(s) from this call follow in the next message]"
                returned.append({"type": "text", "text": f"Attachment(s) returned by tool call {_field(block, 'tool_use_id')}:"})
                returned.extend(media)
            if _field(block, "is_error", False):
                text = json.dumps({"status": "error", "message": text})
            result.append({"role": "tool", "tool_call_id": _field(block, "tool_use_id"), "content": text})
        if returned:
            result.append({"role": "user", "content": returned})
        if ordinary:
            text, media = _parts(ordinary)
            result.append({"role": "user", "content": [*media, {"type": "text", "text": text}] if media else text})
    return result
