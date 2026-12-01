"""Opening an initialized WAL queue is a read even while a job updates status."""
from concurrent.futures import ThreadPoolExecutor
import threading

import background_jobs
import config


def test_concurrent_first_connections_create_one_usable_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    def tables(_):
        with background_jobs.connection() as connection:
            return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(tables, range(36)))
    assert all({"pdf_jobs", "pdf_job_checkpoints"} <= names for names in results)


def test_opening_existing_queue_does_not_request_schema_write_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    with background_jobs.connection():
        pass
    writing, release = threading.Event(), threading.Event()
    def writer():
        with background_jobs.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            writing.set()
            assert release.wait(5), "fixture writer release timed out"
            connection.execute("COMMIT")
    with ThreadPoolExecutor(max_workers=2) as pool:
        active = pool.submit(writer)
        assert writing.wait(5)
        try:
            def read():
                with background_jobs.connection() as connection:
                    return connection.execute("SELECT count(*) FROM pdf_jobs").fetchone()[0]
            assert pool.submit(read).result(timeout=2) == 0
        finally:
            release.set()
        active.result(timeout=5)
