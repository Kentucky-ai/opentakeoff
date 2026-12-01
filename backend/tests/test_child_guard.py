"""Worker pools and sidecars die with the server that started them (child_guard.py). The desktop app leaked them: a restart
(SIGTERM to the server) left spawn workers behind under init, 68 of them after a few restarts, ~17 GB, and the OOM killer took
the app down. Linux/macOS only (Windows has the desktop shell's Job Object)."""
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

import child_guard

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX process model")
BACKEND = str(Path(__file__).resolve().parents[1])


def run_script(tmp_path, body, **env):
    script = tmp_path / "parent.py"
    script.write_text(f"import os, sys\nsys.path.insert(0, {BACKEND!r})\n" + textwrap.dedent(body))
    e = {**os.environ, "PYTHONUNBUFFERED": "1", "OTP_LOCAL": "1", **env}
    return subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=e)


def wait_for(predicate, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = predicate()
        if got:
            return got
        time.sleep(0.1)
    return None


def catches_sigterm(pid) -> bool:
    """The process has its own SIGTERM handler (Linux: SigCgt in /proc/<pid>/status). The server is up only then: a
    SIGTERM before uvicorn installs its handlers takes the default action and ends it at once, which on a loaded machine
    came within the old fixed 3 s wait. Elsewhere (no /proc) it reports True, and the fixed wait stays the only guard."""
    try:
        line = next(l for l in Path(f"/proc/{pid}/status").read_text().splitlines() if l.startswith("SigCgt:"))
    except (OSError, StopIteration):
        return True
    return bool(int(line.split()[1], 16) >> (signal.SIGTERM - 1) & 1)


def alive(pid):
    try:
        stat = open(f"/proc/{pid}/stat", "rb").read().decode("latin-1")
        return stat.rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


POOL_PARENT = """
    import page_workers
    if __name__ == "__main__":
        print("READY", flush=True)
        page_workers.run("time:sleep", [(120,)] * 3, 3)
"""


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL])
def test_pool_workers_exit_on_their_own_when_the_parent_dies(tmp_path, sig):
    parent = run_script(tmp_path, POOL_PARENT)
    try:
        workers = wait_for(lambda: (d := child_guard.descendants(parent.pid)) and len(d) >= 4 and d, 60)   # 3 workers + the tracker
        assert workers, "the pool did not start"
        parent.send_signal(sig)
        parent.wait(timeout=10)
        left = wait_for(lambda: not any(alive(p) for p in workers), 10)   # SIGKILL: within 10 s on their own
        assert left, [p for p in workers if alive(p)]
    finally:
        parent.kill()
        for pid in workers or []:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def test_a_sidecar_script_ends_with_its_parent(tmp_path):
    parent = run_script(tmp_path, f"""
        import subprocess, time
        code = "import sys, time; sys.path.insert(0, " + repr({BACKEND!r}) + "); import child_guard; child_guard.die_with_parent(0.2); open(" + repr({str(tmp_path / 'ready')!r}) + ", 'w').close(); time.sleep(120)"
        child = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)   # a reader sidecar: its own session
        print("CHILD", child.pid, flush=True)
        time.sleep(120)
    """)
    try:
        pid = int(parent.stdout.readline().decode().split()[1])
        assert wait_for(lambda: (tmp_path / "ready").exists(), 30), "the sidecar did not start"
        parent.kill()
        parent.wait(timeout=10)
        assert wait_for(lambda: not alive(pid), 10), "the sidecar outlived its parent"
    finally:
        parent.kill()


def test_the_server_takes_its_workers_and_sidecars_with_it_on_sigterm(tmp_path):
    """The real server path: local_server.main() under uvicorn, a pool running inside it and a sidecar of its own; SIGTERM the
    parent and nothing of it is left within 5 s (the restart case that leaked)."""
    parent = run_script(tmp_path, f"""
        import subprocess, threading, time
        os.environ.update(SPLINE_WORKSPACE={str(tmp_path / 'ws')!r}, SPLINE_SESSION_SECRET="s" * 40, OTP_SECRET_KEY="k" * 40, OTP_CACHE_DIR={str(tmp_path / 'cache')!r})
        import page_workers, local_server
        sidecar = None
        def pool():
            time.sleep(6)       # after the server is up
            print("POOL", flush=True)
            page_workers.run("time:sleep", [(120,)] * 3, 3)
        if __name__ == "__main__":
            threading.Thread(target=pool, daemon=True).start()
            sidecar = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)
            local_server.main(["--port", "0", "--log-level", "warning"])
    """)
    try:
        assert wait_for(lambda: len(child_guard.descendants(parent.pid)) >= 5, 120), child_guard.descendants(parent.pid)  # sidecar + 3 workers + tracker
        everyone = child_guard.descendants(parent.pid)
        parent.send_signal(signal.SIGTERM)
        parent.wait(timeout=30)
        assert wait_for(lambda: not any(alive(p) for p in everyone), 5), [p for p in everyone if alive(p)]
    finally:
        parent.kill()
        for pid in child_guard.descendants(parent.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def test_kill_children_ends_every_descendant_even_in_other_sessions(tmp_path):
    parent = run_script(tmp_path, """
        import subprocess, time
        kids = [subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=(i % 2 == 0)) for i in range(4)]
        import child_guard
        print("KIDS", *[k.pid for k in kids], flush=True)
        time.sleep(1)
        print("KILLED", len(child_guard.kill_children(grace_s=0.5)), flush=True)
    """)
    out = parent.communicate(timeout=60)[0].decode()
    pids = [int(x) for x in next(l for l in out.splitlines() if l.startswith("KIDS")).split()[1:]]
    assert "KILLED 4" in out, out
    assert not any(alive(p) for p in pids)


STUCK_SERVER = """
    import subprocess, threading, time
    os.environ.update(SPLINE_WORKSPACE={ws!r}, SPLINE_SESSION_SECRET="s" * 40, OTP_SECRET_KEY="k" * 40, OTP_CACHE_DIR={cache!r})
    import local_server
    {extra}
    def stuck():                      # background work that never reaches a safe point (a long native call)
        time.sleep(600)
    if __name__ == "__main__":
        threading.Thread(target=stuck, name="prewarm-stuck", daemon=False).start()      # counted as running work by shutdown.busy()
        sidecar = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)
        local_server.main(["--port", "0", "--log-level", "warning"])
"""


def test_sigterm_with_work_that_never_stops_still_exits_within_the_deadline(tmp_path):
    """The painting sweep saw a server in the middle of an index pass outlive its SIGTERM (34 threads, SIGKILL needed), so two
    servers ran on one workspace. Graceful stop waits for background work (up to 30 s) and for assistant runs (up to 110 s):
    the server must end by itself after OTP_SERVER_FORCE_EXIT_S, children included."""
    parent = run_script(tmp_path, STUCK_SERVER.format(ws=str(tmp_path / "ws"), cache=str(tmp_path / "c"), extra=""),
                        OTP_SERVER_FORCE_EXIT_S="2")
    try:
        assert wait_for(lambda: child_guard.descendants(parent.pid) and (tmp_path / "ws").exists(), 120)
        assert wait_for(lambda: catches_sigterm(parent.pid), 120)    # the server's own SIGTERM handler is in place
        time.sleep(3)                          # the server is up
        everyone = child_guard.descendants(parent.pid)
        started = time.monotonic()
        parent.send_signal(signal.SIGTERM)
        parent.wait(timeout=15)
        took = time.monotonic() - started
        assert took < 8, took
        assert parent.returncode in (-signal.SIGTERM, 128 + signal.SIGTERM), parent.returncode
        assert wait_for(lambda: not any(alive(p) for p in everyone), 5)
    finally:
        parent.kill()
        for pid in child_guard.descendants(parent.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def test_a_second_sigterm_ends_it_at_once(tmp_path):
    parent = run_script(tmp_path, STUCK_SERVER.format(ws=str(tmp_path / "ws"), cache=str(tmp_path / "c"), extra=""),
                        OTP_SERVER_FORCE_EXIT_S="60")
    try:
        assert wait_for(lambda: child_guard.descendants(parent.pid) and (tmp_path / "ws").exists(), 120)
        assert wait_for(lambda: catches_sigterm(parent.pid), 120)    # the server's own SIGTERM handler is in place
        time.sleep(3)
        parent.send_signal(signal.SIGTERM)
        time.sleep(0.5)
        assert parent.poll() is None           # graceful stop is waiting on the stuck work
        parent.send_signal(signal.SIGTERM)
        parent.wait(timeout=5)
    finally:
        parent.kill()
        for pid in child_guard.descendants(parent.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def test_the_desktop_stop_request_also_ends_a_server_held_up_by_stuck_work(tmp_path):
    entry_dir = str(Path(BACKEND).parent / "desktop" / "python")
    body = STUCK_SERVER.format(ws=str(tmp_path / "ws"), cache=str(tmp_path / "c"), extra="").replace(
        "import local_server", f"sys.path.insert(0, {entry_dir!r})\n    import otp_desktop_entry").replace(
        "local_server.main(", "otp_desktop_entry.main(")
    script = tmp_path / "parent.py"
    script.write_text(f"import os, sys\nsys.path.insert(0, {BACKEND!r})\nos.chdir({BACKEND!r})\n" + textwrap.dedent(body))
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "OTP_LOCAL": "1", "OTP_DESKTOP_FORCE_EXIT_S": "1", "OTP_DESKTOP_HARD_EXIT_EXTRA_S": "1"}
    parent = subprocess.Popen([sys.executable, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    try:
        assert wait_for(lambda: child_guard.descendants(parent.pid) and (tmp_path / "ws").exists(), 120)
        time.sleep(3)
        everyone = child_guard.descendants(parent.pid)
        started = time.monotonic()
        parent.stdin.write(b"stop\n")
        parent.stdin.flush()
        parent.wait(timeout=15)
        assert time.monotonic() - started < 8
        assert wait_for(lambda: not any(alive(p) for p in everyone), 5)
    finally:
        parent.kill()
        for pid in child_guard.descendants(parent.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def test_a_second_server_on_the_same_workspace_refuses_to_start(tmp_path):
    ws = tmp_path / "ws"
    first = run_script(tmp_path, STUCK_SERVER.format(ws=str(ws), cache=str(tmp_path / "c"), extra=""))
    try:
        assert wait_for(lambda: (tmp_path / "ws.opentakeoff-server-lock").exists(), 120)
        time.sleep(3)
        env = {**os.environ, "OTP_LOCAL": "1", "SPLINE_WORKSPACE": str(ws), "SPLINE_SESSION_SECRET": "s" * 40,
               "OTP_SECRET_KEY": "k" * 40, "OTP_CACHE_DIR": str(tmp_path / "c2")}
        second = subprocess.run([sys.executable, str(Path(BACKEND) / "local_server.py"), "--port", "0"], env=env,
                                capture_output=True, text=True, timeout=60)
        assert second.returncode != 0
        assert "already using this workspace" in second.stderr + second.stdout and str(first.pid) in second.stderr + second.stdout
        assert first.poll() is None                      # the first keeps running
        left = child_guard.descendants(first.pid)
        first.send_signal(signal.SIGKILL)               # a killed holder frees the lock: the next start works
        first.wait(timeout=10)
        import local_server
        local_server.hold_workspace(ws).close()
        for pid in left:
            os.kill(pid, signal.SIGKILL)
    finally:
        first.kill()
        for pid in child_guard.descendants(first.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


# The deadline above is armed from uvicorn's Python signal handler, and CPython runs that handler only in the main thread,
# between bytecodes. A main thread (the event loop) sitting in a native call that restarts after a signal (a blocking read,
# an ONNX/OCR session run: the 34 threads the painting sweep saw) never reaches it, so the stop was never noticed and no
# deadline ran at all. The stop is now noticed by a watcher thread that reads the signal's wake-up descriptor.
NATIVE_BLOCKED_SERVER = """
    import ctypes, subprocess, threading, time
    os.environ.update(SPLINE_WORKSPACE={ws!r}, SPLINE_SESSION_SECRET="s" * 40, OTP_SECRET_KEY="k" * 40, OTP_CACHE_DIR={cache!r})
    import uvicorn, local_server
    original = uvicorn.Server.main_loop
    async def main_loop(self):
        time.sleep(2)                                         # let the server settle, then block like a native call
        print("BLOCKED", flush=True)
        libc, mutex = ctypes.CDLL(None), ctypes.create_string_buffer(128)
        libc.pthread_mutex_init(mutex, None)
        libc.pthread_mutex_lock(mutex)
        libc.pthread_mutex_lock(mutex)    # a native wait that never returns to Python, whatever signal arrives (GIL released)
        await original(self)
    uvicorn.Server.main_loop = main_loop
    if __name__ == "__main__":
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)
        local_server.main(["--port", "0", "--log-level", "warning"])
"""


def test_sigterm_while_the_event_loop_is_inside_a_native_call_still_exits_within_the_deadline(tmp_path):
    parent = run_script(tmp_path, NATIVE_BLOCKED_SERVER.format(ws=str(tmp_path / "ws"), cache=str(tmp_path / "c")),
                        OTP_SERVER_FORCE_EXIT_S="2")
    try:
        assert _read_until(parent, b"BLOCKED", 120)          # the event loop is now inside the native call
        everyone = child_guard.descendants(parent.pid)
        started = time.monotonic()
        parent.send_signal(signal.SIGTERM)
        parent.wait(timeout=15)
        assert time.monotonic() - started < 8
        assert parent.returncode in (-signal.SIGTERM, 128 + signal.SIGTERM), parent.returncode
        assert wait_for(lambda: not any(alive(p) for p in everyone), 5)
    finally:
        parent.kill()
        for pid in child_guard.descendants(parent.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def _read_until(proc, marker, timeout):
    import selectors
    seen, end = b"", time.monotonic() + timeout
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    while time.monotonic() < end and marker not in seen:
        if sel.select(0.5):
            chunk = os.read(proc.stdout.fileno(), 4096)
            if not chunk:
                break
            seen += chunk
    return marker in seen


def test_one_sigterm_seen_by_both_stop_paths_is_one_signal(tmp_path):
    """uvicorn's handler (main thread) and the signal watcher (local_server.watch_stop_signals) both see every SIGTERM. When
    uvicorn's handler armed the deadline first, the watcher took the taken lock for a SECOND signal and exited at once
    (exit 143, the graceful stop skipped: test_a_second_sigterm_ends_it_at_once failed under load). Forced here in that
    order: one signal must not end the process; a second one still does."""
    parent = run_script(tmp_path, """
        import signal, time
        os.environ["OTP_SERVER_FORCE_EXIT_S"] = "60"
        import local_server
        calls = []
        local_server._hard_exit = lambda signum: calls.append(signum)
        signal.signal(signal.SIGTERM, lambda *a: None)          # a Python handler, so the C handler writes the wake-up fd
        local_server.watch_stop_signals()
        local_server.arm_deadline(signal.SIGTERM)                # uvicorn's handler got there first
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(1)
        print("ONE", calls, flush=True)
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(1)
        print("TWO", calls, flush=True)
    """)
    out = parent.communicate(timeout=60)[0].decode()
    assert "ONE []" in out, out
    assert f"TWO [{int(signal.SIGTERM)}]" in out, out
