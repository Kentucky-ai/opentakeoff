"""The HVAC model (Beta): hvac_model.py (client, kept answers, takeoff rows) and hvac_model_api.py (start / status / propose), with the
platform mocked. The answer is a trimmed real one (fixtures/hvac_job_result.json: Ike Skelton M-106, drawn 2592 x 1728 pt, 1" = 8 ft)."""
import json
from pathlib import Path

import httpx
import pdf_fixtures as fitz
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import hvac_model
import main
import otp_users
from conftest import TEST_MANAGER, TEST_ROSTER
from test_agent_shapes import _read_doc, ws  # noqa: F401 — ws is a fixture

SHEET = "plan.pdf#16"
BASE = "/api/projects/p1/hvac-model"
RESULT = json.loads((Path(__file__).parent / "fixtures" / "hvac_job_result.json").read_text())
_real_start, _real_status = hvac_model.start, hvac_model.status     # the client itself (the env fixture stands in for both)


def _hosted(monkeypatch, token="fictional-account-token"):
    import claude
    monkeypatch.setattr(hvac_model, "mode", lambda: "gateway")
    monkeypatch.setattr(claude, "hosted_url", lambda: "https://hvac.test")
    monkeypatch.setattr(claude, "hosted_token", lambda: token)
    hvac_model.forget_state()


@pytest.fixture
def env(ws, monkeypatch):  # noqa: F811
    _, root = ws
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))     # propose acts through the person's own agent token
    client = TestClient(main.app)          # a signed-in person: these are the canvas's routes, not the agent's
    source = root / "p1" / "source"
    source.mkdir()
    doc = fitz.open()
    for _ in range(16):
        doc.new_page(width=200, height=300).draw_rect(fitz.Rect(20, 30, 80, 90))
    doc.save(source / "plan.pdf")
    doc.close()
    _hosted(monkeypatch)
    calls = {"start": [], "status": {}}

    def start(path, page, ft_per_in, transport=None, project_id=None):
        calls["start"].append((path.name, page, ft_per_in))
        return {"id": "hv_1", "status": "queued"}

    monkeypatch.setattr(hvac_model, "start", start)
    monkeypatch.setattr(hvac_model, "status", lambda job_id, transport=None: calls["status"][job_id])
    return client, root, calls


# ── takeoff rows ───────────────────────────────────────────────────────────────────────────

def test_rows_turn_the_answer_into_fractions_of_the_page_and_flag_what_to_check():
    got = hvac_model.rows(RESULT)
    runs, points = got["runs"], got["markers"]
    kinds = sorted(r["condition"] for r in runs)
    assert kinds == ["exhaust_duct", "flex_duct", "outside_air_duct", "return_duct", "supply_duct", "supply_duct"]
    # System x Size conditions; unlabeled rigid ducts go into "<System> — Needs size" and are flagged to check
    assert sorted(r["condition_name"] for r in runs) == [
        "Exhaust duct — Needs size",
        "Flex duct",
        "Outside air duct 30x10",
        'Return duct 6"Ø',
        'Supply duct 8"Ø',
        'Supply duct 8"Ø',
    ]
    # Fittings and accessories are counted as their own items, never dropped
    assert sorted(p["condition"] for p in points) == ["accessory", "equipment", "fitting", "grille", "grille", "grille"]
    assert got["skipped"] == {}
    w, h = RESULT["frame"]["width_px"], RESULT["frame"]["height_px"]
    src = next(i for i in RESULT["items"] if i["label"] == "supply_duct")
    run = next(r for r in runs if r["condition"] == "supply_duct")
    assert run["points_norm"][0] == pytest.approx([src["line"][0][0] / w, src["line"][0][1] / h], abs=1e-3)
    assert all(0 <= c <= 1 for r in runs + points for p in (r.get("points_norm") or [r["center_norm"]]) for c in p)
    assert run["length_model_ft"] > 0 and run["label"] and not run["review"]
    ret = next(r for r in runs if r["condition"] == "return_duct")
    assert ret["review"] and ret["label"].endswith("(check)") and "check" in ret["review_note"] and ret["confidence"] < 0.8
    exh = next(r for r in runs if r["condition"] == "exhaust_duct")
    assert exh["review"] and exh["label"] == "Needs size (check)" and "No size" in exh["review_note"]
    cfm = next(p for p in points if p["condition"] == "grille" and p.get("cfm"))
    assert cfm["tag"] in cfm["label"] and "CFM" in cfm["label"] and not cfm["review"]


def test_schema_v31_render_dims_unlabeled_verify_and_model_version():
    v31 = {
        "schema": "sfg-hvac-production-v3.1",
        "model_version": "hvac-v3-612-push4",
        "render_width_px": 5529,
        "render_height_px": 3686,
        "items": [
            {"label": "supply_duct", "confidence": 0.98, "line": [[100, 200], [500, 200]], "length_ft": 15.0,
             "sheet_metal_sf": 55.0, "attrs": {"attached_size": '12"x10"', "review": False}},
            {"label": "supply_duct", "confidence": 0.96, "line": [[100, 400], [500, 400]], "length_ft": 10.0,
             "attrs": {"attached_size": "UNLABELED (VERIFY)", "review": False}},
        ],
    }
    got = hvac_model.rows(v31)
    assert [r["condition_name"] for r in got["runs"]] == ["Supply duct 12x10", "Supply duct — Needs size"]
    assert got["runs"][0]["sheet_metal_sf"] == 55.0 and not got["runs"][0]["review"]
    assert got["runs"][1]["review"] and got["runs"][1]["label"] == "Needs size (check)"


def test_review_reasons_are_plain_words():
    assert "No size" in hvac_model.review_text("unlabeled_size_verify", 0.99)
    assert "which system" in hvac_model.review_text("ambiguous_sys=RA(0.51)", 0.99)
    assert "really here" in hvac_model.review_text("low_fg_conf=0.31", 0.31)
    assert hvac_model.review_text("", 0.5) == "Low confidence: check it"


def test_an_answer_with_no_page_size_is_refused():
    with pytest.raises(hvac_model.HvacModelError):
        hvac_model.rows({**RESULT, "frame": {}})


# ── the client ─────────────────────────────────────────────────────────────────────────────

def test_client_sends_one_page_with_the_scale_and_the_account_token(tmp_path, monkeypatch):
    import ai_log
    _hosted(monkeypatch, "ctl-token")
    monkeypatch.setattr(ai_log, "LOG_PATH", tmp_path / "ai_calls.jsonl")
    doc = fitz.open()
    doc.new_page(width=200, height=300)
    doc.save(tmp_path / "one.pdf")
    doc.close()
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        if request.url.path == "/kai-hvac-detector/jobs":
            return httpx.Response(202, json={"id": "hv_2", "status": "queued", "deduplicated": False})
        if request.url.path.rstrip("/") == "/kai-hvac-detector":
            return httpx.Response(200, json={"ok": True, "configured": True, "model": "HVAC (Beta)"})
        return httpx.Response(404)

    t = httpx.MockTransport(handler)
    assert hvac_model.configured()
    assert hvac_model.start(tmp_path / "one.pdf", 0, 8.0, transport=t, project_id="p1")["id"] == "hv_2"
    r = seen[0]
    assert r.url.params["ft_per_in"] == "8.000000" and r.url.params["page"] == "0" and r.url.params["use_tta"] == "false"
    # leaving scale blank omits ft_per_in so the model's auto-detect kicks in
    assert hvac_model.start(tmp_path / "one.pdf", 0, None, transport=t, project_id="p1")["id"] == "hv_2"
    assert "ft_per_in" not in seen[1].url.params and seen[1].url.params["use_tta"] == "false"
    assert r.headers["authorization"] == "Bearer ctl-token" and r.headers["content-type"] == "application/pdf" and r.read().startswith(b"%PDF")
    ann = {hvac_model.JOBS_KEY: {"hv_2": {"created": 0}}}
    st = {"status": "done", "charged_usd": 1.0, "model_version": "hvac-v3-612-push4"}
    assert hvac_model.charged(ann, "hv_2", st, "p1") is True
    assert hvac_model.charged(ann, "hv_2", st, "p1") is False          # polled again: logged once
    [rec] = ai_log.read_recent(days=1)
    assert rec["kind"] == "hvac_model" and rec["model"] == "hvac-v3-612-push4" and ai_log.record_cost(rec) == 1.0
    assert hvac_model.health(transport=t)["status"] == "on"


def test_the_model_not_on_the_account_reads_as_off_without_an_error(tmp_path, monkeypatch):
    _hosted(monkeypatch)
    t = httpx.MockTransport(lambda request: httpx.Response(404))
    assert hvac_model.available(transport=t) is False and hvac_model.not_on_account() and not hvac_model.configured()
    assert hvac_model.health(transport=t)["status"] == "off"
    monkeypatch.setattr(hvac_model, "mode", lambda: "off")
    assert hvac_model.health()["status"] == "off" and not hvac_model.configured()


def test_a_failed_start_maps_the_services_error(tmp_path, monkeypatch):
    _hosted(monkeypatch)
    doc = fitz.open()
    doc.new_page(width=200, height=300)
    doc.save(tmp_path / "one.pdf")
    doc.close()
    t = httpx.MockTransport(lambda r: httpx.Response(429, json={"error": {"message": "busy", "retry_after_s": 5}}))
    with pytest.raises(hvac_model.HvacModelError) as e:
        hvac_model.start(tmp_path / "one.pdf", 0, 8.0, transport=t)
    assert e.value.status == 429 and "busy" in str(e.value) and "5 s" in str(e.value)


@pytest.mark.parametrize("status, body, reason", [
    (402, {"error": {"message": "credits used up", "code": "payment_required"}}, "payment_required"),
    (403, {"error": {"message": "Add the HVAC model first", "code": "model_not_added"}}, "model_not_added"),
    # the platform's structured refusal: its words and reason, never the dict printed as text
    (402, {"detail": {"code": "paid_feature_locked", "reason": "card_required", "message": "Add a card to run this model"}}, "card_required"),
    # Platform PR #81 top-level structured 402 fields
    (402, {"code": "paid_feature_locked", "reason": "spend_limit", "title": "Monthly limit hit", "message": "Raise your limit on Billing",
           "action": "raise_limit", "action_url": "/ka/billing/", "owner_name": "Dana"}, "spend_limit"),
])
def test_a_paid_or_permission_refusal_is_the_paid_feature_lock(tmp_path, monkeypatch, status, body, reason):
    """A 402/403 from the model's route is the app's paid-feature lock (Add the model / Add a card), not a raw error."""
    import kentucky_ai
    _hosted(monkeypatch)
    kentucky_ai.clear_refusals()
    doc = fitz.open()
    doc.new_page(width=200, height=300)
    doc.save(tmp_path / "one.pdf")
    doc.close()
    t = httpx.MockTransport(lambda r: httpx.Response(status, json=body))
    with pytest.raises(kentucky_ai.PaidFeatureLocked) as e:
        hvac_model.start(tmp_path / "one.pdf", 0, 8.0, transport=t)
    detail = e.value.detail()
    assert detail["code"] == "paid_feature_locked" and detail["feature"] == "hosted_models"
    assert detail["reason"] == reason and "{" not in detail["message"] and detail["message"]
    if "action" in body:
        assert detail["action"] == body["action"]
        assert detail["action_url"] == body["action_url"]
        assert detail["title"] == body["title"]
        assert detail["owner_name"] == body["owner_name"]
    kentucky_ai.clear_refusals()


@pytest.mark.parametrize("status, code", [(409, "payment_required"), (429, "spend_limit"), (400, "card_required")])
def test_a_refusal_for_money_in_another_status_is_the_lock_too(env, monkeypatch, status, code):
    """Bug 2026-12-15: a refusal for the card or the spending limit that came as a 409 / 429 / 400 passed through as a
    plain error, and the card's look at the sheet showed "Ready to find ductwork on this sheet" with the refusal's words
    under it. Its code says money: it is the paid-feature lock (402), on the status check and on the run."""
    import kentucky_ai
    client, root, calls = env
    kentucky_ai.clear_refusals()
    body = {"error": {"code": code, "message": "Add a card first to run this model."}}
    assert client.post(BASE + "/start", json={"sheet_id": SHEET}).status_code == 200     # the env's start: a job to look at
    monkeypatch.setattr(hvac_model, "_send", lambda transport, method, path, **kw: httpx.Response(status, json=body))
    monkeypatch.setattr(hvac_model, "status", _real_status)
    r = client.get(BASE, params={"sheet_id": SHEET})
    assert r.status_code == 402, r.text
    d = r.json()["detail"]
    assert d["code"] == "paid_feature_locked" and d["feature"] == "hosted_models" and d["reason"] == code
    assert d["message"] == "Add a card first to run this model."
    kentucky_ai.clear_refusals()
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        _real_start(root / "p1" / "source" / "plan.pdf", 1, 8.0)
    kentucky_ai.clear_refusals()
    # a busy model with no such code stays an error to retry (never the lock)
    monkeypatch.setattr(hvac_model, "_send", lambda transport, method, path, **kw: httpx.Response(429, json={"error": {"message": "busy"}}))
    with pytest.raises(hvac_model.HvacModelError):
        _real_status("hv_1")

def test_hvac_status_404_not_started_fallback_includes_scale_set(env):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})

    def vanished(job_id, transport=None):
        raise hvac_model.HvacModelError(404, "not found")

    calls_orig = hvac_model.status
    hvac_model.status = vanished
    try:
        r = client.get(BASE, params={"sheet_id": SHEET})
        assert r.status_code == 200
        js = r.json()
        assert js["state"] == "not_started" and js["scale_set"] is True
    finally:
        hvac_model.status = calls_orig


def test_a_refused_start_answers_402_paid_feature_locked(env, monkeypatch):
    import kentucky_ai
    client, root, calls = env

    def refused(*a, **k):
        raise kentucky_ai.PaidFeatureLocked("hosted_models", "Add a card to run this model", signed_in=True, code="card_required")
    monkeypatch.setattr(hvac_model, "start", refused)
    r = client.post(BASE + "/start", json={"sheet_id": SHEET})
    assert r.status_code == 402, r.text
    d = r.json()["detail"]
    assert d["code"] == "paid_feature_locked" and d["feature"] == "hosted_models" and d["reason"] == "card_required"


def test_a_refused_health_probe_reads_as_unavailable(monkeypatch):
    import kentucky_ai
    _hosted(monkeypatch)
    kentucky_ai.clear_refusals()
    t = httpx.MockTransport(lambda r: httpx.Response(403, json={"error": {"message": "not allowed", "code": "model_not_added"}}))
    assert hvac_model.available(transport=t) is False
    kentucky_ai.clear_refusals()


def test_status_says_whether_the_sheet_has_a_scale_before_a_run(env):
    client, root, calls = env
    r = client.get(BASE, params={"sheet_id": SHEET})
    assert r.status_code == 200 and r.json()["state"] == "not_started" and r.json()["scale_set"] is True
    doc = _read_doc(root)
    doc["sheets"][0]["units_per_px"] = 0
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = client.get(BASE, params={"sheet_id": SHEET})
    assert r.json()["state"] == "not_started" and r.json()["scale_set"] is False and r.json()["scale_offer"] is False


def test_status_says_a_printed_scale_the_run_sets_itself_is_offered(env, monkeypatch):
    # the start route sets a printed scale the Plan Indexer read (ensure_verified_scale): Run is offered, not held for a scale
    client, root, calls = env
    doc = _read_doc(root)
    doc["sheets"][0]["units_per_px"] = 0
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    monkeypatch.setattr(main, "_plan_scale_offer", lambda pid, sid: {"label": '1/8" = 1\'-0"', "verified": True})
    r = client.get(BASE, params={"sheet_id": SHEET})
    assert r.json()["scale_set"] is False and r.json()["scale_offer"] is True
    monkeypatch.setattr(main, "_plan_scale_offer", lambda pid, sid: {"label": "", "verified": False})
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["scale_offer"] is False


# ── the routes ─────────────────────────────────────────────────────────────────────────────

def test_start_sends_the_page_with_the_sheets_feet_per_inch_and_remembers_the_job(env):
    client, root, calls = env
    r = client.post(BASE + "/start", json={"sheet_id": SHEET})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "running" and r.json()["job_id"] == "hv_1"
    assert calls["start"] == [("plan.pdf", 15, pytest.approx(7.2))]        # units_per_px .05 ft per canvas px -> 144 px per inch -> 7.2 ft/in
    job = _read_doc(root)[hvac_model.JOBS_KEY]["hv_1"]
    assert job["sheet_id"] == SHEET and job["before"][SHEET]["upp"] == 0.05


def test_an_uncalibrated_sheet_is_refused_before_the_paid_run(env):
    client, root, calls = env
    doc = _read_doc(root)
    doc["sheets"][0]["units_per_px"] = 0
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = client.post(BASE + "/start", json={"sheet_id": SHEET})
    assert r.status_code == 422 and "scale" in r.text and calls["start"] == []


def test_without_the_model_on_the_account_the_routes_say_so(env, monkeypatch):
    client, root, calls = env
    monkeypatch.setattr(hvac_model, "mode", lambda: "off")
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["state"] == "disabled"
    r = client.post(BASE + "/start", json={"sheet_id": SHEET})
    assert r.json()["state"] == "disabled" and calls["start"] == []


def test_status_follows_the_job_and_keeps_the_finished_answer(env, monkeypatch):
    import ai_log
    client, root, calls = env
    monkeypatch.setattr(ai_log, "LOG_PATH", root / "ai_calls.jsonl")
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["state"] == "not_started"
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {"status": "running", "progress_pct": 40, "stage_label": "Reading the drawing"}
    got = client.get(BASE, params={"sheet_id": SHEET}).json()
    assert got["state"] == "running" and got["progress_pct"] == 40 and got["stage_label"] == "Reading the drawing"
    calls["status"]["hv_1"] = {**RESULT}
    got = client.get(BASE, params={"sheet_id": SHEET}).json()
    # the rows Add to sheet places that are marked to check (3: the propose below says the same), not the model's n_review
    assert got["state"] == "done" and got["object_count"] == 12 and got["review_count"] == 3 and got["duct_lf"] == 468.1
    assert got["counts"]["supply_duct"] == 2 and got["grille_count"] == 34
    assert (root / "p1" / "index" / "hvac_model" / "hv_1.json").exists()
    calls["status"].clear()                                # kept: no second call to the service
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["state"] == "done"
    assert [r["kind"] for r in ai_log.read_recent(days=1)] == ["hvac_model"]          # the charge, logged once


def test_a_failed_job_says_why(env):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {"status": "failed", "error": "no vector linework"}
    got = client.get(BASE, params={"sheet_id": SHEET}).json()
    assert got["state"] == "failed" and "no vector linework" in got["message"]


def test_propose_needs_a_finished_job(env):
    client, root, calls = env
    assert client.post(BASE + "/propose", json={"sheet_id": SHEET}).status_code == 422
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {"status": "running"}
    assert client.post(BASE + "/propose", json={"sheet_id": SHEET}).status_code == 409


def test_propose_puts_runs_and_counts_on_the_sheet_as_suggestions_under_mechanical_conditions(env):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT, "model_version": "hvac-v3-612-push4"}
    st = client.get(BASE, params={"sheet_id": SHEET}).json()
    assert st["model_version"] == "hvac-v3-612-push4" and st["fitting_count"] == 72 and st["accessory_count"] == 16
    r = client.post(BASE + "/propose", json={"sheet_id": SHEET})
    assert r.status_code == 200, r.text
    out = r.json()
    # All 12 items land: 6 duct/flex runs (System x Size + Needs size) + 3 grilles + 1 equipment + 1 fitting + 1 accessory
    assert out["ok"] and out["proposed_count"] == 12 and out["review_count"] == 3
    assert out["by_condition"] == {
        'Supply duct 8"Ø': 2,
        'Return duct 6"Ø': 1,
        "Exhaust duct — Needs size": 1,
        "Outside air duct 30x10": 1,
        "Flex duct": 1,
        "Supply diffusers & registers": 2,        # the grilles by the system the model put them on
        "Return grilles": 1,
        "Equipment (air handlers, fans, units)": 1,
        "Duct fittings": 1,
        "Dampers, valves & risers": 1,
    }
    assert out["not_added"] == {} and "check" in out["message"]
    doc = _read_doc(root)
    conds = {c["finish_tag"]: c for c in doc["conditions"]}
    assert conds['Supply duct 8"Ø']["trade"] == "mechanical" and conds['Supply duct 8"Ø']["measure_kind"] == "linear"
    assert conds["Exhaust duct — Needs size"]["measure_kind"] == "linear"
    assert conds["Duct fittings"]["measure_kind"] == "count" and conds["Dampers, valves & risers"]["measure_kind"] == "count"
    assert conds["Supply diffusers & registers"]["measure_kind"] == "count" and conds["Return grilles"]["measure_kind"] == "count"
    assert conds["Supply diffusers & registers"]["measure_kind"] == "count" and conds["Equipment (air handlers, fans, units)"]["measure_kind"] == "count"
    shapes = [s for s in doc["shapes"] if s["sheet_id"] == SHEET]
    assert len(shapes) == 12 and all(s["origin"]["reviewed"] is False for s in shapes)     # Suggested until the estimator keeps them
    by_cond = {}
    for s in shapes:
        by_cond.setdefault(next(c["finish_tag"] for c in doc["conditions"] if c["id"] == s["condition_id"]), []).append(s)
    sup = by_cond['Supply duct 8"Ø']
    assert all(s["measure_role"] == "linear" and len(s["verts_norm"]) == 2 and s["computed"]["perimeter_lf"] > 0 for s in sup)
    assert all(s["measure_role"] == "count" and s["computed"]["count"] == 1 for s in by_cond["Supply diffusers & registers"] + by_cond["Return grilles"])
    assert all(s["measure_role"] == "count" and s["computed"]["count"] == 1 for s in by_cond["Duct fittings"])
    assert all(s["measure_role"] == "count" and s["computed"]["count"] == 1 for s in by_cond["Dampers, valves & risers"])
    checked = [s for s in shapes if s["origin"]["hvac"]["review"]]
    assert len(checked) == 3 and all(s["label"].endswith("(check)") and s["origin"]["hvac"]["review_note"] for s in checked)
    assert any("CFM" in s["label"] for s in by_cond["Supply diffusers & registers"] + by_cond["Return grilles"])
    assert next(s for s in by_cond['Return duct 6"Ø'])["origin"]["hvac"]["length_model_ft"] > 0
    again = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()        # pressed twice: nothing doubles
    assert again["proposed_count"] == 0
    assert len([s for s in _read_doc(root)["shapes"] if s["sheet_id"] == SHEET]) == 12


def test_artifact_route_proxies_pdf_and_csv_downloads(env, monkeypatch):
    client, _root, _calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    monkeypatch.setattr(hvac_model, "artifact", lambda jid, kind: (b"%PDF-1.4\n" if kind == "pdf" else b"sys,size,lf\n",
                                                                   "application/pdf" if kind == "pdf" else "text/csv; charset=utf-8",
                                                                   "overlay_by_size.pdf" if kind == "pdf" else "bidsheet.csv"))
    r_pdf = client.get(BASE + "/artifact", params={"sheet_id": SHEET, "kind": "pdf"})
    assert r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF") and "overlay_by_size.pdf" in r_pdf.headers["content-disposition"]
    r_csv = client.get(BASE + "/artifact", params={"sheet_id": SHEET, "kind": "csv"})
    assert r_csv.status_code == 200 and b"sys,size,lf" in r_csv.content and "bidsheet.csv" in r_csv.headers["content-disposition"]


def test_a_scale_change_after_the_run_is_refused(env):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    doc = _read_doc(root)
    doc["sheets"][0]["units_per_px"] = 0.07
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = client.post(BASE + "/propose", json={"sheet_id": SHEET})
    assert r.status_code == 409 and "run it again" in r.text


@pytest.mark.parametrize("status", [401, 402, 403])
def test_the_floor_model_maps_refusals_to_the_lock_too(status, monkeypatch):
    """Every model run, not only HVAC: the floor model's route refusing is the same paid-feature lock."""
    import floor_model
    import kentucky_ai
    monkeypatch.setattr(floor_model, "mode", lambda: "gateway")   # never a direct override the machine running the tests may have
    kentucky_ai.clear_refusals()
    r = httpx.Response(status, json={"error": {"message": "credits used up", "code": "payment_required"}},
                       request=httpx.Request("POST", "https://floor.test/jobs"))
    with pytest.raises(kentucky_ai.PaidFeatureLocked) as e:
        floor_model._raise(r)
    assert e.value.feature == "hosted_models"
    assert e.value.signed_in is (False if status == 401 else True)
    kentucky_ai.clear_refusals()
    with pytest.raises(floor_model.FloorModelError):
        floor_model._raise(httpx.Response(500, request=httpx.Request("POST", "https://floor.test/jobs")))


@pytest.mark.parametrize("status", [401, 402, 403])
def test_the_floor_model_direct_mode_keeps_refusals_as_floor_model_errors(monkeypatch, status):
    """In dev direct-override mode (OTP_FLOOR_MODEL_URL), 401/402/403 is from the direct endpoint, not Kentucky AI."""
    import floor_model
    monkeypatch.setenv("OTP_FLOOR_MODEL_URL", "https://modal.example.test")
    assert floor_model.mode() == "direct"
    r = httpx.Response(status, json={"error": {"message": "bad direct key"}},
                       request=httpx.Request("POST", "https://modal.example.test/jobs"))
    with pytest.raises(floor_model.FloorModelError) as e:
        floor_model._raise(r)
    assert e.value.status == status and "bad direct key" in str(e.value)


def test_without_the_models_own_outputs_both_downloads_are_made_from_the_kept_answer(env, monkeypatch):
    """Live 2026-12-14: Overlay PDF and Bid sheet CSV answered 404 "the PDF output is not available for this HVAC job"
    (the platform keeps no artifact for the job). Both are made here from the job's kept answer instead."""
    import csv
    import io
    from pypdf import PdfReader
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    st = client.get(BASE, params={"sheet_id": SHEET}).json()
    assert st["state"] == "done" and st["outputs"] == {"csv": True, "pdf": True}

    def gone(jid, kind, transport=None):
        raise hvac_model.HvacModelError(404, f"the {kind.upper()} output is not available for this HVAC job")
    monkeypatch.setattr(hvac_model, "artifact", gone)
    r = client.get(BASE + "/artifact", params={"sheet_id": SHEET, "kind": "csv"})
    assert r.status_code == 200, r.text
    assert "bidsheet.csv" in r.headers["content-disposition"] and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    by = {row["Condition"]: row for row in rows}
    assert by['Supply duct 8"Ø']["Quantity"] == f"{11.88 + 12.34:.2f}" and by['Supply duct 8"Ø']["Unit"] == "LF"
    assert by["Supply diffusers & registers"]["Quantity"] == "2" and by["Supply diffusers & registers"]["Unit"] == "EA"
    assert by["Return grilles"]["Quantity"] == "1"
    assert sum(int(row["Items"]) for row in rows) == 12
    r = client.get(BASE + "/artifact", params={"sheet_id": SHEET, "kind": "pdf"})
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF") and "overlay_by_size.pdf" in r.headers["content-disposition"]
    pdf = PdfReader(io.BytesIO(r.content))
    assert len(pdf.pages) == 1 and float(pdf.pages[0].mediabox.width) == 200      # the run's one sheet, overlaid
    # the source gone: the overlay is not offered (the card hides it) and asking for it says why in words
    (root / "p1" / "source" / "plan.pdf").unlink()
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["outputs"] == {"csv": True, "pdf": False}
    r = client.get(BASE + "/artifact", params={"sheet_id": SHEET, "kind": "pdf"})
    assert r.status_code == 404 and "source sheet" in r.json()["detail"]


def test_a_start_the_model_finishes_at_once_answers_the_real_totals(env, monkeypatch):
    """Live 2026-12-14: right after a run the card said "Ductwork ready · 0 ft of duct, 0 grilles, 0 equipment"; the start
    route answered done (the platform waited the model out) with no totals, and a done card never polls again."""
    import ai_log
    client, root, calls = env
    monkeypatch.setattr(ai_log, "LOG_PATH", root / "ai_calls.jsonl")
    real_log = hvac_model._log

    def start(path, page, ft_per_in, transport=None, project_id=None):
        real_log(1.0, 10, project_id)                  # what hvac_model.start logs for a new, charged run
        return {**RESULT, "id": "hv_1"}               # the platform's answer carries the finished job
    monkeypatch.setattr(hvac_model, "start", start)
    got = client.post(BASE + "/start", json={"sheet_id": SHEET}).json()
    assert got["state"] == "done" and got["duct_lf"] == 468.1 and got["grille_count"] == 34 and got["equipment_count"] == 13
    assert got["object_count"] == 12 and got["outputs"]["csv"] is True
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["duct_lf"] == 468.1
    assert [r["kind"] for r in ai_log.read_recent(days=1)] == ["hvac_model"]          # the charge, logged once

    # a done answer without the job's items: the totals are read from the job's status before answering
    (root / "p1" / "index" / "hvac_model" / "hv_1.json").unlink()
    monkeypatch.setattr(hvac_model, "start", lambda *a, **k: {"id": "hv_1", "status": "done", "deduplicated": True})
    calls["status"]["hv_1"] = {**RESULT}
    got = client.post(BASE + "/start", json={"sheet_id": SHEET}).json()
    assert got["state"] == "done" and got["duct_lf"] == 468.1 and got["fitting_count"] == 72


def test_add_to_sheet_is_idempotent_and_the_status_says_the_job_is_added(env, monkeypatch):
    """Live 2026-12-14: Add to sheet stayed clickable after adding. The job is marked added (the card reads "Added to
    sheet", also after reopening or running the same sheet again), and a second add puts nothing new on the sheet."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["added"] is False
    first = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()
    assert first["added"] is True and first["proposed_count"] == 12
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["added"] is True
    again = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()
    assert again["proposed_count"] == 0 and again["added"] is True
    assert len([s for s in _read_doc(root)["shapes"] if s["sheet_id"] == SHEET]) == 12
    # Run again on the same sheet and scale: the platform answers the same job, still added
    monkeypatch.setattr(hvac_model, "start", lambda *a, **k: {**RESULT, "id": "hv_1", "deduplicated": True})
    got = client.post(BASE + "/start", json={"sheet_id": SHEET}).json()
    assert got["state"] == "done" and got["added"] is True
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["added"] is True


def _close_neighbours():
    """The fixture plus what a dense mechanical sheet has: a second fitting a few inches from the first (an elbow beside a
    tee), a second short supply run of the same size right beside the first, and one run the model sent without a line."""
    items = [dict(i) for i in RESULT["items"]]
    fit = next(i for i in items if i["label"] == "fitting")
    b = fit["box"]
    items.append({**fit, "box": [b[0] + 12, b[1] + 6, b[2] + 12, b[3] + 6]})
    sup = next(i for i in items if i["label"] == "supply_duct")
    (x0, y0), (x1, y1) = sup["line"]
    items.append({**sup, "line": [[x0 + 14, y0], [x1 + 14, y1]], "box": [sup["box"][0] + 14, sup["box"][1], sup["box"][2] + 14, sup["box"][3]]})
    items.append({"label": "return_duct", "confidence": 0.95, "length_ft": 4.0, "attrs": {"attached_size": "10x8"}})
    return {**RESULT, "items": items}


def test_every_item_the_model_found_lands_or_is_counted_with_why(env):
    """Live 2026-12-14: 2 of the model's objects were silently not added, and the duct total came up short. The repeat check
    meant for a second pass dropped a fitting beside another and a run beside its twin; a run without a line vanished."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = _close_neighbours()
    out = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()
    assert out["proposed_count"] == 14, out                    # 12 + the second fitting + the twin run
    assert out["by_condition"]["Duct fittings"] == 2 and out["by_condition"]['Supply duct 8"Ø'] == 3
    assert out["not_added_count"] == 1 and out["not_added"] == {"the model sent no line to draw it": 1}
    assert "Not added: 1" in out["message"] and "no line" in out["message"]
    again = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()   # a second pass still doubles nothing
    assert again["proposed_count"] == 0 and again["not_added"].get("already on the sheet") == 14
    assert len([s for s in _read_doc(root)["shapes"] if s["sheet_id"] == SHEET]) == 14


def test_a_flex_run_carries_the_models_length_not_its_chord(env):
    """Live 2026-12-14: Flex duct 18.45 LF in its condition, 39.1 LF from the model. The model measures a flex run along the
    curve drawn on the sheet and sends the straight line between its ends (fixture: 1.35 ft over a 0.64 ft line); the shape
    keeps the model's ratio and its quantity is the line x that ratio. Rigid runs measure along their line (no ratio)."""
    rows = {r["condition"]: r for r in hvac_model.rows(RESULT)["runs"]}
    assert rows["flex_duct"]["length_factor"] == pytest.approx(1.35 / 0.6418, abs=0.01)
    assert all("length_factor" not in r for k, r in rows.items() if k != "flex_duct")
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    assert client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()["proposed_count"] == 12
    doc = _read_doc(root)
    cond = {c["id"]: c["finish_tag"] for c in doc["conditions"]}
    flex = next(s for s in doc["shapes"] if cond[s["condition_id"]] == "Flex duct")
    f = flex["origin"]["hvac"]["length_factor"]
    assert flex["computed"]["perimeter_lf"] == pytest.approx(flex["computed"]["plan_lf"] * f, abs=1e-6)
    sup = next(s for s in doc["shapes"] if cond[s["condition_id"]] == 'Supply duct 8"Ø')
    assert "length_factor" not in sup["origin"]["hvac"] and "plan_lf" not in sup["computed"]
    # the shared quantity computer gives the same figure on a recompute (canvas load, drag, rescale)
    import subprocess
    out = subprocess.run(["node", "--input-type=module", "-e", (
        "import { computeShapeMetrics } from './frontend/src/lib/shapeMetrics.js';"
        f"const s = {json.dumps({k: flex[k] for k in ('measure_role', 'verts_norm', 'origin')})};"
        "const q = computeShapeMetrics(s, { w: 1000, h: 1000 }, 0.05, {});"
        "const p = computeShapeMetrics({ ...s, origin: {} }, { w: 1000, h: 1000 }, 0.05, {});"
        "console.log(JSON.stringify([q.perimeter_lf, p.perimeter_lf]));")],
        capture_output=True, text=True, cwd=Path(__file__).resolve().parents[2])
    q, p = json.loads(out.stdout)
    assert q == pytest.approx(p * f, rel=1e-5)


def test_the_conditions_total_the_models_lengths_on_the_sheet_it_read(env):
    """B20b end to end: on the sheet the model read (2592 x 1728 pt at 1" = 8 ft, the fixture's own frame), every duct and
    flex condition's quantity is the model's length for its runs, close neighbours included."""
    client, root, calls = env
    doc = fitz.open()
    for _ in range(16):
        doc.new_page(width=2592, height=1728).draw_rect(fitz.Rect(20, 30, 80, 90))
    doc.save(root / "p1" / "source" / "plan.pdf")
    doc.close()
    ann = _read_doc(root)
    ann["sheets"][0]["units_per_px"] = 8.0 / 144.0          # 1" = 8 ft on the 2x canvas: what the model was sent
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(ann))
    assert client.post(BASE + "/start", json={"sheet_id": SHEET}).status_code == 200
    answer = _close_neighbours()
    calls["status"]["hv_1"] = answer
    out = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()
    assert out["proposed_count"] == 14, out
    doc = _read_doc(root)
    tag = {c["id"]: c["finish_tag"] for c in doc["conditions"]}
    got: dict = {}
    for s in doc["shapes"]:
        if s["measure_role"] == "linear":
            got[tag[s["condition_id"]]] = got.get(tag[s["condition_id"]], 0) + s["computed"]["perimeter_lf"]
    want: dict = {}
    for r in hvac_model.rows(answer)["runs"]:
        want[r["condition_name"]] = want.get(r["condition_name"], 0) + r["length_model_ft"]
    assert got.keys() == want.keys()
    for name in want:
        assert got[name] == pytest.approx(want[name], rel=0.01), name


def _set_origin(root, origin):
    doc = _read_doc(root)
    doc["sheets"][0]["scale_origin"] = origin
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))


UNCONFIRMED = {"actor": "agent", "via": "mcp/agent", "confirmed": False, "selected_label": '1/4" = 1\'-0"'}
CONFIRMED = {"actor": "Michael", "via": "canvas", "confirmed": True, "selected_label": '1/4" = 1\'-0"'}


def test_runs_held_for_an_unconfirmed_scale_are_added_once_it_is_confirmed(env):
    """Final-walk QA (M-106): on a sheet whose scale nobody had confirmed, Add to sheet placed the counts and held back
    every duct run ("Physical calibration needs confirmation"); after the scale was confirmed the button stayed "Added to
    sheet" and Refresh did nothing, so no duct condition or line ever landed. The held runs are said in the status, become
    addable once the scale is confirmed (same scale: no new paid run), and adding them makes the duct conditions."""
    client, root, calls = env
    _set_origin(root, UNCONFIRMED)
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    first = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()
    assert first["proposed_count"] == 6, first                 # 3 grilles + equipment + fitting + accessory
    assert first["held_count"] == 6 and first["not_added_count"] == 6
    assert list(first["not_added"]) == ["held until this sheet's scale is confirmed"]
    st = client.get(BASE, params={"sheet_id": SHEET}).json()
    assert st["added"] is True and st["held_count"] == 6 and st["held_ready"] is False
    assert not [c for c in _read_doc(root)["conditions"] if c.get("measure_kind") == "linear"]

    _set_origin(root, CONFIRMED)                                 # the person confirms the same scale on the canvas
    st = client.get(BASE, params={"sheet_id": SHEET}).json()
    assert st["held_count"] == 6 and st["held_ready"] is True and st.get("held_rerun") is not True
    n_starts = len(calls["start"])
    again = client.post(BASE + "/propose", json={"sheet_id": SHEET})
    assert again.status_code == 200, again.text
    out = again.json()
    assert out["proposed_count"] == 6 and out["held_count"] == 0, out
    assert set(out["by_condition"]) == {'Supply duct 8"Ø', 'Return duct 6"Ø', "Exhaust duct — Needs size",
                                        "Outside air duct 30x10", "Flex duct"}
    assert len(calls["start"]) == n_starts                         # no second paid run
    doc = _read_doc(root)
    runs = [s for s in doc["shapes"] if s["sheet_id"] == SHEET and s["measure_role"] == "linear"]
    assert len(runs) == 6 and all(s["computed"]["perimeter_lf"] > 0 for s in runs)
    assert len([s for s in doc["shapes"] if s["sheet_id"] == SHEET]) == 12      # the counts did not double
    st = client.get(BASE, params={"sheet_id": SHEET}).json()
    assert st["added"] is True and st["held_count"] == 0


def test_held_runs_after_the_scale_changed_need_a_new_run(env):
    """Confirmed at a different scale than the run measured at: the held runs are not added at the old scale; the card is
    told to run the sheet again (the propose route refuses as before)."""
    client, root, calls = env
    _set_origin(root, UNCONFIRMED)
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    client.post(BASE + "/propose", json={"sheet_id": SHEET})
    doc = _read_doc(root)
    doc["sheets"][0]["units_per_px"] = 0.1
    doc["sheets"][0]["scale_origin"] = CONFIRMED
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    st = client.get(BASE, params={"sheet_id": SHEET}).json()
    assert st["held_count"] == 6 and st["held_ready"] is False and st["held_rerun"] is True
    r = client.post(BASE + "/propose", json={"sheet_id": SHEET})
    assert r.status_code == 409 and "run it again" in r.text


def test_downloads_at_an_unconfirmed_scale_hold_the_lengths_and_say_why(env, monkeypatch):
    """Final-walk QA (M-106): the Bid sheet CSV and Overlay PDF printed the model's duct lengths at a scale nobody had
    confirmed, with no word of it. Until the scale is confirmed both are made here: the CSV leaves the lengths blank and
    says why on every row (counts stay), the overlay is stamped. Confirmed, the model's own outputs come back."""
    import csv
    import io
    from pypdf import PdfReader
    client, root, calls = env
    _set_origin(root, UNCONFIRMED)
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    client.get(BASE, params={"sheet_id": SHEET})
    own = []
    monkeypatch.setattr(hvac_model, "artifact", lambda jid, kind: own.append(kind) or (
        b"Condition,Quantity\nSupply duct,24.22\n", "text/csv", "bidsheet.csv"))
    r = client.get(BASE + "/artifact", params={"sheet_id": SHEET, "kind": "csv"})
    assert r.status_code == 200 and own == []                      # not the model's own lengths
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    by = {row["Condition"]: row for row in rows}
    sup = by['Supply duct 8"Ø']
    assert sup["Unit"] == "LF" and sup["Quantity"] == "" and sup["Sheet metal SF"] == ""
    assert "unconfirmed" in sup["Scale"].lower()
    assert by["Supply diffusers & registers"]["Quantity"] == "2"          # counts do not depend on the scale
    r = client.get(BASE + "/artifact", params={"sheet_id": SHEET, "kind": "pdf"})
    assert r.status_code == 200 and own == []
    assert "SCALE UNCONFIRMED" in " ".join(PdfReader(io.BytesIO(r.content)).pages[0].extract_text().split())

    _set_origin(root, CONFIRMED)
    r = client.get(BASE + "/artifact", params={"sheet_id": SHEET, "kind": "csv"})
    assert r.status_code == 200 and own == ["csv"] and b"24.22" in r.content

    doc = _read_doc(root)                                               # the scale changed after the run
    doc["sheets"][0]["units_per_px"] = 0.1
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = client.get(BASE + "/artifact", params={"sheet_id": SHEET, "kind": "csv"})
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert own == ["csv"] and all(row["Quantity"] == "" for row in rows if row["Unit"] == "LF")
    assert "changed" in rows[0]["Scale"].lower()


def test_hvac_placement_cannot_report_missing_batches_as_added(env):
    import hvac_model_api
    client, root, calls = env
    assert client.post(BASE + "/start", json={"sheet_id": SHEET}).status_code == 200
    with pytest.raises(HTTPException) as error:
        hvac_model_api._mark_added("p1", "hv_1", expected={"missing"})
    assert error.value.status_code == 409
    assert not _read_doc(root)[hvac_model.JOBS_KEY]["hv_1"].get("added")
    assert hvac_model.JOBS_KEY not in client.get("/api/projects/p1/canvas/annotations").json()


def test_schedule_review_is_gated_and_uses_only_this_sheets_cached_anchors(env, monkeypatch):
    from project_record import storage
    from test_hvac_sheet_review import _record
    import plan_reading
    client, root, calls = env
    assert client.post(BASE + "/start", json={"sheet_id": SHEET}).status_code == 200
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)
    calls["status"]["hv_1"] = {**RESULT, "items": [{"label": "grille", "box_norm": [.10, .10, .12, .12]}]}
    status = client.get(BASE, params={"sheet_id": SHEET}).json()
    assert status["schedule_review"]["state"] == "indexer_required"
    path = BASE + "/review"
    assert client.get(path, params={"sheet_id": SHEET}).status_code == 402
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(storage, "load", lambda directory: _record(SHEET))
    before = _read_doc(root)["rev"]
    first = client.get(path, params={"sheet_id": SHEET, "limit": 1}).json()
    assert first["state"] == "ready" and first["total"] == 2 and first["next_offset"] == 1
    assert first["issues"][0]["reason"] == "missing_tag"
    assert client.get(path, params={"sheet_id": SHEET, "offset": 1}).json()["issues"][0]["reason"] == "no_device"
    assert client.get(path, params={"sheet_id": "plan.pdf#15"}).status_code == 404
    assert before == _read_doc(root)["rev"]
    assert client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()["proposed_count"] == 1
    kept = next(x for x in _read_doc(root)["shapes"] if x.get("origin", {}).get("hvac"))
    assert kept["origin"]["hvac"]["schedule"]["row_id"] == "row:1"
    assert kept["origin"]["reviewed"] is False


def test_review_agent_seat_is_scoped_to_own_result(env, monkeypatch):
    import plan_reading
    import hvac_model_api
    from types import SimpleNamespace
    client, root, calls = env
    assert client.post(BASE + "/start", json={"sheet_id": SHEET}).status_code == 200
    calls["status"]["hv_1"] = RESULT
    assert client.get(BASE, params={"sheet_id": SHEET}).status_code == 200
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    req = SimpleNamespace(headers={})
    job = _read_doc(root)[hvac_model.JOBS_KEY]["hv_1"]
    assert job.get("review_owner")
    args = ("p1", req, SHEET, 0, 10)
    got = hvac_model_api.review_issues(*args, {"role": "agent", "on_behalf_of": TEST_MANAGER})
    assert got["job_id"] == "hv_1"
    for other in ({"role": "agent", "on_behalf_of": "Other Reviewer"}, {"role": "agent"}):
        with pytest.raises(HTTPException) as refused:
            hvac_model_api.review_issues(*args, other)
        assert refused.value.status_code == 404


def test_assumed_2x_oversized_frame_is_self_healed_from_rigid_duct_scale():
    """Platform fallback `basis: 'assumed'` assumes 5529.6 px long side (1/8\"=1'-0\"), which shrinks
    1/4\"=1'-0\" sheets (rendered at 2764.8 px, 19.2 px/ft) to 50% in the top-left corner. _frame()
    and _px_per_ft() reconcile the true render frame from the rigid duct lines' own px/ft."""
    result = {
        "scale_ft_per_in": 4.0,
        "frame": {"px_per_pt": 2.133333, "width_px": 5529.6, "height_px": 3686.4, "basis": "assumed"},
        "items": [
            {"label": "supply_duct", "confidence": 0.95, "box": [1000.0, 600.0, 1480.0, 610.0],
             "line": [[1000.0, 605.0], [1480.0, 605.0]], "length_ft": 25.0, "attrs": {"attached_size": "12x10", "sys_name": "SA"}},
            {"label": "return_duct", "confidence": 0.94, "box": [1200.0, 800.0, 1584.0, 810.0],
             "line": [[1200.0, 805.0], [1584.0, 805.0]], "length_ft": 20.0, "attrs": {"attached_size": "14x10", "sys_name": "RA"}},
            {"label": "supply_duct", "confidence": 0.96, "box": [600.0, 900.0, 610.0, 1284.0],
             "line": [[605.0, 900.0], [605.0, 1284.0]], "length_ft": 20.0, "attrs": {"attached_size": "10x10", "sys_name": "SA"}},
            {"label": "grille", "confidence": 0.92, "box": [1382.4, 921.6, 1400.0, 940.0], "attrs": {"sys_name": "SA"}},
        ],
    }
    w, h = hvac_model._frame(result)
    assert abs(w - 2764.8) < 2.0 and abs(h - 1843.2) < 2.0
    assert abs(hvac_model._px_per_ft(result) - 19.2) < 0.05
    built = hvac_model.rows(result)
    assert len(built["runs"]) == 3 and len(built["markers"]) == 1
    # Grille at (1391.2, 930.8) on a 2764.8 x 1843.2 render lands near center (0.503, 0.505), NOT (0.25, 0.25)
    gx, gy = built["markers"][0]["center_norm"]
    assert 0.49 <= gx <= 0.52 and 0.49 <= gy <= 0.52

    # Single-duct sheet (e.g. diffuser/grille plan with 1 exhaust duct run) & 0-duct grille-only sheet at 1/4"=1'-0"
    one_duct = {
        "scale_ft_per_in": 4.0,
        "frame": {"px_per_pt": 2.133333, "width_px": 5529.6, "height_px": 3686.4, "basis": "assumed"},
        "items": [
            {"label": "exhaust_duct", "confidence": 0.94, "box": [481.0, 200.0, 490.0, 361.13],
             "line": [[485.0, 200.0], [485.0, 361.13]], "length_ft": 8.39, "attrs": {"sys_name": "EA"}},
            {"label": "grille", "confidence": 0.91, "box": [2440.0, 1480.0, 2462.0, 1511.0], "attrs": {"sys_name": "SA"}},
        ],
    }
    w1, h1 = hvac_model._frame(one_duct)
    assert abs(w1 - 2765.5) < 3.0 and abs(h1 - 1843.7) < 3.0
    zero_duct = {**one_duct, "items": [one_duct["items"][1]]}
    w0, h0 = hvac_model._frame(zero_duct)
    assert abs(w0 - 2764.8) < 2.0 and abs(h0 - 1843.2) < 2.0


def test_hvac_readd_enabled_after_shapes_deleted():
    import hvac_model_api
    from agent_runtime import receipts

    # Live HVAC shape on #18 -> _sheet_has_hvac_shapes is True; receipt kept
    ann = {
        "shapes": [
            {"id": "shp-1", "sheet_id": "plan.pdf#18", "origin": {"hvac": {"confidence": 0.9}}},
            {"id": "shp-floor", "sheet_id": "plan.pdf#7", "origin": {"floor_model": True}},
        ],
        receipts.KEY: {
            "candop_hvac": {"result": {"shape_ids": ["shp-1"]}},
            "candop_floor": {"result": {"shape_ids": ["shp-floor"]}},
        },
    }
    assert hvac_model_api._sheet_has_hvac_shapes(ann, "plan.pdf#18") is True
    hvac_model_api._clear_deleted_hvac_receipts(ann, "plan.pdf#18")
    assert "candop_hvac" in ann[receipts.KEY]

    # Delete all HVAC shapes on #18 -> _sheet_has_hvac_shapes is False and dead HVAC receipt is pruned
    ann["shapes"] = [s for s in ann["shapes"] if s["id"] != "shp-1"]
    assert hvac_model_api._sheet_has_hvac_shapes(ann, "plan.pdf#18") is False
    hvac_model_api._clear_deleted_hvac_receipts(ann, "plan.pdf#18")
    assert "candop_hvac" not in ann[receipts.KEY]
    assert "candop_floor" in ann[receipts.KEY]

