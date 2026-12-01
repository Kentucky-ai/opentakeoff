"""A crash between starting a job and the ledger saying so: the next pass reuses that job (one job, one billed read) and
it stays the job this message started, so Undo still removes it. Fake Gmail, corpus mail, no model."""
import time

import pytest

import inbox
import store
from mail_ingest import apply as mapply, pipeline
from mailboxes import sync
from mailcorpus import generator
from test_mail_ingest_providers import env, _connect, _reads  # noqa: F401

PAT = {"name": "Pat Manager", "role": "precon_manager"}


def test_a_crash_after_the_job_was_started_is_recovered_without_a_second_job_or_read(env, monkeypatch):
    row = _connect("gmail")
    env.add(next(x for x in generator.generate("dev") if x["scenario"] == "gc_direct_invite")["msg"], "c1")
    real = mapply.apply

    def power_cut(*a, **k):
        real(*a, **k)
        raise SystemExit("power cut")                 # not an Exception: nothing catches it, the ledger keeps its lease
    monkeypatch.setattr(mapply, "apply", power_cut)
    sync.sync_mailbox(row["id"])
    with pytest.raises(SystemExit):
        pipeline.resume()
    (m,) = inbox.list_messages()["messages"]
    assert pipeline.status(m["id"])["state"] == "processing" and len(store.list_projects()) == 1
    monkeypatch.setattr(mapply, "apply", real)

    pipeline.resume()                                  # the lease has not expired: nobody else is touched
    assert pipeline.status(m["id"])["state"] == "processing"
    with inbox.connection() as conn:
        conn.execute("UPDATE ingest SET lease_until=?", (time.time() - 1,))
    pipeline.resume()
    st = pipeline.status(m["id"])
    assert st["state"] == "filed" and st["billed"] == 1
    assert st["applied"]["created"] is True            # was: filed to its own job as if it were an existing one
    assert len(store.list_projects()) == 1 and len(_reads()) == 1

    pipeline.undo(m["id"], PAT)                        # so Undo removes the job this message started
    assert store.list_projects() == [] and pipeline.status(m["id"])["state"] == "undone"


def test_a_crash_right_after_a_message_is_stored_still_leaves_it_queued_to_be_read(env, monkeypatch):
    row = _connect("gmail")
    env.add(next(x for x in generator.generate("dev") if x["scenario"] == "gc_direct_invite")["msg"], "s1")

    def power_cut(mid, raw):
        raise SystemExit("power cut")                 # after the message row is in, before anything else is written
    real = pipeline.keep_raw
    monkeypatch.setattr(pipeline, "keep_raw", power_cut)
    with pytest.raises(SystemExit):
        sync.sync_mailbox(row["id"])
    monkeypatch.setattr(pipeline, "keep_raw", real)
    (m,) = inbox.list_messages()["messages"]
    assert pipeline.status(m["id"])["state"] == "pending"      # was: stored, no ledger row, never read, skipped as a duplicate
    assert sync.sync_mailbox(row["id"])["kept"] == 0            # the provider lists it again: still one copy
    pipeline.resume()
    assert pipeline.status(m["id"])["state"] == "filed" and len(_reads()) == 1 and len(store.list_projects()) == 1
