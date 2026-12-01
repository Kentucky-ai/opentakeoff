"""Desktop entry point for the local server: ``python otp_desktop_entry.py --port 0`` with cwd = backend/.

It runs ``backend/local_server.py`` unchanged (same arguments, same ``OTP_LOCAL_PORT=<n>`` line on stdout) and adds
the one thing the desktop shell needs on every OS: a graceful stop that does not depend on signals.

* The shell asks for a graceful shutdown (uvicorn finishes in-flight requests and runs the app's shutdown hooks,
  then exits); the shell still kills the whole process tree after a short timeout. Two channels, because Windows has
  no SIGTERM for a windowless child and also cannot share a pipe the way POSIX does:
  - POSIX: the shell writes ``stop`` to the server's stdin (or closes it). If the shell crashes the pipe closes and
    the server stops by itself, so no orphan keeps the workspace busy.
  - Windows (``OTP_DESKTOP_STOP_FILE`` is set): the shell creates that file. Nothing reads stdin: a thread blocked in
    a synchronous read of an inherited pipe holds that file object's lock, and on Windows any other call on it
    (a child process asking for its type, a console probe) waits behind the read, so the server never started
    (the first Windows CI run: the log stops right after the import-time ``plan index`` line). A crashed shell is
    handled by its Job Object (KILL_ON_JOB_CLOSE), which takes the tree down.
* If the server has not finished starting after ``OTP_DESKTOP_HANG_DUMP_S`` seconds (default 90) every thread's stack
  is written to stderr (the backend log), so a stall shows where it is instead of a bare timeout.

Nothing here changes hosted behaviour: the hosted service never runs this file.
"""
from __future__ import annotations

import faulthandler
import os
import sys
import threading
import time
from pathlib import Path

FORCE_EXIT_AFTER_S = float(os.environ.get("OTP_DESKTOP_FORCE_EXIT_S", "3"))
HARD_EXIT_EXTRA_S = float(os.environ.get("OTP_DESKTOP_HARD_EXIT_EXTRA_S", "2"))

_servers: list = []
_stop = threading.Event()


def _request_exit(server) -> None:
    server.should_exit = True
    try:
        import shutdown
        shutdown.STOPPING.set()  # background work stops at its next safe point now, not after the connections drain
    except Exception:  # noqa: BLE001 - the timers below still hold
        pass

    def force() -> None:
        server.force_exit = True  # open streams (event feeds) would otherwise hold a graceful shutdown open

    def hard() -> None:
        # force_exit skips the connection drain, not the app's shutdown hooks: a worker that never reaches a safe point
        # would still keep this server (and its hold on the workspace) alive after the shell asked it to stop.
        try:
            import child_guard
            child_guard.kill_children(grace_s=0.3)
        finally:
            os._exit(0)

    for delay, fn in ((FORCE_EXIT_AFTER_S, force), (FORCE_EXIT_AFTER_S + HARD_EXIT_EXTRA_S, hard)):
        timer = threading.Timer(delay, fn)
        timer.daemon = True
        timer.start()


def _shutdown() -> None:
    _stop.set()
    if not _servers:
        os._exit(0)  # still importing: nothing to shut down gracefully
    for server in list(_servers):
        _request_exit(server)


def _watch_stdin() -> None:
    try:
        for line in sys.stdin:
            if line.strip().lower() in ("stop", "quit", "exit"):
                break
    except (OSError, ValueError):
        pass
    _shutdown()


def _watch_stop_file(path: str) -> None:
    """No handle is held while waiting: the file appears when the shell asks for the stop."""
    while not os.path.exists(path):
        time.sleep(0.2)
    _shutdown()


def main(argv: list[str]) -> None:
    backend = Path(os.environ.get("OTP_BACKEND_DIR") or os.getcwd()).resolve()
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))
    import uvicorn

    original_init = uvicorn.Server.__init__

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        _servers.append(self)
        if _stop.is_set():
            _request_exit(self)

    uvicorn.Server.__init__ = init

    # A start-up that stalls writes every thread's stack to stderr (the backend log) and stops the timer once the
    # server is up; without it the shell only sees "did not become healthy in time".
    dump_after = float(os.environ.get("OTP_DESKTOP_HANG_DUMP_S", "90"))
    if dump_after > 0:
        started = threading.Event()

        def dump_while_stalled() -> None:
            # An ordinary thread (not faulthandler's GIL-free watchdog, which can disturb a start-up it interrupts):
            # a stall on a lock or a blocking call leaves the GIL free, so this runs and says where everything is.
            while not started.wait(dump_after):
                print(f"[desktop] the server has not finished starting after {dump_after:g} s; threads:", file=sys.stderr, flush=True)
                faulthandler.dump_traceback(file=sys.stderr, all_threads=True)

        threading.Thread(target=dump_while_stalled, name="otp-desktop-hang-dump", daemon=True).start()
        original_startup = uvicorn.Server.startup

        async def startup(self, *args, **kwargs):
            result = await original_startup(self, *args, **kwargs)
            started.set()
            return result

        uvicorn.Server.startup = startup

    stop_file = os.environ.get("OTP_DESKTOP_STOP_FILE", "").strip()
    if stop_file:
        threading.Thread(target=_watch_stop_file, args=(stop_file,), name="otp-desktop-stop-file", daemon=True).start()
    elif os.environ.get("OTP_DESKTOP_STDIN_STOP", "1") == "1":
        threading.Thread(target=_watch_stdin, name="otp-desktop-stdin", daemon=True).start()

    import local_server

    local_server.main(argv)


if __name__ == "__main__":
    main(sys.argv[1:])
