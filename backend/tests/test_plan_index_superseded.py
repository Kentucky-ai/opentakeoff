"""A file replaced by a page edit before its first read finished has no pages and never will: the Plan Indexer is sent
only the files that are not superseded. It must not keep the set "stale" (sweep-04: such a project was re-indexed
endlessly, starving every other project's queue, and showed "245 of 489 pages read" for good)."""
import pytest

import plan_index


@pytest.fixture
def set_up(monkeypatch, tmp_path):
    live = {"name": "plan-2.pdf", "sha256": "a" * 64, "superseded_by": ""}
    old = {"name": "plan.pdf", "sha256": "b" * 64, "superseded_by": "plan-2.pdf"}
    read = {live["sha256"]: [{"page": 1}]}
    key = ",".join(sorted(f["sha256"] for f in (live, old)))
    import plan_indexer_client
    import plan_reading
    import legend_index
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(plan_index, "plan_files", lambda project_dir, record: [old, live])
    monkeypatch.setattr(plan_index, "_pages_for", lambda project_dir, sha: read.get(sha))
    monkeypatch.setattr(plan_index, "file_error", lambda project_dir, sha: "")
    monkeypatch.setattr(plan_index, "state", lambda project_dir: {"graph_key": key})
    monkeypatch.setattr(plan_index, "_graph_path", lambda project_dir: tmp_path)   # exists
    monkeypatch.setattr(plan_indexer_client, "status", lambda project_dir, files: {"state": "ready"})
    monkeypatch.setattr(legend_index, "stale", lambda project_dir, files: False)
    return live, old, read


def test_an_unread_superseded_file_does_not_make_the_set_stale(set_up, tmp_path):
    assert plan_index.is_stale(tmp_path, {}) is False


def test_a_live_file_that_is_unread_still_does(set_up, tmp_path):
    live, _old, read = set_up
    read.pop(live["sha256"])
    assert plan_index.is_stale(tmp_path, {}) is True
