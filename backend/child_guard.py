"""Child processes die with their parent (the desktop app leaked them: restarting the server left its worker pools behind,
reparented to init; after a few restarts that was 68 workers of 255 MB and the kernel's OOM killer took the app down).

* A worker of a ``multiprocessing`` (spawn) pool calls :func:`die_with_parent` in its initializer: it waits on the parent's
  sentinel (a pipe the parent holds open, closed by the OS when the parent dies however it dies, even SIGKILL) and exits at
  once. Other child scripts (the reader sidecars) call it too and watch their parent pid.
* The parent calls :func:`kill_children` when it shuts down (SIGTERM, a restart): every descendant it still has is ended,
  the process groups and sessions its children opened included, so a worker busy in a long job does not outlive the server.

Windows has no orphans to fear here (the desktop shell's Job Object closes with the app), so both are no-ops there. Prctl's
PR_SET_PDEATHSIG is deliberately not used: it fires when the *thread* that started the child ends, and pools are started from
short-lived threads.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time

POLL_S = 1.0


def _exit_now() -> None:
    os._exit(0)


def die_with_parent(poll_s: float = POLL_S) -> None:
    """Call first thing in a child process: it exits when its parent is gone. A ``multiprocessing`` worker waits on the
    parent's sentinel (no polling); any other child watches its parent pid."""
    if os.name != "posix":
        return
    try:
        import multiprocessing
        parent = multiprocessing.parent_process()
    except (ImportError, AttributeError):  # noqa: BLE001
        parent = None
    if parent is not None and getattr(parent, "sentinel", None) is not None:
        def wait_for_parent() -> None:
            from multiprocessing.connection import wait
            wait([parent.sentinel])
            _exit_now()
        threading.Thread(target=wait_for_parent, name="otp-die-with-parent", daemon=True).start()
        return
    original = os.getppid()
    if original == 1:
        return  # started by init itself (a container's pid 1): there is no parent to follow

    def watch() -> None:
        while True:
            time.sleep(poll_s)
            if os.getppid() != original:
                _exit_now()
    threading.Thread(target=watch, name="otp-die-with-parent", daemon=True).start()


def _children_map() -> dict[int, list[int]]:
    """pid -> its direct children, for every process this user can see (Linux /proc, else ps)."""
    kids: dict[int, list[int]] = {}
    try:
        for entry in os.listdir("/proc"):
            if entry.isdigit():
                try:
                    stat = open(f"/proc/{entry}/stat", "rb").read().decode("latin-1")
                    ppid = int(stat[stat.rindex(")") + 2:].split()[1])
                except (OSError, ValueError, IndexError):
                    continue
                kids.setdefault(ppid, []).append(int(entry))
        return kids
    except OSError:
        pass
    try:
        # macOS includes the ps probe itself in the snapshot. It has already exited
        # when we walk the tree and must never be a shutdown target.
        with subprocess.Popen(["ps", "-A", "-o", "pid=,ppid="], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True) as probe:
            try:
                out, _ = probe.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                probe.kill()
                probe.communicate()
                return kids
    except (OSError, subprocess.SubprocessError):
        return kids
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and all(p.isdigit() for p in parts) and int(parts[0]) != probe.pid:
            kids.setdefault(int(parts[1]), []).append(int(parts[0]))
    return kids


def descendants(pid: int | None = None) -> list[int]:
    """Every process below ``pid`` (this one by default), whatever session or group it opened."""
    kids, found, todo = _children_map(), [], [pid or os.getpid()]
    while todo:
        for child in kids.get(todo.pop(), []):
            if child not in found:
                found.append(child)
                todo.append(child)
    return found


def kill_children(grace_s: float = 1.0) -> list[int]:
    """End every descendant of this process: SIGTERM, then SIGKILL for what is left after ``grace_s``. Returns the pids that
    were running. Call when the server shuts down; a no-op on Windows."""
    if os.name != "posix":
        return []
    mine = os.getpid()
    victims = [p for p in descendants() if p != mine]
    for sig, wait in ((signal.SIGTERM, grace_s), (signal.SIGKILL, 0.0)):
        for pid in victims:
            try:
                os.kill(pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
        end = time.monotonic() + wait
        while wait and time.monotonic() < end and any(_alive(p) for p in victims):
            time.sleep(0.05)
    for pid in victims:       # reap the ones that are our own children (no zombies)
        try:
            os.waitpid(pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            pass
    return victims


def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            return f.read().decode("latin-1").rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
