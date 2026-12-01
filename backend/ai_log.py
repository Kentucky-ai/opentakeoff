"""AI call observability — append-only JSONL log of every Anthropic call.

Captures model, usage (input/output/cache tokens), latency, kind (assistant |
extract | crossref | risk), project_id, and user. Posted prices are folded in
by /api/ai-spend at *read* time (not write time) so pricing changes don't
require re-logging history.

Two ways to log:
- ``log_call(...)`` — direct call after a Claude response.
- ``timed_call(...)`` — context manager that times + records automatically:

      with ai_log.timed_call(model=M, kind="extract", project_id=pid) as box:
          box["resp"] = client.messages.create(...)
      resp = box["resp"]

This module never raises — observability must never break the calling code.
"""
from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from config import WORKSPACE_DIR

LOG_PATH = WORKSPACE_DIR / "ai_calls.jsonl"
# Serialize the append — the extraction legs now run CONCURRENTLY (one thread per leg),
# and a bare append of a record over PIPE_BUF (4 KB) could interleave two legs' JSON on
# one line, corrupting `ai_calls.jsonl` — which is the "all 3 legs fired" verification
# signal. One process, so a threading.Lock suffices.
_LOG_LOCK = threading.Lock()

# Anthropic posted prices per million tokens (USD). Update as Anthropic publishes.
# Source: https://www.anthropic.com/pricing
# cache_write is the 5-minute write (1.25x input); a 1-hour write costs 2x input and is
# priced from ``cache_write_1h`` (defaults to 2x input when an entry omits it).
PRICES: dict[str, dict[str, float]] = {
    "claude-opus-5-5":             {"input": 4.0,  "output": 20.0, "cache_read": 0.2,  "cache_write": 5.0,  "cache_write_1h": 8.0},
    "claude-sonnet-5-5":           {"input": 2.0,  "output": 10.0, "cache_read": 0.1,  "cache_write": 2.5,  "cache_write_1h": 4.0},
    "claude-haiku-5-5":            {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125, "cache_write_1h": 0.2},
    # Tier 1 of the assistant router (Cerebras, through the gateway). Approximate list price —
    # RE-VERIFY; the gateway's own ledger is the billing authority, this is local observability.
    # The assistant on the gateway's OpenRouter route, priced at the dearest pinned host (controlplane/app/pricing.py,
    # the billing authority); local observability only.
    "deepseek/deepseek-v4.1-flash": {"input": 0.30, "output": 1.20, "cache_read": 0.007, "cache_write": 0.30},
    "gpt-oss-120b":                {"input": 0.35, "output": 0.75, "cache_read": 0.0,  "cache_write": 0.0},
    "claude-fable-5":              {"input": 10.0, "output": 50.0, "cache_read": 1.0,  "cache_write": 12.5},
    "claude-opus-4-8":             {"input": 5.0,  "output": 25.0, "cache_read": 0.5,  "cache_write": 6.25},
    "claude-opus-4-7":             {"input": 5.0,  "output": 25.0, "cache_read": 0.5,  "cache_write": 6.25},
    "claude-sonnet-5":             {"input": 3.0,  "output": 15.0, "cache_read": 0.3,  "cache_write": 3.75},
    "claude-sonnet-4-6":           {"input": 3.0,  "output": 15.0, "cache_read": 0.3,  "cache_write": 3.75},
    "claude-haiku-4-5-20251001":   {"input": 1.0,  "output": 5.0,  "cache_read": 0.1,  "cache_write": 1.25},
    "claude-haiku-4-5":            {"input": 1.0,  "output": 5.0,  "cache_read": 0.1,  "cache_write": 1.25},
    # Gemini extraction-trial backends. Approximate 2026 list prices — RE-VERIFY the
    # exact model id + rate before relying on these for the spend caps (per the brief).
    # No prompt-cache accounting for Gemini here (we don't use its context cache).
    "gemini-flash-latest":         {"input": 0.30, "output": 2.50, "cache_read": 0.0,  "cache_write": 0.0},
    "gemini-flash-lite-latest":    {"input": 0.10, "output": 0.40, "cache_read": 0.0,  "cache_write": 0.0},
    "gemini-3.6-flash":            {"input": 1.50, "output": 7.50, "cache_read": 0.0,  "cache_write": 0.0},
    "gemini-3.5-flash":            {"input": 1.50, "output": 9.00, "cache_read": 0.0,  "cache_write": 0.0},
    "gemini-2.5-flash":            {"input": 0.30, "output": 2.50, "cache_read": 0.0,  "cache_write": 0.0},
    "gemini-2.5-flash-lite":       {"input": 0.10, "output": 0.40, "cache_read": 0.0,  "cache_write": 0.0},
    "gemini-2.0-flash":            {"input": 0.10, "output": 0.40, "cache_read": 0.0,  "cache_write": 0.0},
    # OpenAI GPT-5.6 extraction legs. List prices 2026-07; RE-VERIFY before relying on
    # these for the caps. NOTE the 272K-input cliff (2x in / 1.5x out above 272K tokens
    # in one request) is NOT modeled here — this flat rate under-counts a >272K call.
    "gpt-5.6-terra":               {"input": 2.50, "output": 15.0, "cache_read": 0.25, "cache_write": 0.0},
    "gpt-5.6-luna":                {"input": 1.00, "output": 6.00, "cache_read": 0.10, "cache_write": 0.0},
    "gpt-5.6-sol":                 {"input": 5.00, "output": 30.0, "cache_read": 0.50, "cache_write": 0.0},
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _usage_dict(usage: Any) -> dict[str, Any]:
    """Extract token counts from an Anthropic Usage object (SDK class or dict)."""
    if usage is None:
        return {}
    if hasattr(usage, "model_dump"):
        d = usage.model_dump()
    elif hasattr(usage, "to_dict"):
        d = usage.to_dict()
    elif isinstance(usage, dict):
        d = usage
    else:
        d = {k: getattr(usage, k, None) for k in (
            "input_tokens", "output_tokens",
            "cache_read_input_tokens", "cache_creation_input_tokens",
        )}
    out = {k: int(v) for k, v in d.items() if isinstance(v, int) and not isinstance(v, bool)}
    # 1-hour cache writes cost more than 5-minute ones: keep the split the API reports
    # (usage.cache_creation.ephemeral_1h_input_tokens) so the cost reads right.
    cc = d.get("cache_creation") if isinstance(d, dict) else None
    if isinstance(cc, dict) and isinstance(cc.get("ephemeral_1h_input_tokens"), int):
        out["cache_creation_1h_input_tokens"] = int(cc["ephemeral_1h_input_tokens"])
    if isinstance(d.get('iterations'),list):
        out['iterations']=[{**_usage_dict({k:v for k,v in row.items() if k!='iterations'}),
                            'type':row.get('type'),'model':row.get('model')}
                           for row in d['iterations'] if isinstance(row,dict)]
    return out


def log_call(
    *,
    model: str,
    kind: str,
    usage: Any = None,
    project_id: Optional[str] = None,
    user: Optional[str] = None,
    latency_ms: Optional[int] = None,
    error: Optional[str] = None,
    provider_status: Optional[int] = None,
    provider_category: Optional[str] = None,
    usd: Optional[float] = None,
) -> None:
    """Append one JSONL record describing an AI call. Never raises. ``usd`` records a call priced per
    job rather than per token (the floor model: the control plane's per-sheet charge)."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        rec: dict[str, Any] = {
            "ts": _now_iso(),
            "model": model,
            "kind": kind,
            "usage": _usage_dict(usage),
            "project_id": project_id or "",
            "user": user or "",
            "latency_ms": latency_ms,
        }
        from agent_runtime.runs import current_id
        rec['turn_id']=current_id() or ''
        rec['prompt_tokens']=prompt_tokens(rec['usage'])
        if error:
            rec["error"] = error[:300]
            # Keep refusal vs outage diagnosable after the exception is gone.
            # Never persist provider response bodies, headers or credentials.
            if type(provider_status) is int and 100 <= provider_status <= 599:
                rec["provider_status"] = provider_status
            if provider_category in {"provider_failure", "provider_edge_access_denied",
                                     "provider_access_denied", "provider_rate_limited"}:
                rec["provider_category"] = provider_category
        if usd is not None:
            rec["usd"] = float(usd)
        from collab import workspace
        if workspace.enabled():
            workspace.append_events(LOG_PATH,[rec])
            return
        line = json.dumps(rec, separators=(",", ":")) + "\n"
        with _LOG_LOCK, LOG_PATH.open("a") as f:
            f.write(line)
    except Exception:  # noqa: BLE001 — observability must never break callers
        pass


@contextmanager
def timed_call(
    *,
    model: str,
    kind: str,
    project_id: Optional[str] = None,
    user: Optional[str] = None,
) -> Iterator[dict[str, Any]]:
    """Wrap an Anthropic call. Assign the response to ``box["resp"]``; usage
    + latency are captured automatically. Errors are logged and re-raised."""
    import ai_context

    box: dict[str, Any] = {"resp": None}
    err: Optional[str] = None
    provider_status = provider_category = None
    t0 = time.monotonic()
    try:
        # the gateway headers (X-OTP-Kind, X-OTP-User) follow the kind this call logs under
        with ai_context.acting(user=user or None, kind=kind):
            yield box
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {str(e)[:200]}"
        provider_status = getattr(e, "status_code", None)
        provider_category = getattr(e, "category", None)
        raise
    finally:
        latency_ms = int((time.monotonic() - t0) * 1000)
        usage = getattr(box.get("resp"), "usage", None)
        log_call(
            model=model, kind=kind, usage=usage,
            project_id=project_id, user=user,
            latency_ms=latency_ms, error=err,
            provider_status=provider_status, provider_category=provider_category,
        )


# Conservative fallback rate for a model missing from PRICES — a NEW model id must never
# cost $0 to the spend caps (that's how gpt-5.6/gemini-3.6 went uncounted). Priced at the
# frontier tier so an unknown model over-counts rather than hides.
_UNKNOWN_PRICE = {"input": 5.0, "output": 30.0, "cache_read": 0.5, "cache_write": 6.25}


def _cost_usd(model: str, u: dict[str, int]) -> float:
    if isinstance(u.get('iterations'),list) and u['iterations']:
        # Top-level tokens contain executor usage only. Price each iteration
        # once at its own model's rates; do not add the totals a second time.
        return sum(_cost_usd(row.get('model') or model,{k:v for k,v in row.items() if k!='iterations'})
                   for row in u['iterations'])
    p = PRICES.get(model)
    if p is None:
        import logging
        logging.getLogger(__name__).warning(
            "ai_log: model %r missing from PRICES — costed at the conservative fallback rate; "
            "add it to PRICES so the spend caps are accurate", model)
        p = _UNKNOWN_PRICE
    w1h = min(u.get("cache_creation_1h_input_tokens", 0), u.get("cache_creation_input_tokens", 0))
    w5m = u.get("cache_creation_input_tokens", 0) - w1h
    multiplier=5 if model=='claude-haiku-5-5' and prompt_tokens(u)>100_000 else 1
    return multiplier*(
        u.get("input_tokens", 0)               * p.get("input", 0)       / 1_000_000
      + u.get("output_tokens", 0)              * p.get("output", 0)      / 1_000_000
      + u.get("cache_read_input_tokens", 0)    * p.get("cache_read", 0)  / 1_000_000
      + w5m                                    * p.get("cache_write", 0) / 1_000_000
      + w1h * p.get("cache_write_1h", 2 * p.get("input", 0))             / 1_000_000
    )


def prompt_tokens(usage):
    """Anthropic reports uncached input separately from cache reads/writes."""
    return sum(usage.get(key,0) for key in ('input_tokens','cache_read_input_tokens','cache_creation_input_tokens'))
def record_cost(r: dict) -> float:
    """One record's USD: its own ``usd`` when the call was priced per job, else its tokens at PRICES."""
    if r.get("usd") is not None:
        return float(r["usd"])
    return _cost_usd(r.get("model", ""), r.get("usage", {}) or {})


def rollup(records: list[dict], group_by: str) -> dict[str, dict[str, Any]]:
    """Compute tokens + cost per group. ``group_by`` ∈ {model, project_id, user, kind}."""
    out: dict[str, dict[str, Any]] = {}
    for r in records:
        key = r.get(group_by) or "—"
        u = r.get("usage", {}) or {}
        slot = out.setdefault(key, {
            "calls": 0,
            "input_tokens": 0, "output_tokens": 0,
            "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
            "cost_usd": 0.0,
            "max_prompt_tokens":0,
        })
        slot["calls"] += 1
        slot["input_tokens"]                 += u.get("input_tokens", 0)
        slot["output_tokens"]                += u.get("output_tokens", 0)
        slot["cache_read_input_tokens"]      += u.get("cache_read_input_tokens", 0)
        slot["cache_creation_input_tokens"]  += u.get("cache_creation_input_tokens", 0)
        slot["cost_usd"]                     += record_cost(r)
        slot['max_prompt_tokens']=max(slot['max_prompt_tokens'],prompt_tokens(u))
    for k in out:
        out[k]["cost_usd"] = round(out[k]["cost_usd"], 4)
        total=prompt_tokens(out[k])
        out[k]['cache_hit_rate']=out[k]['cache_read_input_tokens']/total if total else 0.
    return out


def read_recent(days: int = 30) -> list[dict]:
    from collab import workspace
    if workspace.enabled():
        import db
        with db.read_connection() as conn:
            return [row["data"] for row in conn.execute("select data from workspace_events where path=%s and (data->>'ts')::timestamptz>=clock_timestamp()-%s*interval '1 day' order by id",(workspace.key(LOG_PATH),days))]
    """Stream-read the JSONL and return entries within ``days`` of now (UTC)."""
    if not LOG_PATH.exists():
        return []
    cutoff = datetime.now(timezone.utc).timestamp() - days * 86400
    out: list[dict] = []
    try:
        for line in LOG_PATH.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            try:
                if datetime.fromisoformat(rec.get("ts", "")).timestamp() < cutoff:
                    continue
            except Exception:  # noqa: BLE001
                pass
            out.append(rec)
    except Exception:  # noqa: BLE001
        return out
    return out
