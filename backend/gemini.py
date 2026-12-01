"""Google Gemini client wiring — an alternative bulk-extraction backend, trialed
against the finish-schedule eval.

Parallels ``claude.py`` and is kept separate so the Anthropic path is untouched.
The extraction pipeline selects Gemini when ``MODEL_EXTRACT`` starts with "gemini"
(set ``SPLINE_MODEL_EXTRACT=gemini-2.5-flash``). Key comes from ``GEMINI_API_KEY``
in ``backend/.env`` (never committed/deployed, same as the Anthropic key).

Only the client + readiness live here; the actual extraction call (schema, PDF
handling, usage logging) lives in ``pipeline._call_extraction_gemini`` so it sits
next to the Claude path it mirrors.
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Any, Optional

import config  # noqa: F401 — importing config loads backend/.env into os.environ

# Never read from the environment: a server-level provider key is not used on a hosted
# tenant (config.SERVER_AI_KEY_VARS). The Gemini leg stays off; the parse runs on the
# customer's own Claude key.
GEMINI_API_KEY = ""

_log = logging.getLogger(__name__)

# Bounded transport retry. The SDK ships retry support but leaves it OFF
# (`HttpOptions.retry_options` defaults to None), so before this every transient 503
# was a one-shot failure — and `pipeline._extract_once` degrades the union to
# Claude-only on ANY exception, so a single blip silently cost the whole second model.
#
# The budget is deliberately SMALL. `attempts` counts the ORIGINAL request (3 = 2
# retries), and the SDK's own defaults (5 attempts, 60s max_delay) are wrong for a
# parse path: during a sustained outage every extraction pays the full budget before
# degrading anyway. Observed 2026-07-22 — gemini-3.5-flash returned 503 for ~45min
# straight, 7/7 failures across a 78s backoff. Retry buys us blips, not outages, so
# spend ~3s on it, not a minute. 408/429/5xx only — never retry a 4xx we caused.
#
# 408 is included here but not in wave6's (now removed) app-level set: a request
# timeout on a bulk PDF extraction is worth one cheap re-send.
RETRY_ATTEMPTS = 3
RETRY_STATUS_CODES = [408, 429, 500, 502, 503, 504]


def is_configured() -> bool:
    return bool(GEMINI_API_KEY)


@lru_cache(maxsize=1)
def get_client() -> Optional[Any]:
    """Lazily construct the Gemini client; None if no key is configured."""
    if not GEMINI_API_KEY:
        return None
    from google import genai
    from google.genai import types as gtypes

    return genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=gtypes.HttpOptions(
            retry_options=gtypes.HttpRetryOptions(
                attempts=RETRY_ATTEMPTS,
                initial_delay=1.0,
                max_delay=8.0,
                exp_base=2.0,
                jitter=1.0,
                http_status_codes=RETRY_STATUS_CODES,
            ),
        ),
    )


def generate_content(client: Any, **kwargs: Any) -> Any:
    """The single call surface for Gemini generation — used by the extraction and
    3-way-union paths in ``pipeline`` (and mirrored by ``gpt.generate``).

    MERGE NOTE (2026-07-22, wave6 × #112): wave6 added an application-level retry
    loop here at the same time #112 configured retry on the TRANSPORT (see
    ``HttpRetryOptions`` in ``get_client``). Keeping both would MULTIPLY — 3
    transport attempts × 5 app attempts = up to 15 requests with compounding
    backoff — which is exactly the "every extraction pays the full budget during a
    sustained outage" failure #112's budget was sized against. The transport retry
    wins: it covers every call through the client, is bounded at ~3s on live 503
    evidence, and is already under test. So this stays a thin pass-through and the
    retry policy lives in exactly ONE place. Do not re-add a loop here.
    """
    return client.models.generate_content(**kwargs)
