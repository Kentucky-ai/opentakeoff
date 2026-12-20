"""A company with the Plan Indexer in My models but no card on file (launch blocker 2026-12-02, first-run audit): the app sent
the set to the Plan Indexer on its own, the platform refused it for no card, and the refusal took the FREE reading away:
Documents read "No drawing sheets yet", the sheet numbers were lost, and the printed scale and the page text answered 503.

Now a refused or failed paid job never touches the free reading (plan_index.free_reading, os_reading.use(project_id)), the
app checks the card before it sends anything on its own (ka_account.card_on_file), and the summary offers this set's price
with "Add a card" (state "locked", locked.code "card_required") instead of a failure. Fictional sheets only."""
import time

import pytest

import chat_runtime
import ka_account
import ka_stacks
import kentucky_ai
import os_reading
import plan_index
import plan_indexer_client as pic
import store
from test_os_free_readers import _account, _agent, client  # noqa: F401 - the shared fixture: a fictional two-sheet set


def _files(c, monkeypatch=None):
    """The set's folder and files, once the upload's own background pass is over; with ``monkeypatch`` no further pass
    starts in the background (a status read schedules one; the test runs the pass itself)."""
    for _ in range(300):
        if not plan_index.running(c.pid):
            break
        time.sleep(0.05)
    if monkeypatch is not None:
        monkeypatch.setattr(plan_index, "schedule", lambda pid: c.scheduled.append(pid) or True)
        c.scheduled = []
    d = store.PROJECTS_DIR / c.pid
    return d, plan_index.plan_files(d, store.get_project(c.pid))


def _ledger(d, files, entry):
    led = pic.ledger(d)
    led.pop("locked", None)
    led["sets"] = {pic.set_key(files): entry} if entry else {}
    pic._save_ledger(d, led)


def _free_reads_answer(c):
    """Documents lists the sheets with their numbers and printed scale, and the scale and the page text answer (not 503)."""
    os_reading.pages(c.pid)                   # the background read the summary starts, done here
    s = c.get(f"/api/projects/{c.pid}/plan-index").json()
    by = {x["sheet_id"]: x for x in s.get("sheets") or []}
    assert set(by) == {"plan.pdf", "schedule.pdf"}, s
    assert by["plan.pdf"]["sheet_no"] == "A-101" and by["schedule.pdf"]["sheet_no"] == "A-601"
    assert by["plan.pdf"]["scale"]["label"] == '1/4" = 1\'-0"'
    assert s["free_reading"]["source"] == os_reading.SOURCE
    r = c.get(f"/api/projects/{c.pid}/canvas/plan-scale", params={"sheet_id": "plan.pdf"})
    assert r.status_code == 200 and r.json()["suggestion"]["label"] == '1/4" = 1\'-0"', r.text
    r = c.get(f"/api/projects/{c.pid}/canvas/sheet-words", params={"sheet": "plan.pdf"})
    assert r.status_code == 200, r.text
    jar = list(c.cookies.jar)
    h = _agent(c)
    r = c.get(f"/api/projects/{c.pid}/canvas/sheet-lines", params={"sheet": "plan.pdf"}, headers=h)
    assert r.status_code == 200 and "A-101" in [x["text"] for x in r.json()["lines"]], r.text
    r = c.get(f"/api/projects/{c.pid}/reading/name-sheets", headers=h)
    assert {x["sheet"]: x["number"] for x in r.json()["sheets"]} == {"plan.pdf": "A-101", "schedule.pdf": "A-601"}
    for cookie in jar:                       # the person's session again (the agent's headers cleared it)
        c.cookies.jar.set_cookie(cookie)
    return s


@pytest.mark.plan_reading_locked
def test_a_set_refused_for_no_card_keeps_the_free_reading_and_offers_its_price(client, monkeypatch):  # noqa: F811
    _account(monkeypatch, True)                       # the Plan Indexer is in My models
    monkeypatch.setattr(ka_account, "card_on_file", lambda force=False: None)   # not known: the job is sent
    monkeypatch.setattr(ka_account, "billing", lambda force=False: None)
    d, files = _files(client, monkeypatch)
    _ledger(d, files, None)

    def refused(*a, **k):
        raise kentucky_ai.PaidFeatureLocked("plan_indexer", "Add a card first. Usage is pay as you go: the card is charged as "
                                            "your usage adds up, $25 at a time.", signed_in=True, code="payment_required")
    monkeypatch.setattr(pic, "STANDIN", None)
    monkeypatch.setattr(kentucky_ai, "require", lambda feature: None)
    monkeypatch.setattr(pic, "_start_job", refused)
    assert pic.index_plans(client.pid, d, files, index_version=plan_index.INDEX_VERSION, graph_path=d / "g.json") is None
    assert pic.status(d, files)["state"] == "needs_card"
    assert plan_index.free_reading(d, files) and os_reading.use(client.pid)
    s = _free_reads_answer(client)
    # said calmly, with this set's price (2 pages at 5¢ = 10¢, so the $2 minimum), never "could not finish reading"
    assert s["state"] == "locked" and s["locked"]["code"] == "card_required", s
    assert s["locked"]["quote"] == {"pages": 2, "usd": "2.00", "drawing_page_usd": "0.05", "spec_page_usd": "0.03",
                                    "min_job_usd": "2.00", "minimum": True}
    assert "error" not in s and s["indexer"]["state"] == "needs_card"
    # the refusal is not re-sent on every status read
    assert not plan_index.is_stale(d, store.get_project(client.pid))
    # ... but it is as soon as the platform says a card is on file where it said none when it refused ...
    assert pic.ledger(d)["sets"][pic.set_key(files)]["card"] is None
    monkeypatch.setattr(ka_account, "card_on_file", lambda force=False: True)
    assert pic.waiting_for_card(d, files)          # it did not say then: a platform that refuses with a card waits
    led = pic.ledger(d)
    led["sets"][pic.set_key(files)]["card"] = False
    pic._save_ledger(d, led)
    assert not pic.waiting_for_card(d, files)
    # ... and, when the platform does not say, after a pause
    monkeypatch.setattr(ka_account, "card_on_file", lambda force=False: None)
    assert pic.waiting_for_card(d, files)
    monkeypatch.setattr(pic, "REFUSED_RETRY_S", 0)
    assert not pic.waiting_for_card(d, files)


@pytest.mark.plan_reading_locked
def test_a_failed_or_refused_job_never_takes_the_free_reading_away(client, monkeypatch):  # noqa: F811
    _account(monkeypatch, True)
    monkeypatch.setattr(ka_account, "billing", lambda force=False: None)
    d, files = _files(client, monkeypatch)
    for entry in ({"state": "error", "error": "Kentucky AI answered 503", "at": time.time(), "retry_at": time.time() + 60},
                  {"state": "error", "error": "This would go over your monthly limit.", "final": True, "code": "spend_limit", "at": 1.0},
                  {"state": "stopped", "at": 1.0}):
        _ledger(d, files, entry)
        s = _free_reads_answer(client)
        assert s["state"] in ("error", "stopped"), s["state"]
    # the account lost the Plan Indexer's job altogether (an older "locked" answer): free as well
    led = pic.ledger(d)
    led["sets"], led["locked"] = {}, {"signed_in": True, "at": 1.0}
    pic._save_ledger(d, led)
    _free_reads_answer(client)


@pytest.mark.plan_reading_locked
def test_nothing_is_sent_on_its_own_without_a_card_and_it_is_sent_once_the_card_is_on(client, monkeypatch):  # noqa: F811
    _account(monkeypatch, True)
    card = {"on": False}
    monkeypatch.setattr(ka_account, "card_on_file", lambda force=False: card["on"])
    monkeypatch.setattr(ka_account, "billing", lambda force=False: {"card_on_file": card["on"], "problem": "",
                                                                     "indexer": {"drawing_page_usd": "0.05", "spec_page_usd": "0.03",
                                                                                 "min_job_usd": "2.00"}})
    d, files = _files(client, monkeypatch)
    _ledger(d, files, None)
    sent = []
    monkeypatch.setattr(pic, "STANDIN", None)
    monkeypatch.setattr(kentucky_ai, "require", lambda feature: None)
    monkeypatch.setattr(pic, "_start_job", lambda *a, **k: sent.append(a) or "job_1")
    monkeypatch.setattr(pic, "_run_job", lambda *a, **k: None)       # still reading
    assert pic.index_plans(client.pid, d, files, index_version=plan_index.INDEX_VERSION, graph_path=d / "g.json") is None
    assert sent == [] and pic.status(d, files)["state"] == "needs_card"
    assert pic.waiting_for_card(d, files) and not plan_index.is_stale(d, store.get_project(client.pid))
    s = _free_reads_answer(client)
    assert s["state"] == "locked" and s["locked"]["code"] == "card_required"
    # the card is added (and the person agreed to the per-page price once, test_plan_index_cost_ok.py): the set is stale
    # again (the status read schedules a pass) and the pass sends it
    import settings
    settings.update_settings(plan_indexer_cost_ok="2026-12-01T00:00:00+00:00")
    card["on"] = True
    assert not pic.waiting_for_card(d, files) and plan_index.is_stale(d, store.get_project(client.pid))
    assert client.get(f"/api/projects/{client.pid}/plan-index", params={"sheets": False}).json()["state"] == "indexing"
    assert client.pid in client.scheduled
    pic.index_plans(client.pid, d, files, index_version=plan_index.INDEX_VERSION, graph_path=d / "g.json")
    assert len(sent) == 1 and pic.status(d, files)["state"] == "pending"


@pytest.mark.plan_reading_locked
def test_with_a_card_the_set_is_sent_as_before(client, monkeypatch):  # noqa: F811
    _account(monkeypatch, True)
    monkeypatch.setattr(ka_account, "card_on_file", lambda force=False: True)
    import settings
    settings.update_settings(plan_indexer_cost_ok="2026-12-01T00:00:00+00:00")   # the price agreed once (test_plan_index_cost_ok.py)
    d, files = _files(client, monkeypatch)
    _ledger(d, files, None)
    sent = []
    monkeypatch.setattr(pic, "STANDIN", None)
    monkeypatch.setattr(kentucky_ai, "require", lambda feature: None)
    monkeypatch.setattr(pic, "_start_job", lambda *a, **k: sent.append(a) or "job_1")
    monkeypatch.setattr(pic, "_run_job", lambda *a, **k: None)
    pic.index_plans(client.pid, d, files, index_version=plan_index.INDEX_VERSION, graph_path=d / "g.json")
    assert len(sent) == 1 and pic.status(d, files)["state"] == "pending"
    # while its job has not answered, the free reading stays (the list never empties to "No drawing sheets yet") ...
    assert plan_index.free_reading(d, files) and os_reading.use(client.pid)
    # ... and once it has read the set, the Plan Indexer answers, as before
    for f in files:
        plan_index._pages_path(d, f["sha256"]).parent.mkdir(parents=True, exist_ok=True)
        plan_index._pages_path(d, f["sha256"]).write_text("[]")
    assert not plan_index.free_reading(d, files) and not os_reading.use(client.pid)


def test_the_quote_uses_the_platforms_prices_and_the_minimum():
    assert ka_stacks.indexer_quote(17)["usd"] == "2.00" and ka_stacks.indexer_quote(17)["minimum"] is True
    assert ka_stacks.indexer_quote(60) == {"pages": 60, "usd": "3.00", "drawing_page_usd": "0.05", "spec_page_usd": "0.03",
                                           "min_job_usd": "2.00", "minimum": False}
    assert ka_stacks.indexer_quote(0)["usd"] == "2.00" and ka_stacks.indexer_quote(-3)["pages"] == 0
    prices = ka_stacks.indexer_prices({"stacks": [{"key": "b", "items": [
        {"kind": "llm", "slug": "m"}, {"kind": "extension", "key": "plan-indexer", "drawing_page_usd": "0.04", "min_job_usd": "1.50"}]}]})
    assert prices == {"drawing_page_usd": "0.04", "spec_page_usd": "0.03", "min_job_usd": "1.50"}
    assert ka_stacks.indexer_quote(100, prices)["usd"] == "4.00"
    assert ka_stacks.indexer_prices(None) == ka_stacks.INDEXER_DEFAULT
    assert ka_stacks.indexer_quote(10, {"drawing_page_usd": "x"})["usd"] == "2.00"       # an unusable price: the built-in one


def test_billing_is_read_from_the_catalogue_and_not_known_when_signed_out(monkeypatch):
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "1")
    monkeypatch.setattr(ka_account, "signed_in", lambda: True)
    calls = []
    payload = {"billing": {"card_on_file": False, "problem": "Add a card first."}, "stacks": [
        {"key": "balanced", "featured": True, "typical_job": {"usd": "4.36"},
         "items": [{"kind": "extension", "key": "plan-indexer", "drawing_page_usd": "0.05", "spec_page_usd": "0.03", "min_job_usd": "2.00"}]}]}
    monkeypatch.setattr(ka_account, "authorized", lambda m, p, b=None: calls.append(p) or (200, payload))
    ka_account.forget_billing()
    assert ka_account.card_on_file() is False and ka_account.billing()["job_usd"] == "4.36"
    assert calls == ["app/stacks/"]                                  # asked once a minute, not on every check
    ka_account.forget_billing()
    monkeypatch.setattr(ka_account, "authorized", lambda m, p, b=None: (404, {}))
    assert ka_account.card_on_file() is None                         # an older platform: not known, the app sends as before
    monkeypatch.setattr(ka_account, "signed_in", lambda: False)
    ka_account.forget_billing()
    assert ka_account.billing() is None
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    monkeypatch.setattr(ka_account, "signed_in", lambda: True)
    assert ka_account.billing(force=True) is None                    # Marketplace closed: nothing is asked
    ka_account.forget_billing()


def test_the_assistant_says_add_a_card_not_something_went_wrong():
    e = kentucky_ai.PaidFeatureLocked("hosted_models", "Add a card first. Usage is pay as you go.", signed_in=True, code="payment_required")
    assert chat_runtime.classify_error(e)[0] == "card_required"
    assert chat_runtime.classify_error(kentucky_ai.PlatformRefused(402, {"code": "card_required", "message": "x"}))[0] == "card_required"
    limit = kentucky_ai.PaidFeatureLocked("hosted_models", "This would go over your monthly limit. Raise the limit on the "
                                          "Billing page.", signed_in=True, code="spend_limit")
    assert chat_runtime.classify_error(limit)[0] != "card_required"

    class Refused(Exception):
        status_code = 402
        body = {"error": {"message": "Add a card first. Usage is pay as you go.", "type": "payment_required"}}
    assert chat_runtime.classify_error(Refused()) == ("card_required", chat_runtime.CARD_REQUIRED)
