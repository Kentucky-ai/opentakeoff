"""``replace(tmp, dst)``: the rename that makes a file written beside its destination the destination, made durable.

The usual ``tmp.write_text(...); os.replace(tmp, dst)`` survives a killed process but not a power cut: the rename can reach
the disk before the new bytes do, leaving an empty or partial file. This flushes the new bytes first and the directory entry
after (Windows has no directory handles: the rename itself is still atomic there). No dependencies, so any module can use it;
``collab.workspace.atomic_write`` is the same thing for callers that have the bytes in hand."""
from __future__ import annotations

import os
from pathlib import Path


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
    os.replace(src, dst)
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
