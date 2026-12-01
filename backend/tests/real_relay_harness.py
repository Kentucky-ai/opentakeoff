"""Run the real Teams relay (Kentuck-AI-Train relay/relay.py) locally for tests, with a stub Kentucky AI platform in front of it.

Set TEAMS_RELAY_DIR to the folder holding relay.py (and `pip install -r relay/requirements.txt`). The relay is started with its own
uvicorn settings (--ws-max-size 300000, as its Dockerfile) and ENTITLEMENT_TTL shortened to one second so a seat or Teams change shows
within a connection's next message instead of after a minute (the only change to its behavior).

``RealRelay`` offers what the tests need: ``start()/kill()`` (the process; its SQLite file and blob folder survive), ``tokens`` and
``seats`` and ``teams_paid`` (what the stub platform answers), ``log`` (the stored edits), ``forget_before(seq)`` (the 30-day prune),
``upload_blob`` and ``snapshot``. Fictional data only."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WRAPPER = '''
import os, sys
sys.path.insert(0, os.environ["TEAMS_RELAY_DIR"])
import relay
if not os.environ.get("TEAMS_RELAY_REAL_TIMERS"):
    relay.ENTITLEMENT_TTL = 1
    if hasattr(relay, "RECHECK_S"):
        relay.RECHECK_S = 1      # the newer relay re-checks open connections on a timer: shortened so tests need not wait 30 s
import uvicorn
uvicorn.run(relay.app, host="127.0.0.1", port=int(os.environ["RELAY_PORT"]), ws_max_size=300000, log_level="warning")
'''


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class RealRelay:
    def __init__(self, relay_dir: str, workdir: Path | None = None):
        self.relay_dir = relay_dir
        self.dir = Path(workdir or tempfile.mkdtemp(prefix="teams-relay-"))
        self.port = free_port()
        self.tokens: set[str] = set()
        self.seats = 50
        self.teams_paid = True
        self.storage: dict | None = None     # the platform's "storage" on the teams row: {"state": "active"|"read_only", "used_bytes", "quota_bytes", "deletes_at"}
        self.asked: list[str] = []          # keys the platform stub was asked about, in order
        self.proc = None
        outer = self

        class Platform(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):  # noqa: N802
                key = (self.headers.get("Authorization") or "")[7:]
                outer.asked.append(key)
                ok = key in outer.tokens
                if not ok:
                    self.send_response(401)
                    self.end_headers()
                    return
                row = {"id": "teams", "kind": "extension", "seats": outer.seats, "company_id": "c1"}
                if outer.storage:
                    row["storage"] = outer.storage
                    if outer.storage.get("state") == "read_only":
                        row["seats"] = 0
                rows = [row] if outer.teams_paid else []
                body = json.dumps({"data": rows}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.platform = ThreadingHTTPServer(("127.0.0.1", 0), Platform)
        threading.Thread(target=self.platform.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}"

    def start(self):
        env = {**os.environ, "TEAMS_RELAY_DIR": self.relay_dir, "RELAY_PORT": str(self.port), "RELAY_DB": str(self.dir / "relay.sqlite3"),
               "RELAY_BLOB_DIR": str(self.dir / "blobs"), "KA_PLATFORM_API": f"http://127.0.0.1:{self.platform.server_address[1]}/api/ka"}
        self.proc = subprocess.Popen([sys.executable, "-c", WRAPPER], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        end = time.time() + 20
        while time.time() < end:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=1).read()
                return self
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
        raise RuntimeError("the relay did not start: " + (self.proc.stderr.read().decode()[-500:] if self.proc.poll() is not None else ""))

    def kill(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.proc and self.proc.stderr:
            self.proc.stderr.close()

    def drop_connections(self):
        """A dropped network: the process restarts on the same port with its data."""
        self.kill()
        self.start()

    # ---- what the relay stored
    def _db(self):
        import sqlite3
        return sqlite3.connect(str(self.dir / "relay.sqlite3"), timeout=10)

    @property
    def log(self) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        db = self._db()
        try:
            for project, seq, by, cid, body in db.execute("SELECT project, seq, by, client_id, body FROM ops ORDER BY project, seq"):
                out.setdefault(project, []).append({"seq": seq, "by": by, "id": cid, "ops": json.loads(body)})
        finally:
            db.close()
        return out

    def forget_before(self, seq: int) -> None:
        """The 30-day prune, on demand: edits numbered below ``seq`` are gone (the head's number is kept, as the relay does)."""
        db = self._db()
        try:
            db.execute("DELETE FROM ops WHERE seq < ?", (seq,))
            db.commit()
        finally:
            db.close()

    def head(self, project: str) -> dict:
        db = self._db()
        try:
            r = db.execute("SELECT seq, snapshot, snapshot_seq FROM heads WHERE project=?", (project,)).fetchone()
        finally:
            db.close()
        return {"seq": r[0], "snapshot": r[1], "snapshot_seq": r[2]} if r else {"seq": 0, "snapshot": None, "snapshot_seq": None}

    def http(self, method: str, path: str, key: str, member: str, body: bytes | None = None) -> bytes:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, method=method,
                                     headers={"Authorization": f"Bearer {key}", "X-KA-Member": member})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()

    def upload_blob(self, project: str, key: str, member: str, data: bytes) -> dict:
        return json.loads(self.http("POST", f"/v1/blobs/{project}?name=x", key, member, data))
