"""Mail ingestion on every operating system the local app runs on: no time-zone database (Windows without tzdata)
still gives every bid date its zone and offset, Windows-style line endings and paths read the same."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from mail_ingest import text, when
from mailcorpus import generator, mime, newsys


def test_without_a_time_zone_database_every_us_zone_keeps_its_offsets(monkeypatch):
    def missing(name):
        raise ZoneInfoNotFoundError(name)
    real = ZoneInfo
    monkeypatch.setattr(when, "ZoneInfo", missing)
    start = datetime(2026, 1, 1, 1, 30)
    for name in when.US_ZONES:
        z = when.tz(name)
        assert isinstance(z, when.USZone)
        for h in range(0, 24 * 800, 7):          # two years, every 7 hours: both changes, both directions
            d = start + timedelta(hours=h)
            assert d.replace(tzinfo=z).utcoffset() == d.replace(tzinfo=real(name)).utcoffset(), (name, d)


def test_a_bid_date_reads_the_same_without_a_time_zone_database(monkeypatch):
    def missing(name):
        raise ZoneInfoNotFoundError(name)
    ex = [e for e in generator.generate("dev")[:150] if e["label"]["kind"] == "bid_invite"]
    want = {e["id"]: newsys.predict(e, mode="rules")["fields"].get("bid_due") for e in ex}
    monkeypatch.setattr(when, "ZoneInfo", missing)
    got = {e["id"]: newsys.predict(e, mode="rules")["fields"].get("bid_due") for e in ex}
    assert got == want and any(v and v[-6] in "+-" for v in got.values())


def test_crlf_mail_reads_like_lf_mail():
    e = next(x for x in generator.generate("dev") if x["scenario"] == "gc_direct_invite")
    raw = mime.to_mime(e["msg"])
    crlf = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    a, b = text.from_mime(raw), text.from_mime(crlf)
    assert a.subject == b.subject and a.body.replace("\r", "") == b.body.replace("\r", "")
