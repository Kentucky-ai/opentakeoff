"""A busy mailbox: more mail than one pass may page through. Nothing is lost and nothing is listed again forever."""
import copy
import time

import inbox
from mail_ingest import pipeline
from mailboxes import store as mstore, sync, outlook
from mailcorpus import generator
from test_mail_ingest_providers import env, _connect, _reads  # noqa: F401


def _many(n: int) -> list[dict]:
    base = next(e for e in generator.generate("dev") if e["scenario"] == "gc_direct_invite")["msg"]
    out = []
    for i in range(n):
        m = copy.deepcopy(base)
        m["message_id"] = f"<bulk-{i}@gc.test>"
        m["subject"] = f"Bid Request {i:04d}"
        m["attachments"] = []
        out.append(m)
    return out


def test_an_outlook_mailbox_past_the_page_limit_is_read_in_full_across_passes(env, monkeypatch):
    fake = env
    n = outlook.MAX_PAGES * 50 + 130                       # 1130 messages: 23 pages of 50
    for i, m in enumerate(_many(n)):
        fake.add(m, f"b{i:05d}")
    row = _connect("outlook")
    seen = 0
    for _ in range(4):
        out = sync.sync_mailbox(row["id"])
        assert "error" not in out
        seen += out["kept"]
        if seen >= n:
            break
    with inbox.connection() as conn:
        stored = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    assert stored == n, f"{stored} of {n} stored"            # was: the first 1000, again and again
    assert mstore.get(row["id"])["cursor"].startswith("https://graph.microsoft.com/")
    again = sync.sync_mailbox(row["id"])
    assert again["kept"] == 0                                 # caught up: the next pass lists only what is new


def _gmail_calls(fake, rx):
    import re
    return [c for c in fake.calls if re.search(rx, c[2])]


def test_a_gmail_first_pass_past_the_page_limit_is_read_in_full_across_passes(env):
    from mailboxes import gmail
    fake = env
    n = gmail.MAX_PAGES * 100 + 60                          # more than one pass lists
    for i, m in enumerate(_many(n)):
        fake.add(m, f"g{i:05d}")
    row = _connect("gmail")
    total = 0
    for _ in range(4):
        out = sync.sync_mailbox(row["id"])
        assert "error" not in out, out
        total += out["kept"]
    with inbox.connection() as conn:
        stored = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    assert stored == n, f"{stored} of {n} stored"            # was: the newest 500; the rest never seen
    assert mstore.get(row["id"])["cursor"].isdigit()         # caught up: the position is Gmail's history id again
    assert sync.sync_mailbox(row["id"])["kept"] == 0


def test_a_message_deleted_before_it_is_read_does_not_restart_the_whole_backfill(env):
    fake = env
    for i, m in enumerate(_many(6)):
        fake.add(m, f"d{i}")
    row = _connect("gmail")
    sync.sync_mailbox(row["id"])
    base_lists = len(_gmail_calls(fake, r"/messages$"))
    for i, m in enumerate(_many(12)[6:], start=6):
        fake.add(m, f"d{i}")
    fake.deleted.add("d7")                                  # a message the person deleted before the next pass
    out = sync.sync_mailbox(row["id"])
    assert "error" not in out and out["kept"] == 5          # d6, d8..d11
    assert len(_gmail_calls(fake, r"/messages$")) == base_lists   # was: a full re-list, as if Gmail had lost our place


def test_recovery_after_a_long_outage_reads_back_to_the_last_good_pass_not_the_last_attempt(env):
    """Every failed pass (provider unreachable) used to stamp last_sync = now, so after an outage longer than Gmail keeps
    history the read-back started from the last ATTEMPT (3 days) and mail from the outage was skipped for good."""
    import time
    import httpx
    from mailboxes import http as mhttp
    fake = env
    for i, m in enumerate(_many(4)):
        fake.add(m, f"o{i}")
    row = _connect("gmail")
    assert sync.sync_mailbox(row["id"])["kept"] == 4                       # a good pass
    twelve_days = time.time() - 12 * 86400
    mstore.update(row["id"], last_ok=twelve_days, last_sync=twelve_days)    # ... twelve days ago
    up = mhttp.TRANSPORT

    def down(request):
        raise httpx.ConnectError("offline")
    mhttp.TRANSPORT = httpx.MockTransport(down)
    try:
        for _ in range(3):                                                  # the app keeps trying while the network is out
            assert sync.sync_mailbox(row["id"])["error"] == "unreachable"
    finally:
        mhttp.TRANSPORT = up
    assert sync.backfill_days(mstore.get(row["id"])) >= 13                  # was 3: from the last attempt
    assert mstore.get(row["id"])["last_sync"] > twelve_days + 86400         # "last checked" still shows the attempt


def test_a_workspace_from_before_last_ok_gets_the_column_and_keeps_its_mailboxes(tmp_path, monkeypatch):
    import sqlite3
    import config
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    (tmp_path / "inbox").mkdir()
    old = sqlite3.connect(tmp_path / "inbox" / "inbox.sqlite3")
    old.execute("CREATE TABLE mailboxes (id TEXT PRIMARY KEY, provider TEXT NOT NULL, address TEXT NOT NULL, owner TEXT NOT NULL DEFAULT '',"
                " owner_name TEXT NOT NULL DEFAULT '', shared INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, cursor TEXT NOT NULL DEFAULT '',"
                " last_sync REAL, last_error TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'connected', filter_mode TEXT NOT NULL DEFAULT 'job',"
                " filter_label TEXT NOT NULL DEFAULT '', filter_label_name TEXT NOT NULL DEFAULT '', kept INTEGER NOT NULL DEFAULT 0, skipped INTEGER NOT NULL DEFAULT 0)")
    old.execute("INSERT INTO mailboxes (id, provider, address, created_at, last_sync, cursor) VALUES ('mbx_0123456789abcdef','gmail','a@b.test',1,100,'42')")
    old.commit()
    old.close()
    row = mstore.get("mbx_0123456789abcdef")
    assert row["cursor"] == "42" and row["last_ok"] is None
    assert sync.backfill_days(row) == sync.MAX_BACKFILL_DAYS                # an old row falls back to its last_sync, as before
    mstore.update("mbx_0123456789abcdef", last_ok=time.time())
    assert sync.backfill_days(mstore.get("mbx_0123456789abcdef")) == sync.RESTART_DAYS
