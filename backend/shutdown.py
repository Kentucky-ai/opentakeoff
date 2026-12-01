"""Stopping the app's background work cleanly when the process ends (a desktop quit, a server restart, a test session).

Index passes, the automatic floor takeoff and the takeoff warm-up run on threads of their own, some of them inside native
code (PDFium, ONNX Runtime). Left running into interpreter shutdown, a thread in native code was torn down mid-call and
the process aborted ("terminate called without an active exception", exit 134), with the job's last step cut short.

At exit:
1. ``STOPPING`` is set first, before Python joins its non-daemon threads (the same hook concurrent.futures uses).
2. Background work checks it at its safe points (``check()``: between index steps, between the pages it reads) and
   abandons there by raising ``ShuttingDown``. Every file it writes is already an atomic replace, so nothing is half
   written; a durable job abandoned this way goes back to the queue with its attempt refunded and resumes next start.
3. ``stop_workers()`` (the app's shutdown event, and atexit) waits, bounded, for those threads to reach that point.
"""
from __future__ import annotations

import atexit
import logging
import threading
import time

log = logging.getLogger("shutdown")

STOPPING = threading.Event()
JOIN_TIMEOUT_S = 30.0


class ShuttingDown(BaseException):
    """Raised at a safe point once the process is stopping: the work is abandoned there, nothing half written. A
    BaseException (like SystemExit), so the ``except Exception`` handlers on the way out do not record it as a failure."""


def check() -> None:
    if STOPPING.is_set():
        raise ShuttingDown()


def stopping() -> bool:
    return STOPPING.is_set()


TRANSIENT = ("durable-pdf-", "prewarm-", "thumbs-")   # threads that end when their work does


def busy() -> list[str]:
    """What is still working: transient worker threads alive, and the work the thread pools (plan index, automatic floor
    takeoff, takeoff warm-up) hold. An idle pool thread is not work: it is left alone (joining one waited out the timeout)."""
    import sys
    me = threading.current_thread()
    out = [t.name for t in threading.enumerate() if t is not me and t.is_alive() and t.name.startswith(TRANSIENT)]
    for name, attr in (("plan_index", "_RUNNING"), ("floor_auto", "_QUEUED"), ("takeoff_warm", "_QUEUED")):
        mod = sys.modules.get(name)
        out += [f"{name}:{p}" for p in list(getattr(mod, attr, ()) or ())]
    return out


def stop_workers(timeout: float = JOIN_TIMEOUT_S, *, resume_after: bool = False) -> list[str]:
    """Signal background work to stop and wait (at most ``timeout`` s) for it to reach a safe point. Returns the names of
    threads still running when the time ran out (logged; the process goes on ending).

    ``resume_after``: the app's shutdown event, which is not always the end of the process (an app started again in the
    same process, every ``with TestClient(app)`` in the tests): the signal is lifted once the workers have stopped, so
    work started afterwards runs. Left set, every later index pass in that process stopped at its first step."""
    STOPPING.set()
    try:
        return _join(timeout)
    finally:
        if resume_after:
            STOPPING.clear()


def _join(timeout: float) -> list[str]:
    deadline = time.monotonic() + timeout
    while busy() and time.monotonic() < deadline:
        time.sleep(0.05)
    left = busy()
    if left:
        log.warning("shutdown: background work still running after %.0f s: %s", timeout, left)
    return left


def _signal_early() -> None:
    STOPPING.set()


_register = getattr(threading, "_register_atexit", None)   # runs before Python joins non-daemon threads (3.9+)
if _register is not None:
    try:
        _register(_signal_early)
    except RuntimeError:   # interpreter already shutting down
        pass
atexit.register(stop_workers)
