"""Read-only pipe protocol shared by the web app and isolated geometry workers."""
import json
import os
from pathlib import Path
import time

from fastapi import HTTPException

ENGINE_CLI=Path(__file__).resolve().parent.parent/'mcp'/'scripts'/'engine_cli.mjs'


def node_bin():
    import shutil
    import platform_compat
    return platform_compat.node_bin()   # OTP_NODE, PATH, Homebrew


def converse(node: str, mode: str, job: dict, fetch_cb, timeout_s: float = 60.0,
                         sam_cb=None, ink_cb=None, partial_cb=None, *, engine_cli=None) -> dict:
    """Drive one conversational engine_cli run: write the job line, answer
    {"fetch": {crop, drop}} requests via fetch_cb (and {"fetch_sam": ...} via
    sam_cb when the mode has a mask tier), return the {"done": ...} payload.
    Kills the process on timeout — a hung engine must surface as a clean 502,
    never a wedged request thread."""
    import subprocess
    import threading
    # --experimental-strip-types: the net engine imports TypeScript modules
    # (lib/wallnetwork.ts, lib/polyarr.ts); Node ≥23.6 strips types by default
    # and accepts the flag as a no-op, Node 22.6–23.5 needs it stated
    proc = subprocess.Popen([node, "--experimental-strip-types", str(engine_cli or ENGINE_CLI), mode],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, bufsize=1)
    box: dict = {}

    def _drive():
        try:
            proc.stdin.write(json.dumps(job) + "\n")
            proc.stdin.flush()
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                msg = json.loads(line)
                if "fetch" in msg:
                    req = msg["fetch"]
                    # a multi-sheet mode (symbol-sweep) names the sheet per window
                    vec = (fetch_cb(req.get("crop"), req.get("drop"), req["sheet"]) if req.get("sheet")
                           else fetch_cb(req.get("crop"), req.get("drop")))
                    proc.stdin.write(json.dumps(vec) + "\n")
                    proc.stdin.flush()
                elif "fetch_sam" in msg:
                    ans = (sam_cb(msg["fetch_sam"]) if sam_cb
                           else {"error": "sam engine not configured"})
                    proc.stdin.write(json.dumps(ans) + "\n")
                    proc.stdin.flush()
                elif "fetch_ink" in msg:
                    ans = ink_cb() if ink_cb else {"error": "net engine not configured"}
                    proc.stdin.write(json.dumps(ans) + "\n")
                    proc.stdin.flush()
                elif "done" in msg:
                    box["done"] = msg["done"]
                    return
                elif "partial" in msg and partial_cb:
                    partial_cb(msg['partial'])
        except Exception as e:  # noqa: BLE001 — surfaced as a 502 below
            box["error"] = f"{type(e).__name__}: {e}"

    # Drain stderr concurrently: a noisy engine can fill its pipe before exiting
    # even after the complete done line was read. Retain only a bounded diagnostic.
    diagnostic = []
    def drain_stderr():
        retained = 0
        for chunk in iter(lambda: proc.stderr.read(1024), ""):
            if retained < 2400:
                part = chunk[:2400 - retained]
                diagnostic.append(part)
                retained += len(part)

    deadline = time.monotonic() + timeout_s
    stderr_thread = threading.Thread(target=drain_stderr, daemon=True)
    stderr_thread.start()
    t = threading.Thread(target=_drive, daemon=True)
    t.start()
    try:
        t.join(max(0, deadline - time.monotonic()))
        if t.is_alive():
            raise HTTPException(status_code=502, detail=f"trace engine timed out ({timeout_s:.0f}s)")
        try:
            proc.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        if "done" not in box:
            stderr_thread.join(.2)
            lines = [line.strip() for line in "".join(diagnostic).splitlines() if line.strip()]
            fatal = next((line for line in lines if 'FATAL ERROR' in line), None)
            detail = box.get('error') or fatal or ('; '.join(lines[:3])[:400] if lines else 'engine returned no completed result')
            raise HTTPException(status_code=502, detail=f"trace engine: {detail}")
        try:
            proc.wait(timeout=max(.01, min(5, deadline - time.monotonic())))
        except subprocess.TimeoutExpired as error:
            raise HTTPException(status_code=502, detail="trace engine did not exit within its deadline") from error
        stderr_thread.join(.2)
        if proc.returncode:
            lines = "".join(diagnostic).splitlines()
            detail = lines[0][:300] if lines else "engine exited unsuccessfully"
            raise HTTPException(status_code=502, detail=f"trace engine: {detail}")
        return box["done"]
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        t.join(.2)
        stderr_thread.join(.2)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            try:
                pipe.close()
            except Exception:  # noqa: BLE001
                pass
