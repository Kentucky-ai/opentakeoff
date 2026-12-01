"""A reader under its address-space budget can start the native threads its libraries ask for.

Live 2026-10-19 on 8 vCPU: each new thread's own glibc malloc arena (64 MiB reserved) ran the table reader
past RLIMIT_AS and it aborted ("cannot allocate memory for thread-local data") on Set G pages 2, 31, 34.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

RUN = Path(__file__).resolve().parents[1] / "reading" / "sidecar" / "run.py"


@pytest.mark.skipif(sys.platform != "linux", reason="RLIMIT_AS and glibc arenas are Linux-only")
def test_a_burst_of_threads_starts_under_the_reading_memory_cap(tmp_path):
    (tmp_path / "thread_burst_probe.py").write_text(
        "import threading\n"
        "keep = []\n"
        "def work():\n"
        "    keep.append(bytearray(200_000))\n"
        "    threading.Event().wait(0.5)\n"
        "ts = [threading.Thread(target=work) for _ in range(64)]\n"
        "[t.start() for t in ts]; [t.join() for t in ts]\n"
        "print('ok', len(keep))\n")
    env = {k: v for k, v in os.environ.items() if k != "MALLOC_ARENA_MAX"}
    env["PYTHONPATH"] = str(tmp_path)
    out = subprocess.run([sys.executable, str(RUN), "--memory-mb", "1536", "--module", "thread_burst_probe"],
                         capture_output=True, text=True, timeout=60, env=env)
    assert out.returncode == 0, out.stderr[-800:]
    assert out.stdout.strip() == "ok 64"
