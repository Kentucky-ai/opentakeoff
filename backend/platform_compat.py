"""One place for the operating-system differences the backend depends on.

The server runs on Linux in production and on Windows, macOS and Linux as the local desktop app
(OTP_LOCAL=1). Everything here behaves exactly as the POSIX calls it replaces on POSIX hosts; the
Windows branches emulate the same contract as closely as the platform allows:

* ``fcntl`` — the real module on POSIX. On Windows a stand-in with the same ``flock(fd_or_file, op)``
  and ``LOCK_*`` names, implemented with ``msvcrt.locking`` on one byte far past the data (so readers of
  the locked file are never blocked by Windows' mandatory byte-range locks). ``LOCK_NB`` failures raise
  ``BlockingIOError`` like POSIX. Shared locks are exclusive on Windows (no caller uses LOCK_SH).
* ``NEW_PROCESS_GROUP`` / ``adopt`` / ``kill_process_group`` — start a child in its own process group
  and kill the whole tree. POSIX: ``start_new_session`` + ``killpg(SIGKILL)``. Windows: a new process
  group plus a Job Object (kill-on-close) the child is assigned to right after start; the kill
  terminates the job, falling back to a psutil tree walk.
* ``set_rlimit`` — ``resource.setrlimit`` where the limit exists and is enforceable, else a no-op that
  reports False (Windows has no rlimits; the parent's deadline and RSS polling still apply).
* ``process_tree_rss`` / ``resident_bytes`` / ``peak_resident_bytes`` — psutil where available, procfs/
  ``ps``/``getrusage`` otherwise.
* ``wait_readable`` — ``select`` on a pipe where pipes are selectable (POSIX); a reader thread elsewhere.
* ``cache_root`` / ``tool_path`` — per-OS defaults for paths that used to be hard-coded Linux paths.

Keep this module import-light: it is imported by worker entry points before heavy libraries.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

IS_WINDOWS = os.name == "nt"
IS_POSIX = os.name == "posix"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


# --------------------------------------------------------------------------------------------- file locks

try:
    import fcntl  # noqa: F401  (re-exported: ``from platform_compat import fcntl``)
except ImportError:  # Windows
    fcntl = None


class _WindowsFlock:
    """flock(2) over msvcrt.locking. Lock byte _OFFSET (past any real data) of the open file."""

    LOCK_SH = 1
    LOCK_EX = 2
    LOCK_NB = 4
    LOCK_UN = 8
    _OFFSET = 0x3FFFFFFF  # within a signed 32-bit offset; lock files and journals never reach it
    _POLL_S = 0.02

    @staticmethod
    def _fd(target) -> int:
        return target if isinstance(target, int) else target.fileno()

    def _call(self, fd: int, mode: int) -> None:
        import msvcrt
        position = os.lseek(fd, 0, os.SEEK_CUR)
        try:
            os.lseek(fd, self._OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, mode, 1)
        finally:
            os.lseek(fd, position, os.SEEK_SET)

    def flock(self, target, operation: int) -> None:
        import msvcrt
        fd = self._fd(target)
        if operation & self.LOCK_UN:
            try:
                self._call(fd, msvcrt.LK_UNLCK)
            except OSError:
                pass  # POSIX unlock of an unlocked file is not an error either
            return
        while True:
            try:
                self._call(fd, msvcrt.LK_NBLCK)
                return
            except OSError as error:
                if operation & self.LOCK_NB:
                    raise BlockingIOError(getattr(error, "errno", 0), "resource temporarily unavailable") from None
                time.sleep(self._POLL_S)


if fcntl is None:
    fcntl = _WindowsFlock()


# ------------------------------------------------------------------------------------- process groups

if IS_WINDOWS:
    NEW_PROCESS_GROUP: dict = {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)}
else:
    NEW_PROCESS_GROUP = {"start_new_session": True}

_JOBS: dict[int, int] = {}  # Windows: child pid -> job handle
_JOBS_LOCK = threading.Lock()


_KERNEL32 = None


def _kernel32():
    """kernel32 with explicit signatures: handles are pointer-sized, never truncated to a C int."""
    global _KERNEL32
    if _KERNEL32 is None:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        k.SetInformationJobObject.restype = wintypes.BOOL
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.AssignProcessToJobObject.restype = wintypes.BOOL
        k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.TerminateJobObject.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CloseHandle.restype = wintypes.BOOL
        _KERNEL32 = k
    return _KERNEL32


def _windows_job(pid: int, memory_bytes: int | None = None) -> int | None:
    """Create a kill-on-close Job Object and put ``pid`` in it. None when the platform refuses."""
    import ctypes
    from ctypes import wintypes
    kernel32 = _kernel32()

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BASIC_LIMITS(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class EXTENDED_LIMITS(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC_LIMITS), ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    JOB_OBJECT_LIMIT_JOB_MEMORY = 0x200
    JobObjectExtendedLimitInformation = 9
    PROCESS_SET_QUOTA, PROCESS_TERMINATE = 0x0100, 0x0001

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = EXTENDED_LIMITS()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if memory_bytes:
        info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_JOB_MEMORY
        info.JobMemoryLimit = int(memory_bytes)
    kernel32.SetInformationJobObject(job, JobObjectExtendedLimitInformation, ctypes.addressof(info),
                                     ctypes.sizeof(info))
    process = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)
    ok = bool(process) and bool(kernel32.AssignProcessToJobObject(job, process))
    if process:
        kernel32.CloseHandle(process)
    if not ok:
        kernel32.CloseHandle(job)
        return None
    return job


def adopt(process, *, memory_bytes: int | None = None):
    """Call right after starting a child with ``**NEW_PROCESS_GROUP``. Windows: put it in a Job Object so
    ``kill_process_group`` reaches every descendant (and an optional memory cap applies). POSIX: no-op —
    the new session already groups the tree. Returns the process for chaining."""
    if IS_WINDOWS and getattr(process, "pid", None):
        try:
            job = _windows_job(process.pid, memory_bytes)
        except (OSError, AttributeError, ValueError):
            job = None
        if job:
            with _JOBS_LOCK:
                _JOBS[process.pid] = job
    return process


def _release_job(pid: int, terminate: bool) -> bool:
    with _JOBS_LOCK:
        job = _JOBS.pop(pid, None)
    if not job:
        return False
    kernel32 = _kernel32()
    try:
        if terminate:
            kernel32.TerminateJobObject(job, 1)
    finally:
        kernel32.CloseHandle(job)
    return True


def _kill_tree_psutil(pid: int) -> None:
    try:
        import psutil
    except ImportError:
        try:
            os.kill(pid, signal.SIGTERM if IS_WINDOWS else signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        return
    try:
        root = psutil.Process(pid)
        family = root.children(recursive=True) + [root]
    except psutil.Error:
        return
    for member in family:
        try:
            member.kill()
        except psutil.Error:
            pass


def kill_process_group(target) -> None:
    """SIGKILL the child's whole process group (POSIX) or job/tree (Windows). ``target`` is a Popen or a pid.
    A group that is already gone is not an error (macOS reports EPERM for a reaped group)."""
    pid = target if isinstance(target, int) else target.pid
    if IS_WINDOWS:
        if not _release_job(pid, terminate=True):
            # Never walk a pid we already reaped: Windows reuses pids quickly.
            if isinstance(target, int) or getattr(target, "returncode", None) is None:
                _kill_tree_psutil(pid)
        return
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def pid_alive(pid: int) -> bool:
    """POSIX ``kill(pid, 0)`` liveness: False only when the pid certainly does not exist. Never signals on
    Windows, where ``os.kill(pid, 0)`` would TerminateProcess the target."""
    if IS_WINDOWS:
        try:
            import psutil
            return psutil.pid_exists(pid)
        except ImportError:
            return True  # unknown: callers cap by age
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def forget(target) -> None:
    """Close a Windows job handle for a child that exited normally (no-op elsewhere)."""
    if IS_WINDOWS:
        _release_job(target if isinstance(target, int) else target.pid, terminate=False)


# --------------------------------------------------------------------------------------- resource limits

def set_rlimit(name: str, soft: int, hard: int | None = None) -> bool:
    """``resource.setrlimit(getattr(resource, name), (soft, hard))`` where it exists and the kernel accepts
    it. False where unsupported (Windows, or macOS refusing RLIMIT_AS) — callers keep their other guards."""
    try:
        import resource
    except ImportError:
        return False
    which = getattr(resource, name, None)
    if which is None:
        return False
    try:
        resource.setrlimit(which, (soft, soft if hard is None else hard))
        return True
    except (ValueError, OSError):
        return False


def peak_resident_bytes() -> int | None:
    """This process's peak resident set size in bytes."""
    try:
        import resource
        scale = 1 if IS_MACOS else 1024  # ru_maxrss: bytes on macOS, KiB on Linux
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale
    except ImportError:
        pass
    try:
        import psutil
        info = psutil.Process().memory_info()
        return int(getattr(info, "peak_wset", 0) or info.rss)
    except Exception:  # noqa: BLE001 - optional dependency / platform API
        return None


def resident_bytes() -> int | None:
    """This process's current resident memory in bytes."""
    try:
        with open("/proc/self/status") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    try:
        import psutil
        return int(psutil.Process().memory_info().rss)
    except Exception:  # noqa: BLE001
        return None


def process_tree_rss(pid: int) -> int | None:
    """Resident bytes of ``pid`` and its descendants via psutil, None where psutil is unavailable."""
    try:
        import psutil
    except ImportError:
        return None
    try:
        root = psutil.Process(pid)
        family = [root] + root.children(recursive=True)
    except psutil.Error:
        return 0
    total = 0
    for member in family:
        try:
            total += member.memory_info().rss
        except psutil.Error:
            pass
    return total


# ------------------------------------------------------------------------------------------------ pipes

def wait_readable(stream, timeout: float) -> bool:
    """True once ``stream`` (a pipe opened by subprocess) has data or EOF within ``timeout`` seconds.

    POSIX uses select(). Windows cannot select on pipes: a helper thread peeks one line ahead with
    ``stream.peek``; the line stays in the buffer for the caller's ``readline``."""
    if not IS_WINDOWS:
        import select
        return bool(select.select([stream], [], [], timeout)[0])
    done = threading.Event()
    buffered = getattr(stream, "buffer", stream)   # a text-mode pipe peeks on its binary buffer

    def peek():
        try:
            buffered.peek(1)
        except (OSError, ValueError, AttributeError):
            pass
        done.set()

    threading.Thread(target=peek, daemon=True, name="pipe-peek").start()
    return done.wait(timeout)


class PipeReader:
    """Chunks from a subprocess pipe with a timeout, on every OS.

    ``read(timeout)`` returns the chunks available within ``timeout`` (possibly none); ``closed`` turns
    True once EOF is seen. POSIX keeps the selector loop the callers used before; Windows (no select on
    pipes) reads on a daemon thread into a queue."""

    def __init__(self, stream, chunk_size: int = 8192):
        self.stream, self.chunk_size, self.closed = stream, chunk_size, False
        self._selector = self._queue = None

    def __enter__(self):
        if IS_WINDOWS:
            import queue
            self._queue = queue.Queue()
            fd = self.stream.fileno()

            def pump():
                while True:
                    try:
                        chunk = os.read(fd, self.chunk_size)
                    except OSError:
                        chunk = b""
                    self._queue.put(chunk)
                    if not chunk:
                        return

            threading.Thread(target=pump, daemon=True, name="pipe-reader").start()
        else:
            import selectors
            self._selector = selectors.DefaultSelector()
            self._selector.register(self.stream, selectors.EVENT_READ)
        return self

    def __exit__(self, *error):
        if self._selector is not None:
            self._selector.close()

    def read(self, timeout: float) -> list[bytes]:
        if self.closed:
            time.sleep(max(0.0, timeout))
            return []
        chunks: list[bytes] = []
        if self._selector is not None:
            for key, _ in self._selector.select(timeout):
                chunk = os.read(key.fd, self.chunk_size)
                if not chunk:
                    self._selector.unregister(key.fileobj)
                    self.closed = True
                    continue
                chunks.append(chunk)
            return chunks
        import queue
        try:
            chunk = self._queue.get(timeout=timeout)
            while True:
                if not chunk:
                    self.closed = True
                    break
                chunks.append(chunk)
                chunk = self._queue.get_nowait()
        except queue.Empty:
            pass
        return chunks


# ------------------------------------------------------------------------------------------------ paths

def user_cache_dir(app: str = "OpenTakeoff") -> Path:
    """Per-user cache directory: %LOCALAPPDATA%\\<app>\\Cache, ~/Library/Caches/<app>, $XDG_CACHE_HOME/<app>."""
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / app / "Cache"
    if IS_MACOS:
        return Path.home() / "Library" / "Caches" / app
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / app


def cache_root(name: str, server_default: str) -> Path:
    """A cache directory that used to be a hard-coded server path. OTP_CACHE_DIR/<name> when set; the
    server path on Linux outside local mode (unchanged production behaviour); else the per-user cache."""
    override = os.environ.get("OTP_CACHE_DIR")
    if override:
        return Path(override) / name
    if IS_LINUX and os.environ.get("OTP_LOCAL") != "1":
        return Path(server_default)
    return user_cache_dir() / name


def tool_path(env_var: str, server_default: str, executable: str) -> str:
    """An external tool's path: ``env_var`` when set; the server path when it exists; else whatever is on
    PATH under ``executable`` (``.exe`` is added by ``shutil.which`` on Windows); else the server path."""
    configured = os.environ.get(env_var)
    if configured:
        return configured
    if Path(server_default).exists():
        return server_default
    import shutil
    return shutil.which(executable) or server_default


def node_bin() -> str:
    """The Node.js binary: OTP_NODE (the desktop bundle's own node) when set, else ``node`` on PATH (``node.exe`` on
    Windows), else Homebrew's on a Mac. "" when there is none."""
    import shutil
    configured = os.environ.get("OTP_NODE", "").strip()
    if configured:
        return configured if Path(configured).is_file() else (shutil.which(configured) or "")
    return shutil.which("node") or ("/opt/homebrew/bin/node" if os.path.exists("/opt/homebrew/bin/node") else "")


def fsync_dir(directory) -> None:
    """Make a rename inside ``directory`` durable. POSIX fsyncs the directory; Windows has no directory handles
    to fsync (os.O_DIRECTORY does not exist there) and NTFS renames are already journaled, so it is a no-op."""
    flag = getattr(os, "O_DIRECTORY", None)
    if flag is None:
        return
    handle = os.open(directory, os.O_RDONLY | flag)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)
