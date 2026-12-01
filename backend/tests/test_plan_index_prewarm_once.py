"""One ink prewarm per project at a time (flooring trade check 2026-11-21): index passes retried every few seconds on a
rate-limited Plan Indexer each started another prewarm, each with its own pool of worker processes: 98 workers in 26 s,
and the app was killed for memory."""
import threading
from pathlib import Path

import plan_index


def test_a_pass_started_while_a_prewarm_runs_does_not_start_another(monkeypatch):
    release, started, calls = threading.Event(), threading.Event(), []

    def slow(project_id, project_dir, files):
        calls.append(project_id)
        started.set()
        release.wait(5)

    monkeypatch.setattr(plan_index, "_prewarm", slow)
    plan_index._start_prewarm("p1", Path("."), [])
    assert started.wait(5)
    for _ in range(5):                        # five more passes while the first prewarm still runs
        plan_index._start_prewarm("p1", Path("."), [])
    plan_index._start_prewarm("p2", Path("."), [])   # another project is its own prewarm
    release.set()
    for _ in range(100):
        if not plan_index._PREWARMING:
            break
        threading.Event().wait(0.05)
    assert sorted(calls) == ["p1", "p2"]
    started.clear()
    plan_index._start_prewarm("p1", Path("."), [])   # once it has finished, the next pass may prewarm again
    assert started.wait(5) and calls.count("p1") == 2
