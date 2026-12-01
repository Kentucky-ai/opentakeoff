"""Stand-in for Kentucky AI's ``/api/ka/v1/chat/completions`` during evaluations, with a hard-capped cost ledger.

The app's own client (``agent_runtime.openai_compatible_provider.OpenAICompatibleClient``, what ``llm.kentucky_client``
returns in production) is pointed at an OpenAI-compatible provider read from the environment, so the agents under test
make exactly the requests they make in the app. Every response's usage is priced and appended to the ledger; once the
ledger reaches its cap no further request is sent (``BudgetExceeded``).

Keys are read from the environment and never logged, written or printed.
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

LEDGER = Path(__file__).with_name("results") / "cost_ledger.jsonl"
CAP_USD = float(os.getenv("AGENT_EVAL_CAP_USD") or 10.0)


@dataclass(frozen=True)
class Model:
    key: str            # short name used in reports
    family: str
    base_url: str
    env: str            # the environment variable holding the key (never its value)
    model: str
    # USD per million tokens; deliberately conservative (at or above list price) so the cap holds
    price_in: float
    price_cached: float
    price_out: float


MODELS = {
    "deepseek-flash": Model("deepseek-flash", "deepseek", "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY",
                            "deepseek-flash", 0.30, 0.03, 1.20),
    "qwen-27b": Model("qwen-27b", "qwen (cerebras)", "https://api.cerebras.ai/v1", "CEREBRAS_API_KEY",
                      "qwen-3.8-27b", 0.60, 0.60, 1.20),
    "gpt-oss-120b": Model("gpt-oss-120b", "gpt-oss (cerebras)", "https://api.cerebras.ai/v1", "CEREBRAS_API_KEY",
                          "gpt-oss-120b", 0.35, 0.35, 0.75),
}


class BudgetExceeded(RuntimeError):
    pass


_LOCK = threading.Lock()


def spent() -> float:
    if not LEDGER.exists():
        return 0.0
    total = 0.0
    for line in LEDGER.read_text().splitlines():
        try:
            total += float(json.loads(line).get("usd") or 0)
        except ValueError:
            continue
    return total


def price(model: Model, usage: dict) -> float:
    prompt = int(usage.get("prompt_tokens") or 0)
    cached = int(usage.get("prompt_cache_hit_tokens") or (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    out = int(usage.get("completion_tokens") or 0)
    return ((prompt - cached) * model.price_in + cached * model.price_cached + out * model.price_out) / 1e6


def record(model: Model, usage: dict, tag: str) -> float:
    usd = price(model, usage)
    with _LOCK:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER.open("a") as f:
            f.write(json.dumps({"t": round(time.time(), 1), "model": model.key, "tag": tag, "usd": round(usd, 6),
                                "prompt": usage.get("prompt_tokens"), "completion": usage.get("completion_tokens"),
                                "cached": usage.get("prompt_cache_hit_tokens") or
                                (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0}) + "\n")
    return usd


class Meter:
    """Per-run tallies (tokens, usd, model calls) for the task being scored."""

    def __init__(self):
        self.calls = 0
        self.usd = 0.0
        self.prompt = 0
        self.completion = 0

    def add(self, usd, usage):
        self.calls += 1
        self.usd += usd
        self.prompt += int(usage.get("prompt_tokens") or 0)
        self.completion += int(usage.get("completion_tokens") or 0)


class _Completions:
    def __init__(self, owner):
        self.owner = owner

    def create(self, **kwargs):
        o = self.owner
        if spent() >= CAP_USD:
            raise BudgetExceeded(f"evaluation budget of ${CAP_USD:.2f} reached; no request sent")
        kwargs["model"] = o.model.model
        if o.model.family == "deepseek":
            # thinking at low effort: the cheapest setting the provider documents, the same for every agent under test
            kwargs.setdefault("extra_body", {})
        stream = bool(kwargs.get("stream"))
        if stream:
            kwargs["stream_options"] = {"include_usage": True}
        for attempt in range(4):
            try:
                result = o.sdk.chat.completions.create(**kwargs)
                break
            except Exception as error:   # noqa: BLE001 - provider rate limits are retried a few times
                status = getattr(error, "status_code", None)
                if status in (429, 500, 502, 503) and attempt < 3:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise
        if not stream:
            usage = result.usage.model_dump() if result.usage else {}
            o.charge(usage)
            return result
        return _MeteredStream(result, o)


class _MeteredStream:
    def __init__(self, inner, owner):
        self.inner, self.owner = inner, owner

    def __iter__(self):
        for chunk in self.inner:
            if getattr(chunk, "usage", None) is not None:
                self.owner.charge(chunk.usage.model_dump())
            yield chunk

    def close(self):
        try:
            self.inner.close()
        except Exception:   # noqa: BLE001
            pass

    def __getattr__(self, name):
        return getattr(self.inner, name)


class _Chat:
    def __init__(self, owner):
        self.completions = _Completions(owner)


class MeteredSDK:
    """An OpenAI SDK look-alike (``.chat.completions.create``) that prices every response into the ledger."""

    def __init__(self, model: Model, tag: str = ""):
        from openai import OpenAI
        key = os.environ.get(model.env, "")
        if not key:
            raise RuntimeError(f"{model.env} is not set")
        self.model = model
        self.tag = tag
        self.meter = Meter()
        self.sdk = OpenAI(api_key=key, base_url=model.base_url, max_retries=0, timeout=180)
        self.chat = _Chat(self)

    def charge(self, usage: dict) -> None:
        usd = record(self.model, usage, self.tag)
        self.meter.add(usd, usage)

    def close(self):
        self.sdk.close()


def app_client(model_key: str, tag: str = ""):
    """The app's production chat client class, on the evaluation provider: (client, metered sdk)."""
    from agent_runtime.openai_compatible_provider import OpenAICompatibleClient
    model = MODELS[model_key]
    sdk = MeteredSDK(model, tag)
    client = OpenAICompatibleClient(base_url=model.base_url, model=model.model, key="eval", service="Kentucky AI",
                                    provider="kentucky", supports_images=False, honor_model=False, sdk=sdk)
    return client, sdk
