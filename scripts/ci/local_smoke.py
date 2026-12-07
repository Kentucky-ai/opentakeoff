"""Smoke test: start Premium in local mode (OTP_LOCAL=1) and check it answers on loopback.

    python scripts/ci/local_smoke.py [--block-optional] [--timeout 180]

Starts ``backend/local_server.py --port 0`` with freshly generated secrets and a temporary workspace, waits for
the port it prints, then checks:
  * GET /api/health is 200,
  * GET /api/me is the local seat (no sign-in in local mode),
  * a foreign Host header is refused (403),
  * billing is off with full access, with no billing routes behind it.
``--block-optional`` makes psycopg unimportable in the server process, proving local mode
boots without them. Works on Windows, macOS and Linux. Exit status 0 on success.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"

BLOCKER = r'''
import importlib.abc, runpy, sys
class _Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] in ("psycopg", "psycopg_pool", "psycopg_binary"):
            raise ModuleNotFoundError(f"No module named {name!r} (blocked by local_smoke)", name=name)
sys.meta_path.insert(0, _Block())
sys.argv = [sys.argv[1], *sys.argv[2:]]
runpy.run_path(sys.argv[0], run_name="__main__")
'''


def request(port: int, path: str, host: str | None = None, cookie: str | None = None) -> tuple[int, bytes]:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}")
    if host:
        req.add_header("Host", host)
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def redeem(url: str) -> tuple[int, str]:
    """Open the printed one-use URL without following the redirect; return its browser cookie."""
    req = urllib.request.Request(url)
    try:
        response = urllib.request.build_opener(NoRedirect).open(req, timeout=30)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        if response.code != 303:
            return response.code, ""
        return response.code, response.headers.get("set-cookie", "").split(";", 1)[0]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--block-optional", action="store_true")
    parser.add_argument("--timeout", type=float, default=180.0)
    options = parser.parse_args()

    workspace = Path(tempfile.mkdtemp(prefix="otp-local-smoke-"))
    env = {key: value for key, value in os.environ.items()
           if key not in ("DATABASE_URL", "OTP_COLLAB_STORE", "OTP_ENV", "OTP_LOCAL_TOKEN",
                          "OTP_LOCAL_HANDOFF_KEY", "OTP_DESKTOP")}
    env.update(OTP_LOCAL="1", SPLINE_WORKSPACE=str(workspace), OPENTAKEOFF_HOME=str(workspace / "home"), PYTHONUNBUFFERED="1",
               SPLINE_SESSION_SECRET=secrets.token_hex(24), OTP_SECRET_KEY=secrets.token_hex(12),
               OTP_CACHE_DIR=str(workspace / "cache"))
    server = str(BACKEND / "local_server.py")
    command = ([sys.executable, "-c", BLOCKER, server, "--port", "0"] if options.block_optional
               else [sys.executable, server, "--port", "0"])
    process = subprocess.Popen(command, cwd=BACKEND, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    lines: list[str] = []
    port_box: list[int] = []
    url_box: list[str] = []   # the one-use address the server prints carries a signed handoff code

    def pump() -> None:
        for raw in process.stdout:
            line = raw.decode(errors="replace").rstrip()
            lines.append(line)
            print("  server|", line, flush=True)
            if line.startswith("OTP_LOCAL_PORT=") and not port_box:
                port_box.append(int(line.split("=", 1)[1]))
            if "/api/local/session?code=" in line and not url_box:
                url_box.append(line.strip())

    threading.Thread(target=pump, daemon=True).start()
    failures: list[str] = []
    try:
        deadline = time.monotonic() + options.timeout
        status = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                failures.append(f"server exited early with {process.returncode}")
                break
            if port_box:
                try:
                    status, body = request(port_box[0], "/api/health")
                    if status == 200:
                        break
                except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
                    pass
            time.sleep(0.5)
        else:
            failures.append(f"no healthy answer within {options.timeout:.0f}s")
        if not failures:
            port = port_box[0]
            print("health:", body.decode()[:300])
            status, _ = request(port, "/api/me")
            print("no token:", status)
            if status != 401:
                failures.append(f"/api/me without the local token answered {status}, expected 401")
            url = url_box[0] if url_box else None
            if not url:
                failures.append("the server did not print its one-use address")
            cookie = ""
            if url:
                status, cookie = redeem(url)
                if status != 303 or not cookie.startswith("otp_local="):
                    failures.append(f"browser handoff answered {status} without a seat cookie")
                status, _ = redeem(url)
                if status != 403:
                    failures.append(f"browser handoff replay answered {status}, expected 403")
            status, body = request(port, "/api/me", cookie=cookie)
            me = json.loads(body) if status == 200 else {}
            print("me:", status, me)
            if status != 200 or me.get("role") != "precon_manager":
                failures.append(f"/api/me answered {status} {body[:200]!r}")
            status, _ = request(port, "/api/me", host="attacker.example", cookie=cookie)
            print("foreign host:", status)
            if status != 403:
                failures.append(f"a foreign Host header was answered with {status}, expected 403")
            status, body = request(port, "/api/billing/status", cookie=cookie)
            billing = json.loads(body) if status == 200 else {}
            print("billing:", status, billing)
            if status != 200 or billing.get("access") is not True or billing.get("enabled") is not False:
                failures.append(f"/api/billing/status answered {status} {body[:200]!r}, expected full access, no billing")
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    if failures:
        print("LOCAL SMOKE FAILED:\n  " + "\n  ".join(failures))
        return 1
    print("local smoke: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
