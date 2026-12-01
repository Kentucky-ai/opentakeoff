"""Apply limits inside the child, before any engine imports (safe with threads)."""
from __future__ import annotations

import argparse
import os
import runpy
import sys
import signal
from pathlib import Path


def _peak_rss_reader():
    """A zero-argument peak-resident-bytes reader: getrusage on POSIX, psutil's peak working set on Windows."""
    try:
        import resource
    except ImportError:  # Windows: no rlimits; psutil reports the peak working set
        import psutil
        process = psutil.Process()
        return lambda: int(getattr(process.memory_info(), "peak_wset", 0) or process.memory_info().rss)
    scale = 1 if sys.platform == "darwin" else 1024  # ru_maxrss: bytes on macOS, KiB on Linux
    return lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale


def _watch_rss(limit: int) -> None:
    """Fallback where RLIMIT_AS cannot be set (macOS, Windows): kill the child past the RSS budget."""
    import threading
    import time
    peak = _peak_rss_reader()

    def watch() -> None:
        while True:
            if peak() > limit:
                os._exit(137)
            time.sleep(0.02)

    threading.Thread(target=watch, daemon=True, name="rss-watchdog").start()


def _limit_memory(limit: int, address_limit: int | None = None) -> str:
    try:
        import resource
    except ImportError:  # Windows: the parent's Job Object caps memory too; keep the resident watchdog here.
        try:
            _watch_rss(limit)
        except ImportError:
            return "none"
        return "watchdog"
    try:
        resource.setrlimit(resource.RLIMIT_AS, (address_limit or limit, address_limit or limit))
        return "rlimit"
    except (ValueError, OSError):
        # macOS refuses RLIMIT_AS; enforce the same budget on resident size instead.
        _watch_rss(limit)
        return "watchdog"


def guard_parent() -> None:
    """Linux kills a worker when its caller dies, including outer index timeouts."""
    if sys.platform != "linux":
        return
    import ctypes
    parent = os.getppid()
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
        raise RuntimeError("could not install parent-death guard")
    if os.getppid() != parent:
        os.kill(os.getpid(), signal.SIGKILL)


def _share_malloc_arenas() -> None:
    """glibc gives each new thread its own malloc arena, reserving up to 64 MiB of address space, up to 8 per
    core. Under the RLIMIT_AS budget a burst of native threads (OpenCV's pool, PDFium, ONNX) then cannot get
    thread-local memory and aborts the reader: live 2026-10-19 on 8 vCPU, Set G pages 2, 31 and 34,
    "cannot allocate memory for thread-local data: ABORT" / SIGABRT. Two shared arenas cost nothing here."""
    os.environ["MALLOC_ARENA_MAX"] = "2"   # children this process execs
    if sys.platform != "linux":
        return
    try:
        import ctypes
        ctypes.CDLL(None).mallopt(-8, 2)   # M_ARENA_MAX, for this process (set before any thread starts)
    except (OSError, AttributeError):
        pass


def main() -> None:
    guard_parent()
    _share_malloc_arenas()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--memory-mb", required=True, type=int)
    parser.add_argument("--native-reserve-mb", type=int, default=0)
    parser.add_argument("--file-limit-mb", type=int, default=16)
    parser.add_argument("--nice", type=int, default=0, choices=range(0,20))
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--module")
    target.add_argument("--exec", dest="executable")
    parser.add_argument("args", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    if options.nice and hasattr(os, "nice"):
        os.nice(options.nice)
    if options.args[:1] == ["--"]:
        options.args = options.args[1:]
    if options.memory_mb <= 0:
        parser.error("memory limit must be positive")
    if not 16 <= options.file_limit_mb <= 256:
        parser.error("file limit must be between 16 and 256 MiB")
    limit = options.memory_mb * 1024 * 1024
    address_limit = limit + options.native_reserve_mb * 1024 * 1024
    os.environ["OTP_READING_MEMORY_ENFORCEMENT"] = _limit_memory(limit, address_limit)
    # stdout/stderr are files on the Python caller; cap disk and parent memory use.
    file_limit = options.file_limit_mb * 1024 * 1024
    try:
        import resource
    except ImportError:  # Windows: no RLIMIT_FSIZE; the parent's output-size polling still applies.
        resource = None
    if resource is not None:
        resource.setrlimit(resource.RLIMIT_FSIZE, (file_limit, file_limit))
    root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(root / "backend"))
    # Bound numerical worker threads independently of the host's CPU count.
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["OPENCV_FOR_THREADS_NUM"] = "1"   # cv2 is imported before ocr_runtime's setNumThreads(1)
    if options.executable:
        # CoreCLR otherwise reserves a host-sized heap, exceeding the address-space cap.
        os.environ["DOTNET_GCHeapHardLimit"] = hex(min(limit // 4, 256 * 1024 * 1024))[2:]
        os.environ["DOTNET_gcServer"] = "0"
        os.environ["DOTNET_PROCESSOR_COUNT"] = "1"
        os.execv(options.executable, [options.executable, *options.args])
    sys.argv = [options.module, *options.args]
    runpy.run_module(options.module, run_name="__main__")


if __name__ == "__main__":
    main()
