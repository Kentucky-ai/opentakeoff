"""The tour must reach real Scope/Estimate data, not silently stop at a PDF."""
import pytest
from fastapi.testclient import TestClient
import config
import main
import settings
import store


def test_reset_demo_populates_scope_and_estimate(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path / 'projects')
    monkeypatch.setattr(config, 'WORKSPACE_DIR', tmp_path)
    # a flooring company with no flooring conditions in its library gets the built-in flooring sample
    # (tests/test_sample_project.py covers the sample built from a company's own trades)
    settings.update_settings(trades_in_scope=['flooring'])
    client = TestClient(main.app)
    response = client.post('/api/demo/reset')
    assert response.status_code == 200 and response.json()['ok']
    model_response = client.get('/api/projects/demo-tour/model')
    assert model_response.status_code == 200
    model = model_response.json()
    assert len(model['scope_items']) >= 5
    assert len(model['estimate_lines']) > 0
    ann = client.get('/api/projects/demo-tour/canvas/annotations').json()
    expected = sum(s.get('computed', {}).get('area_sf', 0) for s in ann['shapes'] if s['measure_role'] == 'floor_area')
    observed = sum(s.get('measure', {}).get('area_sf', 0) or 0 for s in model['scope_items'])
    assert observed == pytest.approx(expected)
    # it opens with every condition in the estimate, by the canvas's own rule (lib/dirty.js)
    from test_sample_project import _js_dirty
    js = _js_dirty(ann)
    assert js is None or js['dirty'] == []
