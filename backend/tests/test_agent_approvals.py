"""Exact decisions, stale previews and uncertain writes are actual domain gates."""
import copy
from conftest import hosted_models_on
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import agent_tokens
import config
import main
import otp_users
import store
from agent_runtime import approvals
from conftest import TEST_ROSTER
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel, ScopeItem, Measure


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    pid = store.create_project("Fictional Approval Fixture")["id"]
    store.update_project(pid, owner="Pat Manager")
    model = WorksheetModel(project_id=pid, project_name="Fictional Approval Fixture", scope_items=[
        ScopeItem(id="keep", finish_tag="P-1", trade="paint", measure=Measure(area_sf=36)),
        ScopeItem(id="drop", finish_tag="p-1", trade="paint", measure=Measure(perimeter_lf=12))])
    pipeline.save_model(pid, model)
    main._write_annotations(pid, {"conditions": [{"id": "c1", "scope_item_id": "drop"}], "shapes": [], "sheets": []})
    user = TestClient(main.app)
    agent = TestClient(main.app)
    agent.cookies.clear()
    agent.headers["X-Spline-Agent-Token"] = agent_tokens.mint_turn("Pat Manager")
    return user, agent, pid


def pending(env, action="scope_merge", args=None):
    user, agent, pid = env
    path = f"/api/projects/{pid}/" + ("scope/merge" if action == "scope_merge" else "estimate-template/apply")
    args = args or {"keep_id": "keep", "drop_ids": ["drop"], "confirmed": True}
    result = agent.post(path, json=args)
    assert result.status_code == 409, result.text
    body = result.json()["detail"]
    assert body["code"] == "approval_required"
    record = body["approval"]
    if action == "scope_merge":
        assert {"field": "measure.perimeter_lf", "from": None, "to": 12} in record["preview"]["keeper_changes"]
    return path, args, f"/api/projects/{pid}/agent-approvals/{record['approval_id']}", record


@pytest.mark.parametrize("action,args", [("scope_merge", {"keep_id": "keep", "drop_ids": ["drop"], "confirmed": True}),
                                          ("apply_estimate_template", {"template_id": "builtin", "confirmed": True})])
def test_model_boolean_cannot_authorize_and_human_decision_executes_once(env, action, args):
    user, agent, pid = env
    before = pipeline.load_model(pid).model_dump(mode="json")
    path, args, url, record = pending(env, action, args)
    assert pipeline.load_model(pid).model_dump(mode="json") == before
    assert agent.post(url + "/decision", json={"approve": True}).status_code == 403
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    payload = {**args, "approval_id": record["approval_id"]}
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(lambda _: agent.post(path, json=payload), range(3)))
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    assert sum(r.json().get("replayed") is True for r in responses) == 2
    assert user.get(url).json()["state"] == "committed"
    assert approvals.KEY not in user.get(f"/api/projects/{pid}/canvas/annotations").json()


@pytest.mark.parametrize("change", ["model", "annotations", "source_manifest", "work_package"])
def test_changed_material_inputs_require_a_fresh_decision(env, change):
    user, agent, pid = env
    path, args, url, record = pending(env)
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    if change == "model":
        model = pipeline.load_model(pid); model.notes = "revised fixture"; pipeline.save_model(pid, model)
    elif change == "annotations":
        ann = main._read_annotations(pid); ann["conditions"][0]["label"] = "Revised"; main._write_annotations(pid, ann)
    elif change == "work_package":
        store.update_project(pid, work_packages=[{"id": "general", "label": "General", "trade": "general"}],
            active_work_package_id="general", work_package_version=1)
    else:
        store.update_project(pid, source_files=[{"name": "revision.pdf", "sha256": "new-fixture"}])
    response = agent.post(path, json={**args, "approval_id": record["approval_id"]})
    assert response.status_code == 409 and "changed" in response.text.lower()
    assert len(pipeline.load_model(pid).scope_items) == 2


def test_expired_declined_and_foreign_requests_cannot_run(env):
    user, agent, pid = env
    path, args, url, record = pending(env)
    user.post(url + "/decision", json={"approve": False}).raise_for_status()
    assert agent.post(path, json={**args, "approval_id": record["approval_id"]}).status_code == 409
    _, _, url2, record2 = pending(env)
    ann = main._read_annotations(pid)
    ann[approvals.KEY][record2["approval_id"]]["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    main._write_annotations(pid, ann, server_state=True)
    assert user.post(url2 + "/decision", json={"approve": True}).status_code == 409
    foreign = TestClient(main.app); foreign.cookies.clear()
    foreign.headers["X-Spline-Agent-Token"] = agent_tokens.mint_turn("Lee Lead")
    assert foreign.get(url).status_code == 404
    assert foreign.post(path, json={**args, "approval_id": record["approval_id"]}).status_code == 404


def test_wrong_arguments_and_browser_ledger_forgery_do_not_enlarge_a_grant(env):
    user, agent, pid = env
    path, args, url, record = pending(env)
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    assert agent.post(path, json={**args, "keep_id": "drop", "drop_ids": ["keep"], "approval_id": record["approval_id"]}).status_code == 409
    ann = main._read_annotations(pid)
    forged = copy.deepcopy(ann); forged[approvals.KEY][record["approval_id"]]["state"] = "committed"
    main._write_annotations(pid, forged)
    assert main._read_annotations(pid)[approvals.KEY][record["approval_id"]]["state"] == "approved"


def test_failure_after_file_effect_is_uncertain_and_cannot_be_replayed(env, monkeypatch):
    user, agent, pid = env
    path, args, url, record = pending(env)
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    original = pipeline.record_and_project
    def lose_reply(*a, **kw):
        original(*a, **kw)
        raise OSError("fictional failure after persisted effect")
    monkeypatch.setattr(pipeline, "record_and_project", lose_reply)
    payload = {**args, "approval_id": record["approval_id"]}
    with pytest.raises(OSError):
        agent.post(path, json=payload)
    assert user.get(url).json()["state"] == "outcome_unknown"
    assert agent.post(path, json=payload).status_code == 409
    assert len(pipeline.load_model(pid).scope_items) == 1


def test_model_lock_flag_is_blocked_at_shared_guard_but_exact_manager_grant_works(env):
    user, agent, pid = env
    store.update_project(pid, status="submitted")
    response = agent.post(f"/api/projects/{pid}/edit", json={"target": "margin", "fields": {"labor_margin_pct": 10}, "locked_ok": True})
    assert response.status_code == 403 and "model locked_ok" in response.text
    assert pipeline.load_model(pid).labor_margin_pct != 10
    path, args, url, record = pending(env, args={"keep_id": "keep", "drop_ids": ["drop"], "locked_ok": True})
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    response = agent.post(path, json={**args, "approval_id": record["approval_id"]})
    assert response.status_code == 200, response.text
    assert len(pipeline.load_model(pid).scope_items) == 1


def test_manager_authority_is_rechecked_after_approval(env, monkeypatch):
    user, agent, pid = env
    store.update_project(pid, status="submitted")
    path, args, url, record = pending(env, args={"keep_id": "keep", "drop_ids": ["drop"], "locked_ok": True})
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    demoted = {**TEST_ROSTER, "Pat Manager": "estimator"}
    monkeypatch.setattr(otp_users, "roster", lambda: dict(demoted))
    response = agent.post(path, json={**args, "approval_id": record["approval_id"]})
    assert response.status_code == 403
    assert len(pipeline.load_model(pid).scope_items) == 2


def test_shared_agent_cannot_claim_a_persons_approval(env, monkeypatch):
    _, agent, _ = env
    monkeypatch.setattr(config, "AGENT_TOKEN", "fictional-shared-agent")
    agent.headers["X-Spline-Agent-Token"] = "fictional-shared-agent"
    response = agent.post(f"/api/projects/{env[2]}/scope/merge", json={"keep_id": "keep", "drop_ids": ["drop"]})
    assert response.status_code == 403 and "personal agent identity" in response.text


@pytest.fixture
def paid_env(env, monkeypatch):
    import jobs
    import claude
    import suites
    user, agent, pid = env
    started = []
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(suites, "is_on", lambda _: True)
    estimate = {"pages": 12, "files": 1, "size_class": "small", "est_cost_usd": .4, "legs": ["fictional-reader"]}
    monkeypatch.setattr(pipeline, "estimate_parse", lambda _, **kw: {**copy.deepcopy(estimate), "profile": "flooring", "sheets": kw.get("sheets", ["fictional.pdf"])})
    import hashlib
    path = store.PROJECTS_DIR / pid / "source" / "fictional.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-fictional approval boundary")
    source_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(pipeline, "_pdf_page_count", lambda *a: 12)
    store.update_project(pid, source_files=[{"name": "fictional.pdf", "sha256": source_hash}], ai_settings={"parser": True})
    def launch(project_id, **kwargs):
        # The launch claim has already been durably saved before this boundary.
        records = main._read_annotations(pid)[approvals.KEY]
        if records:
            assert any(r["state"] == "executing" for r in records.values())
        started.append((project_id, kwargs))
        return {"state": "running", "started": "fixture"}
    monkeypatch.setattr(jobs, "start_parse", launch)
    return user, agent, pid, started, estimate


def paid_pending(paid_env, *, confirm=False):
    user, agent, pid, _, _ = paid_env
    path = f"/api/projects/{pid}/parse"
    response = agent.post(path, params={"confirm": confirm}, json={"sheets": ["fictional.pdf"]})
    assert response.status_code == 409, response.text
    record = response.json()["detail"]["approval"]
    return path, f"/api/projects/{pid}/agent-approvals/{record['approval_id']}", record


def test_paid_model_flags_do_not_spend_and_exact_person_decision_launches_once(paid_env):
    user, agent, pid, started, _ = paid_env
    path, url, record = paid_pending(paid_env, confirm=True)
    assert not started
    assert record["preview"]["documents"]["pages"] == 12
    assert "cost_estimate" not in record["preview"] and "est_cost_usd" not in str(record["preview"])
    assert agent.post(url + "/decision", json={"approve": True}).status_code == 403
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    arguments = {"confirm": True, "approval_id": record["approval_id"]}
    result = agent.post(path, params=arguments, json={"sheets": ["fictional.pdf"]})
    assert result.status_code == 200 and len(started) == 1
    for _ in range(3):
        replay = agent.post(path, params=arguments, json={"sheets": ["fictional.pdf"]})
        assert replay.status_code == 200 and replay.json()["replayed"] is True
    assert len(started) == 1 and user.get(url).json()["state"] == "committed"


@pytest.mark.parametrize("changed", ["sources", "settings", "estimate"])
def test_paid_material_changes_invalidate_approved_launch(paid_env, changed):
    user, agent, pid, started, estimate = paid_env
    path, url, record = paid_pending(paid_env)
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    if changed == "sources":
        store.update_project(pid, source_files=[{"name": "fictional.pdf", "sha256": "revised-source"}])
    elif changed == "settings":
        store.update_project(pid, ai_settings={"parser": True, "rfi": False})
    else:
        estimate["est_cost_usd"] = 1
    response = agent.post(path, params={"approval_id": record["approval_id"]}, json={"sheets": ["fictional.pdf"]})
    assert response.status_code == 409 and not started


def test_paid_launch_failure_cannot_authorize_an_automatic_retry(paid_env, monkeypatch):
    import jobs
    user, agent, pid, started, _ = paid_env
    path, url, record = paid_pending(paid_env)
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    original = jobs.start_parse
    def lost_reply(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("fixture launch reply lost")
    monkeypatch.setattr(jobs, "start_parse", lost_reply)
    assert agent.post(path, params={"approval_id": record["approval_id"]}, json={"sheets": ["fictional.pdf"]}).status_code == 429
    assert user.get(url).json()["state"] == "outcome_unknown"
    assert agent.post(path, params={"approval_id": record["approval_id"]}, json={"sheets": ["fictional.pdf"]}).status_code == 409
    assert len(started) == 1


@pytest.mark.parametrize("tail", ["final-parse", "ingest", "ingest-audio", "reassess", "canvas/parse-schedule"])
def test_agent_cannot_bypass_paid_approval_using_another_entry_point(paid_env, tail):
    _, agent, pid, started, _ = paid_env
    response = agent.post(f"/api/projects/{pid}/{tail}", json={"confirmed": True})
    assert response.status_code == 403 and not started


@pytest.mark.parametrize("entrypoint", ["chat", "stream"])
def test_ui_approval_reference_cannot_approve_or_transfer_a_request(paid_env, monkeypatch, entrypoint):
    import llm
    user, _, pid, started, _ = paid_env
    monkeypatch.setattr(llm, "assistant_configured", lambda: True)
    monkeypatch.setattr(llm, "assistant_client", lambda: pytest.fail("invalid reference reached the model"))
    _, url, record = paid_pending(paid_env)
    body = {"project_id": pid, "message": "Continue the approved request.", "approval_id": record["approval_id"]}
    route = f"/api/assistant/{entrypoint}"
    assert user.post(route, json=body).status_code == 409, "pending reference is not a decision"
    foreign = TestClient(main.app)
    import users
    foreign.cookies.set("spline_session", users.make_token("Lee Lead"))
    assert foreign.post(route, json=body).status_code == 404
    assert user.post(route, json={**body, "project_id": None}).status_code == 422
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    ann = main._read_annotations(pid)
    ann[approvals.KEY][record["approval_id"]]["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    main._write_annotations(pid, ann, server_state=True)
    assert user.post(route, json=body).status_code == 409
    assert not started


@pytest.mark.parametrize('target,key,attribute',[('finish_price','price','finish_price_overrides'),
                                                ('labor_override','rate','labor_rate_overrides')])
def test_project_price_changes_require_exact_human_approval_and_replay_once(env,target,key,attribute):
    user,agent,pid=env
    path=f'/api/projects/{pid}/edit'
    args={'target':target,'fields':{'label':'Fictional quoted line',key:9.25}}
    before=pipeline.load_model(pid).model_dump(mode='json')
    response=agent.post(path,json=args)
    assert response.status_code==409,response.text
    record=response.json()['detail']['approval']
    assert record['preview']['to']==9.25 and record['preview']['label']=='fictional quoted line'
    assert pipeline.load_model(pid).model_dump(mode='json')==before
    url=f'/api/projects/{pid}/agent-approvals/{record["approval_id"]}/decision'
    assert agent.post(url,json={'approve':True}).status_code==403
    user.post(url,json={'approve':True}).raise_for_status()
    changed={**args,'fields':{'label':'Fictional quoted line',key:99},'approval_id':record['approval_id']}
    assert agent.post(path,json=changed).status_code==409
    payload={**args,'approval_id':record['approval_id']}
    response=agent.post(path,json=payload);response.raise_for_status()
    assert getattr(pipeline.load_model(pid),attribute)=={'fictional quoted line':9.25}
    repeated=agent.post(path,json=payload);repeated.raise_for_status()
    assert repeated.json()['replayed']


def test_price_approval_rejects_a_stale_preview_after_a_human_changes_the_rate(env):
    user,agent,pid=env;path=f'/api/projects/{pid}/edit'
    args={'target':'finish_price','fields':{'label':'fictional line','price':3}}
    record=agent.post(path,json=args).json()['detail']['approval']
    user.post(path,json={**args,'fields':{'label':'fictional line','price':4}}).raise_for_status()
    url=f'/api/projects/{pid}/agent-approvals/{record["approval_id"]}/decision'
    assert user.post(url,json={'approve':True}).status_code==409
    assert pipeline.load_model(pid).finish_price_overrides=={'fictional line':4}


def test_price_approval_survives_canvas_presence_heartbeat_but_not_unknown_session_data(env):
    user, agent, pid = env
    path = f'/api/projects/{pid}/edit'
    args = {'target':'finish_price','fields':{'label':'Fictional board','price':20}}
    result = agent.post(path, json=args)
    assert result.status_code == 409
    record = result.json()['detail']['approval']
    ann = main._read_annotations(pid)
    ann['session'] = {'id':'new-browser','started_ts':'later','client':'spline-canvas/2','last_canvas_put_ts':'later'}
    main._write_annotations(pid, ann)
    url = f"/api/projects/{pid}/agent-approvals/{record['approval_id']}/decision"
    user.post(url, json={'approve':True}).raise_for_status()
    agent.post(path, json={**args,'approval_id':record['approval_id']}).raise_for_status()
    assert pipeline.load_model(pid).finish_price_overrides['fictional board'] == 20
    from agent_runtime import protected_actions
    label = (protected_actions.price_labels(pipeline.load_model(pid), 'finish_price') or ['fictional board'])[0]
    second = agent.post(path, json={**args,'fields':{'label':label,'price':21}})
    record = second.json()['detail']['approval']
    # A price card depends on its own label's price and lines, not on unrelated project state (live 2026-11-05:
    # every waiting price card went stale while the person approved the one before it). Canvas/session data changing
    # leaves it valid; the same price changed underneath it does not.
    ann = main._read_annotations(pid)
    ann['session']['future_business_field'] = 'changed'
    main._write_annotations(pid, ann)
    model = pipeline.load_model(pid)
    model.finish_price_overrides[label] = 19                       # someone else set this same price meanwhile
    pipeline.save_model(pid, model)
    url = f"/api/projects/{pid}/agent-approvals/{record['approval_id']}/decision"
    assert user.post(url, json={'approve':True}).status_code == 409
    assert pipeline.load_model(pid).finish_price_overrides[label] == 19


def test_a_price_label_no_estimate_line_prices_under_is_refused_before_any_card(env):
    """Live 2026-10-20, Clinic: "lvt-1 installed" was approved and saved, matched no line, and the estimate kept its
    placeholder price. A label must be one of the estimate's own; a near one is named."""
    user, agent, pid = env
    path = f'/api/projects/{pid}/edit'
    user.post(path, json={'target': 'finish_price', 'fields': {'label': 'p-1', 'price': 1}}).raise_for_status()
    from agent_runtime import protected_actions
    labels = protected_actions.price_labels(pipeline.load_model(pid), 'finish_price')
    assert labels, "the fixture's estimate has material lines"
    wrong = agent.post(path, json={'target': 'finish_price', 'fields': {'label': labels[0] + ' installed', 'price': 4.25}})
    assert wrong.status_code == 422 and wrong.json()['detail']['code'] == 'unknown_price_label'
    assert repr(labels[0]) in wrong.json()['detail']['message']
    right = agent.post(path, json={'target': 'finish_price', 'fields': {'label': labels[0], 'price': 4.25}})
    assert right.status_code == 409 and right.json()['detail']['approval']
