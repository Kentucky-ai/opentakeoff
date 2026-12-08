"""app_modules_proxy.py: a platform module's API routes are relayed, unread, to the platform's /api/ka/app/<module>/<route>/ with the
Kentucky AI sign-in; only the routes on its list; JSON and files pass through, anything else does not; signed out and offline answer
with a code. app_context.py: the workspace facts a module reads. main.py registers the relay only when no build compiled the guide in."""
import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app_modules_proxy
import kentucky_ai

BASE = "https://platform.example.test/api/ka"


@pytest.fixture
def relay(monkeypatch):
    """An app with the guide relay; the platform answers from ``state["answer"]`` and records each request."""
    monkeypatch.setenv("KENTUCKY_AI_API_BASE", BASE)
    monkeypatch.setattr(kentucky_ai, "access_token", lambda: "tok")
    state = {"sent": [], "answer": httpx.Response(200, json={"ok": True})}

    def request(method, url, json=None, content=None, headers=None, timeout=None, **kw):
        state["sent"].append({"method": method, "url": url, "content": content, "headers": headers})
        if isinstance(state["answer"], Exception):
            raise state["answer"]
        return state["answer"]

    monkeypatch.setattr(httpx, "request", request)
    app = FastAPI()
    app.include_router(app_modules_proxy.router_for("guide"))
    state["client"] = TestClient(app)
    return state


def test_a_get_is_relayed_with_its_query_and_the_answer_comes_back(relay):
    relay["answer"] = httpx.Response(200, json={"flow": {"version": "9"}, "strings": {}})
    r = relay["client"].get("/api/guide/flow?lang=es")
    assert r.status_code == 200 and r.json() == {"flow": {"version": "9"}, "strings": {}} and r.headers["cache-control"] == "no-store"
    sent = relay["sent"][0]
    assert sent["method"] == "GET" and sent["url"] == f"{BASE}/app/guide/flow/?lang=es" and sent["headers"]["Authorization"] == "Bearer tok"


def test_a_post_body_is_relayed_unread(relay):
    body = {"events": [{"event": "started", "lang": "en"}]}
    relay["answer"] = httpx.Response(200, json={"kept": 1})
    r = relay["client"].post("/api/guide/events", json=body)
    assert r.json() == {"kept": 1}
    assert relay["sent"][0]["url"] == f"{BASE}/app/guide/events/" and json.loads(relay["sent"][0]["content"]) == body


def test_the_platforms_refusal_is_passed_through(relay):
    relay["answer"] = httpx.Response(429, json={"error": {"code": "budget", "message": "No more questions."}})
    r = relay["client"].post("/api/guide/turn", json={"kind": "ask", "question": "How?"})
    assert r.status_code == 429 and r.json() == {"detail": {"code": "budget", "message": "No more questions."}}


def test_a_file_passes_through(relay):
    relay["answer"] = httpx.Response(200, content=b"%PDF-1.7 fake", headers={"content-type": "application/pdf",
                                                                             "content-disposition": 'attachment; filename="Practice.pdf"'})
    r = relay["client"].get("/api/guide/practice-set")
    assert r.status_code == 200 and r.content == b"%PDF-1.7 fake" and r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'attachment; filename="Practice.pdf"'


def test_html_or_script_never_passes(relay):
    relay["answer"] = httpx.Response(200, content=b"<script>alert(1)</script>", headers={"content-type": "text/html"})
    assert relay["client"].get("/api/guide/state").status_code == 502


@pytest.mark.parametrize("method,path", [("GET", "/api/guide/turn"), ("POST", "/api/guide/flow"), ("GET", "/api/guide/admin"),
                                         ("GET", "/api/guide/..%2F..%2Fapp%2Fme"), ("POST", "/api/guide/state")])
def test_only_the_listed_routes(relay, method, path):
    r = relay["client"].request(method, path, json={} if method == "POST" else None)
    assert r.status_code in (404, 405) and relay["sent"] == []


def test_a_strange_query_is_refused(relay):
    assert relay["client"].get("/api/guide/flow?lang=" + "x" * 300).status_code == 400 and relay["sent"] == []


def test_signed_out_and_offline(relay, monkeypatch):
    relay["answer"] = httpx.ConnectError("down")
    r = relay["client"].get("/api/guide/flow")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "offline"
    monkeypatch.setattr(kentucky_ai, "access_token", lambda: "")
    r = relay["client"].get("/api/guide/flow")
    assert r.status_code == 401 and r.json()["detail"]["code"] == "signed_out"


def test_free_and_open_whatever_the_marketplace(relay, monkeypatch):
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    assert relay["client"].get("/api/guide/state").status_code == 200


@pytest.mark.anonymous
def test_the_relay_needs_the_apps_own_sign_in(relay):
    app = FastAPI()
    app.include_router(app_modules_proxy.router_for("guide"))
    assert TestClient(app).get("/api/guide/flow").status_code == 401 and relay["sent"] == []


def test_main_relays_the_guide_only_without_a_compiled_in_one():
    """With setup_guide importable (a private build) its own router answers /api/guide/*; without it, the relay."""
    code = ("import sys; {block}import main\n"
            "def flat(routes):\n"
            "    for r in routes:\n"
            "        inner = getattr(r, 'original_router', None)\n"
            "        yield from (flat(inner.routes) if inner is not None else [r])\n"
            "print(sorted({{getattr(r.endpoint, '__module__', '') for r in flat(main.app.routes) if getattr(r, 'path', '').startswith('/api/guide/')}}))")
    backend = Path(__file__).resolve().parents[1]
    def run(block):
        out = subprocess.run([sys.executable, "-c", code.format(block=block)], cwd=backend, capture_output=True, text=True, timeout=300)
        assert out.returncode == 0, out.stderr[-2000:]
        return out.stdout.strip().splitlines()[-1]
    assert run("sys.modules['setup_guide'] = None; ") == "['app_modules_proxy']"
    if (backend / "setup_guide.py").exists():
        assert run("") == "['setup_guide']"


def test_app_context_lists_the_workspace_facts():
    import main
    body = TestClient(main.app).get("/api/app/context").json()
    for key in ("app", "admin", "user", "signed_in", "checklist", "progress", "trades", "trade_ids", "units", "company", "card_on_file",
                "free_pages", "page_price", "projects"):
        assert key in body
    assert body["admin"] is True and body["units"] in ("imperial", "metric") and isinstance(body["projects"], list)
