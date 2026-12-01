"""Three Teams estimators on one machine: three app servers (three workspaces), the fake Kentucky AI platform signed in as an owner,
an admin and a member, and the fake Teams relay in front of one port.

    python e2e/teams-stack.py /tmp/teams-stack      # prints STACK={...} (urls) then serves until killed

A control server (STACK.ctl) lets a browser script do what a bad network does: ``/drop?member=EMAIL`` closes that person's
relay connection, ``/expire`` expires every access token (the relay and the platform then answer "unauthorized" until the app
refreshes), ``/seats?members=a,b`` (empty = no limit), ``/offline?member=EMAIL`` / ``/online?member=EMAIL`` (that person's network goes away and comes back). Fictional data only; loopback only. The relay's HTTP half (blob POST) is a thin
front here because the websockets server cannot read request bodies: it forwards /v1/live to the relay untouched."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend" / "tests"))
sys.path.insert(0, str(ROOT / "backend"))
import fake_ka_platform as ka  # noqa: E402
from fake_teams_relay import FakeRelay  # noqa: E402

PEOPLE = [("olive", "owner"), ("avery", "admin"), ("pat", "member")]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main(work: Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    platforms = {}
    for who, role in PEOPLE:
        p, srv = ka.serve(free_port())
        base = ka.Platform().users["olive"]
        p.users[who] = {**base, "name": f"{who.title()} {role.title()}", "email": f"{who}@example.test", "role": role,
                        "can_add_paid": role == "owner"}
        p.allowlist.add(who)
        p.user_for_next_authorize = who
        p.portal_session_on = p.auto_click = True
        p.extensions["teams"] = {"seats": 3, "seats_used": 3}
        platforms[who] = p

    def token_ok(token: str) -> bool:
        return any(p.bearer_user(f"Bearer {token}")[0] == 200 for p in platforms.values())

    class PlatformRelay(FakeRelay):
        def _auth(self, headers):
            auth = headers.get("Authorization", "")
            if not token_ok(auth[7:] if auth.startswith("Bearer ") else ""):
                return "unauthorized", (headers.get("X-KA-Member") or "").lower()
            self.tokens.add(auth[7:])
            return super()._auth(headers)

    relay = PlatformRelay(free_port()).start()
    offline: set[str] = set()   # members whose network is down: the front refuses them (a closed socket, or 503)

    class Front(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _json(self, status, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlparse(self.path)
            if (self.headers.get("X-KA-Member") or "").lower() in offline:
                self.close_connection = True
                return
            if path.path == "/v1/live":   # a websocket: tunnel the raw bytes to the relay
                up = socket.create_connection(("127.0.0.1", relay.port))
                head = f"GET {self.path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in self.headers.items()) + "\r\n"
                up.sendall(head.encode())
                self.connection.settimeout(None)

                def pump(a, b):
                    try:
                        while (d := a.recv(65536)):
                            b.sendall(d)
                    except OSError:
                        pass
                    finally:
                        for s in (a, b):
                            try:
                                s.shutdown(socket.SHUT_RDWR)
                            except OSError:
                                pass
                t = threading.Thread(target=pump, args=(up, self.connection), daemon=True)
                t.start()
                pump(self.connection, up)
                self.close_connection = True
                return
            self._http(None)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            self._http(self.rfile.read(n) if n else b"")

        def _http(self, body):
            path = urlparse(self.path)
            if (self.headers.get("X-KA-Member") or "").lower() in offline:
                self.close_connection = True
                return
            err, member = relay._auth(self.headers)
            if err:
                return self._json(402 if err == "teams_required" else 401, {"error": {"code": err, "message": err}})
            parts = path.path.strip("/").split("/")
            if self.command == "POST" and parts[:2] == ["v1", "blobs"] and len(parts) == 3:
                return self._json(200, relay.add_blob(parts[2], body))
            if self.command == "GET" and parts[:2] == ["v1", "blobs"] and len(parts) == 4:
                data = relay.blobs.get(parts[2], {}).get(parts[3])
                return self._json(200, data, "application/octet-stream") if data is not None else self._json(404, {"error": {"message": "no such blob"}})
            if self.command == "GET" and path.path == "/v1/projects":
                out = [{"project": p, "name": s.get("name"), "snapshot": s["blob"], "snapshot_seq": s["seq"]} for p, s in relay.snapshots.items()]
                return self._json(200, {"projects": out})
            self._json(404, {"error": {"message": "not found"}})

    front = ThreadingHTTPServer(("127.0.0.1", free_port()), Front)
    front.daemon_threads = True
    threading.Thread(target=front.serve_forever, daemon=True).start()

    class Ctl(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/drop":
                relay.drop_connections(q.get("member") or None)
            elif u.path == "/expire":
                for p in platforms.values():
                    p.expire_access()
                relay.drop_connections()
            elif u.path == "/seats":
                relay.seats = {m for m in q.get("members", "").split(",") if m} or None
                relay.drop_connections()
            elif u.path == "/offline":
                offline.add(q["member"])
                relay.drop_connections(q["member"])
            elif u.path == "/online":
                offline.discard(q["member"])
            elif u.path == "/state":
                pass
            elif u.path == "/connects":   # the relay's view of the last connection attempts (no tokens)
                body = json.dumps([{"member": c["member"], "err": c["err"], "token_ok": token_ok(c["token"])} for c in relay.connects[-int(q.get("n") or 8):]]).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            elif u.path == "/log":   # the last n numbered batches, to see what a loop of saves is sending
                n = int(q.get("n") or 5)
                out = [item for items in relay.log.values() for item in items[-n:]]
                body = json.dumps(out)[:200000].encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            body = json.dumps({"log": {k: len(v) for k, v in relay.log.items()}, "conns": len(relay.conns),
                               "connects": len(relay.connects)}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    ctl = ThreadingHTTPServer(("127.0.0.1", free_port()), Ctl)
    threading.Thread(target=ctl.serve_forever, daemon=True).start()

    stack = {"work": str(work), "relay": f"ws://127.0.0.1:{front.server_address[1]}", "ctl": f"http://127.0.0.1:{ctl.server_address[1]}", "apps": {}}
    procs = []
    for who, role in PEOPLE:
        port = free_port()
        ws = work / who
        ws.mkdir(exist_ok=True)
        env = {**os.environ, "OTP_LOCAL": "1", "OTP_REQUIRE_SIGN_IN": "0", "SPLINE_WORKSPACE": str(ws), "SPLINE_SESSION_SECRET": "s" * 40, "OTP_SECRET_KEY": "k" * 40,
               "KENTUCKY_AI_URL": platforms[who].base, "KENTUCKY_TEAMS_RELAY": stack["relay"],
               "OTP_TEST_INDEXER_STANDIN": str(ROOT / "backend" / "tests" / "served_answers.py"), "OTP_STANDIN_MODE": "live"}
        procs.append(subprocess.Popen([sys.executable, str(ROOT / "backend" / "local_server.py"), "--port", str(port)], env=env,
                                      cwd=ROOT / "backend", stdout=open(work / f"{who}.log", "w"), stderr=subprocess.STDOUT))
        stack["apps"][who] = {"url": f"http://127.0.0.1:{port}", "email": f"{who}@example.test", "platform": platforms[who].base}
    print("STACK=" + json.dumps(stack), flush=True)
    try:
        while True:
            time.sleep(3600)
    finally:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/teams-stack"))
