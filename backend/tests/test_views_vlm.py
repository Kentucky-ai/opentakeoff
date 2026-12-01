"""views_vlm (backbone 1 fallback pilot): off unless configured; a confident plan is a view, an unsure one a question, never a
guess. The model service is faked here; the page is a real public sheet (Bee County TX tax office A1.0, fixture shared with
test_plan_views_span_titleblock.py)."""
from conftest import private_fixture
from pathlib import Path

import pytest

import views_vlm

FIX = Path(__file__).parent / "fixtures" / "plan_views" / "beeco-taxoffice-floor-plan-lone-title.pdf"
PLAN = {"floor_plan": True, "bbox_2d": [37, 37, 647, 960], "title": "FLOOR PLAN", "sheet_kind": "floor_plan", "p_true": 0.97, "secs": 2.4}


URL = "https://models.example.test/views-vlm"


def _on(monkeypatch, url="https://models.example.test"):
    """OTP_VIEWS_VLM on, and hosted models on the signed-in Kentucky AI account."""
    import claude
    import kentucky_ai
    monkeypatch.setenv("OTP_VIEWS_VLM", "1")
    monkeypatch.setattr(kentucky_ai, "has", lambda feature: feature == "hosted_models")
    monkeypatch.setattr(claude, "hosted_url", lambda: url)
    monkeypatch.setattr(claude, "hosted_token", lambda: "k")


def test_off_unless_configured_and_https(monkeypatch):
    monkeypatch.delenv("OTP_VIEWS_VLM", raising=False)
    assert views_vlm.fallback_view(FIX, 0) == {"status": "off"}
    _on(monkeypatch, url="http://models.example.test")
    assert views_vlm.settings()[2] is False
    _on(monkeypatch)
    assert views_vlm.settings()[2] is True


def test_judge_view_question_none():
    assert views_vlm.judge(PLAN, confidence=0.9)["status"] == "view"
    assert views_vlm.judge({**PLAN, "p_true": 0.6}, confidence=0.9)["status"] == "question"
    assert views_vlm.judge({**PLAN, "floor_plan": False}, confidence=0.9)["status"] == "none"
    assert views_vlm.judge({**PLAN, "bbox_2d": [10, 10, 100, 100]}, confidence=0.9)["status"] == "none"       # too small
    assert views_vlm.judge({**PLAN, "title": "REFLECTED CEILING PLAN"}, confidence=0.9)["status"] == "none"
    v = views_vlm.judge(PLAN, confidence=0.9)["view"]
    assert v["kind"] == "plan" and v["bbox_norm"] == [0.037, 0.037, 0.647, 0.96] and v["source"] == "views_vlm"


def test_a_real_sheet_is_rendered_and_sent_and_latency_is_reported(monkeypatch):
    private_fixture(FIX)
    _on(monkeypatch)
    sent = {}

    def fake(url, key, png):
        sent.update(url=url, key=key, n=len(png), head=png[:8])
        return PLAN
    monkeypatch.setattr(views_vlm, "_post", fake)
    monkeypatch.setenv("OTP_VIEWS_VLM_SHADOW", "0")
    out = views_vlm.fallback_view(FIX, 0)
    assert sent["url"] == URL + "/predict" and sent["key"] == "k"
    assert sent["head"] == b"\x89PNG\r\n\x1a\n" and sent["n"] > 10000
    assert out["status"] == "view" and out["latency_s"] >= 0 and out["model_secs"] == 2.4


def test_shadow_mode_is_the_default_and_never_sets_a_view(monkeypatch):
    private_fixture(FIX)
    """tester 2026-11-05: in production it starts in shadow mode; every plan view the model finds is a question."""
    _on(monkeypatch)
    monkeypatch.delenv("OTP_VIEWS_VLM_SHADOW", raising=False)
    monkeypatch.setattr(views_vlm, "_post", lambda url, key, png: PLAN)
    out = views_vlm.fallback_view(FIX, 0)
    assert out["status"] == "question" and out["shadow"] is True and out["view"]["bbox_norm"]


def test_a_failing_service_is_a_fallback_never_an_error(monkeypatch):
    _on(monkeypatch)

    def boom(url, key, png):
        raise OSError("connection refused")
    monkeypatch.setattr(views_vlm, "_post", boom)
    assert views_vlm.fallback_view(FIX, 0)["status"] == "unavailable"
