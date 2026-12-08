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
    t = httpx.MockTransport(lambda r: httpx.Response(402, json={"error": {"message": "credits used up"}}))
    with pytest.raises(hvac_model.HvacModelError) as e:
        hvac_model.start(tmp_path / "one.pdf", 0, 8.0, transport=t)
    assert e.value.status == 402 and "credits" in str(e.value)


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
