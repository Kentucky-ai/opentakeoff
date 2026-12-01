import json

import pytest
from fastapi.testclient import TestClient

import costbook
import main
import pricing
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path)
    (tmp_path/'p1').mkdir()
    (tmp_path/'p1'/'project.json').write_text(json.dumps({'id': 'p1', 'name': 'Fictional'}))
    pipeline.save_model('p1', WorksheetModel(project_id='p1'))
    costbook.put('labor_classes', 'lab', {'name': 'Installer', 'base_wage': 20})
    costbook.put('crews', 'crew', {'name': 'Crew', 'members': [{'labor_class_id': 'lab', 'count': 1}]})
    return TestClient(main.app)


def edit(client, target, fields, did=None):
    return client.post('/api/projects/p1/edit', json={'target': target, 'fields': fields, 'id': did})


def test_rates_bindings_and_codes_replay(client):
    code = next(iter(costbook.load()['cost_codes']))
    assert edit(client, 'markup', {'profit_pct': 10, 'escalation_pct': 3}).status_code == 200
    assert edit(client, 'labor_binding', {'label': '  Widget  labor ', 'crew_id': 'crew', 'units_per_hour': 25}).status_code == 200
    assert edit(client, 'cost_code_override', {'label': 'Widget', 'cost_code': code}).status_code == 200
    fresh = WorksheetModel(project_id='p1')
    pipeline._apply_decisions(fresh, pipeline.load_decisions('p1'))
    assert fresh.profit_pct == 10 and fresh.escalation_pct == 3
    assert fresh.labor_bindings['widget labor']['units_per_hour'] == 25
    assert fresh.cost_code_overrides['widget'] == code


@pytest.mark.parametrize('target,fields', [('markup', {'profit_pct': 'NaN'}), ('markup', {'equipment_margin_pct': 100}),
    ('labor_binding', {'label': 'Labor', 'crew_id': 'missing'}), ('labor_binding', {'label': 'Labor', 'units_per_hour': 0}),
    ('cost_code_override', {'label': 'Widget', 'cost_code': 'missing'}), ('markup', {'markup_stack': [{'kind': 'cost', 'rate_pct': 'Infinity'}]})])
def test_invalid_edit_logs_nothing(client, target, fields):
    assert edit(client, target, fields).status_code in (400, 422)
    assert pipeline.load_decisions('p1') == []


def test_one_selected_quote_per_package(client):
    for did, amount in [('q1', 50), ('q2', 70)]:
        assert edit(client, 'sub_quote_add', {'package': 'Package', 'vendor': did, 'amount': amount}, did).status_code == 200
    assert edit(client, 'sub_quote_select', {}, 'q1').status_code == 200
    response = edit(client, 'sub_quote_select', {}, 'q2')
    assert response.status_code == 200
    assert [q['id'] for q in response.json()['subcontract_quotes'] if q['selected']] == ['q2']
    result = pricing.price_model(pipeline.load_model('p1'), pricing.STUB)
    assert result['totals']['by_category']['subcontract'] == 70


def test_standard_rates_update_custom_steps(client):
    stack = pricing.LEGACY_STACK(WorksheetModel(project_id='p1'))
    assert edit(client, 'markup', {'markup_stack': stack}).status_code == 200
    response = edit(client, 'markup', {'labor_margin_pct': 25})
    assert next(s for s in response.json()['markup_stack'] if s['id'] == 'labor_margin')['rate_pct'] == 25
