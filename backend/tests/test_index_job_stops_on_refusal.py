"""An index job does not spin against a refusing Plan Indexer (flooring trade check 2026-11-21): jobs._run_index rebuilt
the set ~4 times a second while the platform answered 400/429, sent ~30 jobs a minute and held the server's shutdown."""
import jobs
import plan_index
import plan_indexer_client
import store


def test_a_refused_set_gets_one_pass_not_a_loop(monkeypatch):
    calls = []

    def build(project_id):
        calls.append(project_id)
        if len(calls) > 5:
            raise AssertionError("the index job kept rebuilding a set the Plan Indexer refused")
        return {"state": "ready"}

    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid})
    monkeypatch.setattr(plan_index, "build", build)
    monkeypatch.setattr(plan_index, "is_stale", lambda d, r: True)          # the refused set stays unread
    monkeypatch.setattr(plan_index, "plan_files", lambda d, r: [{"name": "A101.pdf", "sha256": "a" * 64}])
    monkeypatch.setattr(plan_indexer_client, "status", lambda d, f: {"state": "error"})
    jobs._run_index("p1")
    assert calls == ["p1"]


def test_a_set_still_being_read_keeps_its_job(monkeypatch):
    # pending (the Plan Indexer is reading): the loop goes on until the set is no longer stale, as before
    stale = iter([True, True, False])
    calls = []
    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid})
    monkeypatch.setattr(plan_index, "build", lambda pid: calls.append(pid) or {"state": "ready"})
    monkeypatch.setattr(plan_index, "is_stale", lambda d, r: next(stale))
    monkeypatch.setattr(plan_index, "plan_files", lambda d, r: [{"name": "A101.pdf", "sha256": "a" * 64}])
    monkeypatch.setattr(plan_indexer_client, "status", lambda d, f: {"state": "pending"})
    jobs._run_index("p1")
    assert calls == ["p1", "p1", "p1"]
