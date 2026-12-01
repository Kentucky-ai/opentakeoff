"""AI-feature defaults (2026-09-27): parser + schedule reader ON for NEW projects only,
and the pre-run cost estimate priced for every extraction leg that will actually run.

What must hold:
  * a project created through POST /api/projects is stamped with the whole switch set — parser and schedule_reader on;
  * an EXISTING project reads exactly what it read before the flip: the stored
    {parser: False, rfi, risk} record keeps parser off and schedule_reader off, a record
    with no ai_settings at intake keeps parser off, and the legacy past-intake back-compat
    still turns the parser on;
  * the parser being on by default does not open a path around the gates: switch off → 409
    needs_enable, large set → 409 needs_confirm, spend cap → 429, all before any job starts;
  * estimate_parse prices the legs `_extract_once` would run (single / 2-way / 3-way) and
    keeps its size class anchored to the single-read rate, so the gate fires on the same sets.
"""
import json
import hashlib

import pytest
from fastapi.testclient import TestClient

import ai_log
import claude
import config
import jobs
import main
import store
from modules.estimator_guide import pipeline


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    started = []
    # No job thread, ever: record what would have started instead.
    monkeypatch.setattr(jobs, "start_parse", lambda pid, **kw: started.append((pid, kw)) or {"state": "running"})
    c = TestClient(main.app)
    c.started = started
    return c


def _write(tmp_path, pid, **rec):
    (tmp_path / pid).mkdir(parents=True, exist_ok=True)
    (tmp_path / pid / "source").mkdir(exist_ok=True)
    (tmp_path / pid / "project.json").write_text(json.dumps({"id": pid, "name": pid, **rec}))


def _with_pages(tmp_path, monkeypatch, pid, pages):
    """Give a project one source PDF of `pages` pages (page count stubbed — no pdf_ops)."""
    (tmp_path / pid / "source" / "set.pdf").write_bytes(b"%PDF-1.4 stub")
    rec = store.get_project(pid)
    rec["source_files"] = [{"name": "set.pdf", "kind": "plan", "sha256": hashlib.sha256((tmp_path / pid / "source" / "set.pdf").read_bytes()).hexdigest(), "bytes": 1024}]
    store._write(pid, rec)
    monkeypatch.setattr(pipeline, "_pdf_page_count", lambda fp, sha: pages)


def _legs(monkeypatch, union, union3):
    monkeypatch.setattr(pipeline, "_extract_union_enabled", lambda: union)
    monkeypatch.setattr(pipeline, "_extract_union3_enabled", lambda: union3)


# ── new projects: stamped ON ────────────────────────────────────────────────────
def test_a_new_project_is_stamped_with_parser_and_schedule_reader_on(client, tmp_path):
    r = client.post("/api/projects", json={"name": "Maple Commons"})
    assert r.status_code == 200
    pid = r.json()["id"]
    on_disk = json.loads((tmp_path / pid / "project.json").read_text())["ai_settings"]
    assert on_disk == store.NEW_PROJECT_AI_SETTINGS, "the whole set is written, not inferred later"
    s = client.get(f"/api/projects/{pid}/ai-settings").json()
    assert s["parser"] is True and s["schedule_reader"] is True
    assert s["scale_read"] is True and s["rfi"] is True
    assert s["parse_all_pages"] is True, "the whole plan set is read by default"


def test_main_defaults_are_the_store_stamp():
    assert main._AI_DEFAULTS is store.NEW_PROJECT_AI_SETTINGS
    assert main._AI_DEFAULTS["parser"] is True and main._AI_DEFAULTS["schedule_reader"] is True


# ── existing projects: unchanged ────────────────────────────────────────────────
def test_an_existing_project_keeps_what_it_stored(client, tmp_path):
    """The pre-flip stamp was {parser: False, rfi, risk} — schedule_reader was never written."""
    _write(tmp_path, "old", status="intake", ai_settings={"parser": False, "rfi": True, "risk": True})
    s = client.get("/api/projects/old/ai-settings").json()
    assert s["parser"] is False
    assert s["schedule_reader"] is False, "an unstored key reads as its pre-flip default, not the new one"
    assert s["scale_read"] is True


def test_an_existing_project_the_estimator_toggled_is_untouched(client, tmp_path):
    _write(tmp_path, "tog", status="parsed", ai_settings={
        "parser": True, "rfi": False, "risk": True, "scale_read": False, "schedule_reader": False})
    s = client.get("/api/projects/tog/ai-settings").json()
    assert (s["parser"], s["rfi"], s["scale_read"], s["schedule_reader"]) == (True, False, False, False)


def test_a_record_with_no_ai_settings_at_intake_stays_off(client, tmp_path):
    _write(tmp_path, "bare", status="intake")
    s = client.get("/api/projects/bare/ai-settings").json()
    assert s["parser"] is False and s["schedule_reader"] is False


def test_legacy_back_compat_still_turns_the_parser_on_past_intake(client, tmp_path):
    """A project that predates ai_settings and was already parsed keeps Re-parse available."""
    _write(tmp_path, "legacy", status="parsed")
    s = client.get("/api/projects/legacy/ai-settings").json()
    assert s["parser"] is True
    assert s["schedule_reader"] is False


def test_the_schedule_reader_gate_still_409s_on_an_existing_project(client, tmp_path):
    _write(tmp_path, "old", status="intake", ai_settings={"parser": False, "rfi": True, "risk": True})
    r = client.post("/api/projects/old/canvas/parse-schedule",
                    json={"image_b64": "aGVsbG8=", "width": 10, "height": 10})
    assert r.status_code == 409 and r.json()["detail"]["feature"] == "schedule_reader"


def test_read_every_page_switch_round_trips(client, tmp_path):
    """The project page posts {parse_all_pages: true}; the body model used to drop it."""
    pid = client.post("/api/projects", json={"name": "Maple Commons"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/ai-settings", json={"parse_all_pages": True})
    assert r.status_code == 200 and r.json()["parse_all_pages"] is True
    assert pipeline._parse_all_pages(pid) is True
    # and the estimator's cost-saver: switched off, triage runs again
    r = client.post(f"/api/projects/{pid}/ai-settings", json={"parse_all_pages": False})
    assert r.status_code == 200 and r.json()["parse_all_pages"] is False
    assert pipeline._parse_all_pages(pid) is False
    # and a partial post leaves every other switch where it was
    assert r.json()["parser"] is True and r.json()["schedule_reader"] is True


# ── the gates still stand in front of a default-on parser ──────────────────────
def test_switch_off_still_409s_before_any_job(client, tmp_path, monkeypatch):
    pid = client.post("/api/projects", json={"name": "Gate One"}).json()["id"]
    _with_pages(tmp_path, monkeypatch, pid, 20)
    client.post(f"/api/projects/{pid}/ai-settings", json={"parser": False})
    r = client.post(f"/api/projects/{pid}/parse", json={"sheets": ["set.pdf" if p == 1 else f"set.pdf#{p}" for p in range(1, 21)]})
    assert r.status_code == 409 and r.json()["detail"]["needs_enable"] is True
    assert client.started == []


def test_a_typical_new_project_parses_with_its_own_switches(client, tmp_path, monkeypatch):
    pid = client.post("/api/projects", json={"name": "Small Set"}).json()["id"]
    _with_pages(tmp_path, monkeypatch, pid, 20)
    r = client.post(f"/api/projects/{pid}/parse", json={"sheets": ["set.pdf" if p == 1 else f"set.pdf#{p}" for p in range(1, 21)]})
    assert r.status_code == 200
    assert client.started[0][0] == pid
    assert client.started[0][1]["ai"] == main._ai_settings(store.get_project(pid))
    assert len(client.started[0][1]["sheets"]) == 20


def test_a_large_new_project_still_needs_confirm(client, tmp_path, monkeypatch):
    # the three-leg union read is the flooring profile's (a General project reads with Sonnet alone); since companies no
    # longer default to flooring (trade catalog, 2026-10-31) this company says it bids flooring
    import settings as settings_mod
    settings_mod.update_settings(trades_in_scope=["flooring"])
    _legs(monkeypatch, True, True)
    pid = client.post("/api/projects", json={"name": "Big Set"}).json()["id"]
    _with_pages(tmp_path, monkeypatch, pid, 200)
    r = client.post(f"/api/projects/{pid}/parse", json={"sheets": ["set.pdf" if p == 1 else f"set.pdf#{p}" for p in range(1, 201)]})
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["needs_confirm"] is True and d["estimate"]["size_class"] == "large"
    assert d["estimate"]["legs"] == ["gemini", "gpt", "sonnet"]
    assert "200 pages" in d["message"] and "$" not in d["message"]
    assert d["estimate"]["est_cost_usd"] > 0, "internal spending estimate remains available to enforcement"
    assert client.started == []
    assert client.post(f"/api/projects/{pid}/parse?confirm=true", json={"sheets": ["set.pdf" if p == 1 else f"set.pdf#{p}" for p in range(1, 201)]}).status_code == 200
    assert len(client.started) == 1


def test_the_spend_cap_still_429s_a_default_on_parse(tmp_path, monkeypatch):
    """Real jobs.start_parse this time — the cap check runs before any thread starts."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(config, "AI_PROJECT_USD_CAP", 1.0)
    c = TestClient(main.app)
    pid = c.post("/api/projects", json={"name": "Capped"}).json()["id"]
    _with_pages(tmp_path, monkeypatch, pid, 20)
    spent = [{"model": "claude-sonnet-5-5", "project_id": pid,
              "usage": {"input_tokens": 2_000_000, "output_tokens": 0}}]
    monkeypatch.setattr(ai_log, "read_recent", lambda days=1: spent)
    monkeypatch.setattr(jobs.threading, "Thread", _no_thread)
    r = c.post(f"/api/projects/{pid}/parse", json={"sheets": ["set.pdf" if p == 1 else f"set.pdf#{p}" for p in range(1, 21)]})
    assert r.status_code == 429 and "cost cap" in r.json()["detail"]
    assert jobs.JOBS.get(pid) is None


def _no_thread(*a, **k):  # pragma: no cover - fails loud if the cap check leaks a job
    raise AssertionError("a capped parse must not start a job thread")


# ── the estimate prices the legs that will run ─────────────────────────────────
@pytest.mark.parametrize("union,union3,legs,multiple", [
    (False, False, ["sonnet"], 1.0),
    (True, False, ["gemini", "sonnet"], 1.15),
    (True, True, ["gemini", "gpt", "sonnet"], 2.08),
])
def test_legs_follow_the_extractor_predicates(monkeypatch, union, union3, legs, multiple):
    _legs(monkeypatch, union, union3)
    assert pipeline.parse_legs() == legs
    assert pipeline.parse_cost_multiple() == multiple


def test_union3_flag_without_the_base_union_is_single_model(monkeypatch):
    """_extract_once only reaches the 3-way tail inside the base union — so must the estimate."""
    _legs(monkeypatch, False, True)
    assert pipeline.parse_legs() == ["sonnet"]


def test_estimate_prices_the_live_union(client, tmp_path, monkeypatch):
    _legs(monkeypatch, True, True)
    _write(tmp_path, "p", status="intake")
    _with_pages(tmp_path, monkeypatch, "p", 100)
    e = client.get("/api/projects/p/parse-estimate").json()
    assert e["legs"] == ["gemini", "gpt", "sonnet"] and e["cost_multiple"] == 2.08
    assert e["per_page"] == pytest.approx(0.015 * 2.08)
    assert e["est_cost_usd"] == pytest.approx(round(100 * 0.015 * 2.08, 2))   # $3.12, not $1.50
    assert e["size_class"] == "typical", "100 pages is not an outlier just because three models read it"


@pytest.mark.parametrize("pages,klass", [(149, "typical"), (150, "large"), (399, "large"), (400, "very_large")])
def test_size_class_thresholds_are_unchanged_under_the_union(client, tmp_path, monkeypatch, pages, klass):
    _legs(monkeypatch, True, True)
    _write(tmp_path, "p", status="intake")
    _with_pages(tmp_path, monkeypatch, "p", pages)
    assert client.get("/api/projects/p/parse-estimate").json()["size_class"] == klass


def test_single_model_estimate_is_the_old_number(client, tmp_path, monkeypatch):
    _legs(monkeypatch, False, False)
    _write(tmp_path, "p", status="intake")
    _with_pages(tmp_path, monkeypatch, "p", 100)
    e = client.get("/api/projects/p/parse-estimate").json()
    assert e["per_page"] == 0.015 and e["est_cost_usd"] == 1.5 and e["legs"] == ["sonnet"]


def test_leg_ratios_match_the_measured_ledger():
    """pipeline.LEG_COST_VS_SONNET is scripts/measure_parse_leg_cost.py's output (45 three-leg
    production parses, 2026-07-22 → 09-25: Gemini 0.149×, GPT 0.932×) rounded to 2 places.
    A change here needs a re-measure, not a guess."""
    assert pipeline.LEG_COST_VS_SONNET == {"sonnet": 1.0, "gemini": 0.15, "gpt": 0.93}
