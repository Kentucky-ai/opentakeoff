"""Parallel MCP calls sometimes answered 403 "'Local estimator' is not on the roster" (found when load_plan and count_marks
began reading sheets several at a time): deps._reload_roster emptied config.ROSTER and then refilled it, and a request
that looked in between found nobody. The reload now writes the current seats first and drops the gone ones after."""
import threading

import config
import deps
import otp_users


def test_a_reload_never_shows_an_empty_roster(monkeypatch):
    monkeypatch.setattr(otp_users, "roster", lambda: {"Local estimator": "estimator", "Second": "lead"})
    saved = dict(config.ROSTER)
    config.ROSTER.clear()
    config.ROSTER.update({"Local estimator": "estimator", "Gone": "estimator"})
    missed = []
    stop = threading.Event()

    def reader():
        while not stop.is_set():
            if "Local estimator" not in config.ROSTER:
                missed.append(1)

    threads = [threading.Thread(target=reader) for _ in range(4)]
    for t in threads:
        t.start()
    try:
        for _ in range(3000):
            deps._reload_roster()
    finally:
        stop.set()
        for t in threads:
            t.join()
        config.ROSTER.clear()
        config.ROSTER.update(saved)
    assert not missed, f"{len(missed)} lookups found the seat missing during a reload"


def test_the_roster_is_whole_while_the_seats_are_read(monkeypatch):
    """Reading the seats is the slow part (a file): the old reload had already emptied the roster by then."""
    seen = []

    def seats():
        seen.append(dict(config.ROSTER))
        return {"Local estimator": "estimator"}

    monkeypatch.setattr(otp_users, "roster", seats)
    saved = dict(config.ROSTER)
    config.ROSTER.clear()
    config.ROSTER.update({"Local estimator": "estimator"})
    try:
        deps._reload_roster()
    finally:
        config.ROSTER.clear()
        config.ROSTER.update(saved)
    assert seen == [{"Local estimator": "estimator"}], "the roster was emptied before the seats were read"


def test_a_reload_drops_seats_that_are_gone(monkeypatch):
    monkeypatch.setattr(otp_users, "roster", lambda: {"Kept": "lead"})
    saved = dict(config.ROSTER)
    config.ROSTER.clear()
    config.ROSTER.update({"Kept": "estimator", "Gone": "estimator"})
    try:
        deps._reload_roster()
        assert dict(config.ROSTER) == {"Kept": "lead"}
    finally:
        config.ROSTER.clear()
        config.ROSTER.update(saved)
