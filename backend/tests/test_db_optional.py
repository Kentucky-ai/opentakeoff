"""Postgres is optional: with DATABASE_URL unset the app must boot without psycopg installed.

main.py's startup hook imports db on every boot. db.py used to import psycopg/psycopg_pool at
module top, so a files-only venv without the driver crashed at startup. Runs whether or not
psycopg is installed: the driver is made unimportable through sys.modules.
"""
import importlib
import sys

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def no_driver(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    for name in list(sys.modules):
        if name == "db" or name.split(".")[0] in ("psycopg", "psycopg_pool", "psycopg_binary"):
            monkeypatch.delitem(sys.modules, name)
    for name in ("psycopg", "psycopg.rows", "psycopg_pool"):
        monkeypatch.setitem(sys.modules, name, None)   # `import psycopg` now raises ImportError
    yield
    sys.modules.pop("db", None)                       # the next importer gets a clean module


def test_files_only_startup_needs_no_postgres_driver(no_driver):
    import main

    with TestClient(main.app) as client:              # runs the startup hooks, db.migrate included
        assert client.get("/api/health").status_code == 200
    db = importlib.import_module("db")
    assert db.enabled() is False and db.migrate() == []


def test_a_configured_database_without_the_driver_fails_loudly(no_driver, monkeypatch):
    db = importlib.import_module("db")
    monkeypatch.setenv("DATABASE_URL", "postgresql://synthetic@127.0.0.1:1/none")
    with pytest.raises(ImportError):
        db.get_pool()
