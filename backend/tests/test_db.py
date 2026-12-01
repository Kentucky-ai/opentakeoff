"""Postgres plumbing is optional; actual transactions/migrations use Postgres 17."""
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

psycopg = pytest.importorskip("psycopg")   # optional driver: a files-only venv skips these
from psycopg import sql  # noqa: E402
from psycopg.conninfo import make_conninfo  # noqa: E402

import db  # noqa: E402


@pytest.fixture
def database(monkeypatch):
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        pytest.skip("DATABASE_URL is unset")
    from collab import team_gate
    if not team_gate.available():
        pytest.skip("Postgres holds a Team workspace; the open-source build has no Team code (collab.team)")
    schema = "otp_test_" + uuid.uuid4().hex
    db.close()
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("create schema {}").format(sql.Identifier(schema)))
        monkeypatch.setenv("DATABASE_URL", make_conninfo(url, options=f"-c search_path={schema}"))
        try:
            yield
        finally:
            db.close()
            admin.execute(sql.SQL("drop schema {} cascade").format(sql.Identifier(schema)))


def test_files_only_never_opens_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    # db imports the driver lazily (get_pool), so the pool class is patched where it is imported from
    monkeypatch.setattr("psycopg_pool.ConnectionPool", lambda *a, **kw: pytest.fail("connected without DATABASE_URL"))
    assert not db.enabled()
    assert db.migrate() == []
    with pytest.raises(RuntimeError, match="disabled"):
        with db.transaction():
            pytest.fail("entered a disabled database transaction")


def test_pool_reused_and_closed(database):
    first = db.get_pool()
    assert db.get_pool() is first
    db.close()
    assert first.closed
    assert db.get_pool() is not first


def test_transaction_commit_and_rollback(database):
    with db.transaction() as conn:
        conn.execute("create table example (id integer primary key)")
        conn.execute("insert into example values (1)")
    with pytest.raises(ValueError, match="abort"):
        with db.transaction() as conn:
            conn.execute("insert into example values (2)")
            raise ValueError("abort")
    with db.transaction() as conn:
        assert conn.execute("select id from example order by id").fetchall() == [{"id": 1}]


def test_nested_transaction_uses_savepoint(database):
    with db.transaction() as outer:
        outer.execute("create table example (id integer primary key)")
        outer.execute("insert into example values (1)")
        with pytest.raises(ValueError):
            with db.transaction() as inner:
                assert inner is outer
                inner.execute("insert into example values (2)")
                raise ValueError("abort nested")
        outer.execute("insert into example values (3)")
    with db.transaction() as conn:
        assert conn.execute("select id from example order by id").fetchall() == [{"id": 1}, {"id": 3}]


def test_after_commit_callbacks_coalesce_and_follow_rollback(database):
    seen = []
    with db.transaction():
        db.after_commit("project", lambda: seen.append("first"))
        with pytest.raises(ValueError):
            with db.transaction():
                db.after_commit("project", lambda: seen.append("aborted replacement"))
                db.after_commit("other", lambda: seen.append("aborted addition"))
                raise ValueError("abort")
        assert seen == []
        db.after_commit("project", lambda: seen.append("committed replacement"))
    assert seen == ["committed replacement"]
    with pytest.raises(ValueError):
        with db.transaction():
            db.after_commit("project", lambda: seen.append("aborted outer"))
            raise ValueError("abort")
    assert seen == ["committed replacement"]


def test_threaded_transactions_have_isolated_connections(database):
    with db.transaction() as conn:
        conn.execute("create table example (id integer primary key)")
    ready = threading.Barrier(4)

    def insert(index):
        with db.transaction() as conn:
            ready.wait(timeout=10)
            conn.execute("insert into example values (%s)", (index,))
            return conn.execute("select pg_backend_pid() as pid").fetchone()["pid"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        pids = list(pool.map(insert, range(4)))
    assert len(set(pids)) == 4
    with db.transaction() as conn:
        assert conn.execute("select count(*) as n from example").fetchone()["n"] == 4


def test_migrations_order_and_repeat(database, tmp_path):
    (tmp_path / "0002_second.sql").write_text("insert into example values (2);")
    (tmp_path / "0001_first.sql").write_text("create table example (id integer primary key); insert into example values (1);")
    assert db.migrate(tmp_path) == ["0001_first.sql", "0002_second.sql"]
    assert db.migrate(tmp_path) == []
    with db.transaction() as conn:
        assert conn.execute("select id from example order by id").fetchall() == [{"id": 1}, {"id": 2}]
        assert len(conn.execute("select * from schema_migrations").fetchall()) == 2


def test_failed_migration_rolls_back_and_can_be_fixed(database, tmp_path):
    (tmp_path / "0001_first.sql").write_text("create table example (id integer primary key);")
    bad = tmp_path / "0002_bad.sql"
    bad.write_text("insert into missing_table values (1);")
    with pytest.raises(psycopg.errors.UndefinedTable):
        db.migrate(tmp_path)
    with db.transaction() as conn:
        assert conn.execute("select to_regclass('example') as name").fetchone()["name"] is None
        assert conn.execute("select to_regclass('schema_migrations') as name").fetchone()["name"] is None
    bad.write_text("insert into example values (1);")
    assert len(db.migrate(tmp_path)) == 2


def test_applied_migrations_are_immutable(database, tmp_path):
    first = tmp_path / "0001_first.sql"
    first.write_text("create table example (id integer primary key);")
    db.migrate(tmp_path)
    first.write_text("drop table example;")
    with pytest.raises(RuntimeError, match="Previously applied migration changed"):
        db.migrate(tmp_path)
    with db.transaction() as conn:
        assert conn.execute("select count(*) as n from example").fetchone()["n"] == 0


@pytest.mark.parametrize("names", [("bad.sql",), ("0001_one.sql", "0001_two.sql")])
def test_invalid_migration_names_refused(database, tmp_path, names):
    for name in names:
        (tmp_path / name).write_text("select 1;")
    with pytest.raises(RuntimeError, match="Invalid or duplicate"):
        db.migrate(tmp_path)


def test_concurrent_migrations_run_once(database, tmp_path):
    (tmp_path / "0001_first.sql").write_text("create table example (id integer primary key); insert into example values (1);")
    ready = threading.Barrier(4)

    def migrate(_):
        ready.wait(timeout=10)
        return db.migrate(tmp_path)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(migrate, range(4)))
    assert sum(len(result) for result in results) == 1
    with db.transaction() as conn:
        assert conn.execute("select count(*) as n from example").fetchone()["n"] == 1


def test_concurrent_migrations_across_processes_run_once(database, tmp_path):
    """Two separate OS processes (two app replicas booting together): the advisory lock
    makes the second wait for the first, then see the migration as applied."""
    import json
    import subprocess
    import sys
    from pathlib import Path

    (tmp_path / "0001_slow.sql").write_text(
        "create table example (id integer primary key); select pg_sleep(1.5); insert into example values (1);")
    code = "import json, sys, db; from pathlib import Path; print(json.dumps(db.migrate(Path(sys.argv[1]))))"
    backend = Path(__file__).resolve().parents[1]
    procs = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], cwd=backend, env=os.environ.copy(),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    outputs = [p.communicate(timeout=60) for p in procs]
    assert [p.returncode for p in procs] == [0, 0], outputs
    applied = [json.loads(out.strip().splitlines()[-1]) for out, _ in outputs]
    assert sorted(applied) == [[], ["0001_slow.sql"]], applied
    with db.transaction() as conn:
        assert conn.execute("select count(*) as n from example").fetchone()["n"] == 1
