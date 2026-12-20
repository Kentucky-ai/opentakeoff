"""Model-routing seam — one place that decides which model runs a task.

Every task runs on Kentucky AI hosted models (backend/claude.py); the app keeps no AI provider keys and has no
local-model route. The cheap/high-volume tasks (normalize, summarize, filter) are tagged distinctly in ``_ROUTES``.

``complete()`` is the single call surface and always wraps the call in
``ai_log.timed_call`` so every provider is cost/latency tracked.

Every model, whatever its family (Claude, gpt-oss for the Assistant's plain questions ``Task.QUESTION``, the OpenRouter
models in claude.OPENROUTER_MODELS), is reached one way: Kentucky AI's Chat Completions at ``/api/ka/v1/chat/completions``
(``kentucky_client``), with the call's own ``model`` and the signed-in account's token, stamped with ``X-OTP-User`` /
``X-OTP-Kind``. The platform serves no per-family routes (there is no ``/v1/models/<family>/v1``).
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Optional
from functools import lru_cache

import ai_log
import claude


class Task(str, Enum):
    REASON = "reason"        # frontier: bid-prediction rationale, risk synthesis
    EXTRACT = "extract"      # frontier: bulk plan/spec extraction
    ASSISTANT = "assistant"  # in-page chat
    QUESTION = "assistant_question"  # assistant tier 1: plain questions, read-only tools
    NORMALIZE = "normalize"  # cheap: status/type normalization on import
    SUMMARIZE = "summarize"  # cheap: condense comps into prompt text
    FILTER = "filter"        # cheap: rank / dedupe candidates


# task -> (provider, model).
_ROUTES: dict[Task, tuple[str, str]] = {
    Task.REASON:    ("anthropic", claude.MODEL_REASON),
    Task.EXTRACT:   ("anthropic", claude.MODEL_EXTRACT),
    Task.ASSISTANT: ("anthropic", claude.MODEL_ASSISTANT),
    Task.QUESTION:  ("kentucky", claude.MODEL_QUESTION),     # gpt-oss, through Chat Completions like every model
    Task.NORMALIZE: ("anthropic", claude.MODEL_ASSISTANT),
    Task.SUMMARIZE: ("anthropic", claude.MODEL_ASSISTANT),
    Task.FILTER:    ("anthropic", claude.MODEL_ASSISTANT),
}

# Models that reject forced tool use (tool_choice type "tool"/"any" → 400).
# Verified live 2026-06-09: claude-fable-5 400s on both; "auto" + an explicit
# instruction reliably produces the tool_use block. Opus 5.5 / Sonnet 5.5 / Fable 5.1
# document the same 400 (claude.NO_FORCED_TOOL_MODELS is the one list).
_NO_FORCED_TOOL_MODELS = claude.NO_FORCED_TOOL_MODELS


NO_AI_MESSAGE = claude.no_ai_message()


def route(task: Task) -> tuple[str, str]:
    """Return (provider, model_id) for a task kind. Every task runs on Kentucky AI: the Assistant on the company's chosen
    Marketplace model, every other task on its own model through the same client (claude.get_client)."""
    if task == Task.ASSISTANT:
        from agent_runtime.provider_settings import selection
        chosen = selection()
        return chosen["provider"], chosen["model"]
    return _ROUTES.get(task, ("anthropic", claude.MODEL_ASSISTANT))


def assistant_client():
    """The Assistant's model client: Kentucky AI's Chat Completions on the chosen model (claude.get_client), or None with
    no credential (no AI in the app)."""
    return claude.get_client()


def _kentucky_token() -> str:
    """The signed-in account's access token, read on every request (15 minutes, rotating; kentucky_link.credential)."""
    import kentucky_link
    return kentucky_link.api_key()


@lru_cache(maxsize=2)
def _kentucky_client(base_url: str, model: str):
    from agent_runtime.openai_compatible_provider import OpenAICompatibleClient
    return OpenAICompatibleClient(base_url=base_url, model=model, token_source=_kentucky_token,
                                  service="Kentucky AI", provider="kentucky", supports_images=True, honor_model=True,
                                  models_source=_kentucky_models, vision_source=_kentucky_vision,
                                  on_token_expired=_kentucky_token_refreshed)


def _kentucky_token_refreshed() -> bool:
    """The platform refused the access token as expired: refresh it now (token_source reads the new one)."""
    import ka_account
    return bool(ka_account.refreshed_token())


def _kentucky_models() -> set:
    """The model slugs in the company's My models (the last /v1/models answer)."""
    import kentucky_link
    return {str(r.get("id")) for r in kentucky_link.rows() if r.get("kind") != "extension" and r.get("id")}


def _kentucky_vision() -> dict:
    """{model slug: reads images} from the last /v1/models answer (capabilities.vision), for the models that say."""
    import kentucky_link
    out = {}
    for r in kentucky_link.rows():
        caps = r.get("capabilities") if isinstance(r.get("capabilities"), dict) else {}
        if r.get("kind") != "extension" and r.get("id") and isinstance(caps.get("vision"), bool):
            out[str(r["id"])] = caps["vision"]
    return out


def drawing_reader() -> dict:
    """The model a drawing-page read goes to and what the company's model list says about it: ``{model, vision, pricing}``.
    The read asks for the extraction model and gets it when the company has it in My models, else the company's chosen model
    (OpenAICompatibleClient.target_model). ``vision`` is the platform's capabilities.vision (None when it says nothing);
    ``pricing`` the row's customer prices per 1M tokens, or None when the row lists none. Never raises."""
    import claude
    import kentucky_link
    try:
        from agent_runtime.provider_settings import selection
        chosen = str(selection().get("model") or "")
        rows = [r for r in kentucky_link.rows() if r.get("kind") != "extension" and r.get("id")]
    except Exception:  # noqa: BLE001 - not known: nothing said
        return {"model": "", "vision": None, "pricing": None}
    want = claude.extract_model()
    have = {str(r["id"]): r for r in rows}
    model = want if want in have else chosen
    row = have.get(model) or {}
    caps = row.get("capabilities") if isinstance(row.get("capabilities"), dict) else {}
    p = row.get("pricing") if isinstance(row.get("pricing"), dict) else None
    try:
        ok = p is not None and float(p.get("input_per_mtok_usd")) >= 0 and float(p.get("output_per_mtok_usd")) >= 0 \
            and (float(p["input_per_mtok_usd"]) > 0 or float(p["output_per_mtok_usd"]) > 0)
    except (TypeError, ValueError):
        ok = False
    return {"model": model, "vision": caps["vision"] if isinstance(caps.get("vision"), bool) else None,
            "pricing": {"input_per_mtok_usd": str(p["input_per_mtok_usd"]), "output_per_mtok_usd": str(p["output_per_mtok_usd"])} if ok else None}


def kentucky_client(model: str):
    """Kentucky AI's Chat Completions at ``/api/ka/v1``, billed to the company; None when signed out. Each call's own model= is sent, so extraction and chat keep their models."""
    from agent_runtime.provider_settings import kentucky_credential
    token, source = kentucky_credential()
    if not token and source != "account_offline":
        return None
    import kentucky_link
    return _kentucky_client(kentucky_link.base_url() + "/v1", model)


def assistant_configured():
    return claude.is_configured()


def complete(
    task: Task,
    *,
    system: Any,
    messages: list[dict],
    max_tokens: int = 1024,
    tools: Optional[list[dict]] = None,
    tool_choice: Optional[dict] = None,
    project_id: str = "",
    user: str = "",
    log_kind: Optional[str] = None,
    thinking_off: bool = False,
    _model: Optional[str] = None,
) -> Any:
    """Run a completion for ``task`` and return the provider response object.

    The Kentucky AI client's Anthropic-shaped reply (``.content`` text / tool-use blocks, ``.stop_reason``,
    ``.usage``), whatever the model's family. Always logged via ai_log under ``log_kind`` (defaults to the task value)."""
    provider, model = route(task)
    model = _model or model
    kind = log_kind or task.value

    if provider in ("anthropic", "kentucky"):
        client = assistant_client() if task == Task.ASSISTANT else claude.get_client()
        if client is None:
            raise RuntimeError(claude.no_ai_message())
        kwargs: dict[str, Any] = {"model": model, "max_tokens": max_tokens,
                                  "system": system, "messages": messages}
        if thinking_off and (claude.hosted_enabled() or model in claude.NO_FORCED_TOOL_MODELS):
            # 5.x models think by default; older self-host models keep their request as before
            kwargs["extra_body"] = claude.thinking_off(model)
        if tools:
            kwargs["tools"] = tools
        if tool_choice:
            kwargs["tool_choice"] = tool_choice
            if model in _NO_FORCED_TOOL_MODELS and tool_choice.get("type") in ("tool", "any"):
                # Fable 5 400s on forced tool use ("tool_choice forces tool use is
                # not compatible with this model"). Downgrade to auto and steer via
                # an appended user turn; callers already guard missing tool output.
                name = tool_choice.get("name", "")
                kwargs["tool_choice"] = {"type": "auto"}
                steer = (f"You MUST answer by calling the {name} tool. Do not reply in plain text."
                         if name else
                         "You MUST answer by calling one of the provided tools. Do not reply in plain text.")
                kwargs["messages"] = messages + [{"role": "user", "content": steer}]
        with ai_log.timed_call(model=model, kind=kind, project_id=project_id, user=user) as box:
            box["resp"] = claude.create_message(client, **kwargs)
        resp = box["resp"]
        answered = getattr(resp, "stop_reason", None) != "max_tokens" and any(
            getattr(b, "type", None) == "tool_use" for b in getattr(resp, "content", None) or [])
        if tool_choice and tool_choice.get("type") in ("tool", "any") and not answered and claude.step_up(model):
            # Haiku could not answer a tool-forced task: Sonnet tries it once
            return complete(task, system=system, messages=messages, max_tokens=max_tokens, tools=tools,
                            tool_choice=tool_choice, project_id=project_id, user=user,
                            log_kind=f"{kind}_step_up", thinking_off=thinking_off, _model=claude.step_up(model))
        return resp

    raise RuntimeError(f"unknown provider: {provider}")
