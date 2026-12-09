"""Start Premium as the local single-user server (OTP_LOCAL=1) on Windows, macOS or Linux.

    python local_server.py [--port 8765]          # from backend/

Binds 127.0.0.1 only, one worker (the app's locks are in-process plus file locks: it must stay one
process), no proxy headers (nothing sits in front of a local server, so X-Forwarded-* is never trusted).
The desktop shell sets the secrets (SPLINE_SESSION_SECRET, OTP_SECRET_KEY) and SPLINE_WORKSPACE in the
environment before starting it. ``--port 0`` picks a free port and prints ``OTP_LOCAL_PORT=<n>`` on stdout
once the socket is bound, so the shell can read which one.
"""
from __future__ import annotations

import argparse
import os
import signal
import socket
import sys
import threading
from pathlib import Path


FORCE_EXIT_AFTER_S = float(os.environ.get("OTP_SERVER_FORCE_EXIT_S", "5"))


def _hard_exit(signum: int) -> None:
    """The graceful stop ran out of time: end every child, then this process the way the signal would have (exit 128+n).
    Every file the background work writes is an atomic replace and a durable job goes back to its queue, so nothing is
    left half written; skipping interpreter teardown is what keeps a thread in native code from aborting it."""
    import child_guard
    child_guard.kill_children(grace_s=0.3)
    os._exit(128 + signum)


_deadline_armed = threading.Lock()   # taken (never released) by whichever path first starts the stop deadline


def arm_deadline(signum: int) -> bool:
    """Start the stop deadline once: background work is told to stop at its next safe point and, if the process is still here
    after ``FORCE_EXIT_AFTER_S``, :func:`_hard_exit` ends it. Called from uvicorn's signal handler and from the signal watcher
    below, which both see every signal: whichever runs first arms it. A second signal is counted by each path on its own (the
    watcher's own count, uvicorn's should_exit), never by this lock: one SIGTERM seen by both paths is still one (the
    watcher used to read the lock uvicorn's handler had just taken as a second signal and exit at once, exit 143). Returns
    True on the first call."""
    if not _deadline_armed.acquire(blocking=False):
        return False
    try:
        import shutdown
        shutdown.STOPPING.set()
    except Exception:   # noqa: BLE001 - the deadline below still holds
        pass
    timer = threading.Timer(FORCE_EXIT_AFTER_S, _hard_exit, args=(signum,))
    timer.daemon = True
    timer.start()
    return True


def watch_stop_signals() -> None:
    """Notice SIGTERM/SIGINT/SIGBREAK without the main thread. CPython runs a Python signal handler only in the main thread,
    between bytecodes: while that thread (the event loop) sits inside a native call that does not return (an OCR/ONNX session
    run, a PDF library; 34 threads on the painting sweep) no handler ran, the deadline was never armed and the server ignored
    SIGTERM until it was SIGKILLed. The C-level handler also writes the signal number to the wake-up descriptor, which a
    watcher thread reads to start the deadline from. Must be called from the main thread, once the event loop is running (the
    loop takes the descriptor for itself when it starts): the descriptor it had is kept and every byte is passed on to it."""
    global _wakeup_sockets
    if threading.current_thread() is not threading.main_thread():
        return
    wanted = {getattr(signal, name) for name in ("SIGTERM", "SIGINT", "SIGBREAK") if hasattr(signal, name)}
    reader, writer = socket.socketpair()
    writer.setblocking(False)
    try:
        previous = signal.set_wakeup_fd(writer.fileno(), warn_on_full_buffer=False)
    except (ValueError, OSError):
        reader.close()
        writer.close()
        return
    _wakeup_sockets = (reader, writer)   # kept open for the life of the process

    seen = 0                  # the stop signals this watcher has read: the second one means now

    def run() -> None:
        nonlocal seen
        while True:
            try:
                data = reader.recv(16)
            except OSError:
                return
            if not data:
                return
            if previous != -1:   # the event loop's own wake-up: it still has to see the signal when it is free again
                try:
                    os.write(previous, data)
                except OSError:
                    pass
            for number in data:
                if number in wanted:
                    seen += 1
                    if seen > 1:
                        _hard_exit(number)
                    arm_deadline(number)

    threading.Thread(target=run, name="otp-stop-signal-watch", daemon=True).start()


_wakeup_sockets = None
_server_lock = None   # held for the life of the process; the OS drops it when this process ends, however it ends


def hold_workspace(workspace: Path):
    """One server per workspace: an exclusive OS lock on ``<workspace>.opentakeoff-server-lock`` (a file of its own, beside
    the one the desktop shell holds for the app). Two servers on one workspace race on the same project files; the second
    one refuses to start and says who holds it. Returns the open lock file, or raises ``SystemExit`` with the message."""
    path = workspace.parent / (workspace.name + ".opentakeoff-server-lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.seek(0)
        holder = handle.read().strip() or "another process"
        handle.close()
        raise SystemExit(f"Another OpenTakeoff server (pid {holder}) is already using this workspace ({workspace}). "
                         "Close it first; two servers on one workspace would overwrite each other's files.")
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


PORT_FILE = "local_port.txt"


def _try_bind(port: int) -> socket.socket | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name != "nt":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", port))
        return sock
    except OSError:
        sock.close()
        return None


def _bind(port: int, workspace) -> socket.socket:
    """Bind the server's socket. ``--port 0`` (the desktop app) reuses the port of the last start when it is free: the
    page's address, and so the browser storage that holds the interface's choices (layout, theme, Hide the tour and
    sample project), stays the same from one start to the next. A taken port falls back to any free one."""
    if port:
        sock = _try_bind(port)
        if sock is None:
            raise OSError(f"port {port} is in use")
        return sock
    remembered = Path(workspace) / PORT_FILE
    try:
        last = int(remembered.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        last = 0
    sock = _try_bind(last) if 1024 <= last <= 65535 else None
    if sock is None:
        sock = _try_bind(0)
        if sock is None:
            raise OSError("no free port on 127.0.0.1")
        try:
            remembered.parent.mkdir(parents=True, exist_ok=True)
            remembered.write_text(str(sock.getsockname()[1]), encoding="utf-8")
        except OSError:
            pass   # a read-only workspace: the next start simply picks again
    return sock


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=int(os.environ.get("OTP_LOCAL_PORT") or 8765))
    parser.add_argument("--log-level", default=os.environ.get("OTP_LOCAL_LOG_LEVEL", "info"))
    options = parser.parse_args(argv)
    os.environ["OTP_LOCAL"] = "1"
    # No token from the shell (a browser install, a dev run): make one, Jupyter-style. Every API call then needs it (the
    # header, or the HttpOnly SameSite=Strict cookie the one-use URL below sets). The desktop shell and tests that
    # need a fixed value set OTP_LOCAL_TOKEN themselves.
    if not os.environ.get("OTP_LOCAL_TOKEN", "").strip():
        import secrets
        os.environ["OTP_LOCAL_TOKEN"] = secrets.token_urlsafe(32)
    if not os.environ.get("OTP_LOCAL_HANDOFF_KEY", "").strip() and os.environ.get("OTP_DESKTOP") != "1":
        import secrets
        os.environ["OTP_LOCAL_HANDOFF_KEY"] = secrets.token_hex(32)
    backend = Path(__file__).resolve().parent
    os.chdir(backend)
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))

    import uvicorn

    global _server_lock
    import config
    _server_lock = hold_workspace(config.WORKSPACE_DIR)

    # Bind first so the chosen port is known (and owned) before the app imports; uvicorn serves on this socket.
    sock = _bind(options.port, config.WORKSPACE_DIR)
    port = sock.getsockname()[1]
    import mcp_transport
    mcp_transport.browser_port = port
    os.environ["OTP_LOCAL_PORT"] = str(port)
    print(f"OTP_LOCAL_PORT={port}", flush=True)
    import local_mode
    # The desktop shell obtains its own code after the server is healthy. Only a standalone browser run prints one.
    if os.environ.get("OTP_DESKTOP") != "1":
        import urllib.parse
        start_url = (f"http://127.0.0.1:{port}/api/local/session?code="
                     f"{urllib.parse.quote(local_mode.issue_handoff(port), safe='')}&next=%2F")
        print(f"OpenTakeoff is running. Open this address once in your browser within five minutes:\n  {start_url}", flush=True)
        if sys.stdout.isatty():
            try:
                import webbrowser
                webbrowser.open(start_url)
            except Exception:   # noqa: BLE001 - the printed address is enough
                pass

    config = uvicorn.Config("main:app", host="127.0.0.1", port=port, workers=1, proxy_headers=False,
                            forwarded_allow_ips="", server_header=False, log_level=options.log_level)
    local_mode.redact_access_log()   # the access line may carry a one-use /api/local/session?code=…
    import child_guard

    class GuardedServer(uvicorn.Server):
        """Asks background work to stop at once and backs the graceful stop with a deadline: a worker that does not reach a
        safe point, or a shutdown hook waiting on a long assistant run, must not keep a server alive that was told to stop
        (two servers then ran on one workspace). A second signal means now."""

        async def startup(self, sockets=None):
            watch_stop_signals()   # here, on the running loop's thread: the loop has taken the wake-up descriptor by now
            await super().startup(sockets=sockets)

        async def shutdown(self, sockets=None):
            # Agent tools still call the browser listener internally. Keep its socket bound until
            # authenticated connector requests finish so a recycled port cannot receive a turn token.
            await mcp_transport.stop()
            await super().shutdown(sockets=sockets)

        def handle_exit(self, sig, frame):
            if self.should_exit:
                _hard_exit(sig)
            arm_deadline(sig)   # already done by the signal watcher, which is what works while this thread is stuck
            super().handle_exit(sig, frame)

    server = GuardedServer(config)
    if os.name == "posix" and threading.current_thread() is threading.main_thread():
        def on_term(signum, _frame):
            # uvicorn re-raises the signal after a graceful stop, with the handler it replaced, which would end this process
            # before the ``finally`` below: the workers and sidecars are ended here, then the default action.
            child_guard.kill_children()
            signal.signal(signum, signal.SIG_DFL)
            os.kill(os.getpid(), signum)
        signal.signal(signal.SIGTERM, on_term)
    try:
        server.run(sockets=[sock])
    finally:
        # the server stopped (a restart, Ctrl-C, an error): its worker pools and sidecars go with it, not on to init
        child_guard.kill_children()


if __name__ == "__main__":
    main()
