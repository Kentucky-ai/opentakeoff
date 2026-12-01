"""Adapter for independently audited legacy spreadsheet data, with opt-out."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager

import company_library as lib

FORMATS = (".ods", ".xlsm", ".xls", ".xlsb")
MEMORY_BYTES = 512 * 1024 * 1024
TIMEOUT_SECONDS = 20
_SLOTS = threading.BoundedSemaphore(1)


@contextmanager
def _slot():
    if not _SLOTS.acquire(blocking=False):
        raise lib.LibraryError(429, "Another legacy workbook is being read. Retry after it finishes.")
    try:
        yield
    finally:
        _SLOTS.release()


def enabled():
    # Replica costbook read/check/write parity is a separate prerequisite. Do
    # not expose an importer in a storage mode it has not been verified against.
    return os.getenv("OTP_PREMIUM_LEGACY_SPREADSHEET_IMPORTS", "1") == "1" and os.getenv("OTP_MULTI_REPLICA", "0") != "1"


def read(data, filename, *, sheet=None, header_row=1, max_rows=20000, inspect_only=False):
    if not enabled():
        raise lib.LibraryError(422, "Legacy spreadsheet imports are not enabled for this workspace; use values-only XLSX or CSV.")
    suffix = Path(filename).suffix.lower()
    if suffix not in FORMATS:
        raise lib.LibraryError(422, "Upload an Excel (.xlsx, .xls, .xlsb, .xlsm) or OpenDocument (.ods) workbook.")
    if not 0 < len(data) <= 10 * 1024 * 1024:
        raise lib.LibraryError(422, "Use a non-empty workbook no larger than 10 MB.")
    if (sheet is not None and (not isinstance(sheet, str) or len(sheet) > 200)
            or type(header_row) is not int or not 1 <= header_row <= 1000
            or type(max_rows) is not int or not 1 <= max_rows <= 20000):
        raise lib.LibraryError(422, "Choose a valid worksheet and a header row from 1 to 1000.")
    with _slot():
        return _run(data, suffix, sheet, header_row, max_rows, inspect_only)


def _run(data, suffix, sheet, header_row, max_rows, inspect_only):
    with tempfile.TemporaryDirectory(prefix="otp-legacy-") as folder:
        source, output = Path(folder) / ("source" + suffix), Path(folder) / "result.json"
        source.write_bytes(data)
        source.chmod(0o600)
        # One bounded child on every OS. POSIX (Linux, macOS): the worker caps itself with rlimits, and the run's
        # deadline kills it. Windows has no rlimits: the child goes into a Job Object with the same memory cap
        # (platform_compat.adopt) and the deadline kills the job.
        env = {"PATH": os.defpath, "LANG": "C.UTF-8", "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
        for name in ("SYSTEMROOT", "SystemRoot", "TEMP", "TMP"):   # Windows needs these for Python to start
            if os.environ.get(name):
                env[name] = os.environ[name]
        command = [sys.executable, "-I", str(Path(__file__).with_name("legacy_spreadsheet_worker.py")),
                   str(source), str(output), suffix, sheet or "", str(header_row), str(max_rows),
                   "inspect" if inspect_only else "read"]
        try:
            returncode = _run_bounded(command, env)
        except subprocess.TimeoutExpired:
            raise lib.LibraryError(422, "Legacy workbook exceeded the 20-second read limit. Split it into smaller values-only sheets.") from None
        if returncode != 0 or not output.is_file() or output.stat().st_size > 64 * 1024 * 1024:
            raise lib.LibraryError(422, "Legacy workbook exceeded the reader resource limits or could not be read safely.")
        try:
            packet = json.loads(output.read_text())
        except (ValueError, OSError):
            raise lib.LibraryError(422, "Legacy reader did not return a complete result.") from None
    if packet.get("error"):
        raise lib.LibraryError(422, packet["message"])
    return packet


def _run_bounded(command, env):
    if os.name != "nt":
        return subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=TIMEOUT_SECONDS,
                              env=env).returncode
    import platform_compat
    child = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
                             **platform_compat.NEW_PROCESS_GROUP)
    platform_compat.adopt(child, memory_bytes=MEMORY_BYTES)
    try:
        return child.wait(timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        platform_compat.kill_process_group(child)
        child.wait()
        raise
    finally:
        platform_compat.forget(child)
