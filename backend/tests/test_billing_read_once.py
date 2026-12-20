"""Tester 2026-12-15: in the Marketplace the Billing tab sat on its skeletons for 10-25 s. The platform's catalogue
(GET /api/ka/app/stacks/, which carries the card check) can take that long, and the app asked it again on top of every read
still on its way: the card form's watch every 4 s, the Stack Shelf's every 3 s, each surface's card check. The platform's own
Billing page in the pane waited behind them. Now there is one read at a time: a minute-old answer comes at once and is asked
again behind it, and every other caller waits for the read on its way. Fictional fixtures only."""
import threading
import time

import pytest

import ka_account

BODY = {"billing": {"card_on_file": False}, "stacks": [
    {"key": "balanced", "featured": True, "items": [{"kind": "extension", "key": "plan-indexer"}]}]}


@pytest.fixture
def slow(monkeypatch):
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "1")
    monkeypatch.setattr(ka_account, "signed_in", lambda: True)
    gate, calls = threading.Event(), []

    def authorized(method, path, body=None):
        calls.append(path)
        gate.wait(5)
        return 200, {**BODY, "billing": {"card_on_file": len(calls) > 1}}

    monkeypatch.setattr(ka_account, "authorized", authorized)
    ka_account.forget_billing(person_changed=True)
    yield gate, calls
    gate.set()
    for _ in range(50):
        if ka_account._billing_read is None:
            break
        time.sleep(0.02)
    ka_account.forget_billing(person_changed=True)


def test_reads_on_their_way_are_shared_never_sent_again(slow):
    gate, calls = slow
    got = []
    askers = [threading.Thread(target=lambda: got.append(ka_account.billing(force=True))) for _ in range(4)]
    askers.append(threading.Thread(target=lambda: got.append(ka_account.catalogue(force=True))))
    for t in askers:
        t.start()
        time.sleep(0.02)
    time.sleep(0.1)
    gate.set()
    for t in askers:
        t.join(5)
    assert calls == ["app/stacks/"]                 # five callers, one platform read
    assert len(got) == 5 and all(g is not None for g in got)
    assert ka_account.catalogue()["stacks"][0]["key"] == "balanced"


def test_a_minute_old_answer_comes_at_once_and_is_asked_again_behind_it(slow, monkeypatch):
    gate, calls = slow
    gate.set()
    assert ka_account.billing()["card_on_file"] is False and calls == ["app/stacks/"]
    gate.clear()
    with ka_account._lock:
        ka_account._billing["at"] -= ka_account.BILLING_TTL_S + 1     # a minute later
    t0 = time.monotonic()
    assert ka_account.billing()["card_on_file"] is False                 # the last answer, at once
    assert time.monotonic() - t0 < 1.0
    assert ka_account.billing()["card_on_file"] is False                 # still at once while the new read is on its way
    gate.set()
    for _ in range(100):
        if ka_account._billing_read is None:
            break
        time.sleep(0.02)
    assert calls == ["app/stacks/", "app/stacks/"]
    assert ka_account.billing()["card_on_file"] is True                  # the new answer, once it came


def test_the_shelf_reads_the_shared_catalogue(slow, monkeypatch):
    from fastapi.testclient import TestClient

    import main
    gate, calls = slow
    gate.set()
    import kentucky_link
    monkeypatch.setattr(kentucky_link, "rows", lambda: [])
    got = TestClient(main.app).get("/api/marketplace/stacks").json()
    assert got["source"] == "platform" and got["billing"]["card_on_file"] is False and calls == ["app/stacks/"]
    assert ka_account.billing()["card_on_file"] is False and calls == ["app/stacks/"]   # the card check kept from that read


def test_a_read_on_its_way_when_the_answer_is_forgotten_is_not_kept(slow):
    """A model run used a free sheet (kentucky_ai forgets the billing answer) while a read begun before it was on its way:
    the next look asks anew, and the older read's answer is not kept over it."""
    gate, calls = slow
    gate.set()
    ka_account.billing()
    gate.clear()
    with ka_account._lock:
        ka_account._billing["at"] -= ka_account.BILLING_TTL_S + 1
    ka_account.billing()                                    # the last answer at once; a read behind it, held at the gate
    assert len(calls) == 2
    ka_account.forget_billing()                             # the run ended
    late = threading.Thread(target=lambda: ka_account.billing())
    late.start()
    time.sleep(0.1)
    assert len(calls) == 3                                  # asked anew, not waiting on the read begun before the run
    gate.set()
    late.join(5)
    for _ in range(100):
        if ka_account._billing_read is None:
            break
        time.sleep(0.02)
    with ka_account._lock:
        assert ka_account._billing["value"]["card_on_file"] is True and ka_account._billing["at"] > 0
