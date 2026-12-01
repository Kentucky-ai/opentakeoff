"""Pass 2 (crash and recovery): a workspace database that is not a database is set aside once, a new one starts, and the
person is told; it used to fail every query for ever (the job poller logged a traceback each cycle, the Inbox answered
"internal error") with no word to the person."""
import sqlite3

import pytest

import announcements
import background_jobs
import config
import contacts
import inbox
import sqlite_guard


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(announcements, "_PATH", tmp_path / "announcements.json")
    sqlite_guard.forget()
    yield
    sqlite_guard.forget()


def _notes():
    return [a["title"] for a in announcements.list_for("")]


def _garbage(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"this is not a database " * 400)


def test_a_garbage_job_list_is_set_aside_and_work_continues():
    path = config.WORKSPACE_DIR / ".background_jobs.sqlite3"
    _garbage(path)
    with background_jobs.connection() as conn:
        assert conn.execute("SELECT count(*) FROM pdf_jobs").fetchone()[0] == 0
    kept = list(config.WORKSPACE_DIR.glob(".background_jobs.sqlite3.damaged-*"))
    assert len(kept) == 1 and kept[0].read_bytes().startswith(b"this is not a database")
    assert "The background job list was damaged" in _notes()
    with background_jobs.connection():       # the second use does not set anything else aside
        pass
    assert len(list(config.WORKSPACE_DIR.glob(".background_jobs.sqlite3.damaged-*"))) == 1


def test_a_garbage_inbox_and_contacts_database_start_fresh():
    _garbage(inbox.root() / "inbox.sqlite3")
    with inbox.connection() as conn:   # noqa: F841
        pass
    _garbage(contacts._path())
    contacts.connection().close()
    assert {"The Inbox database was damaged", "The contacts database was damaged"} <= set(_notes())


def test_a_database_with_a_torn_page_is_set_aside(tmp_path):
    path = config.WORKSPACE_DIR / "contacts.sqlite3"
    contacts.connection().close()
    sqlite_guard.forget()
    raw = bytearray(path.read_bytes())
    for i in range(4096, min(len(raw), 4096 * 3)):   # trample the table pages, keep the header
        raw[i] = 0xFF
    path.write_bytes(bytes(raw))
    contacts.connection().close()
    assert "The contacts database was damaged" in _notes()


def test_a_good_database_and_a_locked_one_are_left_alone():
    contacts.connection().close()
    sqlite_guard.forget()
    holder = sqlite3.connect(contacts._path(), timeout=1, isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        assert sqlite_guard.ensure_sound(contacts._path(), what="The contacts database") is False   # busy is not damage
    finally:
        holder.close()
    assert not list(config.WORKSPACE_DIR.glob("contacts.sqlite3.damaged-*")) and _notes() == []
