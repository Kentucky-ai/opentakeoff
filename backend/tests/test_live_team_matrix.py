"""The live channel obeys exactly the project-team gate: every seat x every storage mode, WebSocket and SSE.

The HTTP gate matrix (test_project_team_matrix) sweeps APIRoute paths; WebSocket routes bypass HTTP
middleware, so the socket's own authorization is swept here against the same expectations.
"""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main
from test_project_team_matrix import DENIED, SEATS, _expected, _identity, world  # noqa: F401  (fixture)
try:
    from test_collab_live import live_socket
except ImportError:   # the open-source build has no Team code: the socket is refused there, so a plain connect does
    def live_socket(client, url, **kwargs):
        return client.websocket_connect(url, **kwargs)
from test_db import database  # noqa: F401  (fixture used by `world`)

ORIGIN = {"Origin": "http://testserver"}


def _headers(who):
    identity = _identity(who)
    out = dict(identity.get("headers", {}))
    if identity.get("cookie"):
        out["Cookie"] = identity["cookie"]
    return out


def _can_open(client, pid, headers):
    try:
        with live_socket(client, f"/api/projects/{pid}/live/ws?last_seq=0", headers=headers) as socket:
            socket.receive_json()      # first frame: ops or ping; the socket is really accepted
            return True, None
    except WebSocketDisconnect as error:
        return False, error.code


@pytest.mark.parametrize("who", SEATS)
def test_websocket_and_sse_follow_the_project_team_gate(world, who):
    mode, pid = world
    read, _ = _expected(mode, who)
    with TestClient(main.app) as client:
        client.cookies.clear()
        socket_headers = {**_headers(who), **({} if who in ("shared_agent", "service") else ORIGIN)}
        opened, code = _can_open(client, pid, socket_headers)
        sse = client.get(f"/api/projects/{pid}/live?last_seq=999999999", headers=_headers(who))   # a future cursor ends the stream with a resync
        if mode == "files":
            assert not opened and sse.status_code in (403, 404)     # live needs the database; files mode degrades, never leaks
        elif read == "pass":
            assert opened, (who, code)
            # the SSE stream is not an agent route (agent_runtime/agent_routes.py: no tool reads it), so the agent is refused there
            assert sse.status_code == (403 if who == "shared_agent" else 200), (who, sse.status_code)
        else:
            assert not opened and code == 4403, (who, code)
            assert sse.status_code == 403, (who, sse.status_code)


@pytest.mark.parametrize("who", ["manager", "estimator_member", "owner_seat", "viewer"])
def test_websocket_refuses_a_cross_site_or_missing_origin_even_with_a_valid_seat(world, who):
    mode, pid = world
    if mode == "files":
        pytest.skip("live updates need the database")
    with TestClient(main.app) as client:
        client.cookies.clear()
        for origin in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": "http://testserver:9999"}, {}):
            opened, code = _can_open(client, pid, {**_headers(who), **origin})
            assert not opened and code == 4403, (who, origin, code)


def test_anonymous_and_unknown_projects_never_open(world):
    mode, pid = world
    with TestClient(main.app) as client:
        client.cookies.clear()
        assert _can_open(client, pid, ORIGIN)[0] is False
        client.cookies.set("spline_session", "forged.token.value")
        assert _can_open(client, pid, ORIGIN)[0] is False
        for bad in ("missing-project", "..%2f..%2fetc"):
            assert _can_open(client, bad, {**_headers("manager"), **ORIGIN})[0] is False
