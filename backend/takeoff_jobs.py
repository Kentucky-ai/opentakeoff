"""Server takeoffs that can outlast one request (the door and window takeoff, the painter's trim takeoff): the route
waits WAIT_S for the run; a run still going answers status "running" and the assistant calls again (the floor_takeoff
pattern). The finished result is kept for KEEP_S so the call that collects it, and any re-call, returns at once."""
from __future__ import annotations

import threading as _threading
import time

WAIT_S = 25.0
KEEP_S = 600.0
_JOBS: dict = {}
_JOBS_LOCK = _threading.Lock()


class _Job:
    def __init__(self, fn):
        self.started = time.monotonic()
        self.done = _threading.Event()
        self.result = None
        self.error = None
        self.finished = None

        def go():
            try:
                self.result = fn()
            except Exception as e:  # noqa: BLE001 — surfaced to the caller of wait()
                self.error = e
            finally:
                self.finished = time.monotonic()
                self.done.set()
        self.thread = _threading.Thread(target=go, name="takeoff-job", daemon=True)
        self.thread.start()

    def wait(self, timeout: float):
        """The result, None while still running; raises the run's own error."""
        if not self.done.wait(timeout):
            return None
        if self.error is not None:
            raise self.error
        return self.result


def job(key, fn) -> _Job:
    """The run for this key (project, sheets, source files): an existing one, or a new one started now."""
    now = time.monotonic()
    with _JOBS_LOCK:
        for k in [k for k, j in _JOBS.items() if j.finished and now - j.finished > KEEP_S]:
            _JOBS.pop(k, None)
        j = _JOBS.get(key)
        if j is None or (j.done.is_set() and j.error is not None):
            j = _JOBS[key] = _Job(fn)
        return j


def forget(key, run: _Job) -> None:
    """Drop a finished run once its caller has the result: the next call computes again (from its kept result)."""
    with _JOBS_LOCK:
        if _JOBS.get(key) is run and run.done.is_set():
            _JOBS.pop(key, None)
