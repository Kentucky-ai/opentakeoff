"""desktop/python/otp_desktop_entry.py: the server the desktop shell starts must reach "startup complete" with its stdin
held open by a pipe nobody closes (the first Windows CI run stalled there), stop gracefully on the shell's request over
either channel, and write every thread's stack if its start-up ever stalls."""
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ENTRY = BACKEND.parent / "desktop" / "python" / "otp_desktop_entry.py"


def start(tmp_path, **extra_env):
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "OTP_COLLAB_STORE", "OTP_ENV", "OTP_DESKTOP_STOP_FILE")}
    env.update(OTP_LOCAL="1", SPLINE_WORKSPACE=str(tmp_path / "ws"), PYTHONUNBUFFERED="1", OTP_BACKEND_DIR=str(BACKEND),
               SPLINE_SESSION_SECRET=secrets.token_hex(24), OTP_SECRET_KEY=secrets.token_hex(12),
               OTP_CACHE_DIR=str(tmp_path / "cache"), **extra_env)
    proc = subprocess.Popen([sys.executable, "-u", str(ENTRY), "--port", "0"], cwd=BACKEND, env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    lines: "queue.Queue[str]" = queue.Queue()
    seen: list[str] = []

    def pump():
        for raw in proc.stdout:
            text = raw.decode(errors="replace").rstrip()
            seen.append(text)
            lines.put(text)

    threading.Thread(target=pump, daemon=True).start()
    return proc, lines, seen


def wait_for(lines, needle, timeout=120):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if needle in lines.get(timeout=0.5):
                return True
        except queue.Empty:
            pass
    return False


def finish(proc, timeout=30):
    try:
        return proc.wait(timeout=timeout)
    finally:
        if proc.poll() is None:
            proc.kill()


def test_starts_with_stdin_held_open_and_stops_on_the_stdin_request(tmp_path):
    proc, lines, seen = start(tmp_path)
    try:
        assert wait_for(lines, "Application startup complete"), "\n".join(seen)
        assert proc.poll() is None, "the open pipe alone must not stop the server"
        proc.stdin.write(b"stop\n")
        proc.stdin.flush()
        assert finish(proc) == 0
    finally:
        proc.kill()


def test_stop_file_channel_never_reads_stdin_and_stops_on_the_file(tmp_path):
    stop = tmp_path / "server.stop"
    proc, lines, seen = start(tmp_path, OTP_DESKTOP_STOP_FILE=str(stop))
    try:
        assert wait_for(lines, "Application startup complete"), "\n".join(seen)
        # A stdin that says "stop", then closes, means nothing on this channel (and nothing is blocked reading it).
        proc.stdin.write(b"stop\n")
        proc.stdin.close()
        time.sleep(2)
        assert proc.poll() is None, "stdin must not be what stops the server on the stop-file channel"
        stop.write_text("stop")
        assert finish(proc) == 0
    finally:
        proc.kill()


def test_a_stalled_start_dumps_every_threads_stack(tmp_path):
    proc, lines, seen = start(tmp_path, OTP_DESKTOP_HANG_DUMP_S="0.2")
    try:
        assert wait_for(lines, "has not finished starting"), "\n".join(seen)
        assert wait_for(lines, "Application startup complete"), "the dump does not stop the start\n" + "\n".join(seen)
        proc.stdin.write(b"stop\n")
        proc.stdin.flush()
        assert finish(proc) == 0
    finally:
        proc.kill()


def test_a_normal_start_writes_no_dump(tmp_path):
    proc, lines, seen = start(tmp_path, OTP_DESKTOP_HANG_DUMP_S="60")
    try:
        assert wait_for(lines, "Application startup complete"), "\n".join(seen)
        time.sleep(1)
        assert not any("has not finished starting" in line or "Thread 0x" in line for line in seen)
        proc.stdin.write(b"stop\n")
        proc.stdin.flush()
        finish(proc)
    finally:
        proc.kill()
