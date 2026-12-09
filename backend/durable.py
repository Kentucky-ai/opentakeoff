"""``replace(tmp, dst)``: the rename that makes a file written beside its destination the destination, made durable.

The usual ``tmp.write_text(...); os.replace(tmp, dst)`` survives a killed process but not a power cut: the rename can reach
the disk before the new bytes do, leaving an empty or partial file. This flushes the new bytes first and the directory entry
after (Windows has no directory handles: the rename itself is still atomic there). No dependencies, so any module can use it;
``collab.workspace.atomic_write`` is the same thing for callers that have the bytes in hand.

``os_replace(src, dst)`` is the bare rename both use. On Windows a rename over a file that another process has open for a
moment (antivirus scanning it, the search indexer, OneDrive syncing it) is refused with PermissionError (WinError 5 or 32);
it retries that a few times with short backoff, about 1.5 s in all, the way Git and VS Code do, then raises."""
from __future__ import annotations

import os
from pathlib import Path
import time

# Retry a refused rename only where the refusal is usually another process holding the file for a moment.
RETRY_PERMISSION_ERRORS = os.name == "nt"
RETRY_DELAYS = (0.01, 0.02, 0.04, 0.06, 0.08, 0.1, 0.15, 0.2, 0.3, 0.5)   # seconds; ~1.5 s over 10 retries
_sleep = time.sleep


def os_replace(src, dst) -> None:
    """``os.replace``, retried on Windows while another process briefly holds `dst` (or `src`) open."""
    delays = RETRY_DELAYS if RETRY_PERMISSION_ERRORS else ()
    for delay in delays:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            _sleep(delay)
    os.replace(src, dst)   # the last try: a refusal that outlasts the retries is a real one, raised as it is


def replace(src, dst) -> None:
    src, dst = Path(src), Path(dst)
    try:
        with open(src, "rb+") as handle:
            handle.flush()
            os.fsync(handle.fileno())
    except FileNotFoundError:
        raise
    except OSError:
        raise
    os_replace(src, dst)
    if hasattr(os, "O_DIRECTORY"):
        try:
            fd = os.open(dst.parent, os.O_RDONLY | os.O_DIRECTORY)
        except OSError:
            return
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)
