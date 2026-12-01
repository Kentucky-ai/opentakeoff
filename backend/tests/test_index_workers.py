"""Index steps on every core (tester 2026-10-29: "as fast as humanly possible ... using the CPU of the workspace") and
the workspace's outputs by content: each gives what the one-process read gives."""
import pytest
import json

import pdf_fixtures as fitz

import index_cache
import page_workers
import sheet_index
import store


def _pdf(path, pages=9):
    doc = fitz.open()
    for i in range(pages):
        p = doc.new_page(width=1224, height=792)
        p.insert_text((1080, 760), f"A-{101 + i}", fontsize=18)
        p.insert_text((1000, 700), f"FLOOR PLAN LEVEL {i + 1}", fontsize=9)
    doc.save(path)
    return path


def test_ranges_cover_every_page_once_in_order():
    pages = list(range(1, 12))
    assert page_workers.ranges(pages, 4) == [[1, 2, 3], [4, 5, 6], [7, 8, 9], [10, 11]]
    assert page_workers.ranges(pages, 1) == [pages]
    assert page_workers.ranges([1, 2], 8) == [[1], [2]]


def test_worker_count_follows_the_cores_and_the_override(monkeypatch):
    monkeypatch.delenv("OTP_PAGE_WORKERS", raising=False)
    monkeypatch.setattr(page_workers, "cores", lambda: 16.0)
    assert page_workers.count(100) == 16 and page_workers.count(100, share=0.25) == 4 and page_workers.count(3) == 3
    monkeypatch.setenv("OTP_PAGE_WORKERS", "2")
    assert page_workers.count(100) == 2


def test_outputs_are_kept_and_recalled_by_bytes_and_name(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("OTP_INDEX_CACHE", "on")
    sha = "ab" * 32
    out = tmp_path / "a" / "pages" / f"{sha}.v1.json.gz"
    out.parent.mkdir(parents=True)
    out.write_bytes(b"read once")
    index_cache.keep(sha, "set.pdf", out)
    again = tmp_path / "b" / "pages" / out.name
    assert index_cache.recall(sha, "set.pdf", again) and again.read_bytes() == b"read once"
    # another name (its sheet ids differ) or another version (its file name differs) is not recalled
    assert not index_cache.recall(sha, "other.pdf", tmp_path / "c" / out.name)
    assert not index_cache.recall(sha, "set.pdf", tmp_path / "c" / f"{sha}.v2.json.gz")
    index_cache.keep_json(sha, "set.pdf", "legends", {"version": "x", "entries": [1]})
    assert index_cache.recall_json(sha, "set.pdf", "legends") == {"version": "x", "entries": [1]}
    monkeypatch.setenv("OTP_INDEX_CACHE", "off")
    assert not index_cache.recall(sha, "set.pdf", tmp_path / "d" / out.name)


def test_the_cache_keeps_the_most_recent_files_only(tmp_path, monkeypatch):
    import os
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("OTP_INDEX_CACHE", "on")
    monkeypatch.setattr(index_cache, "MAX_ENTRIES", 2)
    for i, sha in enumerate(("aa" * 32, "bb" * 32, "cc" * 32)):
        index_cache.keep_json(sha, "set.pdf", "legends", {"i": i})
        os.utime(index_cache._root() / index_cache._key(sha, "set.pdf"), (1000 + i, 1000 + i))
    index_cache._prune()
    assert index_cache.recall_json("aa" * 32, "set.pdf", "legends") is None
    assert index_cache.recall_json("cc" * 32, "set.pdf", "legends") == {"i": 2}


def interrupted_in_a_worker(n):
    """KeyboardInterrupt in a pool worker process, the value when read in the test's own process."""
    import multiprocessing
    if multiprocessing.parent_process() is not None and n == 2:
        raise KeyboardInterrupt
    return n * 10


def test_a_worker_interrupted_in_the_pool_is_read_in_one_process():
    """Live 2026-10-29: a legend worker raised KeyboardInterrupt on a workspace and the whole legend step failed."""
    assert page_workers.run("test_index_workers:interrupted_in_a_worker", [(1,), (2,), (3,)], 2) == [10, 20, 30]


def test_a_set_whose_legends_failed_is_not_stale_again(tmp_path, monkeypatch):
    import plan_index
    monkeypatch.setattr(plan_index, "plan_files", lambda d, r: [{"name": "set.pdf", "sha256": "ab" * 32}])
    monkeypatch.setattr(plan_index, "_pages_for", lambda d, sha: [{"page": 1}])
    monkeypatch.setattr(plan_index, "_graph_path", lambda d: tmp_path / "graph.json.gz")
    (tmp_path / "graph.json.gz").write_bytes(b"x")
    monkeypatch.setattr(plan_index, "state", lambda d: {"graph_key": "ab" * 32, "legends_failed_key": "ab" * 32})
    assert plan_index.is_stale(tmp_path, {}) is False
