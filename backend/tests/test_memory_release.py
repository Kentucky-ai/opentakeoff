"""Freed heap goes back to the OS, and copied projects share one parsed copy of their pages."""
import gzip
import json
import shutil

import memory_release
import plan_index


def test_release_trims_without_failing():
    freed = memory_release.release("test")
    # glibc: a number (may be 0); macOS / musl: None. Never an exception.
    assert freed is None or isinstance(freed, int)


def test_idle_trimmer_off_at_zero(monkeypatch):
    monkeypatch.setenv("OTP_MEMORY_TRIM_S", "0")
    assert memory_release.start_idle_trimmer() is False


def test_release_after_a_large_free_shrinks_resident_memory():
    if memory_release._trim_fn() is None or memory_release.resident_mb() is None:
        return
    junk = [bytes(1000) + bytes([i % 256]) for i in range(300_000)]   # ~300 MB of small objects
    held = memory_release.resident_mb()
    del junk
    memory_release.release("test")
    assert memory_release.resident_mb() < held - 100


def _write_pages(project_dir, sha, n):
    p = plan_index._pages_path(project_dir, sha)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(gzip.compress(json.dumps({"version": plan_index.INDEX_VERSION,
                                            "pages": [{"page": i + 1} for i in range(n)]}).encode()))


def test_copied_projects_share_one_parsed_copy(tmp_path, monkeypatch):
    """Each sandbox visitor gets a copy of the demo project: polling it must not parse the pages again."""
    monkeypatch.setattr(plan_index, "_PAGES_CACHE", {})
    sha = "ab" * 32
    demo, visitor = tmp_path / "demo", tmp_path / "visitor"
    _write_pages(demo, sha, 5)
    shutil.copytree(demo, visitor)   # mtimes preserved, as sandbox._clone does
    a = plan_index.pages_for(demo, sha)
    b = plan_index.pages_for(visitor, sha)
    assert a is b
    assert len(plan_index._PAGES_CACHE) == 1


def test_a_rewritten_pages_file_is_not_served_from_the_shared_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(plan_index, "_PAGES_CACHE", {})
    sha = "cd" * 32
    one, two = tmp_path / "one", tmp_path / "two"
    _write_pages(one, sha, 5)
    _write_pages(two, sha, 7)   # same plan, different reading (size differs)
    assert len(plan_index.pages_for(one, sha)) == 5
    assert len(plan_index.pages_for(two, sha)) == 7


