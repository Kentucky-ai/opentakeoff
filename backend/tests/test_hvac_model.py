"""The HVAC model (Beta): hvac_model.py (client, kept answers, takeoff rows) and hvac_model_api.py (start / status / propose), with the
platform mocked. The answer is a trimmed real one (fixtures/hvac_job_result.json: Ike Skelton M-106, drawn 2592 x 1728 pt, 1" = 8 ft)."""
import json
from pathlib import Path

import httpx
import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import hvac_model
import main
import otp_users
from conftest import TEST_ROSTER
from test_agent_shapes import _read_doc, ws  # noqa: F401 — ws is a fixture

SHEET = "plan.pdf#16"
BASE = "/api/projects/p1/hvac-model"
RESULT = json.loads((Path(__file__).parent / "fixtures" / "hvac_job_result.json").read_text())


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
    assert got["state"] == "done" and got["object_count"] == 12 and got["review_count"] == 2 and got["duct_lf"] == 468.1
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
        "Grilles, registers & diffusers": 3,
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
    assert conds["Grilles, registers & diffusers"]["measure_kind"] == "count" and conds["Equipment (air handlers, fans, units)"]["measure_kind"] == "count"
    shapes = [s for s in doc["shapes"] if s["sheet_id"] == SHEET]
    assert len(shapes) == 12 and all(s["origin"]["reviewed"] is False for s in shapes)     # Suggested until the estimator keeps them
    by_cond = {}
    for s in shapes:
        by_cond.setdefault(next(c["finish_tag"] for c in doc["conditions"] if c["id"] == s["condition_id"]), []).append(s)
    sup = by_cond['Supply duct 8"Ø']
    assert all(s["measure_role"] == "linear" and len(s["verts_norm"]) == 2 and s["computed"]["perimeter_lf"] > 0 for s in sup)
    assert all(s["measure_role"] == "count" and s["computed"]["count"] == 1 for s in by_cond["Grilles, registers & diffusers"])
    assert all(s["measure_role"] == "count" and s["computed"]["count"] == 1 for s in by_cond["Duct fittings"])
    assert all(s["measure_role"] == "count" and s["computed"]["count"] == 1 for s in by_cond["Dampers, valves & risers"])
    checked = [s for s in shapes if s["origin"]["hvac"]["review"]]
    assert len(checked) == 3 and all(s["label"].endswith("(check)") and s["origin"]["hvac"]["review_note"] for s in checked)
    assert any("CFM" in s["label"] for s in by_cond["Grilles, registers & diffusers"])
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
