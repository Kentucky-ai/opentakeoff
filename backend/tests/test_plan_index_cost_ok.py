"""With a card on file the card is the OK (owner 2026-12-18): a set is read at once, except one read priced over $10,
which waits for one click on its price ("warn them if one index costs over $10"), asked per set. Model runs with a card
on file run without asking ("not ask anymore after theyve put in a card"), unless the company set its own amount.
Fictional sheets."""
import json

import pytest

import ka_account
import kentucky_ai
import plan_index
import plan_indexer_client as pic
from agent_core import settings as agent_settings
from test_os_free_readers import _account, client  # noqa: F401 - the shared fixture: a fictional two-sheet set
from test_plan_index_no_card import _files, _ledger

PRICES = {"drawing_page_usd": "0.05", "spec_page_usd": "0.03", "min_job_usd": "2.00"}


def _sending(monkeypatch):
    sent = []
    monkeypatch.setattr(pic, "STANDIN", None)
    monkeypatch.setattr(kentucky_ai, "require", lambda feature: None)
    monkeypatch.setattr(pic, "_start_job", lambda *a, **k: sent.append(a) or "job_1")
    monkeypatch.setattr(pic, "_run_job", lambda *a, **k: None)
    return sent


def _card(monkeypatch, on=True):
    b = {"card_on_file": on, "problem": "", "indexer": PRICES}
    monkeypatch.setattr(ka_account, "card_on_file", lambda force=False: on)
    monkeypatch.setattr(ka_account, "billing", lambda force=False: b)
    monkeypatch.setattr(ka_account, "billing_known", lambda: b)


@pytest.mark.plan_reading_locked
def test_with_a_card_a_set_under_10_is_read_at_once(client, monkeypatch):  # noqa: F811
    _account(monkeypatch, True)
    _card(monkeypatch)
    d, files = _files(client, monkeypatch)
    _ledger(d, files, None)
    monkeypatch.setattr(pic, "set_price_usd", lambda *a: 9.95)
    sent = _sending(monkeypatch)
    assert not pic.needs_cost_ok(d, files)
    pic.index_plans(client.pid, d, files, index_version=plan_index.INDEX_VERSION, graph_path=d / "g.json")
    assert len(sent) == 1 and pic.status(d, files)["state"] == "pending"


@pytest.mark.plan_reading_locked
def test_a_set_over_10_waits_for_one_click_then_is_read(client, monkeypatch):  # noqa: F811
    _account(monkeypatch, True)
    _card(monkeypatch)
    d, files = _files(client, monkeypatch)
    _ledger(d, files, None)
    monkeypatch.setattr(pic, "set_price_usd", lambda *a: 15.0)
    sent = _sending(monkeypatch)
    pic.index_plans(client.pid, d, files, index_version=plan_index.INDEX_VERSION, graph_path=d / "g.json")
    assert sent == [] and pic.status(d, files)["state"] == "needs_ok" and pic.waiting_for_cost_ok(d, files)
    assert pic.cost_ok_given(d)                                          # the click on its price
    assert not pic.needs_cost_ok(d, files) and pic.status(d, files)["state"] == "pending"
    pic.index_plans(client.pid, d, files, index_version=plan_index.INDEX_VERSION, graph_path=d / "g.json")
    assert len(sent) == 1


@pytest.mark.plan_reading_locked
def test_without_a_card_never_asked_here(client, monkeypatch):  # noqa: F811
    _account(monkeypatch, True)
    _card(monkeypatch, False)
    d, files = _files(client, monkeypatch)
    monkeypatch.setattr(pic, "set_price_usd", lambda *a: 50.0)
    assert not pic.needs_cost_ok(d, files)                               # the card form says the price instead


def test_older_callers_never_ask():
    assert pic.needs_cost_ok() is False


@pytest.mark.plan_reading_locked
def test_set_price_is_the_new_pages_at_the_platform_price(client, monkeypatch):  # noqa: F811
    _account(monkeypatch, True)
    _card(monkeypatch)
    d, files = _files(client, monkeypatch)
    monkeypatch.setattr(plan_index, "_new_pages", lambda *a: 300)
    assert pic.set_price_usd(d, files) == pytest.approx(15.0)
    monkeypatch.setattr(plan_index, "_new_pages", lambda *a: 10)
    assert pic.set_price_usd(d, files) == pytest.approx(2.0)          # the per-upload minimum


# ── models: the card is the OK ──
def _agent_file(tmp_path, monkeypatch, data=None):
    p = tmp_path / "agent_settings.json"
    if data is not None:
        p.write_text(json.dumps(data))
    monkeypatch.setattr(agent_settings, "_path", lambda: p)


def test_models_with_a_card_and_no_own_amount_run_without_asking(tmp_path, monkeypatch):
    _agent_file(tmp_path, monkeypatch)
    _card(monkeypatch)
    assert agent_settings.auto_approve_usd() == agent_settings.MAX_USD


def test_models_without_a_card_keep_the_default(tmp_path, monkeypatch):
    _agent_file(tmp_path, monkeypatch)
    _card(monkeypatch, False)
    assert agent_settings.auto_approve_usd() == agent_settings.DEFAULT_USD


def test_a_company_that_set_its_own_amount_keeps_it(tmp_path, monkeypatch):
    _agent_file(tmp_path, monkeypatch, {"auto_approve_usd_per_call": 0})
    _card(monkeypatch)
    assert agent_settings.auto_approve_usd() == 0.0


@pytest.mark.parametrize("card,own,want", [(True, None, 25), (False, None, 5), (True, 0, 0), (True, 1, 1)])
def test_displayed_approval_matches_enforcement(tmp_path, monkeypatch, card, own, want):
    _agent_file(tmp_path, monkeypatch, None if own is None else {"auto_approve_usd_per_call": own})
    _card(monkeypatch, card)
    assert agent_settings.read()["auto_approve_usd_per_call"] == agent_settings.auto_approve_usd() == want


def test_bad_settings_do_not_raise_approval_limit(tmp_path, monkeypatch):
    _agent_file(tmp_path, monkeypatch)
    _card(monkeypatch)
    for bad in ("{", "null", "[]"):
        agent_settings._path().write_text(bad)
        assert agent_settings.auto_approve_usd() == 0


@pytest.mark.parametrize("price,asks", [(9.99, False), (10.00, False), (10.01, True), (None, True), (0.0, False)])
def test_card_index_threshold(tmp_path, monkeypatch, price, asks):
    _card(monkeypatch)
    monkeypatch.setattr(pic, "set_price_usd", lambda *a: price)
    assert pic.needs_cost_ok(tmp_path, [{"name": "test.pdf", "sha256": "a" * 64}]) is asks


def test_an_unpriced_read_is_asked_without_a_price(monkeypatch):
    """Michael 2026-12-18: when the read cannot be priced, it waits for the click like a read over $10, and the ask names
    no price it does not know."""
    import ka_stacks
    import plan_index

    def broken(*a, **k):
        raise RuntimeError("no price")
    monkeypatch.setattr(ka_stacks, "indexer_quote", broken)
    detail = plan_index._cost_ok_detail(12, "p")
    assert detail["code"] == "cost_ok_required" and detail["quote"] is None
    assert "$10" not in detail["title"]
