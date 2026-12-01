"""Concurrent server processes reuse one source pass rather than duplicate it."""
import json
import multiprocessing
import shutil
import sys
import time

import pytest

import plan_index


@pytest.mark.skipif(sys.platform == 'win32', reason='uses the fork start method (POSIX only)')
def test_waiter_rechecks_deletion_without_recreating_project(tmp_path):
    project = tmp_path / 'fictional-index'
    project.mkdir()
    (project / 'project.json').write_text('{}')
    ctx = multiprocessing.get_context('fork')
    started = ctx.Event()
    result = ctx.Queue()
    def wait():
        original = plan_index.fcntl.flock
        def signal_before_lock(stream, operation):
            if operation == plan_index.fcntl.LOCK_EX: started.set()
            return original(stream, operation)
        plan_index.fcntl.flock = signal_before_lock
        result.put(plan_index.build(project.name, project))
    with plan_index._project_build_lock(project) as present:
        assert present
        worker = ctx.Process(target=wait)
        worker.start()
        assert started.wait(5)
        shutil.rmtree(project)
    try:
        # 5 s flaked under a loaded -n 4 run (a lock-and-build child took 10 s, trade check 2026-11-21): a bound, not a timing
        worker.join(30)
        assert worker.exitcode==0 and result.get(timeout=10)=={}
        assert not project.exists()
    finally:
        if worker.is_alive(): worker.terminate(); worker.join(2)
