"""The extraction union must never fail QUIETLY.

Two guards, both regression-shaped (each pins a specific way this broke before):

1. The Gemini client carries a BOUNDED transport retry. The SDK ships retry support
   but defaults `HttpOptions.retry_options` to None, so a single transient 503 used
   to drop the union to single-model with no retry at all (observed 2026-07-22:
   gemini-3.5-flash 503'd for ~45min). The budget must stay small — the SDK's own
   defaults (5 attempts / 60s max_delay) would tax every parse during an outage.

2. A single-backend failure marks the raw dict, and _extract_raw raises that to the
   project record as `extraction_degraded`. This is the one that actually bites: a
   degraded union returns FEWER review flags than a healthy one (no `_both_tags` →
   annotate_review skips the single_model signal), so the thinner schedule also looks
   more confident. A clean run must clear the flag, or the banner outlives the outage.

No network, no Claude, no Gemini.
"""
import pytest

import claude
import gemini
from modules.estimator_guide import pipeline


# ── 1. retry config is attached and bounded ────────────────────────────────────

def test_gemini_client_has_bounded_retry(monkeypatch):
    """Pins the retry options onto the constructed client. If someone drops
    http_options, retry_options silently reverts to None and every blip costs the
    union again — the exact 2026-07-22 failure mode."""
    from google.genai import types as gtypes

    captured = {}

    class _FakeClient:
        def __init__(self, **kw):
            captured.update(kw)

    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "test-key")
    gemini.get_client.cache_clear()
    monkeypatch.setattr("google.genai.Client", _FakeClient)
    try:
        gemini.get_client()
    finally:
        gemini.get_client.cache_clear()

    opts = captured.get("http_options")
    assert isinstance(opts, gtypes.HttpOptions), "client built without http_options"
    retry = opts.retry_options
    assert retry is not None, "retry_options is None — transient 5xx will not be retried"
    # Bounded: `attempts` INCLUDES the original request, so 3 == 2 retries.
    assert retry.attempts == 3
    assert 1 < retry.attempts <= 4, "retry budget too large for a parse path"
    assert retry.max_delay <= 10.0, "max_delay would stall parses during an outage"
    for code in (429, 500, 502, 503, 504):
        assert code in retry.http_status_codes
    assert not any(c < 408 for c in retry.http_status_codes), "never retry our own 4xx"


def test_gemini_client_is_none_without_key(monkeypatch):
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "")
    gemini.get_client.cache_clear()
    try:
        assert gemini.get_client() is None
    finally:
        gemini.get_client.cache_clear()


# ── 2. a degraded union is marked, surfaced, and cleared ───────────────────────

@pytest.fixture
def union_on(monkeypatch):
    """Base 2-way union with the GPT leg UNCONFIGURED — the tuned/validated path.
    Individual tests opt a keyed GPT in (as the 2-way fallback or the 3rd leg) via
    ``_use_gpt`` so behaviour is deterministic regardless of whether a real
    OPENAI_API_KEY happens to be in the environment."""
    import gpt
    monkeypatch.setattr(pipeline, "_extract_union_enabled", lambda: True)
    monkeypatch.setattr(pipeline, "_extract_union3_enabled", lambda: False)
    monkeypatch.setattr(claude, "MODEL_EXTRACT", "claude-sonnet-5-5")
    monkeypatch.setattr(claude, "MODEL_EXTRACT_SECONDARY", "gemini-3.6-flash")
    monkeypatch.setattr(gpt, "is_configured", lambda: False)


def _rows(rows):
    return lambda *a, **k: {"finish_schedule": list(rows)}


def _boom(exc=RuntimeError("503 UNAVAILABLE")):
    def _raise(*a, **k):
        raise exc
    return _raise


def _use_gpt(monkeypatch, *, rows=None, boom=None):
    """Turn the GPT leg on deterministically. In 2-way mode this is the fallback that
    steps into the Gemini primary slot (_try_openai_fallback); in 3-way mode it is the
    third leg (_call_extraction_openai). Both go through gpt.is_configured() +
    pipeline._call_extraction_openai, so pinning those two covers every path."""
    import gpt
    monkeypatch.setattr(gpt, "is_configured", lambda: True)
    monkeypatch.setattr(pipeline, "_call_extraction_openai",
                        _boom(boom) if boom is not None else _rows(rows or []))


# ── 2-way union (SPLINE_EXTRACT_UNION3 off) ────────────────────────────────────

def test_gemini_down_no_gpt_marks_degrade(union_on, monkeypatch):
    """Gemini (merge-primary) down, no GPT key → Sonnet-only result, stamped."""
    monkeypatch.setattr(pipeline, "_call_extraction_gemini", _boom())
    monkeypatch.setattr(pipeline, "_call_extraction_claude", _rows([{"tag": "C-1"}]))

    out = pipeline._extract_once([], "instr")

    assert out["finish_schedule"] == [{"tag": "C-1"}]
    assert out[pipeline.DEGRADED_KEY] == ["gemini-3.6-flash: RuntimeError"]


def test_gemini_down_gpt_fallback_covers_not_degraded(union_on, monkeypatch):
    """The behaviour #112×wave6 turned on: Gemini down but a keyed GPT covers the
    primary slot → the merge still has two legs, so this is NOT degraded and the
    marker must be absent (a covered outage must not read as a thinner parse)."""
    monkeypatch.setattr(pipeline, "_call_extraction_gemini", _boom())
    monkeypatch.setattr(pipeline, "_call_extraction_claude", _rows([{"tag": "C-1"}]))
    _use_gpt(monkeypatch, rows=[{"tag": "G-1"}])

    out = pipeline._extract_once([], "instr")

    assert pipeline.DEGRADED_KEY not in out, "GPT covered — must not be marked degraded"
    tags = {r["tag"] for r in out["finish_schedule"]}
    assert tags == {"G-1", "C-1"}, "GPT (primary) ∪ Sonnet"
    assert "_both_tags" in out


def test_sonnet_down_marks_degrade(union_on, monkeypatch):
    """Symmetric: Sonnet fails → Gemini-only result, stamped."""
    monkeypatch.setattr(pipeline, "_call_extraction_gemini", _rows([{"tag": "P-1"}]))
    monkeypatch.setattr(pipeline, "_call_extraction_claude", _boom(ValueError("overloaded")))

    out = pipeline._extract_once([], "instr")

    assert out["finish_schedule"] == [{"tag": "P-1"}]
    assert out[pipeline.DEGRADED_KEY] == ["claude-sonnet-5-5: ValueError"]


def test_both_down_no_gpt_still_raises(union_on, monkeypatch):
    """Gemini + Sonnet both down and no GPT key → the parse must NOT be swallowed
    into an empty result; the double failure surfaces."""
    monkeypatch.setattr(pipeline, "_call_extraction_gemini", _boom())
    monkeypatch.setattr(pipeline, "_call_extraction_claude", _boom(ValueError("also down")))

    with pytest.raises(ValueError):
        pipeline._extract_once([], "instr")


def test_both_down_gpt_covers_returns_gpt_marked(union_on, monkeypatch):
    """Gemini + Sonnet both down but a keyed GPT covers the primary slot → the parse
    survives on GPT-only and is still stamped degraded (Sonnet was lost)."""
    monkeypatch.setattr(pipeline, "_call_extraction_gemini", _boom())
    monkeypatch.setattr(pipeline, "_call_extraction_claude", _boom(ValueError("also down")))
    _use_gpt(monkeypatch, rows=[{"tag": "G-1"}])

    out = pipeline._extract_once([], "instr")

    assert out["finish_schedule"] == [{"tag": "G-1"}]
    assert out[pipeline.DEGRADED_KEY] == ["claude-sonnet-5-5: ValueError"]


def test_healthy_union_is_not_marked(union_on, monkeypatch):
    """No false positives — a working 2-way union leaves no degrade marker."""
    monkeypatch.setattr(pipeline, "_call_extraction_gemini", _rows([{"tag": "C-1"}]))
    monkeypatch.setattr(pipeline, "_call_extraction_claude", _rows([{"tag": "C-1"}]))

    out = pipeline._extract_once([], "instr")

    assert pipeline.DEGRADED_KEY not in out
    assert out.get("_both_tags"), "healthy union should still stash the agreement set"


# ── 3-way triage union (SPLINE_EXTRACT_UNION3 on) — GPT is a first-class leg ────

def test_union3_two_of_three_still_marks_degrade(union_on, monkeypatch):
    """A 2-of-3 fold is still a degraded union and must say so — else the third leg
    re-opens the exact invisibility #112 closed (fewer legs, fewer review flags, no
    signal why). Gemini down, GPT + Sonnet cover → marked, but the parse holds."""
    monkeypatch.setattr(pipeline, "_extract_union3_enabled", lambda: True)
    monkeypatch.setattr(pipeline, "_call_extraction_gemini", _boom())
    monkeypatch.setattr(pipeline, "_call_extraction_claude", _rows([{"tag": "C-1"}]))
    _use_gpt(monkeypatch, rows=[{"tag": "G-1"}])

    out = pipeline._extract_once([], "instr")

    tags = {r["tag"] for r in out["finish_schedule"]}
    assert tags == {"G-1", "C-1"}
    assert out[pipeline.DEGRADED_KEY] == ["gemini-3.6-flash: RuntimeError"]
    assert "_both_tags" in out


def test_union3_all_three_down_raises(union_on, monkeypatch):
    """Only an ALL-three-down failure may propagate on the 3-way path."""
    monkeypatch.setattr(pipeline, "_extract_union3_enabled", lambda: True)
    monkeypatch.setattr(pipeline, "_call_extraction_gemini", _boom())
    monkeypatch.setattr(pipeline, "_call_extraction_claude", _boom(ValueError("sonnet down")))
    _use_gpt(monkeypatch, boom=RuntimeError("gpt down"))

    with pytest.raises(RuntimeError):
        pipeline._extract_once([], "instr")


def test_union3_healthy_is_not_marked(union_on, monkeypatch):
    """All three legs live → no degrade marker, agreement set still stashed."""
    monkeypatch.setattr(pipeline, "_extract_union3_enabled", lambda: True)
    monkeypatch.setattr(pipeline, "_call_extraction_gemini", _rows([{"tag": "C-1"}]))
    monkeypatch.setattr(pipeline, "_call_extraction_claude", _rows([{"tag": "C-1"}]))
    _use_gpt(monkeypatch, rows=[{"tag": "C-1"}])

    out = pipeline._extract_once([], "instr")

    assert pipeline.DEGRADED_KEY not in out
    assert "_both_tags" in out


# ── the marker must reach the project record and CLEAR on a clean re-parse ──────

def test_degrade_reaches_project_record_and_clears(monkeypatch):
    """The marker must survive _extract_raw onto the project record — and a clean
    re-parse must CLEAR it, so the flag tracks reality instead of latching on."""
    saved = {}
    monkeypatch.setattr(pipeline.store, "update_project",
                        lambda pid, **f: saved.update(f))
    monkeypatch.setattr(pipeline, "_should_triage", lambda pdfs: False)
    monkeypatch.setattr(pipeline, "_expand_oversized", lambda w, *a, **k: w)
    monkeypatch.setattr(pipeline, "_batch_pdfs", lambda w: [w])
    monkeypatch.setattr(pipeline, "_doc_blocks", lambda w: [])

    # degraded parse → flag set, and the private key is stripped from the raw
    monkeypatch.setattr(pipeline, "_extract_once", lambda *a, **k: {
        "finish_schedule": [{"tag": "C-1"}],
        pipeline.DEGRADED_KEY: ["gemini-3.6-flash: ServerError"],
    })
    raw = pipeline._extract_raw([{"b64": "x", "name": "a.pdf"}], "p1", False)
    assert saved["extraction_degraded"] == ["gemini-3.6-flash: ServerError"]
    assert pipeline.DEGRADED_KEY not in raw, "private key must not reach assembly"

    # healthy re-parse → flag cleared
    monkeypatch.setattr(pipeline, "_extract_once", lambda *a, **k: {
        "finish_schedule": [{"tag": "C-1"}], "_both_tags": ["c-1"],
    })
    pipeline._extract_raw([{"b64": "x", "name": "a.pdf"}], "p1", False)
    assert saved["extraction_degraded"] is None, "stale degrade flag must clear"
