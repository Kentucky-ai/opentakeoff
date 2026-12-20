"""Fictitious costs: typed entry, imports, rates and company-admin permissions."""
import io
import json

import openpyxl
import pytest
from fastapi.testclient import TestClient

import company_library as lib
import costbook
import main
import users


@pytest.fixture
def client():
    return TestClient(main.app)


def test_wage_and_crew_rates_are_computed_not_persisted():
    costbook.put('labor_classes', 'lab', {'name': 'Fictional installer', 'base_wage': 20, 'burden_pct': 25, 'fringe': 2})
    costbook.put('equipment', 'lift', {'name': 'Fictional lift', 'rate': 80, 'period': 'day'})
    costbook.put('crews', 'crew', {'name': 'Two installers', 'members': [{'labor_class_id': 'lab', 'count': 2}], 'equipment': [{'equipment_id': 'lift', 'count': 1}]})
    summary = costbook.summary()
    assert summary['labor_classes'][0]['loaded_rate'] == 27
    assert summary['crews'][0]['hourly_rate'] == 64
    assert 'loaded_rate' not in costbook.load()['labor_classes']['lab']
    assert 'hourly_rate' not in costbook.load()['crews']['crew']


def test_csv_preview_commit_and_idempotent_reimport():
    data = b'Name,Unit,Price,Vendor\nFictional paint,gal,"$12.50",Fictional supplier\n'
    preview = costbook.preview('items', data, 'items.csv')
    assert preview['added'] == 1 and preview['mapping']['unit_cost'] == 'Price'
    assert preview['diff'][0]['after']['unit_cost'] == 12.5
    assert not costbook.load()['items']
    assert costbook.commit(preview['preview_id'])['applied']
    assert not costbook.commit(preview['preview_id'])['applied']
    second = costbook.preview('items', data, 'items.csv')
    assert second['unchanged'] == 1 and second['added'] == 0
    assert (lib.root() / 'costbook_imports' / preview['preview_id'] / 'source').read_bytes() == data


def test_import_updates_a_typed_entry_of_the_same_name_instead_of_minting_a_twin():
    costbook.put('items', 'typed1', {'name': 'Fictional paint', 'unit': 'gal', 'unit_cost': 10})
    preview = costbook.preview('items', b'Name,Unit,Price\nfictional PAINT,gal,12\n', 'items.csv')
    assert preview['changed'] == 1 and preview['added'] == 0
    costbook.commit(preview['preview_id'])
    items = costbook.load()['items']
    assert list(items) == ['typed1'] and items['typed1']['unit_cost'] == 12


def test_bad_row_cannot_commit_any_changes():
    preview = costbook.preview('items', b'Name,Price\nGood,5\nInvalid,NaN\n', 'items.csv')
    assert preview['added'] == 1 and preview['row_errors'][0]['row'] == 3
    with pytest.raises(lib.LibraryError) as error:
        costbook.commit(preview['preview_id'])
    assert error.value.status == 422 and costbook.load()['items'] == {}


def test_preview_detects_concurrent_library_changes():
    preview = costbook.preview('items', b'Name,Price\nWidget,5\n', 'items.csv')
    costbook.put('items', 'other', {'name': 'Other', 'unit_cost': 4})
    with pytest.raises(lib.LibraryError) as error:
        costbook.commit(preview['preview_id'])
    assert error.value.status == 409


def test_xlsx_import_and_formula_rejection():
    wb = openpyxl.Workbook()
    wb.active.append(['Name', 'Base wage', 'Burden %'])
    wb.active.append(['Fictional installer', 20, 25])
    stream = io.BytesIO(); wb.save(stream)
    preview = costbook.preview('labor_classes', stream.getvalue(), 'labor.xlsx')
    assert preview['added'] == 1 and not preview['row_errors']
    costbook.commit(preview['preview_id'])
    assert costbook.summary()['labor_classes'][0]['loaded_rate'] == 25
    wb.active['B2'] = '=1+1'; stream = io.BytesIO(); wb.save(stream)
    with pytest.raises(lib.LibraryError, match='formula'):
        costbook.preview('labor_classes', stream.getvalue(), 'labor.xlsx')


@pytest.mark.parametrize('value', ['NaN', 'Infinity', -1, 'bad', 1e20])
def test_invalid_numbers_are_rejected(value):
    with pytest.raises(lib.LibraryError) as error:
        costbook.put('items', 'widget', {'name': 'Widget', 'unit_cost': value})
    assert error.value.status == 422


def test_cost_codes_are_a_tree_and_referenced_rates_cannot_be_deleted():
    costbook.put('cost_codes', 'parent', {'name': 'Parent', 'code': 'P'})
    costbook.put('cost_codes', 'child', {'name': 'Child', 'code': 'C', 'parent_id': 'parent'})
    with pytest.raises(lib.LibraryError, match='tree'):
        costbook.put('cost_codes', 'parent', {'name': 'Parent', 'code': 'P', 'parent_id': 'child'})
    with pytest.raises(lib.LibraryError):
        costbook.delete('cost_codes', 'parent')
    assert costbook.load()['cost_codes']['parent']['parent_id'] == ''


def test_limits_and_unknown_file_types_are_422(monkeypatch):
    monkeypatch.setattr(costbook, 'MAX_ROWS', 1)
    for data, filename in [(b'Name\nOne\nTwo\n', 'items.csv'), (b'x', 'items.xls'), (b'', 'items.csv')]:
        with pytest.raises(lib.LibraryError) as error:
            costbook.preview('items', data, filename)
        assert error.value.status == 422
    monkeypatch.setattr(costbook, 'MAX_BYTES', 1)
    with pytest.raises(lib.LibraryError) as error:
        costbook.preview('items', b'Name\nOne\n', 'items.csv')
    assert error.value.status == 422


def test_admin_only_writes_and_authenticated_reads(client):
    path = '/api/library/costbook/items/widget'
    assert client.put(path, json={'name': 'Widget', 'unit_cost': 5}).status_code == 200
    client.cookies.set('spline_session', users.make_token('Sam Estimator'))
    assert client.get('/api/library/costbook').status_code == 200
    assert client.put(path, json={'name': 'Widget', 'unit_cost': 6}).status_code == 403
    assert client.delete(path).status_code == 403
    assert client.post('/api/library/costbook/import/preview', data={'kind': 'items'}, files={'file': ('items.csv', b'Name\nOne\n')}).status_code == 403
    assert client.post('/api/library/costbook/import/commit', json={'preview_id': 'a'*32}).status_code == 403
    client.cookies.clear()
    assert client.get('/api/library/costbook').status_code == 401


def test_import_end_to_end(client):
    response = client.post('/api/library/costbook/import/preview', data={'kind': 'items'}, files={'file': ('items.csv', b'Name,Price\nWidget,5\n')})
    assert response.status_code == 200 and response.json()['added'] == 1
    result = client.post('/api/library/costbook/import/commit', json={'preview_id': response.json()['preview_id']})
    assert result.status_code == 200 and result.json()['applied']


def test_productivity_import_resolves_customer_crew_name():
    costbook.put('labor_classes', 'lab', {'name': 'Installer', 'base_wage': 20})
    costbook.put('crews', 'crew', {'name': 'Fictional crew', 'members': [{'labor_class_id': 'Installer', 'count': 2}]})
    csv = b'Name,Labor label,Crew,Units per crew hour\nInstall,Widget Labor,Fictional crew,25\n'
    preview = costbook.preview('productivity', csv, 'productivity.csv')
    assert not preview['row_errors']
    costbook.commit(preview['preview_id'])
    assert costbook.preview('productivity', csv, 'productivity.csv')['unchanged'] == 1


def test_flat_crew_csv_groups_members_and_resolves_names():
    costbook.put('labor_classes', 'installer', {'name': 'Installer', 'base_wage': 20})
    costbook.put('labor_classes', 'lead', {'name': 'Lead', 'base_wage': 30})
    csv = b'Crew,Labor class,Headcount\nFictional crew,Installer,2\nFictional crew,Lead,1\n'
    preview = costbook.preview('crews', csv, 'crews.csv')
    assert preview['added'] == 1 and not preview['row_errors']
    costbook.commit(preview['preview_id'])
    assert costbook.summary()['crews'][0]['hourly_rate'] == 70
    assert costbook.preview('crews', csv, 'crews.csv')['unchanged'] == 1


def test_equipment_import_understands_billing_unit():
    preview = costbook.preview('equipment', b'Name,Rate,Unit\nFictional lift,80,day\n', 'equipment.csv')
    assert not preview['row_errors'] and preview['mapping']['period'] == 'Unit'
    assert preview['diff'][0]['after']['hours_per_period'] == 8
    assert preview['diff'][0]['after']['period'] == 'day'


def test_a_product_category_column_is_not_taken_for_the_cost_type():
    # an electrical supplier's list groups its parts under "Category" (WIRING DEVICES, LIGHTING): that is the
    # supplier's product group, not material / labor. Auto-matching it to the cost type turned every row into
    # "unknown cost category" and nothing could be imported (trade check, electrical, 2026-11-21).
    data = (b'Part No.,Description,Net Price ($),U/M,Category\n'
            b'E-REC-20,Fictional duplex receptacle,3.85,EA,WIRING DEVICES\n'
            b'E-FIX-A,Fictional 2x4 troffer,96.50,EA,LIGHTING\n')
    first = costbook.preview('items', data, 'items.csv')
    assert 'category' not in first['suggested_mapping']
    assert first['suggested_mapping']['name'] == 'Description'
    preview = costbook.preview('items', data, 'items.csv', mapping=first['suggested_mapping'])
    assert preview['row_errors'] == [] and preview['added'] == 2
    # a column that does hold cost types still maps
    typed = costbook.preview('items', b'Name,Price,Category\nFictional crew hour,50,labor\nFictional wire,1,material\n', 'items.csv')
    assert typed['mapping']['category'] == typed['suggested_mapping']['category'] == 'Category'
    assert sorted(d['after']['category'] for d in typed['diff']) == ['labor', 'material']


def test_the_summary_says_each_items_trade_so_a_condition_is_priced_from_its_own_trade():
    """HVAC live test 2026-12-14: a duct condition's Price with offered LVT and FL-1. The summary names each item's trade
    (its own, its cost code's, else its words) beside the rows; the stored rows are unchanged."""
    costbook.put('items', 'lvt', {'name': 'LVT', 'unit': 'sf', 'unit_cost': 4})
    costbook.put('items', 'fl1', {'name': 'FL-1 Luxury vinyl tile', 'code': 'FL-1', 'unit': 'sf', 'unit_cost': 4})
    costbook.put('items', 'duct', {'name': 'Galvanized ductwork', 'unit': 'lb', 'unit_cost': 3})
    costbook.put('items', 'odd', {'name': 'Fictional widget', 'unit': 'ea', 'unit_cost': 1})
    trades = costbook.summary()['item_trades']
    assert trades['lvt'] == 'flooring' and trades['fl1'] == 'flooring' and trades['duct'] == 'mechanical'
    assert 'odd' not in trades                               # not known: the picker keeps offering it
    assert 'trade' not in costbook.load()['items']['lvt']
    costbook.put('items', 'lvt', {'name': 'Supply diffuser', 'unit': 'ea', 'unit_cost': 4})
    assert costbook.summary()['item_trades']['lvt'] == 'mechanical'      # a change to the library is read again
