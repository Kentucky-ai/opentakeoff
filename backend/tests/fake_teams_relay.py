"""A local stand-in for the Kentucky AI Teams relay, speaking the protocol teams_sync.Link / teams_api speak.

WebSocket ``/v1/live?project=ID`` (Authorization: Bearer, X-KA-Member): welcome, hello{since}, ops (numbered per project, delivered to
everyone including the sender, de-duplicated by batch id), presence and signal (to the others, never stored), snapshot. HTTP on the same
port: ``GET /v1/projects``, ``POST /v1/blobs/{project}?name=``, ``GET /v1/blobs/{project}/{id}``.

Knobs for the sweep: ``tokens`` (valid bearer tokens), ``teams_paid``, ``seats`` (allowed members), ``kill()`` / ``start()`` to restart the
service on the same port (the log survives, like the real 30-day backlog), ``drop_connections()``.
Fictional data only; nothing here talks to the network beyond loopback.
"""
from __future__ import annotations

import hashlib
import json
import threading
import uuid
from http import HTTPStatus
from urllib.parse import parse_qs, urlparse

from websockets.sync.server import serve


class FakeRelay:
    def __init__(self, port: int = 0):
        self.port = port
        self.tokens: set[str] = set()
        self.teams_paid = True
        self.seats: set[str] | None = None        # None: no seat limit; else only these members may connect
        self.log: dict[str, list[dict]] = {}      # project -> numbered items
        self.seen: dict[str, dict[str, int]] = {}  # project -> batch id -> seq (de-dup)
        self.snapshots: dict[str, dict] = {}
        self.blobs: dict[str, dict[str, bytes]] = {}
        self.conns: dict[str, dict] = {}          # conn id -> {ws, project, member, name}
        self.lock = threading.RLock()
        self.server = None
        self.thread = None
        self.connects: list[dict] = []            # what each connection attempt looked like
        self.max_size_seen = 0
        self.backlog_floor = 0                    # edits numbered at or below this are gone (the real relay keeps 30 days): hello since < floor -> resync
        self.pongs = 0
        self.storage: dict | None = None          # what GET /v1/projects reports under "storage" (state, used_bytes, quota_bytes, deletes_at)
        self.hello_delay = 0.0                    # seconds the relay takes to answer a hello: live edits can overtake the catch-up
        self.hellos: list[dict] = []              # each hello as read: the catch-up is the log at that moment

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}"

    # ---- lifecycle
    def start(self):
        self.server = serve(self._handler, "127.0.0.1", self.port, process_request=self._http, max_size=2 ** 26)
        self.port = self.server.socket.getsockname()[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def kill(self):
        """The relay process dies: every connection drops; the numbered log survives."""
        srv, self.server = self.server, None
        if srv:
            self.drop_connections()
            srv.shutdown()
            srv.socket.close()

    def drop_connections(self, member: str | None = None):
        """Close every connection, or only ``member``'s."""
        with self.lock:
            conns = [c for c in self.conns.values() if member is None or c.get("member") == member]
        for c in conns:
            try:
                c["ws"].close()
            except Exception:  # noqa: BLE001
                pass

    # ---- auth
    def _auth(self, headers):
        auth = headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        member = (headers.get("X-KA-Member") or "").lower()
        if token not in self.tokens:
            return "unauthorized", member
        if not self.teams_paid or (self.storage or {}).get("state") == "read_only":   # read-only: no live editing
            return "teams_required", member
        if self.seats is not None and member not in self.seats:
            return "seats_full", member
        return None, member

    # ---- HTTP (projects, blobs)
    def _http(self, conn, request):
        path = urlparse(request.path)
        if path.path == "/v1/live":
            return None   # websocket upgrade
        err, member = self._auth(request.headers)

        def reply(status, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            return conn.respond(status, data.decode("latin-1")) if False else _resp(status, data, ctype)

        def _resp(status, data, ctype):
            from websockets.http11 import Response
            from websockets.datastructures import Headers
            return Response(status.value, status.phrase, Headers([("Content-Type", ctype), ("Content-Length", str(len(data)))]), data)

        if err:
            code = HTTPStatus.PAYMENT_REQUIRED if err == "teams_required" else HTTPStatus.UNAUTHORIZED
            return reply(code, {"error": {"code": err, "message": err}})
        if path.path == "/v1/projects" and request.headers.get("Upgrade") is None:
            out = [{"project": p, "name": s.get("name"), "snapshot": s["blob"], "snapshot_seq": s["seq"]}
                   for p, s in self.snapshots.items()]
            return reply(HTTPStatus.OK, {"projects": out})
        parts = path.path.strip("/").split("/")
        if parts[:2] == ["v1", "blobs"] and len(parts) >= 3:
            project = parts[2]
            body = getattr(request, "body", None)
            if len(parts) == 4:
                data = self.blobs.get(project, {}).get(parts[3])
                if data is None:
                    return reply(HTTPStatus.NOT_FOUND, {"error": {"message": "no such blob"}})
                return reply(HTTPStatus.OK, data, "application/octet-stream")
        return reply(HTTPStatus.NOT_FOUND, {"error": {"message": "not found"}})

    # ---- websocket
    def _send(self, ws, msg):
        try:
            ws.send(json.dumps(msg))
        except Exception:  # noqa: BLE001
            pass

    def _handler(self, ws):
        q = parse_qs(urlparse(ws.request.path).query)
        project = (q.get("project") or [""])[0]
        err, member = self._auth(ws.request.headers)
        name = ws.request.headers.get("X-KA-Member-Name") or member
        self.connects.append({"project": project, "member": member, "token": ws.request.headers.get("Authorization", "")[7:], "err": err})
        if err:
            self._send(ws, {"t": "error", "code": err, "message": f"relay refused: {err}"})
            ws.close()
            return
        cid = uuid.uuid4().hex[:8]
        with self.lock:
            here = [{"conn": k, "email": c["member"], "name": c["name"]} for k, c in self.conns.items() if c["project"] == project]
            self.conns[cid] = {"ws": ws, "project": project, "member": member, "name": name}
            others = [c["ws"] for k, c in self.conns.items() if c["project"] == project and k != cid]
        self._send(ws, {"t": "welcome", "conn": cid, "here": here})
        for o in others:
            self._send(o, {"t": "joined", "conn": cid, "email": member, "name": name})
        try:
            for raw in ws:
                self.max_size_seen = max(self.max_size_seen, len(raw))
                if len(raw) > 256 * 1024:   # the real relay: MAX_MSG characters of JSON text, then {"t":"error","code":"too_large"} and carry on
                    self._send(ws, {"t": "error", "code": "too_large", "message": "messages are limited to 262144 bytes"})
                    continue
                m = json.loads(raw)
                t = m.get("t")
                if t == "ping":
                    self._send(ws, {"t": "pong"})
                elif t == "pong":
                    self.pongs += 1
                elif t == "hello" and int(m.get("since") or 0) < self.backlog_floor:
                    self._send(ws, {"t": "resync"})   # too far behind to replay: start again from the team's latest snapshot
                elif t == "hello":
                    with self.lock:
                        items = [i for i in self.log.get(project, []) if i["seq"] > int(m.get("since") or 0)]
                        self.hellos.append({"member": member, "since": int(m.get("since") or 0), "upto": len(self.log.get(project, []))})
                    if self.hello_delay:   # the catch-up is cut now and arrives late; live edits in between reach the client first
                        import time
                        time.sleep(self.hello_delay)
                    for at in range(0, len(items), 200):
                        self._send(ws, {"t": "ops", "items": items[at:at + 200]})
                    self._send(ws, {"t": "synced"})
                elif t == "ops":
                    with self.lock:
                        log = self.log.setdefault(project, [])
                        # like the real relay: no de-duplication by batch id (a resend is numbered again)
                        item = {"seq": len(log) + 1, "id": m["id"], "by": member, "ops": m["ops"]}
                        log.append(item)
                        targets = [c["ws"] for c in self.conns.values() if c["project"] == project]
                    for w in targets:
                        self._send(w, {"t": "ops", "items": [item]})
                elif t in ("presence", "signal"):
                    with self.lock:
                        targets = [c["ws"] for k, c in self.conns.items() if c["project"] == project and k != cid]
                    out = {"t": t, "conn": cid, "email": member, "name": name, ("state" if t == "presence" else "data"): m.get("state" if t == "presence" else "data")}
                    for w in targets:
                        self._send(w, out)
                elif t == "snapshot":
                    self.snapshots[project] = {"blob": m["blob"], "seq": m.get("seq", 1), "name": m.get("name")}
        except Exception:  # noqa: BLE001
            pass
        finally:
            with self.lock:
                self.conns.pop(cid, None)
                targets = [c["ws"] for c in self.conns.values() if c["project"] == project]
            for w in targets:
                self._send(w, {"t": "left", "conn": cid})

    # ---- helpers for tests
    def add_blob(self, project: str, data: bytes) -> dict:
        bid = uuid.uuid4().hex
        self.blobs.setdefault(project, {})[bid] = data
        return {"id": bid, "sha256": hashlib.sha256(data).hexdigest()}
