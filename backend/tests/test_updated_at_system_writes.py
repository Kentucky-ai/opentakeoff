"""System writes never move a project in the list (docs/design/UPDATED_AT_SYSTEM_WRITES.md).

Incident 2026-09-27: after #370 deployed, the one-time startup migration
pipeline.stamp_existing_projects rewrote every project.json through store._write, which bumped
`updated_at` on each one to the same second. The project list sorts by updated_at desc, so it came
out reverse-alphabetical and the estimator's most recent bids were buried. Production
dates were restored by hand from the 09-27 backup.

The rule: only a user-meaningful edit bumps updated_at. A migration/stamp, a freeze of what a
record already reads as, a background backfill, a cache of machine output or a sweep flag writes
with touch=False and leaves updated_at byte-identical.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import notify
import reminders
import store
from modules.estimator_guide import pipeline

# Distinct, pre-incident timestamps; names chosen so alphabetical order != recency order.
FIXTURE = {
    "maple-clinic-a1b2c3": ("Maple Clinic", "2026-09-25T21:14:07.123456+00:00"),
    "aspen-place-d4e5f6": ("Aspen Place", "2026-09-24T15:02:11.000001+00:00"),
    "zephyr-lofts-0a0b0c": ("Zephyr Lofts", "2026-08-01T09:00:00+00:00"),
    "sample-office-1d1e1f": ("Sample Office Building", "2026-09-23T18:40:59.999999+00:00"),
}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    for pid, (name, ts) in FIXTURE.items():
        (tmp_path / pid).mkdir()
        # a pre-2026-09-27 record: no estimating_rules, no container_rounding
        (tmp_path / pid / "project.json").write_text(json.dumps({
            "id": pid, "name": name, "status": "submitted", "created_at": ts, "updated_at": ts,
            "bid_due_date": "2026-09-01", "follow_up_date": "2026-09-08", "follow_up_reminded": False,
            "source_files": [{"name": "plans.pdf", "sha256": "abc"}],
        }))
    return tmp_path


def _stamps(ws) -> dict[str, str]:
    return {pid: json.loads((ws / pid / "project.json").read_text())["updated_at"] for pid in FIXTURE}


def _order() -> list[str]:
    return [r["id"] for r in store.list_projects()]


EXPECTED_ORDER = ["maple-clinic-a1b2c3", "aspen-place-d4e5f6", "sample-office-1d1e1f", "zephyr-lofts-0a0b0c"]


def test_the_startup_stamp_leaves_updated_at_byte_identical_and_the_list_order_alone(ws):
    before = _stamps(ws)
    assert _order() == EXPECTED_ORDER
    got = pipeline.stamp_existing_projects()
    assert got == {"stamped": 4, "skipped": 0, "failed": 0}
    for pid in FIXTURE:
        rec = json.loads((ws / pid / "project.json").read_text())
        assert rec["container_rounding"] == "per_line" and isinstance(rec["estimating_rules"], dict), \
            "the stamp still wrote the record"
    assert _stamps(ws) == before
    assert _order() == EXPECTED_ORDER
    # and a second start is a no-op either way
    assert pipeline.stamp_existing_projects()["skipped"] == 4
    assert _stamps(ws) == before


def test_the_project_list_endpoint_keeps_recency_order_after_the_stamp(ws):
    c = TestClient(main.app)
    before = [r["id"] for r in c.get("/api/projects").json()]
    pipeline.stamp_existing_projects()
    assert [r["id"] for r in c.get("/api/projects").json()] == before


def test_every_other_system_write_leaves_updated_at_alone(ws, monkeypatch):
    before = _stamps(ws)
    pid = "maple-clinic-a1b2c3"
    # #372 freeze (also what the status endpoint runs before a status edit)
    pipeline.freeze_container_rounding(pid)
    assert store.get_project(pid)["container_rounding"] == "per_line"
    # the startup-stamp helper the estimator's rule switch runs first
    pipeline._stamp_legacy("aspen-place-d4e5f6")
    # background page-count backfill on canvas open
    store.patch_source_pages(pid, {("plans.pdf", "abc"): 12})
    assert store.get_project(pid)["source_files"][0]["pages"] == 12
    # share-token mint (share link)
    assert store.ensure_share_token(pid)
    # hourly follow-up reminder sweep
    monkeypatch.setattr(notify, "send", lambda *a, **k: None)
    assert reminders.sweep() == 4
    assert all(store.get_project(p)["follow_up_reminded"] for p in FIXTURE)
    assert _stamps(ws) == before
    assert _order() == EXPECTED_ORDER


def test_a_user_edit_still_bumps_updated_at(ws):
    pid = "zephyr-lofts-0a0b0c"
    old = _stamps(ws)[pid]
    rec = store.update_project(pid, gc_email="pm@example.com")
    assert rec["updated_at"] > old
    assert _order()[0] == pid, "the project just worked on comes first"


def test_a_status_edit_through_the_api_bumps_it_even_though_its_freeze_does_not(ws):
    c = TestClient(main.app)
    pid = "sample-office-1d1e1f"
    old = _stamps(ws)[pid]
    assert c.post(f"/api/projects/{pid}/status", json={"status": "won"}).status_code == 200
    rec = store.get_project(pid)
    assert rec["container_rounding"] == "per_line"      # the freeze ran
    assert rec["updated_at"] > old                        # and the user's edit bumped it
    assert _order()[0] == pid


def test_the_estimators_rule_switch_is_a_user_edit(ws):
    pid = "zephyr-lofts-0a0b0c"
    old = _stamps(ws)[pid]
    pipeline.set_estimating_rule(pid, "pattern_waste", "decision", by="Pat Manager")
    assert store.get_project(pid)["updated_at"] > old


def test_touch_false_is_explicit_on_both_store_writers(ws):
    pid = "aspen-place-d4e5f6"
    old = _stamps(ws)[pid]
    store.update_project(pid, note="x", touch=False)
    store.mutate_project(pid, lambda r: r.update(note2="y"), touch=False)
    rec = store.get_project(pid)
    assert rec["note"] == "x" and rec["note2"] == "y" and "touch" not in rec
    assert rec["updated_at"] == old
    store.mutate_project(pid, lambda r: r.update(note3="z"))
    assert store.get_project(pid)["updated_at"] > old
