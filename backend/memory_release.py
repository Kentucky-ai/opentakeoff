"""Give freed heap back to the operating system.

CPython frees objects into glibc's heap, and glibc keeps the pages: a workspace's resident memory stays at the
high-water mark of its heaviest job, which the rest of the computer then cannot use. Measured on a 65-sheet set:
one plan-index build peaks at 755 MB and keeps 695 MB after it ends; ``malloc_trim`` brings the same process to
293 MB.

``release()`` collects and trims: call it when a heavy job ends. ``start_idle_trimmer()`` trims on an interval
while the process is otherwise idle (a trim of a large heap takes milliseconds). Both do nothing where glibc's
``malloc_trim`` is unavailable (macOS, musl).
"""
from __future__ import annotations

import ctypes
import ctypes.util
import gc
import logging
import os
import threading

log = logging.getLogger("otp.memory")
_LIBC = None
_LOCK = threading.Lock()
_TRIMMER: threading.Thread | None = None


def _trim_fn():
    global _LIBC
    if _LIBC is None:
        try:
            _LIBC = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
            _LIBC.malloc_trim.argtypes = [ctypes.c_size_t]
        except (OSError, AttributeError):
            _LIBC = False
    return _LIBC.malloc_trim if _LIBC else None


def resident_mb() -> int | None:
    """This process's resident memory in MB (Linux), else None."""
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


def release(reason: str = "") -> int | None:
    """Collect garbage and return free heap pages to the OS. Returns MB released, when it can tell."""
    trim = _trim_fn()
    if trim is None:
        return None
    with _LOCK:
        before = resident_mb()
        gc.collect()
        trim(0)
        after = resident_mb()
    freed = (before - after) if before is not None and after is not None else None
    if freed and freed >= 50:
        log.info("memory: released %d MB%s (%s MB resident)", freed, f" after {reason}" if reason else "", after)
    return freed


def start_idle_trimmer(interval_s: float | None = None) -> bool:
    """One daemon thread that trims every ``interval_s`` (OTP_MEMORY_TRIM_S, default 120; 0 turns it off)."""
    global _TRIMMER
    if interval_s is None:
        try:
            interval_s = float(os.getenv("OTP_MEMORY_TRIM_S", "120"))
        except ValueError:
            interval_s = 120.0
    if interval_s <= 0 or _trim_fn() is None or (_TRIMMER and _TRIMMER.is_alive()):
        return False
    stop = threading.Event()

    def loop():
        while not stop.wait(interval_s):
            try:
                release("idle trim")
            except Exception:  # noqa: BLE001 — a trim never takes the server down
                log.debug("memory trim failed", exc_info=True)

    _TRIMMER = threading.Thread(target=loop, name="memory-trim", daemon=True)
    _TRIMMER.start()
    return True
