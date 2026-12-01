"""The floor model is not on the company's account: Kentucky AI answers 404 on /api/ka/v1/models/floor-rooms (the
default slug, claude.model_slug("floor")). That is "not added from the Marketplace", not an outage: no error, no failed
takeoff, no retry storm, one debug line, and every floor-model feature shows its normal "add from Marketplace" state.

The fake platform (tests/fake_ka_platform.py) serves no floor-model route, so it answers 404 there, as the platform
does for a company without the model."""
import hashlib
import logging

import httpx
import pytest

import claude
import floor_model
import kentucky_ai
from tests.fake_ka_platform import serve


@pytest.fixture
def platform(monkeypatch):
    p, srv = serve()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.delenv("OTP_FLOOR_MODEL_ASSUME_UP", raising=False)      # the real health probe runs
    monkeypatch.setattr(kentucky_ai, "has", lambda feature: feature == "hosted_models")
    monkeypatch.setattr(claude, "hosted_url", lambda: p.base + "/api/ka/v1/models")
    monkeypatch.setattr(claude, "hosted_token", lambda: "fictional-account-token")
    monkeypatch.setattr(floor_model, "_AVAILABLE", {"ok": None, "until": 0.0})
    yield p
    srv.shutdown()
    srv.server_close()


def _floor_calls(p):
    return [r for r in p.request_log if r[1].startswith("/api/ka/v1/models/floor-rooms")]


def test_a_404_reads_as_not_on_this_account_said_once_and_not_retried(platform, caplog):
    assert floor_model.mode() == "gateway" and floor_model.configured()       # hosted models on the account: asked
    with caplog.at_level(logging.DEBUG, logger="spline"):
        assert floor_model.available() is False
        assert _floor_calls(platform) == [("GET", "/api/ka/v1/models/floor-rooms/", 404)]
        assert floor_model.not_on_account() and floor_model.configured() is False
        for _ in range(20):                                                  # every caller after that: no request
            assert floor_model.available() is False and floor_model.configured() is False
        h = floor_model.health()
        assert h["status"] == "off" and "not on this company's Kentucky AI account" in h["reason"]
    assert len(_floor_calls(platform)) == 1
    said = [r for r in caplog.records if "not on this Kentucky AI account" in r.getMessage()]
    assert len(said) == 1 and said[0].levelno == logging.DEBUG
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_asked_again_after_the_recheck_window(platform, monkeypatch):
    assert floor_model.available() is False
    monkeypatch.setitem(floor_model._ABSENT, "until", 0.0)                   # ten minutes later
    monkeypatch.setattr(floor_model, "_AVAILABLE", {"ok": None, "until": 0.0})
    assert floor_model.configured() and floor_model.available() is False
    assert len(_floor_calls(platform)) == 2


def test_a_job_start_answered_404_turns_the_model_off_with_the_marketplace_reason(platform, monkeypatch, tmp_path):
    monkeypatch.setattr(floor_model, "page_pdf", lambda path, page: b"%PDF-1.7 fictional")
    with pytest.raises(floor_model.FloorModelError) as error:
        floor_model.start(tmp_path / "set.pdf", 0, 9.0)
    assert error.value.status == 404 and "add it from the Marketplace" in str(error.value)
    assert _floor_calls(platform) == [("POST", "/api/ka/v1/models/floor-rooms/jobs", 404)]
    assert floor_model.configured() is False                                 # the takeoff's guard now falls back at once


def test_the_floor_model_panel_shows_add_from_marketplace(platform, monkeypatch, tmp_path):
    """GET /api/projects/{id}/floor-model answers {state: disabled}, the state the panel renders as the "add from
    Marketplace" card (FloorModelPanel / AiTakeoffLauncher: AddFeatureAction feature hosted_models)."""
    import floor_model_api
    assert floor_model.available() is False                                  # the 404, once
    out = floor_model_api.status("p1", None, "plan.pdf#1", {"role": "owner"})
    assert out["state"] == "disabled"


def test_a_panel_submission_answered_404_leaves_no_failed_row(monkeypatch, tmp_path):
    """The panel's direct path (floor_model_cache.submit): a 404 is not a failed, reserved sheet. Nothing ran and nothing
    was charged, so the reservation goes and the sheet runs once the model is added."""
    import config
    import floor_model_cache as f
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(f.config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(kentucky_ai, "has", lambda feature: feature == "hosted_models")
    monkeypatch.setattr(claude, "hosted_url", lambda: "https://ka.example.test/api/ka/v1/models")
    monkeypatch.setattr(claude, "hosted_token", lambda: "fictional-account-token")
    monkeypatch.setenv("OTP_FLOOR_MODEL_SHEET_ALLOWANCE_USD", "1")
    monkeypatch.setenv("OTP_FLOOR_MODEL_BUDGET_USD", "2")
    src = tmp_path / "projects" / "p1" / "source"
    src.mkdir(parents=True)
    (src / "plan.pdf").write_bytes(b"%PDF-1.7 fictional")
    sha = hashlib.sha256(b"%PDF-1.7 fictional").hexdigest()
    monkeypatch.setattr(f, "source_context", lambda p, s, a: ({"source_hash": sha, "upp": .05, "rotation": 0}, 10))
    monkeypatch.setattr(f.store, "PROJECTS_DIR", tmp_path / "projects")
    import floor_model as hosted
    monkeypatch.setattr(hosted, "page_pdf", lambda path, page: b"%PDF-1.7 page")
    posted = []

    def post(url, **kw):
        posted.append(url)
        return httpx.Response(404, json={"detail": "not found"}, request=httpx.Request("POST", url))
    monkeypatch.setattr(f.httpx, "post", post)
    out = f.submit("p1", "plan.pdf#1", {})
    assert out["state"] == "disabled" and "Marketplace" in out["message"]
    assert posted == ["https://ka.example.test/api/ka/v1/models/floor-rooms/jobs"]
    with f.database() as db:
        assert db.execute("SELECT COUNT(*) FROM floor_jobs").fetchone()[0] == 0
    assert f.settings()[2] is False                                          # the panel shows the Marketplace state
