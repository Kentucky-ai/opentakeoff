"""The control-plane gateway admits a few agent calls per company at once and refuses the rest with 429 before the
workspace sees them (live 2026-11-01, Kamai sheet 01: 22 of 25 Decisions "not saved"). Nothing ran, so the same request
goes again after its Retry-After instead of reaching the model as a failed write."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agent_tools as T
from agent_runtime.transport import backend_transport


class _Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code = status
        self._body = body or {}
        self.headers = headers or {}
        self.text = str(self._body)

    def json(self):
        return self._body


def _factory(script, calls):
    class Client:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def request(self, method, url, **kw):
            calls.append((method, url))
            return script.pop(0)

    return Client


def test_a_gateway_429_is_sent_again_after_retry_after(monkeypatch):
    waits = []
    monkeypatch.setattr(T.time, "sleep", lambda s: waits.append(s))
    calls = []
    script = [_Resp(429, {"detail": "too_many_requests"}, {"Retry-After": "5"}), _Resp(429, {"detail": "too_many_requests"}),
              _Resp(200, {"ok": True, "id": "q1"})]
    with backend_transport(_factory(script, calls)):
        resp = T._loopback("raise_decision", "POST", "/api/projects/p1/questions", "http://backend", "tok", body={"title": "x"})
    assert resp.status_code == 200 and resp.json()["id"] == "q1"
    assert len(calls) == 3 and waits == [5.0, 2.0]          # Retry-After honoured, 2 s when the header is missing


def test_a_429_that_keeps_coming_is_still_reported_after_the_last_retry(monkeypatch):
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    calls = []
    script = [_Resp(429, {"detail": "too_many_requests"}) for _ in range(T.ADMISSION_RETRIES + 1)]
    with backend_transport(_factory(script, calls)):
        try:
            T._loopback("raise_decision", "POST", "/api/projects/p1/questions", "http://backend", "tok", body={"title": "x"})
        except T.ToolError as e:
            assert "429" in str(e) or "too_many_requests" in str(e)
        else:
            raise AssertionError("a refused write must reach the model as an error")
    assert len(calls) == T.ADMISSION_RETRIES + 1
