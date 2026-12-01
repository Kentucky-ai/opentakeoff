"""Per-sheet AI cost attribution (X-OTP-Sheet) on Kentucky AI's hosted models.

Nothing here reaches a service or a provider: the hosted client runs over an httpx MockTransport.
Fictional people (the test roster) and projects only.
"""
import chat_runtime
import json
import re
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

import agent_tools
import ai_context
import claude
import main
import store
import users

URL = "http://control.test"
SHEET_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{12}")


# ── the sheet id ─────────────────────────────────────────────────────────────
def test_sheet_ref_is_stable_short_and_carries_no_names():
    ref = ai_context.sheet_ref("maple-street-clinic-1a2b3c", "A1.01 Floor Plan.pdf#3")
    assert SHEET_RE.fullmatch(ref) and len(ref) == 21
    assert ref == ai_context.sheet_ref("maple-street-clinic-1a2b3c", "A1.01 Floor Plan.pdf#3")
    assert set(ref) <= set("0123456789abcdef-")          # hex only: no project or file name
    other_sheet = ai_context.sheet_ref("maple-street-clinic-1a2b3c", "A1.01 Floor Plan.pdf#4")
    other_project = ai_context.sheet_ref("oak-school-4d5e6f", "A1.01 Floor Plan.pdf#3")
    assert other_sheet != ref and other_sheet[:8] == ref[:8]          # same project prefix
    assert other_project[9:] != ref[9:] and other_project[:8] != ref[:8]
    assert ai_context.sheet_ref("", "A1.pdf") == "" and ai_context.sheet_ref("p1", "") == ""


def test_sheet_header_only_while_working_a_sheet():
    assert "X-OTP-Sheet" not in ai_context.headers()
    with ai_context.acting(sheet=ai_context.sheet_ref("p1", "A1.pdf")):
        assert SHEET_RE.fullmatch(ai_context.headers()["X-OTP-Sheet"])
    assert "X-OTP-Sheet" not in ai_context.headers()


def test_ledger_user_matches_the_control_plane_key():
    assert ai_context.ledger_user("Pat Manager") == "Pat Manager"
    assert ai_context.ledger_user("Zoë Ñúñez") == "Zo%C3%AB %C3%91%C3%BA%C3%B1ez"
    assert len(ai_context.ledger_user("Zoë " * 60)) == 120
    assert ai_context.ledger_user("") == "system"


@pytest.fixture
def gateway(monkeypatch):
    monkeypatch.setattr(claude, "hosted_enabled", lambda: True)
    monkeypatch.setattr(claude, "hosted_url", lambda: URL)
    monkeypatch.setattr(claude, "hosted_token", lambda: "fictional-account-token-for-tests-0000")
    claude._gateway_client.cache_clear()
    yield
    claude._gateway_client.cache_clear()


# ── where the sheet comes from ───────────────────────────────────────────────
def test_canvas_call_names_its_sheet_with_x_ot_sheet(tmp_path, monkeypatch):
    """The canvas scale read sends X-OT-Sheet (the URI-encoded sheet key); the model call
    made for it carries that sheet's opaque id."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    seen = []

    def create(**kwargs):
        seen.append(ai_context.headers().get("X-OTP-Sheet"))
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="1:50")], usage=None)
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(claude, "get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    body = {"image_b64": "/9j/AAAA", "media_type": "image/jpeg", "labels": ["1:50"]}
    c = TestClient(main.app)
    assert c.post("/api/projects/p1/canvas/read-scale", json=body,
                  headers={"X-OT-Sheet": "A%C3%A91.pdf%233"}).status_code == 200
    assert c.post("/api/projects/p1/canvas/read-scale", json=body).status_code == 200
    assert seen == [ai_context.sheet_ref("p1", "Aé1.pdf#3"), None]


def test_a_persons_allowance_refusal_is_explained():
    error = SimpleNamespace(status_code=402, body={"error": {
        "type": "user_ai_exhausted", "message": "You've used your AI allowance for this trial; ask your admin to raise it."}})
    code, message = chat_runtime.classify_error(error)
    assert code == "user_ai_exhausted" and message.endswith("for this trial; ask your admin to raise it.")
    bare = SimpleNamespace(status_code=402, body={"error": {"type": "user_ai_exhausted", "message": "Upgrade now"}})
    assert chat_runtime.classify_error(bare)[1] == "You've used your AI allowance for this month; ask your admin to raise it."
