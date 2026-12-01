"""A set the Plan Indexer refused after part of it was already read (app + local platform e2e 2026-11-25: two plan files
uploaded together, the first read and billed, the set refused for the company's monthly spending limit): the summary said
"Reading sheets · 93 of 164 pages read" for good, and every status poll started another pass (52 in eight minutes).
It says the refusal, in the platform's words, and no poll starts a pass while the refusal stands."""
import hashlib

import plan_index
import plan_indexer_client as pic
import plan_reading
import store

SPEND = ("This would go over your monthly limit of $10.00: $9.89 is already used or set aside this month, and this needs up "
         "to $4.92. Raise the limit on the Billing page to go ahead.")


def test_a_partly_read_set_refused_for_the_monthly_limit_says_so_and_stops(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    d = tmp_path / "p1"
    (d / "source").mkdir(parents=True)
    files = [{"name": n, "sha256": hashlib.sha256(n.encode()).hexdigest()} for n in ("A-plans.pdf", "B-plans.pdf")]
    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid, "source_files": files})
    monkeypatch.setattr(plan_index, "plan_files", lambda project_dir, record: files)
    monkeypatch.setattr(plan_index, "_pages_for", lambda project_dir, sha: [{"page": 1, "has_text": True}] if sha == files[0]["sha256"] else None)
    monkeypatch.setattr(plan_index, "_page_count", lambda path, sha: 71)
    monkeypatch.setattr(plan_index, "running", lambda pid: False)
    monkeypatch.setattr(plan_index, "available", lambda: True)
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    led = pic.ledger(d)
    led["sets"][pic.set_key(files)] = {"state": "error", "error": SPEND, "final": True, "code": "spend_limit", "at": 1.0}
    pic._save_ledger(d, led)
    out = plan_index.summary("p1", sheets=False)
    assert out["state"] == "error", out["state"]
    assert SPEND in out["error"] and "tries again in a minute" not in out["error"]
    assert out.get("retry_in")                   # the status route schedules nothing while this stands (main.plan_index_status)
    assert not plan_index.is_stale(d, {"source_files": files})
