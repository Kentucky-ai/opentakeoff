"""AI title-block scale read — POST /canvas/read-scale.

Gate order (auth → 404 → 503 → 409 → size cap → validation → one vision call),
the label-only response contract (the server NEVER computes units-per-px — the
client's scaleFromLabel is the single boundary-guarded authority), label
clamping (frontend STANDARD_SCALES is the source of truth; the server only
bounds count/length), and the ai_settings round-trip for the new scale_read
toggle (ON by default — cheap, click-initiated, like rfi/risk).
"""
import base64
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import claude
import config
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    return TestClient(main.app), tmp_path


_IMG = base64.b64encode(b"\xff\xd8\xff fake jpeg bytes").decode()
_LABELS = ['1/8" = 1\'-0"', '1/4" = 1\'-0"', "1:50", "1:500"]


def _body(**over):
    d = {"image_b64": _IMG, "media_type": "image/jpeg", "labels": _LABELS}
    d.update(over)
    return d


class _FakeMessages:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.reply)], usage=None)


def _wire_claude(monkeypatch, reply='1/8" = 1\'-0"'):
    """Pretend the key is configured and capture the one messages.create call."""
    fake = _FakeMessages(reply)
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(claude, "get_client", lambda: SimpleNamespace(messages=fake))
    return fake


# ── guards, in gate order ─────────────────────────────────────────────────────

@pytest.mark.anonymous
def test_auth_gate_applies(client, monkeypatch):
    c, _ = client
    assert c.post("/api/projects/p1/canvas/read-scale", json=_body()).status_code == 401


def test_unknown_project_and_unsafe_ids_404(client, monkeypatch):
    c, _ = client
    _wire_claude(monkeypatch)
    assert c.post("/api/projects/nope/canvas/read-scale", json=_body()).status_code == 404
    # path-shaped / non-slug ids never touch the filesystem — is_safe_id rejects
    assert c.post("/api/projects/evil..id/canvas/read-scale", json=_body()).status_code == 404


def test_503_when_claude_unconfigured(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(claude, "is_configured", lambda: False)
    assert c.post("/api/projects/p1/canvas/read-scale", json=_body()).status_code == 503


def test_409_when_scale_read_off(client, monkeypatch):
    c, tmp = client
    _wire_claude(monkeypatch)
    (tmp / "p1" / "project.json").write_text(json.dumps(
        {"id": "p1", "name": "Maple", "ai_settings": {"scale_read": False}}))
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body())
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["needs_enable"] is True
    assert d["feature"] == "scale_read"


def test_size_cap_413(client, monkeypatch):
    c, _ = client
    fake = _wire_claude(monkeypatch)
    monkeypatch.setattr(main, "_MAX_SCALE_IMG_BYTES", 200)
    big = _body(image_b64="A" * 500)
    assert c.post("/api/projects/p1/canvas/read-scale", json=big).status_code == 413
    assert fake.calls == []  # capped before any spend


def test_validation_400s(client, monkeypatch):
    c, _ = client
    fake = _wire_claude(monkeypatch)
    assert c.post("/api/projects/p1/canvas/read-scale",
                  content=b"not json", headers={"Content-Type": "application/json"}).status_code == 400
    assert c.post("/api/projects/p1/canvas/read-scale", json=[1, 2]).status_code == 400
    assert c.post("/api/projects/p1/canvas/read-scale", json=_body(image_b64="")).status_code == 400
    assert c.post("/api/projects/p1/canvas/read-scale", json=_body(image_b64=42)).status_code == 400
    assert c.post("/api/projects/p1/canvas/read-scale",
                  json=_body(media_type="image/gif")).status_code == 400
    assert c.post("/api/projects/p1/canvas/read-scale",
                  json=_body(image_b64="not!!valid@@base64")).status_code == 400
    assert c.post("/api/projects/p1/canvas/read-scale", json=_body(labels=[])).status_code == 400
    assert c.post("/api/projects/p1/canvas/read-scale",
                  json=_body(labels=[3, {"x": 1}, "  "])).status_code == 400
    assert fake.calls == []  # nothing invalid ever reaches the model


# ── happy path ────────────────────────────────────────────────────────────────

def test_happy_path_returns_label_only(client, monkeypatch):
    c, _ = client
    fake = _wire_claude(monkeypatch, reply=' 1/8" = 1\'-0" \n')
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body())
    assert r.status_code == 200
    assert r.json() == {"label": '1/8" = 1\'-0"'}   # trimmed; label ONLY — no upp, ever

    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["model"] == claude.MODEL_EXTRACT
    assert call["max_tokens"] == 100
    blocks = call["messages"][0]["content"]
    assert blocks[0]["type"] == "image"
    assert blocks[0]["source"] == {"type": "base64", "media_type": "image/jpeg", "data": _IMG}
    assert blocks[1]["type"] == "text"
    for lbl in _LABELS:
        assert lbl in blocks[1]["text"]
    assert "UNKNOWN" in blocks[1]["text"]


def test_data_url_prefix_stripped(client, monkeypatch):
    c, _ = client
    fake = _wire_claude(monkeypatch)
    r = c.post("/api/projects/p1/canvas/read-scale",
               json=_body(image_b64=f"data:image/jpeg;base64,{_IMG}"))
    assert r.status_code == 200
    assert fake.calls[0]["messages"][0]["content"][0]["source"]["data"] == _IMG


def test_unknown_reply_passes_through(client, monkeypatch):
    """UNKNOWN is a valid reply — the CLIENT decides it maps to nothing."""
    c, _ = client
    _wire_claude(monkeypatch, reply="UNKNOWN")
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body())
    assert r.status_code == 200
    assert r.json() == {"label": "UNKNOWN"}


def test_labels_clamped(client, monkeypatch):
    """The prompt bounds what a hostile client can inject: count and length."""
    c, _ = client
    fake = _wire_claude(monkeypatch)
    many = [f"label-{i:03d}" for i in range(100)] + ["X" * 500]
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body(labels=many))
    assert r.status_code == 200
    prompt = fake.calls[0]["messages"][0]["content"][1]["text"]
    assert "label-039" in prompt          # 40 kept…
    assert "label-040" not in prompt      # …not 41
    assert "X" * 41 not in prompt         # each clamped to 40 chars


def test_long_reply_capped(client, monkeypatch):
    c, _ = client
    _wire_claude(monkeypatch, reply="y" * 500)
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body())
    assert len(r.json()["label"]) == 80


# ── ai_settings round-trip for the new toggle ────────────────────────────────

def test_ai_settings_roundtrip_scale_read(client):
    c, _ = client
    # default ON (cheap, click-initiated — like rfi/risk)
    assert c.get("/api/projects/p1/ai-settings").json()["scale_read"] is True
    # toggle off persists, leaves the other toggles alone
    r = c.post("/api/projects/p1/ai-settings", json={"scale_read": False})
    assert r.status_code == 200
    got = c.get("/api/projects/p1/ai-settings").json()
    assert got["scale_read"] is False
    assert got["rfi"] is True and got["risk"] is True and got["parser"] is False
    # and back on
    c.post("/api/projects/p1/ai-settings", json={"scale_read": True})
    assert c.get("/api/projects/p1/ai-settings").json()["scale_read"] is True


# ── a failed read is "couldn't read the scale", never a 500 ───────────────────

class _Boom:
    def __init__(self, exc):
        self.exc = exc
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        raise self.exc


@pytest.mark.parametrize("exc", [RuntimeError("model service down"), TimeoutError("read timed out"),
                                 PermissionError(13, "file in use")])
def test_failed_read_answers_unknown(client, monkeypatch, exc):
    c, _ = client
    boom = _Boom(exc)
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(claude, "get_client", lambda: SimpleNamespace(messages=boom))
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body())
    assert r.status_code == 200
    assert r.json() == {"label": "UNKNOWN"}
    assert boom.calls == 1


def test_client_that_cannot_start_answers_unknown(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(claude, "is_configured", lambda: True)

    def no_client():
        raise RuntimeError("no client")
    monkeypatch.setattr(claude, "get_client", no_client)
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body())
    assert r.status_code == 200
    assert r.json() == {"label": "UNKNOWN"}


@pytest.mark.parametrize("content", [None, [], [SimpleNamespace(type="text", text=None)],
                                     [SimpleNamespace(type="tool_use")]])
def test_page_with_no_readable_scale_answers_unknown(client, monkeypatch, content):
    """An empty, refused or odd reply (a title block with nothing to read) is UNKNOWN, not a crash."""
    c, _ = client
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(claude, "get_client", lambda: SimpleNamespace(messages=SimpleNamespace(
        create=lambda **kw: SimpleNamespace(content=content, usage=None))))
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body())
    assert r.status_code == 200
    assert r.json() == {"label": "UNKNOWN"}


def test_locked_paid_feature_still_402(client, monkeypatch):
    """A locked feature is said plainly (402), never turned into a quiet UNKNOWN."""
    import kentucky_ai
    c, _ = client
    monkeypatch.setattr(claude, "is_configured", lambda: True)

    def locked():
        raise kentucky_ai.PaidFeatureLocked("hosted_models")
    monkeypatch.setattr(claude, "get_client", locked)
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body())
    assert r.status_code == 402


@pytest.mark.parametrize("status", [401, 402, 403])
def test_platform_refusal_surfaces_as_402(client, monkeypatch, status):
    """The platform refusing the model call (a real provider failure, 401/402/403) is a locked feature, not UNKNOWN."""
    from agent_runtime.cerebras_provider import ProviderFailure
    c, _ = client
    boom = _Boom(ProviderFailure("refused", status_code=status))
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(claude, "get_client", lambda: SimpleNamespace(messages=boom))
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body())
    assert r.status_code == 402
    assert r.json()["detail"]["code"] == "paid_feature_locked"
    assert boom.calls == 1


def test_provider_server_error_still_unknown(client, monkeypatch):
    from agent_runtime.cerebras_provider import ProviderFailure
    c, _ = client
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(claude, "get_client", lambda: SimpleNamespace(messages=_Boom(ProviderFailure("down", status_code=503))))
    r = c.post("/api/projects/p1/canvas/read-scale", json=_body())
    assert r.status_code == 200
    assert r.json() == {"label": "UNKNOWN"}
