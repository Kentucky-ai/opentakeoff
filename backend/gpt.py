"""OpenAI (GPT) extraction backend — a resilience FALLBACK for the Gemini
merge-primary, not a routine third leg.

When the union's Gemini call fails (e.g. the sustained 503 seen 2026-07-22) and a
key is configured, GPT extracts in Gemini's place so a single-vendor outage can't
dark the parser. The merge stays pairwise (GPT-or-Gemini primary + Sonnet second);
no golden re-tuning of the merge weights.

Dormant until ``OPENAI_API_KEY`` is present — ``is_configured()`` is False and the
fallback is a no-op, exactly the lazy pattern in ``gemini.py``. Module is named
``gpt`` (not ``openai``) so it does not shadow the ``openai`` pip package.

Key comes from ``OPENAI_API_KEY`` in ``backend/.env`` (never committed/deployed,
same as the Anthropic and Gemini keys).

NOTE — two things need a live validation pass once a key exists (can't be tested
dormant): (1) the model id in ``MODEL_EXTRACT_FALLBACK`` is a reasonable default,
confirm it against the account's available models; (2) the PDF + JSON Responses-API
call shape in ``pipeline._call_extraction_openai``.
"""
from __future__ import annotations

import logging
import os
import random
import time
from functools import lru_cache
from typing import Any, Optional

import config  # noqa: F401 — importing config loads backend/.env into os.environ

# Never read from the environment: a server-level provider key is not used on a hosted
# tenant (config.SERVER_AI_KEY_VARS). The GPT leg stays off; the parse runs on the
# customer's own Claude key.
OPENAI_API_KEY = ""

# GPT extraction model. Switched gpt-5.6-luna -> gpt-5.6-terra (2026-07-23): the
# whole GPT-5.6 family is reasoning-capable, and a live probe showed Luna at its
# DEFAULT reasoning effort both burned reasoning tokens AND extracted FEWER rows
# (8 vs terra's 24 on the same sheet) — the "thinking" hurt a verbatim-transcription
# task. Terra is the fast tier with far stronger long-context recall (~91% vs Luna's
# ~41%), 1.05M context, vision + JSON, at $2.50/$15 per 1M. Sol ($5/$30) is the
# max-quality escalation. Env-overridable (SPLINE_MODEL_EXTRACT_3).
MODEL_EXTRACT = os.getenv("SPLINE_MODEL_EXTRACT_3", "gpt-5.6-terra")
# Back-compat alias (older name used by the fallback wiring).
MODEL_EXTRACT_FALLBACK = MODEL_EXTRACT

# Reasoning effort for the extraction call. Extraction is verbatim transcription under
# a forced JSON schema, NOT a reasoning task — the probe showed effort="none" ~tripled
# row recall (8->24) vs the default. Keep it off unless a doc genuinely needs it.
# Passed as Responses-API `reasoning={"effort": ...}`; "default" omits the param.
REASONING_EFFORT = os.getenv("SPLINE_OPENAI_REASONING_EFFORT", "none").strip()

# Files-API path (default OFF): upload each PDF once + reference by file_id instead of
# re-sending base64 every call/retry — the cost fix for GPT's uncached PDF re-sends. Enable
# only after a live validation; base64 stays the proven default (and the fallback on failure).
FILES_API = os.getenv("SPLINE_OPENAI_FILES_API", "0") == "1"

_log = logging.getLogger(__name__)

# Same transient-status policy as gemini.generate_content: retry server-side blips,
# surface caller errors (bad key / bad model / bad request) immediately.
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_MAX_RETRIES = int(os.getenv("SPLINE_OPENAI_MAX_RETRIES", "4"))


def is_configured() -> bool:
    return bool(OPENAI_API_KEY)


@lru_cache(maxsize=1)
def get_client() -> Optional[Any]:
    """Lazily construct the OpenAI client; None if no key is configured."""
    if not OPENAI_API_KEY:
        return None
    from openai import OpenAI

    return OpenAI(api_key=OPENAI_API_KEY)


def create_response(client: Any, **kwargs: Any) -> Any:
    """``client.responses.create`` with exponential backoff on transient server
    errors (429/5xx). Non-transient API errors and any non-API exception raise
    immediately. Mirrors ``gemini.generate_content``'s retry contract."""
    from openai import APIStatusError, APIConnectionError

    for attempt in range(_MAX_RETRIES + 1):
        try:
            return client.responses.create(**kwargs)
        except APIConnectionError as e:  # network blip — always transient
            if attempt == _MAX_RETRIES:
                raise
            _delay(attempt, "connection error", kwargs.get("model", "?"))
        except APIStatusError as e:
            code = getattr(e, "status_code", None)
            # `insufficient_quota` is a 429 but PERMANENT (no billing/credits) — retrying
            # it just wastes backoff and buries the real cause. Surface it immediately.
            body_code = getattr(e, "code", None)
            if body_code == "insufficient_quota" or code not in _RETRYABLE_STATUS or attempt == _MAX_RETRIES:
                raise
            _delay(attempt, code, kwargs.get("model", "?"))


def _delay(attempt: int, why: Any, model: str) -> None:
    delay = min(2 ** attempt, 16) + random.uniform(0, 0.5)
    _log.warning("openai %s from %s (attempt %d/%d); retrying in %.1fs",
                 why, model, attempt + 1, _MAX_RETRIES, delay)
    time.sleep(delay)
