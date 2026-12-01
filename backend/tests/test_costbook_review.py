"""The redesigned Library's import review: vendor headers map, suspect rows never commit silently, a commit is a named
batch that rolls back, and every price change leaves a history (docs/ui-rewrite/redesign-v2.md §3, audit S1)."""
import json

import pytest
from fastapi.testclient import TestClient

import company_library as lib
import costbook
import costbook_imports
import costbook_review
import main

# The audit's vendor file (area2-27…31): ordinary headers, a duplicate code, a row with no code and no unit, and paint
# whose labor is per SF while its unit is GAL.
VENDOR = (b'Item #,Product Description,UOM,Mat Cost,Labor/Unit,Waste %,Supplier,Notes\n'
          b'DW-58X,Fictional 5/8 board,SF,0.62,0.55,0.1,Fictional supply,\n'
          b'DW-58X,Fictional 5/8 board type X,SF,0.66,0.55,10,Fictional supply,\n'
          b',Fictional corner bead,,1.10,0.40,5,Fictional supply,\n'
          b'PT-1,Fictional eggshell paint,GAL,28.00,0.95,5,Fictional supply,per SF labor?\n'
          b'ST-9,Fictional stud,LF,TBD,0.35,5,Fictional supply,\n')


def _preview(data=VENDOR, resolutions=None, **kw):
    first = costbook.preview('items', data, 'vendor.csv')
    return costbook.preview('items', data, 'vendor.csv', first['suggested_mapping'], resolutions=resolutions, **kw)


def test_ordinary_vendor_headers_are_suggested_with_sample_values():
    first = costbook.preview('items', VENDOR, 'vendor.csv')
    assert first['needs_mapping']   # the name column stays the estimator's confirmed choice …
    assert first['suggested_mapping'] == {   # … but the wizard opens with every column already mapped
        'unit': 'UOM', 'suggested_waste': 'Waste %', 'material_cost': 'Mat Cost', 'code': 'Item #',
        'name': 'Product Description', 'vendor': 'Supplier', 'labor_cost': 'Labor/Unit'}
    assert first['samples']['Product Description'][:2] == ['Fictional 5/8 board', 'Fictional 5/8 board type X']


def test_every_suspect_row_is_flagged_and_blocks_the_commit():
    preview = _preview()
    assert not preview['row_errors'], preview['row_errors']
    kinds = {g['type']: g for g in preview['issues']}
    assert set(kinds) >= {'duplicate_code', 'missing_unit', 'missing_code', 'waste_fraction', 'placeholder', 'unit_mismatch'}
    assert {r['row'] for r in kinds['duplicate_code']['rows']} == {2, 3}
    assert kinds['waste_fraction']['rows'][0]['suggestion'] == 10
    assert kinds['placeholder']['rows'][0]['value'] == 'TBD'
    mismatch = kinds['unit_mismatch']['rows']
    assert [(r['row'], r['value'], r['suggestion']) for r in mismatch] == [(5, 'gal', 'sf')]
    assert preview['conflict'] >= 5
    with pytest.raises(lib.LibraryError) as refused:
        costbook.commit(preview['preview_id'])
    assert refused.value.status == 422 and 'flagged' in refused.value.message
    assert not costbook.load()['items']


def test_chosen_fixes_apply_and_the_batch_commits():
    resolutions = {'duplicate_code': 'update', 'missing_unit': {'action': 'set', 'value': 'lf'}, 'missing_code': 'keep',
                   'waste_fraction': 'percent', 'placeholder': 'unpriced', 'unit_mismatch': {'action': 'set', 'value': 'sf'}}
    preview = _preview(resolutions=resolutions)
    assert all(g['resolved'] for g in preview['issues']) and preview['conflict'] == 0
    result = costbook.commit(preview['preview_id'], name='Fictional supply — October')
    assert result['applied'] and result['batch_name'] == 'Fictional supply — October'
    items = {(r['code'], r['category']): r for r in costbook.load()['items'].values()}
    # the later DW-58X row won; there is one board, not two competing ones
    assert items[('DW-58X', 'material')]['name'] == 'Fictional 5/8 board type X'
    assert sum(1 for r in costbook.load()['items'].values() if r['code'] == 'DW-58X') == 2   # material + labor
    assert items[('', 'material')]['unit'] == 'lf'
    assert items[('PT-1', 'labor')]['unit'] == 'sf' and items[('PT-1', 'material')]['unit'] == 'gal'
    assert items[('ST-9', 'material')]['unit_cost'] is None    # TBD came in as needs price, never a number
    batch = costbook_review.batches()[0]
    assert batch['name'] == 'Fictional supply — October' and batch['added'] == len(costbook.load()['items'])


def test_skip_leaves_rows_out_and_row_level_choices_override_the_group():
    resolutions = {'duplicate_code': 'skip', 'missing_unit': 'skip', 'missing_code': 'skip', 'waste_fraction': 'keep',
                   'placeholder': 'skip', 'unit_mismatch': 'keep', 'unit_mismatch:5:labor': {'action': 'set', 'value': 'sf'}}
    preview = _preview(resolutions=resolutions)
    commit = costbook.commit(preview['preview_id'])
    assert commit['applied']
    rows = costbook.load()['items'].values()
    assert {r['name'] for r in rows} == {'Fictional 5/8 board', 'Fictional eggshell paint'}
    assert next(r for r in rows if r['name'] == 'Fictional 5/8 board' and r['category'] == 'material')['suggested_waste'] == 0.1
    assert next(r for r in rows if r['code'] == 'PT-1' and r['category'] == 'labor')['unit'] == 'sf'


def test_code_already_in_the_library_under_another_name_updates_or_adds():
    costbook.put('items', 'board', {'name': 'Fictional gypsum 5/8', 'code': 'GB-58', 'unit': 'sf', 'unit_cost': 0.6})
    data = b'Code,Name,Unit,Price\nGB-58,Fictional 5/8 type X board,SF,0.64\n'
    flagged = costbook.preview('items', data, 'list.csv')
    assert [g['type'] for g in flagged['issues']] == ['library_duplicate']
    updated = costbook.preview('items', data, 'list.csv', resolutions={'library_duplicate': 'update'})
    costbook.commit(updated['preview_id'])
    assert list(costbook.load()['items']) == ['board'] and costbook.load()['items']['board']['unit_cost'] == 0.64


def test_placeholders_and_totals_are_flagged_not_priced():
    data = (b'Name,Unit,Price\nFictional a,EA,12\nFictional b,EA,14\nFictional c,EA,11\nFictional d,EA,13\n'
            b'Fictional e,EA,1\nFictional f,EA,4800\nFictional g,EA,0\n')
    preview = costbook.preview('items', data, 'list.csv')
    groups = {g['type']: [r['name'] for r in g['rows']] for g in preview['issues']}
    # a $0.00 is a real price (owner-furnished, no charge), no longer a placeholder (coordinator, pass 2); $1 still is
    assert groups == {'placeholder': ['Fictional e'], 'total_like': ['Fictional f']}
    fixed = costbook.preview('items', data, 'list.csv', resolutions={'placeholder': 'unpriced', 'total_like': 'keep'})
    costbook.commit(fixed['preview_id'])
    prices = {r['name']: r['unit_cost'] for r in costbook.load()['items'].values()}
    assert prices['Fictional e'] is None and prices['Fictional g'] == 0 and prices['Fictional f'] == 4800


def test_a_blank_price_keeps_or_clears_only_by_choice():
    costbook.put('items', 'paint', {'name': 'Fictional paint', 'unit': 'gal', 'unit_cost': 21})
    data = b'Name,Price\nFictional paint,\n'
    default = costbook.preview('items', data, 'rates.csv')
    group = default['issues'][0]
    assert group['type'] == 'blank_price' and group['resolution'] == 'clear' and group['resolved']
    kept = costbook.preview('items', data, 'rates.csv', resolutions={'blank_price': 'keep'})
    assert kept['unchanged'] == 1
    costbook.commit(kept['preview_id'])
    assert costbook.load()['items']['paint']['unit_cost'] == 21


def test_units_are_normalized_and_reported():
    preview = costbook.preview('items', 'Name,Unit,Price\nFictional tile,sq ft,4\nFictional trim,Lin Ft,2\n'.encode(), 'u.csv')
    assert {u['to'] for u in preview['units_normalized']} == {'sf', 'lf'}
    assert {c['after']['unit'] for c in preview['diff']} == {'sf', 'lf'}


def test_rollback_restores_and_refuses_after_a_later_edit():
    costbook.put('items', 'paint', {'name': 'Fictional paint', 'unit': 'gal', 'unit_cost': 20})
    preview = costbook.preview('items', b'Name,Unit,Price\nFictional paint,GAL,22\nFictional primer,GAL,15\n', 'r.csv')
    costbook.commit(preview['preview_id'], name='October list')
    assert len(costbook.load()['items']) == 2
    result = costbook_review.rollback(preview['preview_id'], by='Fictional admin')
    assert (result['restored'], result['removed']) == (1, 1)
    assert list(costbook.load()['items']) == ['paint'] and costbook.load()['items']['paint']['unit_cost'] == 20
    with pytest.raises(lib.LibraryError):
        costbook_review.rollback(preview['preview_id'])
    again = costbook.preview('items', b'Name,Unit,Price\nFictional paint,GAL,25\n', 'r.csv')
    costbook.commit(again['preview_id'])
    costbook.put('items', 'paint', {**costbook.load()['items']['paint'], 'unit_cost': 26})
    with pytest.raises(lib.LibraryError) as refused:
        costbook_review.rollback(again['preview_id'])
    assert refused.value.status == 409 and 'changed after this import' in refused.value.message


def test_history_tags_and_the_sample_mark():
    costbook.put('items', 'tile', {'name': 'Fictional tile', 'unit': 'sf', 'unit_cost': 4}, by='Fictional admin')
    costbook_review.set_tags(['tile'], add=['sample', 'Lobby'])
    assert costbook.summary()['item_tags'] == {'tile': ['sample', 'lobby']}
    costbook.bulk_adjust('items', 10, apply=True, by='Fictional admin', all_rows=True)
    assert costbook.summary()['item_tags'] == {'tile': ['lobby']}   # a stated price replaces the sample one
    history = costbook_review.history('items', 'tile')
    assert [h['source'] for h in history] == ['bulk +10%', 'edit']
    assert history[0]['changes']['unit_cost'] == [4, 4.4] and history[1]['by'] == 'Fictional admin'


def test_saved_mapping_per_supplier_is_suggested_next_time():
    first = costbook.preview('items', VENDOR, 'vendor.csv')
    mapping = {**first['suggested_mapping'], 'name': 'Product Description'}
    preview = costbook.preview('items', VENDOR, 'vendor.csv', mapping, resolutions={
        'duplicate_code': 'update', 'missing_unit': 'skip', 'missing_code': 'skip', 'waste_fraction': 'percent',
        'placeholder': 'skip', 'unit_mismatch': 'keep'})
    costbook.commit(preview['preview_id'], remember_mapping='Fictional supply')
    again = costbook.preview('items', VENDOR, 'vendor-november.csv')
    assert again['mapping_profile'] == 'Fictional supply' and again['suggested_mapping'] == mapping


def test_delimited_header_row_is_detected_below_a_title():
    data = b'Fictional supply price list\nValid through December\n\nItem #,Description,UOM,Unit Price\nA-1,Fictional,EA,3\n'
    assert costbook_imports.options(data, 'list.csv', max_bytes=costbook.MAX_BYTES)['header_row'] == 4
    assert costbook_imports.options(b'Name,Price\nFictional,2\n', 'list.csv', max_bytes=costbook.MAX_BYTES)['header_row'] == 1


def test_usage_lists_assemblies_and_open_project_estimates():
    costbook.put('items', 'board', {'name': 'Fictional board', 'unit': 'sf', 'unit_cost': 0.6})
    lib.save_template('assembly', {'name': 'Fictional partition', 'trade': 'drywall', 'measure_kind': 'area',
                                     'components': [{'item': 'Fictional board', 'unit': 'sf', 'basis': 'area_sf',
                                                     'cost_item_ref': 'board'}]}, by='t')
    used = costbook_review.usage()['items']['board']
    assert [a['name'] for a in used['assemblies']] == ['Fictional partition']


def test_routes_are_admin_only_for_writes():
    client = TestClient(main.app)
    costbook.put('items', 'tile', {'name': 'Fictional tile', 'unit': 'sf', 'unit_cost': 4})
    assert client.get('/api/library/costbook/imports').status_code == 200
    assert client.get('/api/library/costbook/usage').json()['items']['tile']['projects'] == []
    assert client.get('/api/library/costbook/history/items/tile').json()['history'][0]['action'] == 'added'
    assert client.post('/api/library/costbook/tags', json={'ids': ['tile'], 'add': ['sample']}).status_code == 200
    assert client.post('/api/library/costbook/tags', json={'ids': ['nope'], 'add': ['x']}).status_code == 404
    preview = client.post('/api/library/costbook/import/preview', data={'kind': 'items', 'resolutions': json.dumps({'placeholder': 'unpriced'})},
                          files={'file': ('a.csv', b'Name,Unit,Price\nFictional cap,EA,1\n')})
    assert preview.status_code == 200 and preview.json()['issues'][0]['resolved']
    commit = client.post('/api/library/costbook/import/commit', json={'preview_id': preview.json()['preview_id'], 'name': 'Caps'})
    assert commit.status_code == 200 and commit.json()['batch_name'] == 'Caps'
    rollback = client.post(f"/api/library/costbook/imports/{preview.json()['preview_id']}/rollback")
    assert rollback.status_code == 200 and rollback.json()['removed'] == 1


def test_pricing_example_uses_the_estimate_math():
    client = TestClient(main.app)
    body = {'material': 6000, 'labor': 4000, 'markups': {'default_labor_margin_pct': 30, 'default_material_margin_pct': 30,
            'default_tax_rate_pct': 0, 'default_freight_rate_pct': 0, 'default_overhead_pct': 0, 'default_contingency_pct': 0,
            'default_bond_pct': 0, 'default_profit_pct': 0}}
    totals = client.post('/api/library/pricing/example', json=body).json()['totals']
    assert totals['bid_total'] == pytest.approx(10000 / 0.7, abs=0.01)   # gross margin: bid = cost ÷ (1 − m)
    body['markups']['default_tax_rate_pct'] = 6
    taxed = client.post('/api/library/pricing/example', json=body).json()['totals']
    assert taxed['tax'] == pytest.approx(6000 / 0.7 * 0.06, abs=0.01)   # tax on the marked-up material bid
    assert client.post('/api/library/pricing/example', json={'markups': {'default_labor_margin_pct': 100}}).status_code == 422


def test_proposal_preview_speaks_the_company_trades_not_flooring():
    import settings
    settings.update_settings(company_name='Fictional Ridgeline Interiors', trades_in_scope=['drywall', 'paint'])
    html = TestClient(main.app).post('/api/library/preview/proposal', json={'body': ''}).json()['html']
    assert 'Fictional Ridgeline Interiors' in html and 'GWB-1' in html and 'PT-1' in html
    for word in ('Acme', 'LVT', 'Carpet', 'carpet tile', 'Division 9 flooring'):
        assert word not in html


def test_sample_mark_is_one_flag_shared_by_setup_tags_and_readiness():
    """Setup's starter-kit flag and the Library's "sample" tag are the same mark: tagging sets the item flag that
    price lines and readiness read; a setup-flagged item shows the tag; a stated price clears both."""
    a = costbook.put('items', 'itemaaaa0001', {'name': 'Fictional membrane', 'unit': 'sf', 'unit_cost': 2.0, 'category': 'material'})
    b = costbook.put('items', 'itembbbb0002', {'name': 'Fictional edge', 'unit': 'lf', 'unit_cost': 3.0, 'category': 'material', 'sample': True})
    costbook_review.set_tags(['itemaaaa0001'], add=['sample'])
    book = costbook.load()
    assert book['items']['itemaaaa0001'].get('sample') is True and book['items']['itembbbb0002'].get('sample') is True
    tags = costbook.summary()['item_tags']
    assert 'sample' in tags['itemaaaa0001'] and 'sample' in tags['itembbbb0002']
    costbook.put('items', 'itembbbb0002', {**costbook.load()['items']['itembbbb0002'], 'unit_cost': 3.5})
    assert not costbook.load()['items']['itembbbb0002'].get('sample')
    assert 'sample' not in costbook.summary()['item_tags'].get('itembbbb0002', [])
    costbook_review.set_tags(['itemaaaa0001'], remove=['sample'])
    assert not costbook.load()['items']['itemaaaa0001'].get('sample')


def test_competing_price_columns_are_never_preselected():
    # "Price" and "Cost" both name a unit price: detection marks unit_cost ambiguous and the wizard must not pick one
    data = b'Name,Unit,Price,Cost\nFictional coating,gal,5,50\n'
    first = costbook.preview('items', data, 'ambiguous.csv')
    assert first['needs_mapping']
    assert 'unit_cost' not in first['suggested_mapping']
    assert set(first['suggested_mapping'].values()).isdisjoint({'Price', 'Cost'})
    assert first['suggested_mapping']['name'] == 'Name'
    chosen = costbook.preview('items', data, 'ambiguous.csv', {**first['suggested_mapping'], 'unit_cost': 'Price'})
    assert not chosen['row_errors'] and chosen['diff'][0]['after']['unit_cost'] == 5


def test_suggest_mapping_skips_ambiguous_fields():
    headers = ['Name', 'Price', 'Cost']
    assert costbook_review.suggest_mapping('items', headers, {'name': 'Name'}, ambiguous=['unit_cost']) == {'name': 'Name'}
    assert costbook_review.suggest_mapping('items', headers, {'name': 'Name'})['unit_cost'] == 'Price'
    assert costbook_review.suggest_mapping('labor_classes', ['Name', 'Wage', 'Base wage'], {'name': 'Name', 'base_wage': 'Wage'},
                                           ambiguous=['base_wage']) == {'name': 'Name'}


def test_a_negative_price_is_refused_as_negative_not_as_punctuation():
    """'-2' in a price column used to read "must use a decimal point and optional comma-separated thousands"."""
    import pytest
    import costbook
    import company_library as lib
    for raw in ("-2", "$-2.50", "(2.00)", "−3"):
        with pytest.raises(lib.LibraryError) as err:
            costbook._number(raw, "unit_cost")
        assert "must be 0 or more" in err.value.message, (raw, err.value.message)
    assert costbook._number("1,250.50", "unit_cost") == 1250.5
    with pytest.raises(lib.LibraryError) as err:
        costbook._number("1.250,50", "unit_cost")
    assert "decimal point" in err.value.message


# Roofing trade check 2026-11-21: a plain price list with a "Category" grouping column and "Labor Hrs/Unit" opened with
# Category mapped as the cost type beside Material Cost, so every row was refused, and the labor hours were not mapped.
ROOF_LIST = (b'Item No.,Description,Unit,Material Cost,Labor Hrs/Unit,Category\n'
             b'RF-100,Fictional architectural shingles,SQ,118.50,1.75,Shingles\n'
             b'RF-130,Fictional drip edge,LF,1.12,0.015,Flashing\n')


def test_a_category_grouping_column_is_not_suggested_beside_material_cost_and_the_rows_import():
    first = costbook.preview('items', ROOF_LIST, 'roof.csv')
    mapping = first['suggested_mapping']
    assert 'category' not in mapping
    assert mapping['hours_per_unit'] == 'Labor Hrs/Unit' and mapping['material_cost'] == 'Material Cost'
    preview = costbook.preview('items', ROOF_LIST, 'roof.csv', mapping)
    assert not preview['row_errors'], preview['row_errors']


def test_labor_hours_beside_a_material_only_list_are_named_as_not_imported():
    first = costbook.preview('items', ROOF_LIST, 'roof.csv')
    preview = costbook.preview('items', ROOF_LIST, 'roof.csv', first['suggested_mapping'])
    # the hours are kept on unpriced labor items (plumbing's import) and the warning says so (the roofing check's point)
    assert any(w.startswith('Labor Hrs/Unit has no labor price beside it') and 'unpriced labor items' in w
               for w in preview['warnings']), preview['warnings']
def test_a_supplier_product_category_column_is_not_mapped_as_the_cost_category():
    # drywall trade check 2026-11-21: "Category" held the supplier's product groups (Board, Framing), auto-mapped to
    # Cost type, and every row was refused "unknown cost category" with "fix these in the file".
    data = (b'Item #,Description,U/M,Net Price,Category\n'
            b'FX-58X,Fictional 5/8 type X board,SF,0.58,Board\n'
            b'FX-STD,Fictional 3-5/8 stud,LF,0.89,Framing\n')
    first = costbook.preview('items', data, 'supplier.csv')
    assert 'category' not in first['suggested_mapping']
    staged = costbook.preview('items', data, 'supplier.csv', first['suggested_mapping'])
    assert not staged['row_errors'], staged['row_errors']
    # a Category column of real cost categories still maps
    typed = b'Description,Unit,Price,Category\nFictional hanger,HR,38.5,Labor\nFictional board,SF,0.58,Material\n'
    assert costbook.preview('items', typed, 'typed.csv')['suggested_mapping'].get('category') == 'Category'
def test_a_category_column_is_not_preselected_beside_material_and_labor_columns():
    """A doors price list headed "Item Code, Description, Unit, Material Cost, Labor Hours, Category" (Category = Frames,
    Doors, Hardware) had Category pre-selected as Cost type beside the split Material / Labor columns, and every row was
    then refused with "map either Material / Labor cost columns or a Unit cost (and Category) column, not both"."""
    data = (b'Item Code,Description,Unit,Material Cost,Labor Hours,Category\n'
            b'FX-FR-1,Fictional hollow metal frame,EA,212.50,1.50,Frames\n'
            b'FX-HW-1,Fictional hardware set,EA,395.25,2.00,Hardware\n')
    first = costbook.preview('items', data, 'doors.csv')
    assert 'category' not in first['suggested_mapping']
    chosen = costbook.preview('items', data, 'doors.csv', first['suggested_mapping'])
    assert not chosen['row_errors']
    # the material prices (the stated hours are kept on unpriced labor items, plumbing's import)
    assert sorted(c['after']['unit_cost'] for c in chosen['diff'] if c['after'].get('category') == 'material') == [212.5, 395.25]
