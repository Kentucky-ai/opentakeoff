"""All enabled engines through actual upload, background index and read APIs."""
import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import config
import secrets
import plan_index
import store
from reading import health,settings,tools

ROOT=Path(__file__).resolve().parents[2]


def test_all_engine_upload_proof(tmp_path,monkeypatch):
    binary=Path(settings.SETTINGS.dwg2dxf)
    if not binary.is_file() or not plan_index.available():
        pytest.skip('native DWG executable and Node dependencies required')
    # Check shipped defaults before opting this disposable workspace in. Reader
    # activation is a separate change; the foundation must prove both modes.
    for name in settings.ENGINE_VARIABLES.values():monkeypatch.delenv(name,raising=False)
    variables=dict(OTP_DWG2DXF=str(binary),OTP_READING_PYTHON=settings.SETTINGS.python,
                   OTP_READING_CACHE_DIR=str(tmp_path/'cache'))
    defaults=settings.ReadingSettings.from_env(variables)
    for module in (settings,health,tools):monkeypatch.setattr(module,'SETTINGS',defaults)
    assert TestClient(main.app).get('/api/reading/health').json()['modes']==settings.DEFAULTS['modes']
    variables.update({name:'on' for name in settings.ENGINE_VARIABLES.values()})
    for name,value in variables.items():monkeypatch.setenv(name,value)
    configuration=settings.ReadingSettings.from_env(variables)
    for module in (settings,health,tools):monkeypatch.setattr(module,'SETTINGS',configuration)
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path/'projects');store.PROJECTS_DIR.mkdir()
    plan_index._reading_suffix.cache_clear()
    spec=importlib.util.spec_from_file_location('reading_upload_proof',ROOT/'scripts/reading_upload_proof.py')
    proof=importlib.util.module_from_spec(spec);spec.loader.exec_module(proof)
    client=TestClient(main.app)
    token=secrets.token_urlsafe(32)
    monkeypatch.setattr(config,'AGENT_TOKEN',token)
    def request(method,path,*,json_body=None,body=None,content_type='application/json'):
        # Human sessions take precedence over agent headers. Engine routes use
        # the real agent-token principal; fixture setup/cleanup keeps its manager.
        cookies=dict(client.cookies)
        if path.endswith(('/agent-trace-room','/trace-line','/symbol-sweep')):
            client.cookies.clear()
        try:
            response=client.request(method,path,json=json_body,content=body,
                                    headers={'Content-Type':content_type,'X-Spline-Agent-Token':token})
        finally:
            client.cookies.update(cookies)
        assert response.status_code==200,response.text
        return response.json()
    folder=tmp_path/'fixtures';folder.mkdir()
    result=proof.run_proof('',request,proof.fixtures(folder))
    assert result['passed'] and result['indexed_pages']==8
    assert not list(store.PROJECTS_DIR.iterdir())
    plan_index._reading_suffix.cache_clear()
