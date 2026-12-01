"""platform_compat: the POSIX behaviour is unchanged, and the Windows emulations keep the same contract.

The Windows branches are exercised here on every OS through small fakes (msvcrt); the real Windows run is the
windows-latest CI job, where the same tests take the native path.
"""
import os
import subprocess
import sys
import threading
import time
import types

import pytest

import optional_deps
import platform_compat as pc


# ── file locks ─────────────────────────────────────────────────────────────────────────────────────────────

def test_flock_is_exclusive_across_open_files_and_releases(tmp_path):
    path = tmp_path / "x.lock"
    with open(path, "a") as first, open(path, "a") as second:
        pc.fcntl.flock(first, pc.fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            pc.fcntl.flock(second, pc.fcntl.LOCK_EX | pc.fcntl.LOCK_NB)
        pc.fcntl.flock(first, pc.fcntl.LOCK_UN)
        pc.fcntl.flock(second, pc.fcntl.LOCK_EX | pc.fcntl.LOCK_NB)
        pc.fcntl.flock(second, pc.fcntl.LOCK_UN)


def test_flock_accepts_raw_descriptors(tmp_path):
    fd = os.open(tmp_path / "y.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        pc.fcntl.flock(fd, pc.fcntl.LOCK_EX | pc.fcntl.LOCK_NB)
        pc.fcntl.flock(fd, pc.fcntl.LOCK_UN)
    finally:
        os.close(fd)


@pytest.fixture
def fake_msvcrt(monkeypatch):
    """msvcrt.locking semantics: per-(file, offset) exclusive byte locks owned by a descriptor."""
    held = {}
    module = types.SimpleNamespace(LK_UNLCK=0, LK_LOCK=1, LK_NBLCK=2, LK_RLCK=3, LK_NBRLCK=4)

    def locking(fd, mode, nbytes):
        assert nbytes == 1
        key = (os.fstat(fd).st_ino, os.lseek(fd, 0, os.SEEK_CUR))
        if mode == module.LK_UNLCK:
            if held.get(key) != fd:
                raise OSError(13, "not locked")
            del held[key]
        elif held.get(key) not in (None, fd):
            raise OSError(36, "resource deadlock would occur")
        else:
            held[key] = fd

    module.locking = locking
    monkeypatch.setitem(sys.modules, "msvcrt", module)
    return held


def test_windows_flock_emulation(tmp_path, fake_msvcrt):
    lock = pc._WindowsFlock()
    path = tmp_path / "journal.jsonl"
    path.write_text("first line\n")
    with open(path, "a+") as first, open(path, "a+") as second:
        first.seek(3)
        lock.flock(first, lock.LOCK_EX)
        assert first.tell() == 3                                # the caller's position is kept
        assert [offset for (_, offset) in fake_msvcrt] == [lock._OFFSET]   # never a byte of real data
        with pytest.raises(BlockingIOError):
            lock.flock(second, lock.LOCK_EX | lock.LOCK_NB)
        released = threading.Event()

        def blocking_waiter():
            lock.flock(second, lock.LOCK_EX)                    # polls until the first holder lets go
            released.set()

        waiter = threading.Thread(target=blocking_waiter)
        waiter.start()
        time.sleep(0.1)
        assert not released.is_set()
        lock.flock(first, lock.LOCK_UN)
        waiter.join(5)
        assert released.is_set()
        lock.flock(first, lock.LOCK_UN)                         # unlocking an unlocked file is not an error
        lock.flock(second, lock.LOCK_UN)
    assert path.read_text() == "first line\n"


# ── process groups ─────────────────────────────────────────────────────────────────────────────────────────

GRANDCHILD = """
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print(child.pid, flush=True)
time.sleep(60)
"""


def _gone(pid, timeout=5.0):
    import psutil
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.05)
    return False


def test_kill_process_group_reaches_grandchildren():
    pytest.importorskip("psutil")
    proc = subprocess.Popen([sys.executable, "-c", GRANDCHILD], stdout=subprocess.PIPE, **pc.NEW_PROCESS_GROUP)
    pc.adopt(proc)
    try:
        grandchild = int(proc.stdout.readline())
        pc.kill_process_group(proc)
        proc.wait(10)
        assert _gone(grandchild)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.stdout.close()


def test_kill_process_group_of_a_finished_child_is_quiet():
    proc = subprocess.Popen([sys.executable, "-c", "pass"], **pc.NEW_PROCESS_GROUP)
    pc.adopt(proc)
    proc.wait(10)
    pc.kill_process_group(proc)
    pc.kill_process_group(proc.pid)
    pc.forget(proc)


def test_new_process_group_kwargs_match_the_platform():
    if os.name == "nt":
        assert "creationflags" in pc.NEW_PROCESS_GROUP
    else:
        assert pc.NEW_PROCESS_GROUP == {"start_new_session": True}


def test_pid_alive():
    assert pc.pid_alive(os.getpid())
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(10)
    # a reaped pid is gone (it could be reused, but not within this instant on any CI host)
    assert not pc.pid_alive(proc.pid) or os.name == "nt"


# ── limits and memory ─────────────────────────────────────────────────────────────────────────────────────

def test_set_rlimit_unknown_limit_is_a_noop():
    assert pc.set_rlimit("RLIMIT_DOES_NOT_EXIST", 1) is False


def test_memory_probes():
    assert (pc.resident_bytes() or 0) > 1024 * 1024
    assert (pc.peak_resident_bytes() or 0) > 1024 * 1024
    pytest.importorskip("psutil")
    assert pc.process_tree_rss(os.getpid()) > 1024 * 1024


def test_specification_tree_rss_without_procfs(monkeypatch):
    from specifications import runtime
    real = runtime.Path

    class NoProc(type(real())):
        def exists(self):
            return False if str(self) == "/proc" else super().exists()

    monkeypatch.setattr(runtime, "Path", NoProc)
    monkeypatch.setattr(pc, "IS_WINDOWS", True)                      # the Windows branch, on any host
    monkeypatch.setattr(runtime.subprocess, "check_output", lambda *a, **k: pytest.fail("ps must not run"))
    pytest.importorskip("psutil")
    assert runtime.tree_rss(os.getpid()) > 1024 * 1024


# ── pipes ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_wait_readable_and_pipe_reader():
    proc = subprocess.Popen([sys.executable, "-c", "import sys,time; time.sleep(0.3); print('ready', flush=True)"],
                            stdout=subprocess.PIPE)
    try:
        assert pc.wait_readable(proc.stdout, 0.05) is False
        assert pc.wait_readable(proc.stdout, 10) is True
        assert proc.stdout.readline().strip() == b"ready"
    finally:
        proc.wait(10)
        proc.stdout.close()
    proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdout.write('a'*20000); sys.stdout.flush()"],
                            stdout=subprocess.PIPE)
    data = b""
    with pc.PipeReader(proc.stdout) as reader:
        deadline = time.monotonic() + 10
        while not reader.closed and time.monotonic() < deadline:
            data += b"".join(reader.read(0.1))
    proc.wait(10)
    proc.stdout.close()
    assert data == b"a" * 20000 and reader.closed


# ── paths ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_cache_root_defaults(monkeypatch, tmp_path):
    monkeypatch.delenv("OTP_CACHE_DIR", raising=False)
    monkeypatch.delenv("OTP_LOCAL", raising=False)
    server = pc.cache_root("reading", "/data/cache/reading")
    if pc.IS_LINUX:
        assert str(server) == "/data/cache/reading"            # the hosted image keeps its volume path
    else:
        assert server == pc.user_cache_dir() / "reading"
    monkeypatch.setenv("OTP_LOCAL", "1")
    assert pc.cache_root("reading", "/data/cache/reading") == pc.user_cache_dir() / "reading"
    monkeypatch.setenv("OTP_CACHE_DIR", str(tmp_path))
    assert pc.cache_root("reading", "/data/cache/reading") == tmp_path / "reading"


def test_reading_settings_cache_dir_per_os(monkeypatch, tmp_path):
    from reading import settings
    assert settings.ReadingSettings.from_env({"OTP_READING_CACHE_DIR": "/x"}).cache_dir == "/x"
    assert settings.ReadingSettings.from_env({"OTP_CACHE_DIR": str(tmp_path)}).cache_dir == str(tmp_path / "reading")
    local = settings.ReadingSettings.from_env({"OTP_LOCAL": "1"}).cache_dir
    assert local == str(pc.user_cache_dir() / "reading")
    hosted = settings.ReadingSettings.from_env({}).cache_dir
    assert hosted == ("/data/cache/reading" if pc.IS_LINUX else local)
    assert settings.ReadingSettings.from_env({"OTP_DWG2DXF": "C:/tools/dwg2dxf.exe"}).dwg2dxf == "C:/tools/dwg2dxf.exe"


# ── optional dependencies ──────────────────────────────────────────────────────────────────────────────────

def test_lazy_module_defers_import_and_stands_in_for_exceptions(monkeypatch):
    monkeypatch.setitem(sys.modules, "otp_missing_pkg", None)       # unimportable
    lazy = optional_deps.lazy_module("otp_missing_pkg", exceptions=("Error",))
    try:
        raise OSError("local failure")
    except (lazy.Error, OSError) as caught:                          # the clause stays usable without the package
        assert isinstance(caught, OSError)
    assert lazy.Error is lazy.Error
    with pytest.raises(ImportError):
        lazy.connect


def test_lazy_module_forwards_to_the_real_module():
    lazy = optional_deps.lazy_module("json")
    assert lazy.dumps({"a": 1}) == '{"a": 1}'
    assert "loaded" in repr(lazy)


def test_node_bin_override(monkeypatch, tmp_path):
    import plan_index
    fake = tmp_path / ("node.exe" if os.name == "nt" else "node")
    fake.write_text("")
    monkeypatch.setenv("OTP_NODE", str(fake))
    assert pc.node_bin() == str(fake) == plan_index.node_bin()
    monkeypatch.setenv("OTP_NODE", str(tmp_path / "missing-node"))
    assert pc.node_bin() == ""                       # a configured but absent binary is not silently replaced
    monkeypatch.delenv("OTP_NODE")
    import shutil
    assert pc.node_bin() in (shutil.which("node") or "", "/opt/homebrew/bin/node")
