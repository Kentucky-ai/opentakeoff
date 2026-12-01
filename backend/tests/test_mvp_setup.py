"""Fictional first-estimate and template-exchange recovery regressions."""
import io
import json

import openpyxl
import pytest
from fastapi.testclient import TestClient

import company_library as lib
import costbook
import main
import store
import users
from modules.estimator_guide import pipeline


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
def test_unmapped_cost_headers_can_be_reviewed_and_cannot_commit(extension):
    if extension == 'csv':
        data = b'Description,UOM,Purchase Price\nFictional tile,sf,2\n'
    else:
        wb = openpyxl.Workbook(); wb.active.append(['Description', 'UOM', 'Purchase Price']); wb.active.append(['Fictional tile', 'sf', 2])
        stream = io.BytesIO(); wb.save(stream); data = stream.getvalue()
    preview = costbook.preview('items', data, f'costs.{extension}')
    assert preview['needs_mapping'] and preview['headers'][0] == 'Description'
    assert preview['diff'] == [] and preview['row_errors']
    with pytest.raises(lib.LibraryError):
        costbook.commit(preview['preview_id'])
    assert not costbook.load()['items']
    mapped = costbook.preview('items', data, f'costs.{extension}', {'name': 'Description', 'unit': 'UOM', 'unit_cost': 'Purchase Price'})
    assert not mapped['needs_mapping'] and not mapped['row_errors']
    costbook.commit(mapped['preview_id'])
    assert len(costbook.load()['items']) == 1


def test_fresh_estimate_preview_is_read_only_apply_and_repeat_are_safe():
    client = TestClient(main.app)
    project = store.create_project('Fictional starter estimate')['id']
    template = lib.save_template('estimate', {'name': 'Mobilization', 'items': [{'name': 'Mobilization', 'qty': 1, 'unit': 'ls', 'unit_cost': 50}]})
    path = f'/api/projects/{project}/estimate-template'
    preview = client.post(path + '/preview', json={'template_id': template['id']})
    assert preview.status_code == 200 and preview.json()['initializes']
    assert pipeline.load_model(project) is None and not pipeline.load_decisions(project)
    result = client.post(path + '/apply', json={'template_id': template['id'], 'base_rev': 0})
    assert result.status_code == 200, result.text
    assert result.json()['model']['addons'][0]['qty'] == 1
    again = client.post(path + '/apply', json={'template_id': template['id']})
    assert again.status_code == 200 and again.json()['applied'] == 0
    assert len(pipeline.load_model(project).addons) == 1


def test_fresh_template_refuses_invalid_revision_and_invalid_formula_without_writes():
    client = TestClient(main.app); project = store.create_project('Fictional invalid setup')['id']
    template = lib.save_template('estimate', {'name': 'Invalid at zero', 'items': [{'name': 'Ratio', 'qty_formula': '1 / area_sf', 'unit_cost': 50}]})
    path = f'/api/projects/{project}/estimate-template/apply'
    result = client.post(path, json={'template_id': template['id']})
    assert result.status_code == 422, result.text
    assert pipeline.load_model(project) is None and not pipeline.load_decisions(project)
    template = lib.save_template('estimate', {'name': 'Empty'})
    result = client.post(path, json={'template_id': template['id'], 'base_rev': 'bad'})
    assert result.status_code == 400
    assert pipeline.load_model(project) is None
    result = client.post(path, json={'template_id': template['id']})
    assert result.status_code == 200 and pipeline.load_model(project) is not None


@pytest.mark.parametrize('kind', ['estimate', 'assembly', 'proposal', 'rfi'])
def test_template_file_review_commit_roundtrip_and_permissions(kind):
    client = TestClient(main.app)
    source = lib.get_template(kind, lib.list_templates(kind)[0]['id'])
    result = client.get(f"/api/library/template-files/{kind}/{source['id']}")
    assert result.status_code == 200
    packet = result.json(); packet['template']['name'] = 'Fictional imported template'
    packet['template']['id'] = source['id']; packet['template']['default'] = True
    data = json.dumps(packet).encode(); path = f'/api/library/template-files/{kind}'
    old = len(lib.list_templates(kind)); default = lib.default_id(kind) if kind != 'assembly' else None
    response = client.post(path, files={'file': ('template.json', data)})
    assert response.status_code == 200, response.text
    assert len(lib.list_templates(kind)) == old
    result = client.post(path, data={'preview': 'false'}, files={'file': ('template.json', data)})
    assert result.status_code == 200, result.text
    assert result.json()['id'] != source['id'] and len(lib.list_templates(kind)) == old + 1
    if kind != 'assembly': assert lib.default_id(kind) == default
    client.cookies.set('spline_session', users.make_token('Sam Estimator'))
    assert client.post(path, files={'file': ('template.json', data)}).status_code == 403
    assert client.get(f"/api/library/template-files/{kind}/{source['id']}").status_code == 200
    client.cookies.clear()
    assert client.get(f"/api/library/template-files/{kind}/{source['id']}").status_code == 401


@pytest.mark.parametrize('data', [b'not json', b'{"schema":"wrong"}', b'{"schema":"opentakeoff.company-template.v1","kind":"estimate","template":{"name":"Bad","markups":{"tax_rate_pct":NaN}}}', b'[]'])
def test_invalid_template_files_leave_library_unchanged(data):
    before = lib.list_templates('estimate')
    with pytest.raises(lib.LibraryError): lib.read_template_file('estimate', data)
    assert lib.list_templates('estimate') == before
