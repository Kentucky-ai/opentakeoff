"""Exercise owner-approved defaults through the real import/grid/formula paths."""
import pytest
from fastapi.testclient import TestClient

import costbook
import costbook_grid
import dimension_shadow
import formulas
import legacy_spreadsheets
import main
from legacy_spreadsheet_fixtures import ods


FLAGS = ('OTP_PREMIUM_LEGACY_SPREADSHEET_IMPORTS',
         'OTP_PREMIUM_DIMENSION_SHADOW', 'OTP_PREMIUM_COSTBOOK_GRID')


@pytest.fixture(autouse=True)
def default_flags(monkeypatch):
    for name in FLAGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('OTP_MULTI_REPLICA', '0')


def test_unset_flags_import_review_apply_and_shadow(monkeypatch):
    client = TestClient(main.app)
    summary = client.get('/api/library/costbook').json()
    assert summary['grid_enabled'] and '.ods' in summary['import_formats']
    upload = ods([('Costs', [['Name', 'Unit', 'Price'], ['Fictional panel', 'sf', 5]])])
    response = client.post('/api/library/costbook/import/preview',
                           files={'file': ('defaults.ods', upload)}, data={'kind': 'items'})
    assert response.status_code == 200, response.text
    preview = response.json()
    token = preview['preview_id']
    assert not preview['row_errors'] and costbook.load()['items'] == {}
    assert client.post('/api/library/costbook/import/commit', json={'preview_id': token}).status_code == 200
    item_id = next(iter(costbook.load()['items']))
    draft = client.post('/api/library/costbook/grid/preview', json={
        'kind': 'items', 'revision': costbook.revision(),
        'changes': [{'id': item_id, 'fields': {'unit_cost': '7.125'}}]})
    assert draft.status_code == 200, draft.text
    assert costbook.load()['items'][item_id]['unit_cost'] == 5
    applied = client.post('/api/library/costbook/grid/commit',
                          json={'preview_id': draft.json()['preview']['preview_id']})
    assert applied.status_code == 200, applied.text
    assert costbook.load()['items'][item_id]['unit_cost'] == 7.125
    observed = []
    monkeypatch.setattr(dimension_shadow, 'observe_formula', lambda *a, **kw: observed.append(kw))
    assert formulas.eval_formula('area / 9', {'area': 90}, dimensions={'area': 'area'}) == 10
    assert observed == [{'legacy_accepted': True}]


@pytest.mark.parametrize('value', ['0', '', 'false', 'invalid'])
def test_explicit_opt_out_refuses_new_grid_and_legacy_imports(monkeypatch, value):
    for name in FLAGS:
        monkeypatch.setenv(name, value)
    assert not legacy_spreadsheets.enabled() and not costbook_grid.enabled()
    summary = TestClient(main.app).get('/api/library/costbook').json()
    assert not summary['grid_enabled'] and '.ods' not in summary['import_formats']
    monkeypatch.setattr(dimension_shadow, 'observe_formula', lambda *a, **kw: pytest.fail('shadow disabled'))
    assert formulas.eval_formula('5/3', {}) == 1.6667


def test_default_activation_preserves_replica_restrictions(monkeypatch):
    monkeypatch.setenv('OTP_MULTI_REPLICA', '1')
    assert not legacy_spreadsheets.enabled() and not costbook_grid.enabled()


def test_default_activation_preserves_posix_lock_requirement(monkeypatch):
    monkeypatch.setattr(costbook_grid, 'fcntl', None)
    assert not costbook_grid.enabled()
