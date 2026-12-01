"""The Assistant with NO project open (workspace mode), and the chat-side intake path.

Everything here runs the REAL routes: the tool loop's loopback requests are routed
into the FastAPI app (carrying only the turn token, no cookie), so the per-person
project gate, the upload route and the library routes answer exactly as they do for
a browser. Only the model is scripted. Pinned:
  * workspace mode offers only the workspace tools; create_project / open_project
    re-point the REST of the turn at the project (project-id threading) and report
    it so the panel follows;
  * an estimator can list and open only their own projects through the assistant;
  * PDFs attached to the turn become the project's documents through /upload
    (screenshots never do), and the read estimate comes back with them;
  * start_parse states the cost first and starts only on an explicit go;
  * the conversation that started a job moves into the project;
  * apply_estimate_template needs the person's yes; set_project_library persists.
"""
import base64
import json
import types

import pytest
from fastapi.testclient import TestClient

import agent_tools
import assistant_history as ah
import claude
import config
import main
import otp_users
import store
from conftest import TEST_ROSTER
from modules.estimator_guide import pipeline

SAM = "Sam Estimator"
PDF = b"%PDF-1.7\n" + b"%%EOF\n"


# ── a scripted model ─────────────────────────────────────────────────────────

def _blk(**kw):
    return types.SimpleNamespace(**kw)


def text(t):
    return _blk(type="text", text=t)


def use(name, args, id_="tu1"):
    return _blk(type="tool_use", name=name, input=args, id=id_)


class Script:
    """Each entry is the content list of one model reply; the last repeats."""
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []
        self.messages = self

    def create(self, **kw):
        # the loop mutates its message list in place — snapshot what THIS call saw
        self.calls.append({**kw, "messages": list(kw["messages"])})
        content = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return types.SimpleNamespace(content=content, usage=None, stop_reason=None)


class _Loop:
    """httpx.Client stand-in: every loopback request goes into the app, with NO cookie
    (only the turn-token header the executor adds)."""
    def __init__(self, **_kw):
        self.tc = TestClient(main.app)
        self.tc.cookies.clear()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def request(self, method, url, **kw):
        return self.tc.request(method, url, **kw)


def pdf_att(name="floor-plans.pdf", raw=PDF):
    return {"kind": "pdf", "media_type": "application/pdf", "data": base64.b64encode(raw).decode(), "name": name}


def tool_results(script, n):
    """The tool_result blocks fed back after model call ``n`` (0-based), decoded."""
    res = script.calls[n + 1]["messages"][-1]["content"]
    return [(r["is_error"] if "is_error" in r else False,
             r["content"] if isinstance(r["content"], str) else r["content"][-1]["text"]) for r in res]


# ── workspace mode ───────────────────────────────────────────────────────────


# ── plans dropped in the chat ────────────────────────────────────────────────


# ── reading the plans: the cost gate ─────────────────────────────────────────


# ── library ──────────────────────────────────────────────────────────────────


def test_apply_template_without_confirmed_makes_no_request(monkeypatch):
    import httpx
    monkeypatch.setattr(httpx, "Client", lambda **kw: pytest.fail("a network call was made"))
    with pytest.raises(agent_tools.ToolError, match="ask the person first"):
        agent_tools.run_tool("p1", "apply_estimate_template", {"template_id": "x"}, "http://127.0.0.1:1")


# ── the conversation follows the job ─────────────────────────────────────────


