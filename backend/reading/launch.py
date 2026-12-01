"""Launch bounded reading sidecars. Failures are explicit and contain no document text."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import platform_compat

from .settings import SETTINGS, ReadingSettings

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = ROOT / "backend/reading/sidecar/run.py"
OUTPUT_LIMIT = 16 * 1024 * 1024
FILE_LIMIT_MB = {"backend.reading.sidecar.model_regions": 128,
                 "backend.reading.sidecar.visible_pdf": 128,   # public-build: optional
                 "backend.reading.sidecar.cad_import": 256}
_lock = threading.Lock()
_state: dict[str, dict] = {}


class ReadingSidecarError(RuntimeError):
    def __init__(self, engine: str, kind: str, returncode: int | None = None):
        self.engine, self.kind, self.returncode = engine, kind, returncode
        super().__init__(f"{engine} reading sidecar failed ({kind})")


def runtime_state() -> dict:
    with _lock:
        return {engine: dict(record) for engine, record in _state.items()}


def _update(engine: str, **values) -> None:
    with _lock:
        _state.setdefault(engine, {"active": 0, "calls": 0, "failures": 0, "last_error": None}).update(values)


def _kill(child: subprocess.Popen) -> None:
    # group already gone (macOS reports EPERM) is not an error; Windows terminates the child's job.
    platform_compat.kill_process_group(child)
    child.wait()


def _plan_reading_env(env: dict) -> dict:
    """Every reader child reads plan content: the Plan Indexer gate (plan_reading.py) is checked here, before it starts."""
    try:
        import plan_reading
    except ModuleNotFoundError as error:
        if error.name != "plan_reading":
            raise
        from backend import plan_reading
    return plan_reading.child_env(env)


def run_json(engine: str, module: str, args: tuple[str, ...] = (), *,
             input_value: dict | None = None, timeout_kind: str = "grid",
             settings: ReadingSettings = SETTINGS, timeout_s: float | None = None,
             environment: dict[str, str] | None = None,
             executable: str | None = None, plan_content: bool = True) -> dict | list:
    """One JSON reply, bounded time/memory/output, with process-tree cancellation. ``plan_content`` (default) means the
    child reads a plan sheet or spec book: the Plan Indexer gate applies. An estimating import (a company's price list,
    labor rates, a vendor quote) passes ``plan_content=False`` and is never gated."""
    timeout = settings.timeouts[timeout_kind] if timeout_s is None else timeout_s
    if timeout <= 0 or not __import__("math").isfinite(timeout):
        raise ValueError("timeout must be a positive finite number")
    payload = None if input_value is None else (json.dumps(input_value, allow_nan=False) + "\n").encode()
    command = [settings.python, str(BOOTSTRAP), "--memory-mb", str(settings.memory_mb),
               "--file-limit-mb", str(256 if executable else FILE_LIMIT_MB.get(module, 16)),
               *( ["--native-reserve-mb", "2560"] if executable else [] ),
               *( ["--exec", executable] if executable else ["--module", module] ), "--", *args]
    started = time.monotonic()
    with _lock:
        record = _state.setdefault(engine, {"active": 0, "calls": 0, "failures": 0, "last_error": None})
        record["active"] += 1
        record["calls"] += 1
    child = None
    error = None
    try:
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            try:
                child = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE,
                                         stdout=stdout, stderr=stderr, **platform_compat.NEW_PROCESS_GROUP,
                                         env=_plan_reading_env({**os.environ, **(environment or {})}) if plan_content
                                         else {**os.environ, **(environment or {})})
                platform_compat.adopt(child, memory_bytes=None if os.name == "posix" else settings.memory_mb * 1024 * 1024)
            except OSError:
                raise ReadingSidecarError(engine, "launch") from None
            try:
                if os.name == "posix":
                    # CoreCLR reserves virtual code heaps. Bound resident memory separately,
                    # including the high-water mark, while still capping its address space.
                    pending = payload
                    while True:
                        remaining = timeout - (time.monotonic() - started)
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired(command, timeout)
                        try:
                            child.communicate(input=pending, timeout=min(.05, remaining))
                            break
                        except subprocess.TimeoutExpired:
                            pending = None
                            if max(os.fstat(stdout.fileno()).st_size, os.fstat(stderr.fileno()).st_size) > OUTPUT_LIMIT:
                                _kill(child)
                                raise ReadingSidecarError(engine, "output_limit")
                            if not executable or not Path("/proc").is_dir():
                                continue
                            try:
                                status = Path(f"/proc/{child.pid}/status").read_text()
                            except FileNotFoundError:
                                continue
                            resident = [int(line.split()[1]) for line in status.splitlines()
                                        if line.startswith(("VmRSS:", "VmHWM:"))]
                            if resident and max(resident) > settings.memory_mb * 1024:
                                _kill(child)
                                raise ReadingSidecarError(engine, "memory_limit")
                else:
                    child.communicate(input=payload, timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill(child)
                raise ReadingSidecarError(engine, "timeout") from None
            # A sidecar must not leave descendants alive after the parent exits.
            _kill(child)
            if child.returncode != 0:
                raise ReadingSidecarError(engine, "exit", child.returncode)
            stdout.seek(0)
            output = stdout.read(OUTPUT_LIMIT + 1)
            if len(output) > OUTPUT_LIMIT:
                raise ReadingSidecarError(engine, "output_limit")
            try:
                result = json.loads(output, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                raise ReadingSidecarError(engine, "protocol") from None
            if not isinstance(result, (dict, list)):
                raise ReadingSidecarError(engine, "protocol")
            return result
    except ReadingSidecarError as exc:
        error = {"kind": exc.kind, "returncode": exc.returncode}
        raise
    finally:
        if child is not None:
            _kill(child)
        with _lock:
            record = _state[engine]
            record["active"] -= 1
            record["last_duration_ms"] = round((time.monotonic() - started) * 1000, 2)
            if error is not None:
                record["failures"] += 1
                record["last_error"] = error
