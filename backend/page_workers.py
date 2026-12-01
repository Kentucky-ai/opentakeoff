"""Page work spread over worker processes: each process has its own PDFium (pdfdoc._NATIVE_LOCK is process-wide, so
threads would take turns), and a set's pages are read by as many cores as the workspace has (tester 2026-10-29: "I want
the indexing process to be as fast as humanly possible ... multiple workers, using the CPU of the workspace")."""
from __future__ import annotations

import importlib
import logging
import os
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

log = logging.getLogger("spline")


def cores() -> float:
    """vCPUs this container may use: the cgroup's limit (container hosts set it), else the host's."""
    cpus = float(os.cpu_count() or 1)
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        if quota != "max":
            cpus = min(cpus, int(quota) / int(period))
    except (OSError, ValueError):
        pass
    return cpus


def count(jobs: int, share: float = 1.0) -> int:
    """Worker processes for ``jobs`` pieces of work using ``share`` of the cores; OTP_PAGE_WORKERS overrides."""
    try:
        forced = int(os.environ.get("OTP_PAGE_WORKERS", "0"))
    except ValueError:
        forced = 0
    n = forced if forced > 0 else int(cores() * share)
    return max(1, min(n, jobs, 32))


def _call(target: str, args: tuple):
    module, name = target.split(":")
    return getattr(importlib.import_module(module), name)(*args)


def _lower_priority(nice: int) -> None:
    try:
        os.nice(nice)
    except (OSError, AttributeError):  # no os.nice on Windows
        pass


def _init_worker(nice: int) -> None:
    """A page worker: it ends with the server that started it (child_guard), at the reader's niceness."""
    import child_guard
    child_guard.die_with_parent()
    if nice:
        _lower_priority(nice)


def run(target: str, jobs: list[tuple], workers: int, nice: int = 0) -> list:
    """``module:function`` applied to each argument tuple, results in the order given. One worker (or a pool that
    cannot start) runs them here, one after another; an exception in a job is raised to the caller as it would be
    in the serial loop, so callers keep their own per-job error handling inside the function. ``nice``: work done
    ahead of need (a prewarm) yields the cores to the work a step is waiting on."""
    if workers <= 1 or len(jobs) <= 1:
        return [_call(target, a) for a in jobs]
    try:
        pool = ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn"),
                                   initializer=_init_worker, initargs=(nice,))
    except (OSError, ValueError):
        log.warning("page workers: no process pool; reading %d job(s) in one process", len(jobs), exc_info=True)
        return [_call(target, a) for a in jobs]
    try:
        with pool:
            return list(pool.map(_call, [target] * len(jobs), jobs))
    except (Exception, KeyboardInterrupt) as error:   # noqa: BLE001 — a worker interrupted or lost is read here instead
        # live 2026-10-29: a legend worker raised KeyboardInterrupt on a workspace and failed the whole step; the jobs
        # are reads of the same bytes, so the one-process read gives the same result
        log.warning("page workers: %s failed in the pool (%s: %s); reading %d job(s) in one process", target,
                    type(error).__name__, error, len(jobs))
        return [_call(target, a) for a in jobs]


def ranges(pages: list[int], workers: int) -> list[list[int]]:
    """``pages`` cut into at most ``workers`` contiguous runs of near-equal size (each worker opens the PDF once)."""
    n = max(1, min(workers, len(pages)))
    size, extra = divmod(len(pages), n)
    out, i = [], 0
    for k in range(n):
        j = i + size + (1 if k < extra else 0)
        out.append(pages[i:j])
        i = j
    return [r for r in out if r]
