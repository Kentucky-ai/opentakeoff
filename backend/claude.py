"""Anthropic Claude client wiring.

Per the locked decisions: Claude/Anthropic only for this product. Opus for
heavy reasoning (risk/compliance synthesis, conflict detection), Sonnet for
bulk extraction. Static rule/standards context is sent with prompt caching.

The models are reached one way: **Kentucky AI**, on the signed-in account (kentucky_ai.py): its Chat Completions at
``{KENTUCKY_API}/v1/chat/completions`` (llm.kentucky_client), with each call's own model and the account's OAuth access
token (the app takes no API key). Claude, gpt-oss and the OpenRouter models all go that one way. The app keeps no AI
provider keys; a person's own AI subscription works with OpenTakeoff through the MCP server instead. Each request carries ``X-OTP-User`` / ``X-OTP-Kind`` (ai_context.py) so the account's
  usage says who spent what on which kind of work. """
from __future__ import annotations

import json
import os
from typing import Any, Optional


# §11 — PINNED MODEL VERSIONS. Scored runs and production must use a concrete
# version, never a moving "*-latest" alias: a vendor pointer update behind an alias
# can silently regress schedules and we'd learn it from a bad bid, not the eval.
# For Claude, the bare id IS the pinned form (there is no dated snapshot to append —
# a date suffix 404s). For Gemini, gemini-flash-latest resolves to gemini-3.5-flash
# today but WILL drift — pin gemini-3.5-flash for any scored run (run_baseline.sh
# warns on a *-latest override; test_eval_gate asserts these are concrete).
# Every task starts on Haiku 5.5 and can step up to Sonnet 5.5, on hosted models.
MODEL_LIGHT = "claude-haiku-5-5"
MODEL_STEP_UP = "claude-sonnet-5-5"            # a forced-tool task Haiku could not answer
MODEL_REASON = MODEL_LIGHT                     # risk + compliance synthesis, conflict detection
# Bulk spec/plan extraction + cross-reference. Overridable via SPLINE_MODEL_EXTRACT to A/B
# models without a code change — but the override must be a concrete version too.
MODEL_EXTRACT = os.getenv("SPLINE_MODEL_EXTRACT", MODEL_LIGHT)
MODEL_ASSISTANT = MODEL_LIGHT                  # in-page Assistant chat
GATEWAY_MODEL_REASON = MODEL_LIGHT
GATEWAY_MODEL_EXTRACT = MODEL_LIGHT
GATEWAY_MODEL_ASSISTANT = MODEL_LIGHT
# The assistant's cheap first tier (plain questions on Cerebras, through Kentucky AI's hosted models) is off unless
# this is set: with one Haiku model there is nothing cheaper to try first, and a miss costs a second round trip.
ASSISTANT_QUESTION_TIER = os.getenv("OTP_ASSISTANT_QUESTION_TIER", "0") == "1"
# Tier 1 of the assistant router: plain questions, through the hosted models' Cerebras route.
MODEL_QUESTION = "gpt-oss-120b"

# Dual-model extraction (SPLINE_EXTRACT_UNION=1). The eval proved the two backends
# fail on DIFFERENT documents — Gemini reads numeric hotel finish-indexes Sonnet
# misses entirely; Sonnet reads dense lettered QSR schedules Gemini collapses on —
# and the per-doc winner flips unpredictably, so neither alone is safe. Running both
# and unioning the finish schedule lifts flooring-relevant recall from ~57%
# (Sonnet-alone, which returns NOTHING on some plansets) to ~96%. Gemini is ~cents
# on top of the Sonnet call, so this is cheap insurance, not a 2x bill.
# Backend roles: MODEL_EXTRACT is the Claude backend (must be a Claude id in union
# mode — it's what _extract_union_enabled checks) and MODEL_EXTRACT_SECONDARY is the
# pinned Gemini backend. NOTE: as of the Gemini-first flip, GEMINI LEADS THE MERGE
# (the primary — wins finish-schedule tie-breaks and owns the non-schedule fields;
# see extract_merge.merge_extractions and pipeline._extract_once). Both backends still
# run and both must fire; re-run the paid gate after changing which one leads.
# Model id note (2026-07-22): gemini-3.5-flash began returning sustained 503s
# ("model experiencing high demand") and the 2.x flash line is now 404 (retired).
# Moved to gemini-3.6-flash (current GA flash). The 3.x line rejects
# thinking_budget=0, so the extraction/triage configs use thinking_level='low'
# instead — see _gemini_thinking_config in pipeline.py. Verified live against the
# key. Re-run the paid gate before treating this as validated.
MODEL_EXTRACT_SECONDARY = os.getenv("SPLINE_MODEL_EXTRACT_2", "gemini-3.6-flash")
EXTRACT_UNION = os.getenv("SPLINE_EXTRACT_UNION", "0") == "1"


def hosted_url() -> str:
    """Kentucky AI's model routes (``{platform}/api/ka/v1/models``): ``/<slug>/predict``, ``/<slug>/jobs`` and
    ``/<slug>/batches`` (platform contract)."""
    import kentucky_link
    return f"{kentucky_link.base_url().rstrip('/')}/v1/models"


def model_slug(kind: str, default: str) -> str:
    """The slug of the company's model for ``kind`` ("floor", "views"): a row of /v1/models whose id names it,
    else OTP_<KIND>_MODEL_SLUG, else ``default``."""
    env = os.getenv(f"OTP_{kind.upper()}_MODEL_SLUG", "").strip()
    if env:
        return env
    try:
        import kentucky_link
        for row in kentucky_link.rows():
            if row.get("kind") != "extension" and kind in str(row.get("id") or ""):
                return str(row["id"])
    except Exception:   # noqa: BLE001
        pass
    return default


def hosted_token() -> str:
    """The signed-in account's Kentucky AI token ('' when signed out)."""
    import kentucky_link
    return kentucky_link.api_key()


def hosted_enabled() -> bool:
    """Every in-app AI task runs on Kentucky AI: true while the account is signed in. There is no other AI in the app."""
    try:
        from agent_runtime.provider_settings import configured
        return configured()
    except Exception:   # noqa: BLE001 - an unreadable account reads as "no AI"
        return False


def reason_model() -> str:
    return GATEWAY_MODEL_REASON if hosted_enabled() else MODEL_REASON


def extract_model() -> str:
    """The Claude extraction model for this deployment. Self-host keeps MODEL_EXTRACT
    (including a SPLINE_MODEL_EXTRACT override, e.g. a Gemini id)."""
    return GATEWAY_MODEL_EXTRACT if hosted_enabled() else MODEL_EXTRACT


# Open-weight models Kentucky AI's hosted models serve through OpenRouter; the account may name one as its assistant.
OPENROUTER_MODELS = ("deepseek/deepseek-v4.1-flash",)
ASSISTANT_MODEL_CHOICES = ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", *OPENROUTER_MODELS)


def is_openrouter(model: str) -> bool:
    return model in OPENROUTER_MODELS


def assistant_model() -> str:
    """MODEL_ASSISTANT without hosted models. On hosted models, OTP_ASSISTANT_MODEL may pick another of
    ASSISTANT_MODEL_CHOICES (the service still admits only what the account allows)."""
    if not hosted_enabled():
        return MODEL_ASSISTANT
    forced = os.environ.get("OTP_ASSISTANT_MODEL", "").strip()
    if forced in ASSISTANT_MODEL_CHOICES:
        return forced
    return GATEWAY_MODEL_ASSISTANT


def step_up(model: str) -> str | None:
    """The model a failed Haiku call retries on once; None when there is no step up."""
    return MODEL_STEP_UP if model == MODEL_LIGHT else None


def account_choice() -> str:
    """Which AI runs every task: always "kentucky" (the signed-in account, billed to
    the company; never a user's own AI key)."""
    return "kentucky"


def no_ai_message() -> str:
    """What a person reads when no AI can run."""
    return ("Sign in to Kentucky AI to use AI features. To use your own AI subscription, connect your agent to "
            "OpenTakeoff's MCP server.")


def is_configured() -> bool:
    return hosted_enabled()


def get_client() -> Optional[Any]:
    """The model client for this process; None when no Kentucky AI credential is available.

    Kentucky AI through the Chat Completions adapter (``/api/ka/v1``, llm.kentucky_client): the same
    ``.messages.create`` / ``.stream`` surface and Anthropic-shaped replies, so every extraction caller works unchanged;
    each call keeps its own model, and the credential is read per request."""
    if not hosted_enabled():
        return None
    import llm
    from agent_runtime.provider_settings import selection
    return llm.kentucky_client(selection()["model"])


# The chat's model calls stream; a stream that sends nothing for this long is hung (the SDK's default waits 600 s, and
# the OpenRouter route had no limit), so the turn fails with a timeout the panel shows instead of spinning on.
# Connecting gets MODEL_CONNECT_TIMEOUT_S. OTP_MODEL_READ_TIMEOUT_S sets it.
MODEL_READ_TIMEOUT_S = float(os.environ.get("OTP_MODEL_READ_TIMEOUT_S") or 180)
MODEL_CONNECT_TIMEOUT_S = 10.0


def model_timeout(sdk: Any = None) -> Any:
    """The model call timeout in the HTTP library ``sdk`` is built on (``sdk.Timeout``: openai >= 3.60 runs on httpx2 and
    refuses an httpx.Timeout, public build 2026-12-01); httpx's for the Anthropic SDK."""
    kind = getattr(sdk, "Timeout", None)
    if kind is None:
        import httpx
        kind = httpx.Timeout
    return kind(MODEL_READ_TIMEOUT_S, connect=MODEL_CONNECT_TIMEOUT_S)


def chat_timeout(client: Any) -> dict:
    """The chat's call arguments for an explicit timeout: {"timeout": model_timeout()} on the Anthropic SDK client, per
    call so a long non-streamed extraction on the same client keeps the SDK's own limit. {} for anything else: the
    OpenAI-dialect adapters set it on their client, and a test double takes no timeout."""
    import sys
    sdk = sys.modules.get("anthropic")      # never imported here: an Anthropic client means the SDK is loaded already
    kind = getattr(sdk, "Anthropic", None)
    return {"timeout": model_timeout()} if isinstance(kind, type) and isinstance(client, kind) else {}


# The SDK refuses a NON-streaming request whose expected duration exceeds 10 minutes
# (``_calculate_nonstreaming_timeout``: 3600 s * max_tokens / 128_000 > 600 s, i.e.
# max_tokens > 21_333) with "Streaming is required ..." BEFORE sending anything. Calls above
# this threshold go through the streaming API; everything at or below keeps ``messages.create``.
STREAM_ABOVE_MAX_TOKENS = 21_000


# Kentucky AI's hosted models admit a few calls per company at once and refuses the rest with 429 too_many_requests (Retry-After 5 s).
# That is a queue, not an error: a read fans out several batches (QA 2026-10-27, BRI 24 pages: 12 batches, four at a
# time against two slots, and the whole read died on the first refusal, twice). Waited out here, up to ADMISSION_WAIT_S.
# Credit, budget and trial refusals are never retried: waiting does not fix them.
ADMISSION_WAIT_S = 120.0


def _admission_refused(error: Exception) -> float | None:
    """Seconds to wait when ``error`` is the gateway's busy refusal, else None."""
    if getattr(error, "status_code", None) != 429:
        return None
    body = getattr(error, "body", None)
    text = json.dumps(body) if isinstance(body, (dict, list)) else str(body or error)
    if "too_many_requests" not in text and "Too many AI requests" not in text:
        return None
    try:
        return max(1.0, min(30.0, float((getattr(error, "response", None).headers or {}).get("retry-after") or 5)))
    except (AttributeError, TypeError, ValueError):
        return 5.0


def create_message(client: Any, **kwargs: Any) -> Any:
    """``client.messages.create(**kwargs)``, except long calls (max_tokens above
    STREAM_ABOVE_MAX_TOKENS) stream and return the final message. Same request fields, same
    return type (a ``Message`` with ``.content`` / ``.usage`` incl. cache tokens), and the same
    client, so the hosted ``base_url`` works unchanged. A gateway busy refusal waits
    and tries again (ADMISSION_WAIT_S)."""
    import random
    import time
    waited = 0.0
    while True:
        try:
            if int(kwargs.get("max_tokens") or 0) <= STREAM_ABOVE_MAX_TOKENS:
                return client.messages.create(**kwargs)
            with client.messages.stream(**kwargs) as st:
                return st.get_final_message()
        except Exception as error:   # noqa: BLE001 - only the busy refusal is retried; everything else re-raises
            pause = _admission_refused(error)
            if pause is None or waited + pause > ADMISSION_WAIT_S:
                raise
            pause *= 1 + random.random() * 0.5
            time.sleep(pause)
            waited += pause


# Models that reject forced tool use (tool_choice "tool"/"any" -> 400). Callers that
# need one specific tool call steer instead: tool_choice auto + an explicit user turn.
NO_FORCED_TOOL_MODELS = ("claude-fable-5", "claude-fable-5-1", "claude-opus-5-5", "claude-sonnet-5-5",
                         "claude-haiku-5-5")


def forced_tool(model: str, name: str, messages: list[dict]) -> tuple[dict, list[dict]]:
    """(tool_choice, messages) that make ``model`` answer through tool ``name``:
    forced where the model allows it, auto + a steering turn where it 400s."""
    if model in NO_FORCED_TOOL_MODELS:
        steer = f"You MUST answer by calling the {name} tool. Do not reply in plain text."
        return {"type": "auto"}, messages + [{"role": "user", "content": steer}]
    return {"type": "tool", "name": name}, messages


def thinking_off(model: str) -> dict:
    """Request fields that keep a verbatim-transcription call from spending its output
    budget on thinking. Per model: Sonnet 5.5 turns thinking off with ``between_tools``
    (``disabled`` is a 400 there); Opus 5.5 cannot turn it off at all, so it gets low
    effort; Haiku 5.5 and older models take ``disabled`` (Haiku 5.5 accepts it at effort
    high or below, and the gateway never sends more than medium). Merge into ``extra_body``."""
    if model == "claude-sonnet-5-5":
        return {"thinking": {"type": "between_tools"}}
    if model == "claude-opus-5-5":
        return {"output_config": {"effort": "low"}}
    return {"thinking": {"type": "disabled"}}

