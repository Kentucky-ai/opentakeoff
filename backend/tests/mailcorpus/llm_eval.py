"""The evaluation's model calls: an OpenAI-dialect chat-completions endpoint standing in for the Kentucky AI gateway
(``/api/ka/v1/chat/completions``), with a spend ledger and a response cache so a rerun costs nothing.

The stand-in is DeepSeek (``DEEPSEEK_API_KEY`` from the environment; never written anywhere). Every call is appended
to the ledger (tokens, estimated dollars); ``spent()`` is checked before each call against the hard cap.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

import httpx

URL = os.getenv("MAIL_EVAL_LLM_URL", "https://api.deepseek.com/chat/completions")
MODEL = os.getenv("MAIL_EVAL_LLM_MODEL", "deepseek-chat")
CAP_USD = float(os.getenv("MAIL_EVAL_CAP_USD", "5.0"))
# $/M tokens, the stand-in's published prices (cache-miss input, cache-hit input, output). Measured against the
# provider's balance these under-count by about 1.85x (the endpoint served a dearer model): check the balance.
PRICE_IN, PRICE_IN_HIT, PRICE_OUT = 0.28, 0.028, 0.42
UNDERCOUNT = float(os.getenv("MAIL_EVAL_UNDERCOUNT", "1.85"))   # the cap is checked on the corrected figure
ROOT = Path(os.getenv("MAIL_EVAL_DIR") or Path(__file__).resolve().parents[3] / "docs" / "mail-ingestion")
LEDGER = ROOT / "llm_ledger.jsonl"
CACHE = Path(os.getenv("MAIL_EVAL_CACHE") or "/tmp/mail-eval-cache")
_LOCK = threading.Lock()


class OverBudget(RuntimeError):
    pass


def spent() -> float:
    try:
        return sum(json.loads(line).get("usd", 0.0) for line in LEDGER.read_text().splitlines() if line.strip())
    except OSError:
        return 0.0


def _cost(usage: dict) -> float:
    hit = int(usage.get("prompt_cache_hit_tokens") or 0)
    miss = int(usage.get("prompt_cache_miss_tokens") or max(0, int(usage.get("prompt_tokens") or 0) - hit))
    return (miss * PRICE_IN + hit * PRICE_IN_HIT + int(usage.get("completion_tokens") or 0) * PRICE_OUT) / 1e6


def chat(system: str, user: str, *, purpose: str, max_tokens: int = 1200, json_mode: bool = True) -> tuple[str, dict]:
    """(reply text, usage). Cached by (model, system, user); a cached answer costs nothing and is not ledgered."""
    key = hashlib.sha256(json.dumps([MODEL, system, user, max_tokens], sort_keys=True).encode()).hexdigest()
    CACHE.mkdir(parents=True, exist_ok=True)
    cpath = CACHE / f"{key}.json"
    if cpath.exists():
        data = json.loads(cpath.read_text())
        return data["text"], {**data["usage"], "cached": True}
    with _LOCK:
        if spent() * UNDERCOUNT >= CAP_USD:
            raise OverBudget(f"evaluation LLM cap ${CAP_USD} reached")
    body = {"model": MODEL, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens, "temperature": 0}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    last = None
    for attempt in range(4):
        try:
            r = httpx.post(URL, json=body, timeout=120,
                           headers={"Authorization": f"Bearer {os.environ['DEEPSEEK_API_KEY']}"})
            if r.status_code == 429 or r.status_code >= 500:
                last = f"status {r.status_code}"
                time.sleep(2 * (attempt + 1))
                continue
            r.raise_for_status()
            data = r.json()
            break
        except httpx.HTTPError as e:
            last = type(e).__name__
            time.sleep(2 * (attempt + 1))
    else:
        raise RuntimeError(f"evaluation LLM unreachable ({last})")
    text = data["choices"][0]["message"]["content"] or ""
    usage = data.get("usage") or {}
    usd = _cost(usage)
    with _LOCK:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER.open("a") as fh:
            fh.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "purpose": purpose,
                                 "model": data.get("model") or MODEL, "prompt_tokens": usage.get("prompt_tokens"),
                                 "cache_hit_tokens": usage.get("prompt_cache_hit_tokens"),
                                 "completion_tokens": usage.get("completion_tokens"), "usd": round(usd, 6)}) + "\n")
    cpath.write_text(json.dumps({"text": text, "usage": usage}))
    return text, {**usage, "usd": usd}
