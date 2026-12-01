"""One process-wide lock around every PDFium call: PDFium is not thread-safe.

PDFium keeps process-wide state (fonts, the page-object cache, its allocator), so two threads inside it at once crash
the process, separate documents or not: 8 threads rendering and reading text on their own documents aborted or
segfaulted in 6 of 6 runs (2026-11-21, pypdfium2 5.14; "bad_variant_access ... variant is valueless", SIGSEGV). The app
reaches PDFium from many threads in one process: tile and thumbnail renders on FastAPI's thread pool, the plan index
pool, the floor-takeoff and warm-up pools, durable PDF jobs, exports.

``install()`` wraps every function in ``pypdfium2.raw`` (the C bindings that pypdfium2's helpers and this app call,
looked up at call time) so each call runs under one re-entrant lock. A call is the unit: a render is one call
(``FPDF_RenderPageBitmap``), a text read many small ones, so threads still interleave between calls, never inside
PDFium. The lock lives on the ``pypdfium2.raw`` module, so this file imported under two names (``pdfium_guard`` and
``backend.pdfium_guard``, as the sidecars do) still makes one lock. Every module that imports pypdfium2 imports this
first (tests/test_pdfium_thread_safety.py checks it).

At exit weakref's hook closes every live pypdfium2 object and pypdfium2 destroys the library, on the main thread. A background thread still in
PDFium then crashed the process (the title-block OCR of an index pass renders pages outside pdfdoc's document lock).
The exit hook, registered after both and so run before them, first lets the background work stop at
its safe points (shutdown.stop_workers, which requeues an abandoned job) and then takes this lock and keeps it: the
in-flight call finishes, and no thread enters PDFium again while it is torn down.
"""
from __future__ import annotations

import atexit
import ctypes
import functools
import threading
import weakref

_FUNC_TYPES = (ctypes._CFuncPtr,)   # noqa: SLF001 - the type of every ctypes foreign function


def _guarded(fn, lock):
    @functools.wraps(fn, assigned=("__name__", "__doc__"), updated=())
    def call(*args, **kwargs):
        with lock:
            return fn(*args, **kwargs)
    call.__wrapped_pdfium__ = fn
    return call


def install():
    """Idempotent: wrap pypdfium2.raw's functions once per process. Returns the lock."""
    import pypdfium2.raw as raw
    lock = getattr(raw, "_otp_pdfium_lock", None)
    if lock is not None:
        return lock
    lock = threading.RLock()
    for name in dir(raw):
        fn = getattr(raw, name)
        if isinstance(fn, _FUNC_TYPES):
            setattr(raw, name, _guarded(fn, lock))
    raw._otp_pdfium_lock = lock
    # Exit hooks run last registered first. weakref's hook (it closes every live pypdfium2 object, on the main thread)
    # is registered by the first weakref.finalize in the process: make that happen now, before ours, or it ran first
    # and closed a document under a thread still using it (SIGTRAP). Ours then runs before it and before pypdfium2's
    # destroy_lib (registered when pypdfium2 was imported above).
    weakref.finalize(lock, int)
    atexit.register(_hold_at_exit, lock)
    return lock


EXIT_WAIT_S = 30.0


def _hold_at_exit(lock):
    import sys
    stop = getattr(sys.modules.get("shutdown"), "stop_workers", None)
    if stop is not None:
        try:
            stop()        # background work reaches its safe points first (and its job goes back to the queue)
        except Exception:  # noqa: BLE001 - never block the exit on it
            pass
    lock.acquire(timeout=EXIT_WAIT_S)   # kept: the process is ending


def lock():
    """The process's PDFium lock (installing the guard if it is not yet), for a caller that needs several calls to
    run as one, uninterrupted by another thread."""
    return install()


LOCK = install()
