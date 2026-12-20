"""The Plan Indexer's read of an upload says its price as it starts (QA 2026-12-15: a 1-page upload was read at once and
billed the $2.00 minimum, and nothing on screen named a price). While the Plan Indexer reads the set, the summary carries
``read_quote``: ka_stacks.indexer_quote for the pages this read bills (``pages_new``) at the platform's own prices, and with
no card on file the starter's free pages the platform says are left. Prices are never written here: they come from the
fake platform's catalogue (its Plan Indexer item) or the app's existing defaults."""
import ka_account
import plan_index
from test_ka_account import client, platform  # noqa: F401  (the fake platform + a signed-in local app)
from test_plan_index_stop import FILES, _pending, project  # noqa: F401


def _reading(monkeypatch, pid, d):
    monkeypatch.setattr(plan_index, "_new_pages", lambda project_dir, files, pages_total: 1)   # a 1-page upload
    monkeypatch.setattr(plan_index, "_RUNNING", {pid})
    plan_index._save_state(d, {"state": "indexing", "progress": {"stage": "indexer", "done": 0, "total": 0, "step": "drawings"}})


def test_a_one_page_read_says_the_minimum_as_it_starts(platform, client, project, monkeypatch):  # noqa: F811
    pid, d, _ = project
    _pending(platform, d, "running")
    _reading(monkeypatch, pid, d)
    body = client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()
    assert body["state"] == "indexing"
    q = body["read_quote"]
    prices = (ka_account.billing() or {}).get("indexer") or {}
    assert q["pages"] == body["pages_new"] == 1
    assert q["minimum"] is True and q["usd"] == q["min_job_usd"] == prices.get("min_job_usd", q["min_job_usd"])
    assert "free_pages_left" not in q, "a card is on file: no free pages are claimed"


def test_with_no_card_the_read_names_the_free_pages_the_platform_says_are_left(platform, client, project, monkeypatch):  # noqa: F811
    pid, d, _ = project
    _pending(platform, d, "running")
    _reading(monkeypatch, pid, d)
    monkeypatch.setattr(ka_account, "billing", lambda force=False: {"card_on_file": False, "indexer": None,
                                                                    "starter": {"pages": {"granted": 40, "left": 37}}})
    q = client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()["read_quote"]
    assert q["pages"] == 1 and q["free_pages_left"] == 37


def test_no_read_quote_unless_the_plan_indexer_is_reading(platform, client, project, monkeypatch):  # noqa: F811
    pid, d, _ = project
    monkeypatch.setattr(plan_index, "_RUNNING", {pid})
    plan_index._save_state(d, {"state": "indexing", "progress": {"stage": "pages", "done": 0, "total": 1}})
    assert "read_quote" not in client.get(f"/api/projects/{pid}/plan-index?sheets=false").json(), "the free reader: nothing billed"
    plan_index._save_state(d, {"state": "ready"})
    monkeypatch.setattr(plan_index, "_RUNNING", set())
    assert "read_quote" not in client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()
