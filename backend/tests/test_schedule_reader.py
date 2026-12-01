"""Canvas schedule reader — the Import-from-schedule scan path.

POST /api/projects/{id}/canvas/parse-schedule: the per-project gate (409 when
the Schedule reader toggle is off — it defaults OFF), the size caps (400), the
happy path with a monkeypatched llm (rows validated/coerced strictly), and the
ai-settings round-trip for the new schedule_reader key. Vector sheets never
call this endpoint — their text layer parses client-side (scripts/
test_scheduleparse.mjs covers that half).
"""
import base64
import json

import pytest
from fastapi.testclient import TestClient

import claude
import config
import llm
import main
import store


class _Block:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _Resp:
    def __init__(self, text):
        self.content = [_Block(text)]


PNG_B64 = base64.b64encode(b"not-a-real-png-but-valid-base64" * 4).decode()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    # any un-arranged model call is a test bug (the gates must run first)
    monkeypatch.setattr(llm, "complete", _boom)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    return TestClient(main.app)


def _boom(*a, **k):  # pragma: no cover - fails loud if a gate leaks a model call
    raise AssertionError("llm.complete must not be reached")


def _enable(client):
    r = client.post("/api/projects/p1/ai-settings", json={"schedule_reader": True})
    assert r.status_code == 200


def _post(client, **over):
    body = {"image_b64": PNG_B64, "width": 800, "height": 600}
    body.update(over)
    return client.post("/api/projects/p1/canvas/parse-schedule", json=body)


# ── gates ─────────────────────────────────────────────────────────────────────
def test_409_when_reader_off(client):
    r = _post(client)
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["needs_enable"] is True
    assert detail["feature"] == "schedule_reader"


def test_404_unknown_project(client):
    r = client.post("/api/projects/nope/canvas/parse-schedule",
                    json={"image_b64": PNG_B64, "width": 10, "height": 10})
    assert r.status_code == 404


def test_503_when_claude_unconfigured(client, monkeypatch):
    monkeypatch.setattr(claude, "is_configured", lambda: False)
    assert _post(client).status_code == 503


# ── size caps (client clamps to 4096 / the server refuses anything bigger) ───
def test_oversize_dimensions_400(client):
    _enable(client)
    assert _post(client, width=4097).status_code == 400
    assert _post(client, height=9000).status_code == 400
    assert _post(client, width=0).status_code == 400


def test_oversize_payload_400(client):
    _enable(client)
    big = "A" * (11 * 1024 * 1024)  # ~8.25MB decoded — over the 8MB cap
    assert _post(client, image_b64=big).status_code == 400


def test_empty_and_invalid_image_400(client):
    _enable(client)
    assert _post(client, image_b64="").status_code == 400
    assert _post(client, image_b64="not!!valid@@base64").status_code == 400


# ── happy path: monkeypatched llm returns rows, strictly validated ────────────
def test_rows_returned_and_coerced(client, monkeypatch):
    _enable(client)
    calls = {}

    def fake_complete(task, **kwargs):
        calls["task"] = task
        calls["kwargs"] = kwargs
        return _Resp(json.dumps({"rows": [
            {"finish_tag": "cpt-1", "section": "flooring", "category": "floor",
             "description": " CARPET TILE ", "manufacturer": "SHAW",
             "style": "5T112", "spec_color": "1408 HIGH ROLLER", "size": "24X24"},
            {"finish_tag": "CPT-1", "category": "floor"},          # dup — first wins
            {"finish_tag": "", "category": "floor"},               # untagged — dropped
            {"finish_tag": "ACT-1", "category": "CEILING"},
            {"finish_tag": "X-1", "category": "granite",           # unknown → other
             "bogus_field": "must not pass through"},
        ]}))

    monkeypatch.setattr(llm, "complete", fake_complete)
    r = _post(client)
    assert r.status_code == 200
    rows = r.json()["rows"]
    assert [x["finish_tag"] for x in rows] == ["CPT-1", "ACT-1", "X-1"]
    cpt = rows[0]
    assert cpt["section"] == "FLOORING" and cpt["category"] == "floor"
    assert cpt["description"] == "CARPET TILE" and cpt["suggested"] is True
    act = rows[1]
    assert act["category"] == "ceiling" and act["suggested"] is False
    other = rows[2]
    assert other["category"] == "other" and "bogus_field" not in other
    # the call went through the routed seam with the image block + cost tag
    assert calls["task"] == llm.Task.EXTRACT
    assert calls["kwargs"]["log_kind"] == "schedule_read"
    assert calls["kwargs"]["thinking_off"] is True
    content = calls["kwargs"]["messages"][0]["content"]
    assert content[0]["type"] == "image"
    assert content[0]["source"]["data"] == PNG_B64


def test_fenced_reply_still_parses(client, monkeypatch):
    _enable(client)
    fenced = "```json\n" + json.dumps({"rows": [{"finish_tag": "RB-1", "category": "base"}]}) + "\n```"
    monkeypatch.setattr(llm, "complete", lambda task, **k: _Resp(fenced))
    rows = _post(client).json()["rows"]
    assert rows == [{"finish_tag": "RB-1", "section": "", "category": "base",
                     "description": "", "manufacturer": "", "style": "",
                     "spec_color": "", "size": "", "suggested": True}]


def test_garbage_reply_yields_empty_rows(client, monkeypatch):
    _enable(client)
    monkeypatch.setattr(llm, "complete", lambda task, **k: _Resp("I couldn't find a schedule, sorry!"))
    r = _post(client)
    assert r.status_code == 200
    assert r.json()["rows"] == []


# ── ai-settings round-trip for the new key ────────────────────────────────────
def test_ai_settings_roundtrip(client):
    s = client.get("/api/projects/p1/ai-settings").json()
    assert s["schedule_reader"] is False          # OFF by default — vision reads are opt-in
    s = client.post("/api/projects/p1/ai-settings", json={"schedule_reader": True}).json()
    assert s["schedule_reader"] is True
    assert s["parser"] is False and s["rfi"] is True and s["risk"] is True  # others untouched
    s = client.get("/api/projects/p1/ai-settings").json()
    assert s["schedule_reader"] is True           # persisted
    s = client.post("/api/projects/p1/ai-settings", json={"schedule_reader": False}).json()
    assert s["schedule_reader"] is False
