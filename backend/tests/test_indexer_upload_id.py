"""Jobs sent together share one "upload" id, so the platform charges the Plan Indexer's minimum once for them (a set's
drawings and its spec book: 60 drawing pages + a 40-page spec book cost $4.20, never $3.00 + a $2.00 minimum)."""
import re

import plan_indexer_client as P


def test_a_job_started_while_another_runs_joins_its_upload(tmp_path):
    first = P.upload_id(tmp_path)
    assert re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", first)
    P._upload_opened(tmp_path, "ix_drawings")
    assert P.upload_id(tmp_path) == first            # the spec book starts while the drawings run: the same upload
    P._upload_opened(tmp_path, "ix_specs")
    P._upload_closed(tmp_path, "ix_drawings")
    assert P.upload_id(tmp_path) == first            # one of them still runs
    P._upload_closed(tmp_path, "ix_specs")
    later = P.upload_id(tmp_path)
    assert later != first                            # nothing running: an addendum next week is its own upload


def test_a_job_never_marked_ended_stops_holding_the_upload(tmp_path, monkeypatch):
    first = P.upload_id(tmp_path)
    P._upload_opened(tmp_path, "ix_lost")
    real = P.time.time
    monkeypatch.setattr(P.time, "time", lambda: real() + P._UPLOAD_STALE_S + 1)
    assert P.upload_id(tmp_path) != first
