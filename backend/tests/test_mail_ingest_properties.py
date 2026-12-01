"""Properties of mail ingestion (Hypothesis): dates in every style read back to the same clock, the reader never
crashes or invents a job on arbitrary mail, a filing is always one of the jobs it was shown, and any interleaving of
redeliveries, re-reads and resumes reads, files and bills a message exactly once."""
import random
from datetime import datetime, timedelta

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st
from zoneinfo import ZoneInfo

from mail_ingest import decide, text, when
from mailcorpus import dates, generator, mime, mutate, newsys

ZONES = sorted(dates.FAMILY)
STATE_OF = {z: st_ for _c, st_, z in __import__("mailcorpus.entities", fromlist=["CITIES"]).CITIES}


@settings(max_examples=400, deadline=None)
@given(st.sampled_from(ZONES), st.integers(0, 400), st.sampled_from([(9, 0), (10, 30), (12, 0), (14, 0), (17, 45), (0, 30)]),
       st.sampled_from([s for s in dates.STYLES if s not in (dates.s_casual,)]), st.integers(0, 10 ** 6))
def test_every_date_style_reads_back_to_the_same_clock(zone, day, hm, style, seed):
    d = datetime(2026, 9, 1) + timedelta(days=day)
    dt = dates.aware(d.year, d.month, d.day, hm[0], hm[1], zone)
    rng = random.Random(seed)
    written = style(dt, zone, rng)
    w = when.parse(f"Bids due {written}", zone_hint=zone, state=STATE_OF.get(zone, ""))
    assert w is not None and w.day == dt.date(), written
    assert w.at == dt.timetz().replace(tzinfo=None), written
    got = w.aware()
    assert got is not None and got.utcoffset() == dt.utcoffset(), (written, w.zone)


@settings(max_examples=150, deadline=None)
@given(st.integers(1, 12), st.integers(1, 28), st.integers(0, 23), st.sampled_from(ZONES))
def test_a_date_without_a_year_is_the_next_one_after_the_mail(month, dayn, hour, zone):
    ref = datetime(2026, 11, 20, tzinfo=ZoneInfo("UTC"))
    w = when.parse(f"due {month}/{dayn} at {hour % 12 or 12}:00 {'pm' if hour >= 12 else 'am'}", ref=ref, zone_hint=zone)
    got = w.day
    assert ref.date() - timedelta(days=46) <= got <= ref.date() + timedelta(days=321)


printable = st.text(st.characters(blacklist_categories=("Cs",)), max_size=600)


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(printable, printable, st.sampled_from(["a@b.test", "Bids <notifications@buildingconnected.com>",
                                              "x@planhub-secure.test", "", "not an address"]))
def test_the_reader_never_crashes_and_never_files_to_a_job_it_was_not_shown(subject, body, sender):
    v = text.build(subject=subject, sender=sender, text=body)
    jobs = [{"id": "p1", "name": subject[:30] or "Riverside Clinic", "project_number": "", "gc": "", "gc_email": "",
             "address": "", "refs": []}]
    d = decide.decide(v, jobs)
    assert d.kind in decide.classify.KINDS
    assert d.job in (None, "new", "p1")
    if d.kind == "other":
        assert d.job is None or d.ask
    if d.job == "new" and not d.ask:
        assert d.fields.get("project_name")       # a job is never started without a name to start it with


CORPUS = generator.generate("dev")


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.sampled_from(CORPUS), st.sampled_from(mutate.KINDS), st.integers(0, 10 ** 6))
def test_a_mutated_message_is_never_filed_to_a_job_it_is_not_about(example, kind, seed):
    e = mutate.mutate(example, kind, random.Random(seed))
    p = newsys.predict(e, mode="rules+ml")
    if not p["ask"]:
        assert p["job"] == e["label"]["job"] or (p["job"] is None and e["label"]["job"] is None), (e["id"], p["why"])


@settings(max_examples=200, deadline=None)
@given(st.sampled_from(CORPUS))
def test_phishing_never_starts_a_job(example):
    if example["label"]["fields"].get("sub") != "phishing" and example["scenario"] != "phishing":
        return
    p = newsys.predict(example, mode="rules+ml")
    assert p["job"] is None


@settings(max_examples=100, deadline=None)
@given(st.text(max_size=80))
def test_cleaning_a_subject_twice_changes_nothing(s):
    once = text.clean_subject(s)
    assert text.clean_subject(once) == once


# ── exactly once, under any interleaving ────────────────────────────────────

@pytest.fixture
def ws(tmp_path, monkeypatch, paid):
    import config
    import inbox
    import plan_index
    import store
    from mail_ingest import pipeline
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(plan_index, "schedule", lambda pid: None)
    monkeypatch.setattr(pipeline, "_llm", lambda: None)
    monkeypatch.setattr(inbox, "_ask", lambda *a, **k: None)
    paid("mail_ingestion")
    return tmp_path


INVITES = [e for e in CORPUS if e["scenario"] in ("bc_invite", "gc_direct_invite", "procore_invite")][:6]


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.sampled_from(INVITES), st.lists(st.sampled_from(["deliver", "deliver_other_box", "process", "resume",
                                                           "route", "crash"]), min_size=1, max_size=12))
def test_any_interleaving_reads_files_and_bills_a_message_once(ws, example, ops):
    import shutil
    import time
    import inbox
    import kentucky_ai
    import store
    from mail_ingest import pipeline
    from mailboxes import sync
    shutil.rmtree(ws / "inbox", ignore_errors=True)
    shutil.rmtree(ws / "usage", ignore_errors=True)
    shutil.rmtree(ws / "projects", ignore_errors=True)
    box = {"id": "mb1", "provider": "gmail", "address": "estimating@bluegrassfloor.test", "owner_name": "", "shared": 1}
    raw = mime.to_mime(example["msg"])
    mid = None
    for op in ["deliver"] + ops:
        if op in ("deliver", "deliver_other_box"):
            got = sync.store_message({**box, "id": "mb2"} if op == "deliver_other_box" else box,
                                     mime.meta(example["msg"], "g1"), raw)
            mid = mid or got
            assert got is None or got == mid
        elif op == "process":
            pipeline.process(mid)
        elif op == "resume":
            pipeline.resume()
        elif op == "route":
            inbox.read_and_route(mid)
        elif op == "crash":
            if pipeline._claim(mid):        # a worker took it and died: its lease runs out
                with inbox.connection() as conn:
                    conn.execute("UPDATE ingest SET lease_until=? WHERE message_id=?", (time.time() - 1, mid))
    pipeline.resume()
    reads = [e for e in kentucky_ai.usage_events() if e["feature"] == "mail_ingestion"]
    started = [p for p in store.list_projects() if (p.get("from_inbox") or {}).get("message_id") == mid]
    assert len(reads) == 1
    assert pipeline.status(mid)["state"] in ("filed", "asked")
    assert len(started) == (1 if pipeline.status(mid)["state"] == "filed" else 0)
