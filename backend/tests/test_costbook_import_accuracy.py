"""Fictional customer exports: preserve stated costs and refuse ambiguous imports."""
import io
import json

import openpyxl
import pytest
from fastapi.testclient import TestClient

import company_library as lib
import costbook
import main
import users


def workbook_bytes(workbook):
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def commit(preview):
    assert not preview['row_errors'], preview['row_errors']
    costbook.commit(preview['preview_id'])


@pytest.mark.parametrize('filename,text', [
    ('costs.tsv', 'Name\tPrice\nFictional paint\t12.50\n'),
    ('costs.txt', 'Name|Price\nFictional paint|12.50\n'),
    ('costs.csv', 'Name;Price\nFictional paint;12.50\n'),
    ('costs.csv', 'Name,Price\nFictional paint,12.50\n'),
])
@pytest.mark.parametrize('encoding', ['utf-8-sig', 'utf-16'])
def test_delimited_exports_preserve_values(filename, text, encoding):
    preview = costbook.preview('items', text.encode(encoding), filename)
    commit(preview)
    assert next(iter(costbook.load()['items'].values()))['unit_cost'] == 12.50


def test_partial_wage_import_keeps_burden_fringe_and_overtime():
    costbook.put('labor_classes', 'installer', {'name': 'Installer', 'base_wage': 20,
        'burden_pct': 25, 'fringe': 2, 'overtime_multiplier': 1.5})
    preview = costbook.preview('labor_classes', b'Name,Base wage\nInstaller,24\n', 'wages.csv')
    after = preview['diff'][0]['after']
    assert (after['burden_pct'], after['fringe'], after['overtime_multiplier']) == (25, 2, 1.5)
    assert preview['diff'][0]['before_rate'] == {'value': 39.5, 'label': 'Loaded / hour'}
    assert preview['diff'][0]['after_rate'] == {'value': 47, 'label': 'Loaded / hour'}
    commit(preview)
    assert costbook.summary()['labor_classes'][0]['loaded_rate'] == 47  # 24 × 1.25 × 1.5 + 2


def test_partial_material_import_preserves_unit_vendor_taxability_and_coverage():
    costbook.put('items', 'paint', {'name': 'Paint', 'unit': 'gal', 'unit_cost': 5,
        'vendor': 'Fictional supplier', 'taxable': False, 'coverage': 100, 'aliases': ['Coating']})
    preview = costbook.preview('items', b'Name,Price\nPaint,6\n', 'rates.csv')
    commit(preview)
    item = costbook.load()['items']['paint']
    assert item['unit'] == 'gal' and item['coverage'] == 100 and item['aliases'] == ['Coating']
    assert item['taxable'] is False and item['vendor'] == 'Fictional supplier' and item['unit_cost'] == 6


def test_mapped_blank_is_explicit_and_unmapped_is_preserved():
    costbook.put('items', 'paint', {'name': 'Paint', 'unit_cost': 5, 'vendor': 'Fictional supplier'})
    commit(costbook.preview('items', b'Name,Price\nPaint,\n', 'rates.csv'))
    assert costbook.load()['items']['paint']['unit_cost'] is None
    assert costbook.load()['items']['paint']['vendor'] == 'Fictional supplier'


def test_json_records_preserve_per_row_omissions_and_nested_lists():
    costbook.put('items', 'first', {'name': 'First', 'unit_cost': 5, 'taxable': False})
    packet = {'kind': 'items', 'rows': [{'name': 'First', 'aliases': ['Fictional alias']},
                                      {'name': 'Second', 'unit_cost': 6, 'taxable': True}]}
    commit(costbook.preview('items', json.dumps(packet).encode(), 'library.json'))
    assert costbook.load()['items']['first']['unit_cost'] == 5
    assert costbook.load()['items']['first']['taxable'] is False
    assert costbook.preview('items', json.dumps(packet).encode(), 'library.json')['unchanged'] == 2


@pytest.mark.parametrize('data', [b'[{"name":"A","unit_cost":NaN}]',
    b'[{"name":"A","unit_cost":5,"unit_cost":6}]', b'[1,2]',
    b'{"kind":"equipment","rows":[{"name":"A"}]}', b'[]'])
def test_invalid_json_never_changes_library(data):
    before = costbook.revision()
    with pytest.raises(lib.LibraryError) as exc:
        costbook.preview('items', data, 'library.json')
    assert exc.value.status == 422 and costbook.revision() == before


def test_xlsx_worksheet_header_and_percentages_retain_displayed_meaning():
    wb = openpyxl.Workbook()
    wb.active.title = 'Instructions'
    wb.active.append(['Fictional library instructions'])
    rates = wb.create_sheet('Wages')
    rates.append(['Fictional wage export'])
    rates.append(['Name', 'Base wage', 'Burden %', 'Fringe'])
    rates.append(['Installer', 20, .25, 2])
    rates['C3'].number_format = '0%'
    client = TestClient(main.app)
    data = workbook_bytes(wb)
    options = client.post('/api/library/costbook/import/options', files={'file': ('wages.xlsx', data)})
    assert options.status_code == 200 and options.json()['sheets'] == ['Instructions', 'Wages']
    response = client.post('/api/library/costbook/import/preview', data={
        'kind': 'labor_classes', 'sheet': 'Wages', 'header_row': 2}, files={'file': ('wages.xlsx', data)})
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview['sheet'] == 'Wages' and preview['header_row'] == 2
    assert preview['diff'][0]['row'] == 3 and preview['diff'][0]['after']['burden_pct'] == 25
    commit(preview)
    assert costbook.summary()['labor_classes'][0]['loaded_rate'] == 27


@pytest.mark.parametrize('field,kind,raw,expected', [
    ('rate_pct', 'taxes', .0825, 8.25), ('suggested_waste', 'items', .15, 15)])
def test_excel_tax_and_waste_percentages(field, kind, raw, expected):
    wb = openpyxl.Workbook()
    wb.active.append(['name', field])
    wb.active.append(['Fictional', raw])
    wb.active['B2'].number_format = '0.00%'
    preview = costbook.preview(kind, workbook_bytes(wb), 'library.xlsx')
    assert preview['diff'][0]['after'][field] == pytest.approx(expected)
    commit(preview)


def test_excel_percent_format_cannot_become_a_money_rate():
    wb = openpyxl.Workbook()
    wb.active.append(['Name', 'Price'])
    wb.active.append(['Fictional', .25])
    wb.active['B2'].number_format = '0%'
    preview = costbook.preview('items', workbook_bytes(wb), 'rates.xlsx')
    assert 'percentage' in preview['row_errors'][0]['message']
    with pytest.raises(lib.LibraryError):
        costbook.commit(preview['preview_id'])
    assert not costbook.load()['items']


def test_physical_row_numbers_and_preamble_do_not_shift_error_locations():
    preview = costbook.preview('items', b'Fictional export\nName,Price\n\nGood,5\nBad,NaN\n',
                              'rates.csv', header_row=2)
    assert preview['diff'][0]['row'] == 4 and preview['row_errors'][0]['row'] == 5


@pytest.mark.parametrize('data', [b'Name,Price\nWidget,5,99\n', b'Name,Price\nWidget\n'])
def test_extra_or_missing_cells_block_the_entire_import(data):
    preview = costbook.preview('items', data, 'rates.csv')
    assert preview['row_errors'][0]['row'] == 2
    with pytest.raises(lib.LibraryError):
        costbook.commit(preview['preview_id'])
    assert not costbook.load()['items']


def test_ambiguous_price_columns_require_reviewed_mapping():
    data = b'Name,Price,Cost\nWidget,5,50\n'
    preview = costbook.preview('items', data, 'rates.csv')
    assert preview['needs_mapping'] and preview['row_errors'] and not preview['diff']
    with pytest.raises(lib.LibraryError):
        costbook.commit(preview['preview_id'])
    selected = costbook.preview('items', data, 'rates.csv', mapping={'name': 'Name', 'unit_cost': 'Cost'})
    # (the file has no Unit column, so the import also says its rows are saved per "ea": imports lane 2026-11-21)
    assert selected['warnings'][0] == 'Columns not imported: Price'
    assert len(selected['warnings']) == 2 and selected['warnings'][1].startswith('No Unit column is mapped')
    commit(selected)
    assert next(iter(costbook.load()['items'].values()))['unit_cost'] == 50


def test_same_name_multiple_units_requires_id_instead_of_minting_a_third_item():
    for item_id, unit in [('one', 'sf'), ('two', 'sy')]:
        costbook.put('items', item_id, {'name': 'Fictional material', 'unit': unit, 'unit_cost': 5})
    preview = costbook.preview('items', b'Name,Price\nFictional material,6\n', 'rates.csv')
    assert 'explicit ID' in preview['row_errors'][0]['message']
    assert len(costbook.load()['items']) == 2
    commit(costbook.preview('items', b'ID,Name,Price\none,Fictional material,6\n', 'rates.csv'))
    assert costbook.load()['items']['one']['unit'] == 'sf' and costbook.load()['items']['two']['unit_cost'] == 5


@pytest.mark.parametrize('kind', ['labor_classes', 'equipment', 'taxes'])
def test_new_rate_rows_require_an_explicit_rate_including_intentional_zero(kind):
    preview = costbook.preview(kind, b'Name\nFictional\n', 'rates.csv')
    assert preview['row_errors']
    field = {'labor_classes': 'base_wage', 'equipment': 'rate', 'taxes': 'rate_pct'}[kind]
    commit(costbook.preview(kind, f'Name,{field}\nFictional,0\n'.encode(), 'rates.csv'))


@pytest.mark.parametrize('value', ['12,50', '1,00', '5%', True, {'value': 5}])
def test_money_never_strips_ambiguous_decimal_or_percent_punctuation(value):
    with pytest.raises(lib.LibraryError):
        costbook.put('items', 'a', {'name': 'Fictional', 'unit_cost': value})


@pytest.mark.parametrize('value,expected', [('$1,250.50', 1250.50), ('1e-3', .001), ('0', 0)])
def test_explicit_money_formats_are_supported(value, expected):
    assert costbook.put('items', 'a', {'name': 'Fictional', 'unit_cost': value})['unit_cost'] == expected


def test_options_route_is_admin_only_and_authenticated():
    client = TestClient(main.app)
    client.cookies.set('spline_session', users.make_token('Sam Estimator'))
    assert client.post('/api/library/costbook/import/options', files={'file': ('rates.xlsx', b'no')}).status_code == 403
    client.cookies.clear()
    assert client.post('/api/library/costbook/import/options', files={'file': ('rates.xlsx', b'no')}).status_code == 401


def test_preview_resolves_customer_names_to_the_exact_commit_references():
    costbook.put('labor_classes', 'installer', {'name': 'Installer', 'base_wage': 20})
    preview = costbook.preview('crews', b'Crew,Labor class,Headcount\nFictional crew,Installer,2\n', 'crews.csv')
    after = preview['diff'][0]['after']
    assert after['members'] == [{'labor_class_id': 'installer', 'count': 2}]
    commit(preview)
    assert costbook.load()['crews'][after['id']] == after


def test_partial_flat_crew_update_keeps_equipment():
    costbook.put('labor_classes', 'installer', {'name': 'Installer', 'base_wage': 20})
    costbook.put('equipment', 'lift', {'name': 'Lift', 'rate': 80, 'period': 'day'})
    costbook.put('crews', 'crew', {'name': 'Crew', 'members': [{'labor_class_id': 'installer', 'count': 2}],
        'equipment': [{'equipment_id': 'lift', 'count': 1}]})
    preview = costbook.preview('crews', b'Crew,Labor class,Headcount\nCrew,Installer,3\n', 'crews.csv')
    commit(preview)
    assert costbook.summary()['crews'][0]['hourly_rate'] == 70  # 3 × 20 + 80 / 8


@pytest.mark.parametrize('header_row', [0, 1001, True, 1.5])
def test_invalid_header_selection_is_refused(header_row):
    with pytest.raises(lib.LibraryError):
        costbook.preview('items', b'Name,Price\nWidget,5\n', 'rates.csv', header_row=header_row)


def test_excel_zero_padded_cost_code_and_zero_id_are_not_lost():
    wb = openpyxl.Workbook()
    wb.active.append(['ID', 'Name', 'Code'])
    wb.active.append([0, 'Fictional code', 42])
    wb.active['C2'].number_format = '0000'
    preview = costbook.preview('cost_codes', workbook_bytes(wb), 'codes.xlsx')
    assert preview['diff'][0]['after']['id'] == '0' and preview['diff'][0]['after']['code'] == '0042'
    commit(preview)


def test_empty_flat_columns_do_not_discard_a_json_crew_list():
    costbook.put('labor_classes', 'lab', {'name': 'Installer', 'base_wage': 20})
    packet = [{'name': 'Fictional crew', 'members': [{'labor_class_id': 'lab', 'count': 2}],
               'labor_class_id': '', 'count': '', 'equipment_id': '', 'equipment_count': ''}]
    preview = costbook.preview('crews', json.dumps(packet).encode(), 'crews.json')
    assert preview['diff'][0]['after_rate'] == {'value': 40, 'label': 'Loaded / crew-hour'}
    commit(preview)


def test_duplicate_flat_crew_equipment_cannot_double_a_rate_silently():
    costbook.put('labor_classes', 'lab', {'name': 'Installer', 'base_wage': 20})
    costbook.put('labor_classes', 'lead', {'name': 'Lead', 'base_wage': 30})
    costbook.put('equipment', 'lift', {'name': 'Lift', 'rate': 80, 'period': 'day'})
    data = b'Crew,Labor class,Headcount,Equipment,Equipment count\nCrew,Installer,2,Lift,1\nCrew,Lead,1,Lift,1\n'
    preview = costbook.preview('crews', data, 'crews.csv')
    assert any('repeats' in error['message'] for error in preview['row_errors'])
    with pytest.raises(lib.LibraryError):
        costbook.commit(preview['preview_id'])
    assert not costbook.load()['crews']


def test_overlong_import_labels_are_refused_instead_of_truncated():
    preview = costbook.preview('items', ('Name,Price\n' + 'F' * 201 + ',5\n').encode(), 'rates.csv')
    assert '200 characters' in preview['row_errors'][0]['message']
    with pytest.raises(lib.LibraryError):
        costbook.commit(preview['preview_id'])


def test_reviewed_row_correction_changes_only_the_preview_until_commit():
    data = b'Name,Base wage,Burden %,Fringe\nFictional installer,20,25,2\n'
    original = costbook.preview('labor_classes', data, 'wages.csv')
    row = original['diff'][0]['after']
    corrected = costbook.correct_preview(original['preview_id'], row['id'], {'base_wage': 24}, by='Fictional reviewer')
    assert not costbook.load()['labor_classes']
    assert corrected['diff'][0]['after_rate']['value'] == 32
    assert corrected['parent_preview_id'] == original['preview_id']
    assert corrected['corrections'][0]['by'] == 'Fictional reviewer'
    assert corrected['sha256'] == original['sha256']
    assert (lib.root() / 'costbook_imports' / corrected['preview_id'] / 'source').read_bytes() == data
    with pytest.raises(lib.LibraryError) as error:
        costbook.commit(original['preview_id'])
    assert error.value.status == 409
    commit(corrected)
    assert costbook.summary()['labor_classes'][0]['loaded_rate'] == 32


def test_invalid_correction_never_replaces_a_valid_preview():
    preview = costbook.preview('items', b'Name,Price\nFictional,5\n', 'costs.csv')
    row = preview['diff'][0]['after']
    with pytest.raises(lib.LibraryError):
        costbook.correct_preview(preview['preview_id'], row['id'], {'unit_cost': 'NaN'})
    commit(preview)
    assert costbook.load()['items'][row['id']]['unit_cost'] == 5


def test_stale_or_committed_preview_cannot_be_corrected():
    preview = costbook.preview('items', b'Name,Price\nFictional,5\n', 'costs.csv')
    row = preview['diff'][0]['after']
    costbook.put('items', 'other', {'name': 'Other', 'unit_cost': 4})
    with pytest.raises(lib.LibraryError) as exc:
        costbook.correct_preview(preview['preview_id'], row['id'], {'unit_cost': 6})
    assert exc.value.status == 409
    current = costbook.preview('items', b'Name,Price\nFictional,5\n', 'costs.csv')
    commit(current)
    with pytest.raises(lib.LibraryError) as exc:
        costbook.correct_preview(current['preview_id'], row['id'], {'unit_cost': 6})
    assert exc.value.status == 409


def test_correcting_valid_row_does_not_hide_a_malformed_source_row():
    preview = costbook.preview('items', b'Name,Price\nGood,5\nBad,NaN\n', 'costs.csv')
    corrected = costbook.correct_preview(preview['preview_id'], preview['diff'][0]['after']['id'], {'unit_cost': 6})
    assert corrected['row_errors'] == preview['row_errors']
    with pytest.raises(lib.LibraryError):
        costbook.commit(corrected['preview_id'])
    assert not costbook.load()['items']


def test_preview_corrections_have_admin_permissions_and_reuse_validation():
    preview = costbook.preview('items', b'Name,Price\nFictional,5\n', 'costs.csv')
    client = TestClient(main.app)
    path = f"/api/library/costbook/import/{preview['preview_id']}/rows/{preview['diff'][0]['after']['id']}"
    assert client.post(path, json={'fields': {'unit_cost': True}}).status_code == 422
    assert client.post(path, json={'fields': {'unsupported_field': 5}}).status_code == 422
    client.cookies.set('spline_session', users.make_token('Sam Estimator'))
    assert client.post(path, json={'fields': {'unit_cost': 6}}).status_code == 403
    client.cookies.clear()
    assert client.post(path, json={'fields': {'unit_cost': 6}}).status_code == 401


def test_commit_reconciles_a_failure_after_the_library_was_written(monkeypatch):
    preview = costbook.preview('items', b'Name,Price\nFictional,5\n', 'costs.csv')
    original_write = lib._write_json
    def fail_completion(path, record):
        if path.name == 'preview.json' and record.get('committed_at'):
            raise OSError('fictional interrupted completion')
        return original_write(path, record)
    monkeypatch.setattr(lib, '_write_json', fail_completion)
    with pytest.raises(OSError):
        costbook.commit(preview['preview_id'])
    row = preview['diff'][0]['after']
    assert costbook.load()['items'][row['id']]['unit_cost'] == 5
    monkeypatch.setattr(lib, '_write_json', original_write)
    assert not costbook.commit(preview['preview_id'])['applied']
    record = json.loads((lib.root() / 'costbook_imports' / preview['preview_id'] / 'preview.json').read_text())
    assert record['recovered_commit'] and record['committed_at']
    assert len(costbook.load()['items']) == 1


def test_sparse_xlsx_cells_keep_blank_values_without_mapping_error():
    wb = openpyxl.Workbook()
    wb.active.append(['Name', 'Price', 'Vendor'])
    wb.active.append(['Fictional sparse rate', 12.5])
    response = TestClient(main.app).post('/api/library/costbook/import/preview',
        data={'kind': 'items'}, files={'file': ('sparse.xlsx', workbook_bytes(wb))})
    assert response.status_code == 200, response.text
    preview = response.json()
    assert not preview['row_errors'] and preview['added'] == 1
    assert preview['diff'][0]['after']['unit_cost'] == 12.5
    assert preview['diff'][0]['after']['vendor'] == ''


def test_sparse_intro_rows_report_header_problem_and_allow_header_selection():
    wb = openpyxl.Workbook()
    wb.active.append(['Fictional instructions'])
    wb.active.append(['Choose the third-row header'])
    wb.active.append(['Name', 'Price', 'Suggested waste'])
    wb.active.append(['Fictional rate', 12.5, .075])
    wb.active['C4'].number_format = '0.0%'
    data = workbook_bytes(wb)
    client = TestClient(main.app)
    refused = client.post('/api/library/costbook/import/preview',
        data={'kind': 'items'}, files={'file': ('intro.xlsx', data)})
    assert refused.status_code == 422
    assert 'unique non-empty header' in refused.json()['detail']
    valid = client.post('/api/library/costbook/import/preview',
        data={'kind': 'items', 'header_row': 3}, files={'file': ('intro.xlsx', data)})
    assert valid.status_code == 200, valid.text
    assert valid.json()['diff'][0]['after']['suggested_waste'] == 7.5


# A trade contractor's price list keeps material and labor on one row (trade check 2026-10-30: ceilings, roofing,
# demolition and every other trade list came in as "Columns not imported: ... Material Cost, Labor Cost").
TRADE_LIST = ('Item Code,Description,Unit,Material Cost,Labor Cost,Waste %\n'
              'ACT-1,Fictional 2x2 lay-in tile and grid,SF,2.30,1.70,5\n'
              'DM-DOOR,Fictional remove door and frame,EA,,65,0\n')


def _trade_items():
    return sorted((row['code'], row['category'], row['unit'], row['unit_cost'], row['suggested_waste'])
                  for row in costbook.load()['items'].values())


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
def test_material_and_labor_columns_import_as_two_items_per_row(extension):
    data, options = TRADE_LIST.encode(), {}
    if extension == 'xlsx':
        workbook = openpyxl.Workbook()
        workbook.active.append(['Fictional price list'])
        for line in TRADE_LIST.splitlines():
            workbook.active.append([float(c) if c.replace('.', '').isdigit() else (c or None) for c in line.split(',')])
        data, options = workbook_bytes(workbook), {'header_row': 2}
    detected = costbook.preview('items', data, f'prices.{extension}', **options)
    assert detected['mapping'] == {'code': 'Item Code', 'unit': 'Unit', 'suggested_waste': 'Waste %',
                                   'material_cost': 'Material Cost', 'labor_cost': 'Labor Cost'}
    assert detected['needs_mapping']   # the name column stays the estimator's choice
    preview = costbook.preview('items', data, f'prices.{extension}', {**detected['mapping'], 'name': 'Description'},
                               **options)
    assert (preview['added'], preview['changed']) == (3, 0)
    commit(preview)
    assert _trade_items() == [('ACT-1', 'labor', 'sf', 1.7, 0.0), ('ACT-1', 'material', 'sf', 2.3, 5.0),
                              ('DM-DOOR', 'labor', 'ea', 65.0, 0.0)]
    # the same list again changes nothing; a new labor price updates only the labor item
    again = costbook.preview('items', data, f'prices.{extension}', preview['mapping'], **options)
    assert (again['added'], again['changed'], again['unchanged']) == (0, 0, 3)
    if extension == 'csv':
        commit(costbook.preview('items', data.replace(b'2.30,1.70', b'2.30,1.95'), 'prices.csv', preview['mapping']))
        assert _trade_items()[:2] == [('ACT-1', 'labor', 'sf', 1.95, 0.0), ('ACT-1', 'material', 'sf', 2.3, 5.0)]


def test_workbook_options_find_the_header_row_below_a_title():
    workbook = openpyxl.Workbook()
    for line in ['Fictional roofing price list', 'Prices good through next quarter', '']:
        workbook.active.append([line or None])
    workbook.active.append(['Item Code', 'Description', 'Unit', 'Material Cost', 'Labor Cost'])
    workbook.active.append(['SH-1', 'Fictional shingles', 'SQ', 128, 95])
    options = TestClient(main.app).post('/api/library/costbook/import/options',
                                        files={'file': ('roofing.xlsx', workbook_bytes(workbook))})
    assert options.status_code == 200 and options.json()['header_row'] == 4
    plain = openpyxl.Workbook()
    plain.active.append(['Name', 'Price']); plain.active.append(['Fictional paint', 12.5])
    import costbook_imports
    assert costbook_imports.options(workbook_bytes(plain), 'rates.xlsx', max_bytes=costbook.MAX_BYTES)['header_row'] == 1


def test_split_costs_refuse_a_unit_cost_column_too_and_a_row_with_neither():
    both = costbook.preview('items', b'Name,Unit,Material Cost,Labor Cost,Price\nFictional sealant,LF,1,2,3\n', 'prices.csv')
    assert both['row_errors'] and 'not both' in both['row_errors'][0]['message']
    empty = costbook.preview('items', b'Name,Unit,Material Cost,Labor Cost\nFictional sealant,LF,,\n', 'prices.csv')
    assert empty['row_errors'][0]['row'] == 2 and 'neither' in empty['row_errors'][0]['message']


def test_a_zero_or_blank_cost_adds_no_item_but_clears_a_stated_one():
    mapping = {'name': 'Name', 'unit': 'Unit', 'material_cost': 'Material Cost', 'labor_cost': 'Labor Cost'}
    data = b'Name,Unit,Material Cost,Labor Cost\nFictional removal,SF,0.00,0.85\nFictional dumpster,EA,540,0\n'
    commit(costbook.preview('items', data, 'demo.csv', mapping))
    assert sorted((r['name'], r['category'], r['unit_cost']) for r in costbook.load()['items'].values()) == [
        ('Fictional dumpster', 'material', 540.0), ('Fictional removal', 'labor', 0.85)]
    commit(costbook.preview('items', b'Name,Unit,Material Cost,Labor Cost\nFictional dumpster,EA,,0\n', 'demo.csv', mapping))
    dumpster = [r for r in costbook.load()['items'].values() if r['name'] == 'Fictional dumpster']
    assert [(r['category'], r['unit_cost']) for r in dumpster] == [('material', None)]


def test_a_bare_material_column_alone_is_not_a_cost():
    preview = costbook.preview('items', b'Name,Material,Price\nFictional tile,Porcelain,4\n', 'prices.csv')
    assert 'material_cost' not in preview['mapping'] and preview['mapping']['unit_cost'] == 'Price'
    commit(preview)
    assert next(iter(costbook.load()['items'].values()))['unit_cost'] == 4


def test_split_rows_reuse_their_own_category_and_never_take_over_another_entry():
    costbook.put('items', 'typed', {'name': 'Fictional shingles', 'unit': 'sq', 'unit_cost': 120, 'category': 'material'})
    commit(costbook.preview('items', b'Name,Unit,Material Cost,Labor Cost\nFictional shingles,SQ,128,95\n', 'prices.csv'))
    rows = {row['category']: row for row in costbook.load()['items'].values()}
    assert rows['material']['id'] == 'typed' and rows['material']['unit_cost'] == 128
    assert rows['labor']['id'] != 'typed' and rows['labor']['unit_cost'] == 95


def test_labor_hours_column_lands_on_the_labor_item_and_gives_the_line_its_hours():
    """Trade check 2026-10-30: a price list's Labor Hours column was dropped, so every trade estimate read "Hours not
    set". The hours are the labor item's (per its unit); a line priced from that item carries quantity × hours."""
    from types import SimpleNamespace
    import price_sources
    data = (b'Item Code,Description,Unit,Material Cost,Labor Cost,Labor Hours,Waste %\n'
            b'E-100,Fictional duplex receptacle,EA,4.10,31.50,0.45,0\n'
            b'R-1,Fictional shingles,SQ,128,95,1.6,10\n')
    detected = costbook.preview('items', data, 'list.csv')
    assert detected['mapping']['hours_per_unit'] == 'Labor Hours'
    commit(costbook.preview('items', data, 'list.csv', {**detected['mapping'], 'name': 'Description'}))
    rows = {(r['code'], r['category']): r for r in costbook.load()['items'].values()}
    assert rows[('E-100', 'labor')]['hours_per_unit'] == 0.45 and rows[('E-100', 'material')]['hours_per_unit'] is None
    line = SimpleNamespace(qty=20, unit='ea', needs_qty=False)
    assert price_sources._with_item_hours(line, rows[('E-100', 'labor')], {})['hours'] == pytest.approx(9.0)
    # per roofing square, on a line in SF: 2,000 SF = 20 SQ × 1.6 h
    roof = SimpleNamespace(qty=2000, unit='sf', needs_qty=False)
    assert price_sources._with_item_hours(roof, rows[('R-1', 'labor')], {})['hours'] == pytest.approx(32.0)
    # no stated hours, or no quantity yet: no hours (never a guess)
    assert 'hours' not in price_sources._with_item_hours(line, rows[('E-100', 'material')], {})
    assert 'hours' not in price_sources._with_item_hours(SimpleNamespace(qty=None, unit='ea', needs_qty=True), rows[('E-100', 'labor')], {})


def test_a_product_category_column_is_not_matched_as_cost_type():
    # flooring trade check 2026-11-21: a supplier's "Category" column (CARPET, TILE) was matched as Cost type and every
    # row was refused "unknown cost category"; a column of real cost types is still matched
    text = ('Item No.,Description,Net Price,U/M,Category\n'
            'CPT-1,Carpet tile 24x24,27.45,SY,CARPET\nCT-1,Porcelain tile 12x24,5.85,SF,TILE\n')
    preview = costbook.preview('items', text.encode(), 'pricelist.csv')
    assert 'category' not in preview['suggested_mapping']
    commit(costbook.preview('items', text.encode(), 'pricelist.csv', mapping=preview['suggested_mapping']))
    items = {i['code']: i for i in costbook.load()['items'].values()}
    assert (items['CPT-1']['category'], items['CPT-1']['unit_cost']) == ('material', 27.45)
    typed = costbook.preview('items', b'Name,Price,Category\nInstall tile,4.25,labor\nTile,5.85,material\n', 'typed.csv')
    assert typed['suggested_mapping'].get('category') == 'Category'
def test_a_grouping_category_column_is_not_matched_beside_split_costs():
    # plumbing trade check 2026-11-21: a price list with "Material Cost", "Labor Hours" and a "Category" column (the
    # list's own grouping: Domestic water, Fixtures...) had Category pre-matched to Cost type, which split costs refuse,
    # so every row failed "map either Material / Labor cost columns or a Unit cost (and Category) column, not both"
    data = (b'Item Code,Description,Unit,Material Cost,Labor Hours,Category\n'
            b'FX-CU-050,Fictional copper pipe 1/2in,LF,4.85,0.085,Domestic water\n'
            b'FX-WC-01,Fictional water closet,EA,385.00,2.5,Fixtures\n')
    detected = costbook.preview('items', data, 'plumbing.csv')
    assert 'category' not in detected['mapping']
    preview = costbook.preview('items', data, 'plumbing.csv', {**detected['mapping'], 'name': 'Description'})
    assert not preview['row_errors'], preview['row_errors']


def test_install_hours_without_a_labor_price_are_kept_on_an_unpriced_labor_item():
    # plumbing trade check 2026-11-21: "Material Cost" + "Labor Hours" (no labor price column) showed Labor Hours as
    # matched, then committed material items only; the hours were dropped and every condition priced with no labor
    mapping = {'code': 'Item Code', 'name': 'Description', 'unit': 'Unit', 'material_cost': 'Material Cost',
               'hours_per_unit': 'Labor Hours'}
    data = (b'Item Code,Description,Unit,Material Cost,Labor Hours\n'
            b'FX-CU-050,Fictional copper pipe 1/2in,LF,4.85,0.085\n'
            b'FX-CAP,Fictional test cap,EA,1.10,\n')
    commit(costbook.preview('items', data, 'plumbing.csv', mapping))
    rows = sorted((r['code'], r['category'], r['unit_cost'], r.get('hours_per_unit')) for r in costbook.load()['items'].values())
    assert rows == [('FX-CAP', 'material', 1.1, None), ('FX-CU-050', 'labor', None, 0.085),
                    ('FX-CU-050', 'material', 4.85, None)]
def test_a_category_column_beside_material_and_labor_prices_is_not_auto_mapped_as_cost_type():
    """Concrete trade check 2026-11-21: a contractor's list "Item, Description, Unit, Material Cost, Labor Hours per
    Unit, Category" (Category = Concrete / Reinforcing) auto-mapped Category to Cost type, and then every row was refused
    as "map either Material / Labor cost columns or a Unit cost (and Category) column, not both": the import could not go
    on without the person finding and clearing that one mapping. Split prices set each item's cost type themselves."""
    data = (b'Item,Description,Unit,Material Cost,Labor Hours per Unit,Category\n'
            b'C-1,Fictional ready-mix 3000 psi,cy,148.50,0,Concrete\n'
            b'C-2,Fictional rebar #4,lf,0.72,0.012,Reinforcing\n')
    detected = costbook.preview('items', data, 'concrete.csv')
    suggested = detected['suggested_mapping']   # what the wizard pre-selects
    assert 'category' not in detected['mapping'] and 'category' not in suggested
    assert suggested['material_cost'] == 'Material Cost' and suggested['name'] == 'Description'
    preview = costbook.preview('items', data, 'concrete.csv', suggested)
    commit(preview)
    # with plumbing's rule beside it: stated install hours are an unpriced labor item; 0 hours is no labor item
    assert sorted((r['name'], r['category'], r['unit_cost'], r.get('hours_per_unit'))
                  for r in costbook.load()['items'].values()) == [
        ('Fictional ready-mix 3000 psi', 'material', 148.5, None), ('Fictional rebar #4', 'labor', None, 0.012),
        ('Fictional rebar #4', 'material', 0.72, None)]
    # mapped by hand, both still refuse (the person chose it): the existing rule stands
    both = costbook.preview('items', data, 'concrete.csv', {**preview['mapping'], 'category': 'Category'})
    assert both['row_errors'] and 'not both' in both['row_errors'][0]['message']


def test_labor_hours_beside_a_material_price_only_are_reported_not_dropped_silently():
    """Concrete trade check 2026-11-21: "Material Cost, Labor Hours per Unit" (no labor price) showed the hours column as
    matched, then imported material items with no hours and said nothing. Hours live on the labor item, which this list
    does not make, so the dry run says the column is not imported."""
    data = b'Description,Unit,Material Cost,Labor Hours per Unit\nFictional rebar #4,lf,0.72,0.012\n'
    preview = costbook.preview('items', data, 'rebar.csv')
    assert preview['mapping']['hours_per_unit'] == 'Labor Hours per Unit'
    # (with plumbing's import the hours are kept on an unpriced labor item: the warning says that, not "dropped")
    assert any('Labor Hours per Unit has no labor price beside it' in w and 'unpriced labor items' in w for w in preview['warnings'])
    # with a labor price column the hours land on the labor item and nothing is reported
    both = costbook.preview('items', b'Description,Unit,Material Cost,Labor Cost,Labor Hours\nFictional rebar #4,lf,0.72,0.55,0.012\n', 'rebar.csv')
    assert not any('has no labor price beside it' in w for w in both['warnings'])


def test_hours_beside_a_plain_unit_cost_are_reported_not_left_on_a_material_item():
    """Pass 2 steel check 2026-11-21: "Code, Description, Unit, Unit Cost, Labor Hours, Labor Class" (a steel fabricator's
    list: one price per ton, install hours and the crew that sets it) matched every column with no warning and imported
    material items that carried the hours and the class. A material item has no labor, so the bid came out with $0 labor
    and nothing said why. The dry run now says the hours are not turned into labor and names the two ways to price it."""
    data = (b'Code,Description,Unit,Unit Cost,Labor Hours,Labor Class\n'
            b'ST-1,Fictional wide-flange beam,ton,2180.00,9.5,Ironworker\n')
    preview = costbook.preview('items', data, 'steel.csv')
    warns = [w for w in preview['warnings'] if 'Labor Hours' in w and 'no labor' in w]
    assert warns, preview['warnings']
    assert 'Material cost' in warns[0] and 'Category' in warns[0]
    # a Category column makes it plain which rows are labor items: hours x the class's loaded rate prices those, no warning
    both = costbook.preview('items', b'Code,Description,Unit,Unit Cost,Category,Labor Hours,Labor Class\n'
                                     b'ST-1L,Fictional beam erection,ton,,labor,9.5,Ironworker\n', 'steel.csv')
    assert not any('Labor Hours' in w and 'no labor' in w for w in both['warnings']), both['warnings']
    # Material cost columns keep their own, existing rule
    mat = costbook.preview('items', b'Description,Unit,Material Cost,Labor Hours,Labor Class\nFictional beam,ton,2180,9.5,Ironworker\n', 'steel.csv')
    assert not any('Labor Hours' in w and 'no labor' in w for w in mat['warnings']), mat['warnings']


def test_labor_hours_and_a_labor_class_give_labor_items_priced_hours_times_the_loaded_rate():
    """Trade checks 2026-11-21 (concrete, doors): a material-only list with "Labor Hours per Unit" and the class that
    installs made no labor at all. With a Labor class (or Crew) column, each row gets a labor item priced hours x that
    class's loaded rate, derived when pricing reads the library, so a wage change reaches it."""
    from modules.estimator_guide.model import EstimateLine, WorksheetModel
    import pricing
    costbook.put('labor_classes', 'rodbuster', {'name': 'Fictional rodbuster', 'base_wage': 40, 'burden_pct': 10})
    data = (b'Description,Unit,Material Cost,Labor Hours per Unit,Labor Class\n'
            b'Fictional rebar #4,lf,0.72,0.012,fictional RODBUSTER\n'
            b'Fictional chairs,ea,0.30,,\n')
    preview = costbook.preview('items', data, 'rebar.csv')
    preview = costbook.preview('items', data, 'rebar.csv', preview['suggested_mapping'])   # what the wizard pre-selects
    assert preview['mapping']['labor_class_id'] == 'Labor Class'
    assert not any('has no labor price beside it' in w for w in preview['warnings'])
    commit(preview)
    rows = {(r['name'], r['category']): r for r in costbook.load()['items'].values()}
    labor = rows[('Fictional rebar #4', 'labor')]
    assert labor['unit_cost'] is None and labor['hours_per_unit'] == 0.012 and labor['labor_class_id'] == 'rodbuster'
    assert 'labor_class_id' not in rows[('Fictional rebar #4', 'material')]
    assert ('Fictional chairs', 'labor') not in rows          # no hours: no labor item (never a guess)
    assert costbook.load_for_pricing()['items'][labor['id']]['unit_cost'] == pytest.approx(0.012 * 44.0)
    m = WorksheetModel(project_id='p', labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0,
                       estimate_lines=[EstimateLine(id='L1', finish_tag='RB', item='Fictional rebar #4', role='labor', unit='lf', qty=1000)])
    line = pricing.price_model(m)['lines'][0]
    assert line['extended'] == pytest.approx(528.0) and line['hours'] == pytest.approx(12.0)
    costbook.put('labor_classes', 'rodbuster', {'name': 'Fictional rodbuster', 'base_wage': 50, 'burden_pct': 10})
    assert pricing.price_model(m)['lines'][0]['extended'] == pytest.approx(660.0)   # the new wage, no re-import


def test_a_labor_class_the_library_does_not_have_is_a_row_error_not_a_guess():
    data = b'Description,Unit,Material Cost,Labor Hours per Unit,Labor Class\nFictional rebar #4,lf,0.72,0.012,Nobody\n'
    preview = costbook.preview('items', data, 'rebar.csv')
    preview = costbook.preview('items', data, 'rebar.csv', preview['suggested_mapping'])
    assert preview['row_errors'] and 'not in your labor rates' in preview['row_errors'][0]['message']
def test_labor_hours_without_a_labor_cost_are_reported_not_dropped_silently():
    """Doors trade check 2026-11-21: "Item Code, Description, Unit, Material Cost, Labor Hours" (a contractor's list that
    prices labor by its own rates) mapped Labor Hours, then saved every item with no hours and no labor item, and the
    estimate read Labor $0.00 with nothing said. The preview now says those hours are not imported, and why."""
    data = (b'Item Code,Description,Unit,Material Cost,Labor Hours\n'
            b'FX-FR-1,Fictional hollow metal frame,EA,212.50,1.5\n'
            b'FX-HW-1,Fictional hardware set,EA,395.25,\n')
    detected = costbook.preview('items', data, 'doors.csv')
    assert detected['mapping']['hours_per_unit'] == 'Labor Hours'
    preview = costbook.preview('items', data, 'doors.csv', {**detected['mapping'], 'name': 'Description'})
    assert not preview['row_errors']
    # plumbing's import keeps the stated hours on an unpriced labor item (row 2), and the one warning says so: no
    # labor is lost and nothing reads $0.00 without a word
    said = [w for w in preview['warnings'] if w.startswith('Labor Hours has no labor price beside it')]
    assert said and 'unpriced labor items' in said[0]
    labor = [c for c in preview['diff'] if c['after'].get('category') == 'labor']
    assert [(c['after']['name'], c['after'].get('hours_per_unit')) for c in labor] == [('Fictional hollow metal frame', 1.5)]
    # with a labor cost the hours land on the labor item, and nothing is said
    full = b'Item Code,Description,Unit,Material Cost,Labor Cost,Labor Hours\nFX-FR-1,Fictional frame,EA,212.50,96.03,1.5\n'
    ok = costbook.preview('items', full, 'doors2.csv', {**costbook.preview('items', full, 'doors2.csv')['mapping'], 'name': 'Description'})
    assert not [w for w in ok['warnings'] if 'has no labor price beside it' in w]


@pytest.mark.parametrize('header', ['Class', 'Role', 'Labor category', 'Labor classification', 'Worker class'])
def test_a_labor_rate_sheet_headed_by_the_class_or_role_names_its_rows(header):
    # hvac pass 2 check 2026-11-21: a sheet-metal sub's rate sheet "Class | Hourly Rate" matched only the rate; the
    # name column was left unmatched, so the preview said "Map a Name column" and imported nothing, though
    # "Craft", "Trade" and "Position" were already read as the row names
    data = f'{header},Hourly Rate\nFictional journeyman,68.00\nFictional apprentice,38.00\n'.encode()
    preview = costbook.preview('labor_classes', data, 'rates.csv')
    assert preview['mapping'].get('name') == header and preview['mapping'].get('base_wage') == 'Hourly Rate'
    assert not preview['row_errors'], preview['row_errors']
    assert preview['added'] == 2
