"""In-app announcements: audience targeting + dismiss-once."""
import announcements


def _tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(announcements, "_PATH", tmp_path / "announcements.json")


def test_targeted_announcement_only_reaches_audience(monkeypatch, tmp_path):
    _tmp(monkeypatch, tmp_path)
    announcements.add(title="Heads up", body="changes", audience=["Sam Estimator"], item_id="x1")
    assert [a["id"] for a in announcements.list_for("Sam Estimator")] == ["x1"]
    assert announcements.list_for("Lee Lead") == []        # not in audience


def test_everyone_when_audience_empty(monkeypatch, tmp_path):
    _tmp(monkeypatch, tmp_path)
    announcements.add(title="All", body="x", audience=[], item_id="x2")
    assert [a["id"] for a in announcements.list_for("Anyone")] == ["x2"]


def test_ack_dismisses_for_that_user_only(monkeypatch, tmp_path):
    _tmp(monkeypatch, tmp_path)
    announcements.add(title="t", body="b", audience=[], item_id="x3")
    assert announcements.ack("x3", "Sam Estimator") is True
    assert announcements.list_for("Sam Estimator") == []       # dismissed
    assert [a["id"] for a in announcements.list_for("Lee Lead")] == ["x3"]  # others still see it
    assert announcements.ack("nope", "x") is False               # unknown id


def test_add_is_idempotent_by_id(monkeypatch, tmp_path):
    _tmp(monkeypatch, tmp_path)
    announcements.add(title="v1", body="b", item_id="x4")
    announcements.add(title="v2", body="b2", item_id="x4")       # replace, not duplicate
    items = announcements.list_for("u")
    assert len(items) == 1 and items[0]["title"] == "v2"
