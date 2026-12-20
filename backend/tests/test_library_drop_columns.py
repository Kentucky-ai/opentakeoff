"""A price book's own columns on the Library drop path: what the file states (install hours, part numbers, cost codes,
trades, suppliers) reaches the Library however the row was read, and the review shows it. Fictional price books only.
"""
import time

import pytest

import costbook
import library_docparse
import library_drop
from test_library_drop import _upload, client  # noqa: F401  (fixture)


def _book(hours_header='Labor hrs'):
    # a bare "Material" price column: the computer's column rules leave it for the person, so the hosted reader's lines
    # are the read (its answer has names, units and prices only)
    return (f'Item,Description,UOM,Material,{hours_header},Cost code,Trade,Supplier\n'
            'DR-HM-3070,Hollow metal door 3070 18ga,EA,412.00,1.5,08 11 13,Doors,Example Door Supply\n'
            'WN-AL-3040,Aluminum window 3040 fixed,EA,520.00,2.0,08 51 13,Windows,Sample Glass Co\n'
            'DF-2412,Galvanized duct 24x12,LF,18.50,0.35,23 31 13,HVAC,Example Sheet Metal\n').encode()


HOSTED = {'items': [{'name': 'Hollow metal door 3070 18ga', 'unit': 'EA', 'unit_price': 412},
                    {'name': 'Aluminum window 3040 fixed', 'unit': 'EA', 'unit_price': 520},
                    {'name': 'Galvanized duct 24x12', 'unit': 'LF', 'unit_price': 18.5}]}


@pytest.fixture
def hosted(monkeypatch):
    monkeypatch.setattr(library_docparse, 'SHEETS_EXTRACT', lambda sheets, filename: HOSTED)


def _dropped(client, name, data):
    r = client.post('/api/library/drop', json={'intake_ids': [_upload(client, name, data)]})
    assert r.status_code == 200, r.text
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        got = client.get(f'/api/library/drop/{r.json()["id"]}').json()
        if got['status'] != 'reading':
            assert got['status'] == 'ready', got
            return got
        time.sleep(0.05)
    raise AssertionError('drop did not finish')


@pytest.mark.parametrize('header', ['Labor hrs', 'Labor hours', 'Hrs/unit', 'MH', 'Labor Hrs/Unit'])
def test_labor_hours_column_is_kept_when_the_hosted_reader_reads_the_rows(hosted, header):
    out = library_drop.read_file(_book(header), 'door_window_price_book.csv')
    hours = {r['name']: r.get('hours_per_unit') for r in out['rows']}
    assert hours == {'Hollow metal door 3070 18ga': 1.5, 'Aluminum window 3040 fixed': 2.0, 'Galvanized duct 24x12': 0.35}
    assert f'{header}: labor hours kept on 3 items.' in out['notes']          # the review says the column was read


def test_labor_hours_reach_the_library_on_accept(client, hosted):
    got = _dropped(client, 'door_window_price_book.csv', _book())
    assert {r['name']: r.get('hours_per_unit') for r in got['rows']}['Hollow metal door 3070 18ga'] == 1.5
    assert 'Labor hrs: labor hours kept on 3 items.' in got['files'][0]['note']
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    labor = {i['name']: i for i in costbook.load()['items'].values() if i['category'] == 'labor'}
    assert labor['Hollow metal door 3070 18ga']['hours_per_unit'] == 1.5          # on the material's labor item (bug 38)
    assert labor['Galvanized duct 24x12']['hours_per_unit'] == 0.35


def test_split_price_book_keeps_the_hours_on_the_labor_item_only():
    data = (b'Code,Item,Unit,Material $,Labor $,Labor Hrs/Unit\n'
            b'DR-HM-3070,Hollow metal door 3070 18ga,EA,412.00,96.00,1.5\n')
    out = library_drop.read_file(data, 'split_book.csv')
    by = {r['category']: r for r in out['rows']}
    assert by['labor'].get('hours_per_unit') == 1.5 and not by['material'].get('hours_per_unit')


# ── part numbers, cost codes, trades and suppliers (bug 39) ─────────────────────────────────────────────────────────
def test_code_cost_code_trade_and_supplier_columns_are_kept(hosted):
    out = library_drop.read_file(_book(), 'door_window_price_book.csv')
    got = {r['name']: (r.get('code'), r.get('cost_code'), r.get('trade'), r.get('vendor')) for r in out['rows']}
    assert got == {'Hollow metal door 3070 18ga': ('DR-HM-3070', '08 11 13', 'doors', 'Example Door Supply'),
                   'Aluminum window 3040 fixed': ('WN-AL-3040', '08 51 13', 'windows', 'Sample Glass Co'),
                   'Galvanized duct 24x12': ('DF-2412', '23 31 13', 'mechanical', 'Example Sheet Metal')}


def test_the_computer_read_keeps_the_cost_code_and_the_trade_column_too():
    data = (b'Part #,Description,Unit,Unit Cost,Labor hours,Cost Code,Trade,Supplier\n'
            b'DR-HM-3070,Hollow metal door 3070 18ga,EA,412.00,1.5,08 11 13,Doors,Example Door Supply\n'
            b'FR-HM-3070,Hollow metal frame 3070 16ga,EA,265.00,1.25,08 11 13,Doors,Example Door Supply\n')
    out = library_drop.read_file(data, 'doors.csv')
    assert [(r['code'], r.get('cost_code'), r.get('trade'), r['hours_per_unit']) for r in out['rows']] == [
        ('DR-HM-3070', '08 11 13', 'doors', 1.5), ('FR-HM-3070', '08 11 13', 'doors', 1.25)]


def test_price_book_fields_reach_the_library_and_new_cost_codes_are_added_with_one_undo(client, hosted):
    got = _dropped(client, 'door_window_price_book.csv', _book())
    assert {r['name']: r['trade'] for r in got['rows']}['Galvanized duct 24x12'] == 'mechanical'
    r = client.post(f'/api/library/drop/{got["id"]}/accept')
    assert r.status_code == 200, r.text
    book = costbook.load()
    items = {i['name']: i for i in book['items'].values() if i['category'] == 'material'}
    door = items['Hollow metal door 3070 18ga']
    assert (door['code'], door['vendor'], door['trade']) == ('DR-HM-3070', 'Example Door Supply', 'doors')
    twin = next(i for i in book['items'].values() if i['category'] == 'labor' and i['code'] == 'DR-HM-3070')
    assert (twin['hours_per_unit'], twin['trade'], twin['cost_code']) == (1.5, 'doors', door['cost_code'])
    codes = {c['id']: c for c in book['cost_codes'].values()}
    assert codes[door['cost_code']]['code'] == '08 11 13'                       # a real cost code, not None
    assert codes[items['Galvanized duct 24x12']['cost_code']]['code'] == '23 31 13'
    assert client.post(f'/api/library/drop/{got["id"]}/undo').status_code == 200
    after = costbook.load()
    assert not after['items'] and not any(c['code'] in ('08 11 13', '08 51 13', '23 31 13') for c in after['cost_codes'].values())


def test_pdf_part_numbers_are_split_off_the_name(monkeypatch):
    # the hosted document reader answers each line's name with its part number in front
    monkeypatch.setattr(library_docparse, 'EXTRACT', lambda data, filename: {'items': [
        {'name': 'PD-4 Floor prep compound', 'unit': 'BAG', 'unit_price': 38.5},
        {'name': 'PD-7 Self-leveling underlayment', 'unit': 'BAG', 'unit_price': 44.0},
        {'name': 'DR-HM-3070 Hollow metal door 3070 18ga', 'unit': 'EA', 'unit_price': 412}]})
    import pdfdoc
    doc = pdfdoc.new_pdf()
    page = doc.new_page()
    page.insert_text((72, 72), 'Example Flooring Supply  Quote Q-1001', fontsize=11)
    page.insert_text((72, 100), 'PD-4 Floor prep compound   BAG   38.50', fontsize=11)
    page.insert_text((72, 120), 'PD-7 Self-leveling underlayment   BAG   44.00', fontsize=11)
    page.insert_text((72, 140), 'DR-HM-3070 Hollow metal door 3070 18ga   EA   412.00', fontsize=11)
    out = library_drop.read_file(doc.tobytes(), 'flooring_quote.pdf')
    drop = {'files': [{'index': 0, 'name': 'flooring_quote.pdf', '_read': out}]}
    library_drop.finish(drop)
    rows = {r['name']: r.get('code') for r in drop['rows']}
    assert rows == {'Floor prep compound': 'PD-4', 'Self-leveling underlayment': 'PD-7', 'Hollow metal door 3070 18ga': 'DR-HM-3070'}


@pytest.mark.parametrize('name', ['CAT-6 Cable plenum blue', 'RTU-1 Rooftop unit 5 ton', 'R-13 Batt insulation 15in',
                                  'LUS28 joist hanger'])
def test_sizes_ratings_and_tags_are_not_part_numbers(name):
    drop = {'files': [{'index': 0, 'name': 'q.pdf', '_read': {'rows': [
        {'name': name, 'unit': 'ea', 'unit_cost': 10.0, 'category': 'material', 'row': 1},
        {'name': name.replace('1', '2', 1), 'unit': 'ea', 'unit_cost': 11.0, 'category': 'material', 'row': 2}]}}]}
    library_drop.finish(drop)
    assert all(not r.get('code') for r in drop['rows']) and name in [r['name'] for r in drop['rows']] + [name]


# ── the batch's name, an open review, labor rates (bug 42) ──────────────────────────────────────────────────────────
def test_the_batch_is_named_by_its_file(client, hosted):
    got = _dropped(client, 'door_window_price_book.csv', _book())
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    names = [b['name'] for b in client.get('/api/library/costbook/imports').json()['batches']]
    assert 'Library drop: door_window_price_book.csv' in names and not any(n.startswith('Library drop: 1 file') for n in names)
    assert 'Library drop: door_window_price_book.csv (cost codes)' in names
    assert library_drop.batch_name({'files': [{'name': 'Old Bids/a.csv'}, {'name': 'b.pdf'}, {'name': 'c.xlsx'}]}) == \
        'Library drop: a.csv + 2 more files'


def test_an_open_review_comes_back_from_the_server_until_it_is_accepted_or_cancelled(client, hosted):
    got = _dropped(client, 'door_window_price_book.csv', _book())
    assert [d['id'] for d in client.get('/api/library/drops?open=1').json()['drops']] == [got['id']]
    assert client.post(f'/api/library/drop/{got["id"]}/cancel').json()['status'] == 'cancelled'
    assert client.get('/api/library/drops?open=1').json()['drops'] == []
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 409       # nothing saved after a cancel
    again = _dropped(client, 'door_window_price_book.csv', _book())
    assert client.post(f'/api/library/drop/{again["id"]}/accept').status_code == 200
    assert client.get('/api/library/drops?open=1').json()['drops'] == []                  # accepted, nothing held


# ── imported hours price as labor (bug 38, not fixed by the column fix alone) ───────────────────────────────────────
def _labor_rate(client, wage=60.0):
    import readiness
    r = client.put('/api/library/costbook/labor_classes/blendedrate1', json={'name': readiness.BLENDED_LABOR, 'base_wage': wage})
    assert r.status_code == 200, r.text


def test_imported_hours_become_the_items_labor_twin_and_wait_for_a_rate(client, hosted):
    """A price book's 1.5 h on DR-HM-3070 was stored on the material item, where nothing reads labor: the inspector
    said "not set", the Labor column "No labor" and the estimate "Add labor". It is the item's labor twin now. The
    company's setup labor rate is offered, never applied by itself (founder rule 2026-11-30): the twin waits for a rate,
    and once one is chosen it prices hours x that rate through the hour-rate path every labor item uses."""
    import condition_library
    import readiness
    _labor_rate(client, 60.0)
    got = _dropped(client, 'door_window_price_book.csv', _book())
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    summary = client.get('/api/library/costbook').json()
    items = [i for i in summary['items'] if i.get('code') == 'DR-HM-3070']
    material = next(i for i in items if i['category'] == 'material')
    labor = next(i for i in items if i['category'] == 'labor')
    assert material.get('hours_per_unit') is None and material['unit_cost'] == 412.0      # one source of truth
    assert (labor['name'], labor['unit'], labor['hours_per_unit'], labor['unit_cost']) == (material['name'], 'ea', 1.5, None)
    assert not labor.get('labor_class_id'), "the setup rate is never applied by itself"
    assert condition_library.labor_twin(material, summary['items'])['id'] == labor['id']  # the condition's labor
    offer = readiness.setup_labor_rate(costbook.load())
    assert offer and offer['id'] == 'blendedrate1', "the company's setup rate is the one offered"
    # the person takes the offer: the twin prices 1.5 h x $60/hr
    r = client.put(f'/api/library/costbook/items/{labor["id"]}', json={**{k: labor[k] for k in ('name', 'unit', 'category', 'code')
                                                                          if labor.get(k) is not None},
                                                                       'hours_per_unit': 1.5, 'labor_class_id': offer['id']})
    assert r.status_code == 200, r.text
    priced = costbook.with_hour_rates(costbook.load())['items'][labor['id']]
    assert priced['unit_cost'] == 90.0 and priced['rate_from_hours']                      # what the estimate prices


def test_imported_hours_without_a_company_rate_stay_on_an_unpriced_labor_twin(client, hosted):
    got = _dropped(client, 'door_window_price_book.csv', _book())
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    labor = [i for i in costbook.load()['items'].values() if i['category'] == 'labor']
    assert {i['code']: i['hours_per_unit'] for i in labor} == {'DR-HM-3070': 1.5, 'WN-AL-3040': 2.0, 'DF-2412': 0.35}
    assert all(i['unit_cost'] is None and not i.get('labor_class_id') for i in labor)     # needs a rate, never $0


def test_a_reimport_moves_hours_off_the_material_and_keeps_a_priced_twin(client, hosted):
    # an earlier import left the hours on the material item; the twin already has its own price
    for item_id, body in (('doormat00001', {'name': 'Hollow metal door 3070 18ga', 'code': 'DR-HM-3070', 'unit': 'ea', 'unit_cost': 400, 'hours_per_unit': 1.5}),
                          ('doorlab00001', {'name': 'Hollow metal door 3070 18ga', 'code': 'DR-HM-3070', 'unit': 'ea', 'category': 'labor', 'unit_cost': 96})):
        r = client.put(f'/api/library/costbook/items/{item_id}', json=body)
        assert r.status_code == 200, r.text
    got = _dropped(client, 'door_window_price_book.csv', _book())
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    door = [i for i in costbook.load()['items'].values() if i.get('code') == 'DR-HM-3070']
    assert len(door) == 2
    by = {i['category']: i for i in door}
    assert by['material'].get('hours_per_unit') is None and by['material']['unit_cost'] == 412.0
    assert (by['labor']['hours_per_unit'], by['labor']['unit_cost']) == (1.5, 96.0)        # its own price is kept


# ── the stored trade is the item's trade everywhere (R7) ───────────────────────────────────────────────────────────
def test_a_dropped_items_trade_reads_back_with_or_without_a_cost_code(client, hosted):
    """The drop saves each row's trade ("doors", "mechanical") on the item, often with no cost code; the inspector's
    "Cost code and trade" read the cost code alone and said "None". The Library's answer is one: the cost code's
    trade, else the item's own."""
    data = (b'Item,Description,UOM,Material,Trade\n'
            b'DR-HM-3070,Hollow metal door 3070 18ga,EA,412.00,Doors\n'
            b'DF-2412,Galvanized duct 24x12,LF,18.50,HVAC\n')
    got = _dropped(client, 'no_cost_codes.csv', data)
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    items = {i['code']: i for i in client.get('/api/library/costbook').json()['items'] if i['category'] == 'material'}
    assert not items['DR-HM-3070'].get('cost_code')
    assert (items['DR-HM-3070']['trade'], items['DR-HM-3070']['trade_label']) == ('doors', 'Doors')
    import trade_catalog
    assert items['DF-2412']['trade'] and items['DF-2412']['trade_label'] == trade_catalog.label_for(items['DF-2412']['trade'])


def test_trade_is_stored_as_the_catalog_id_and_follows_a_picked_cost_code(client):
    import trade_catalog
    assert costbook.trade_id('Doors') == costbook.trade_id('doors') == trade_catalog.find('doors').id
    assert costbook.trade_id('Our own trade') == 'Our own trade'
    r = client.put('/api/library/costbook/cost_codes/ccflooring1', json={'name': 'Resilient flooring', 'code': '09 65 00', 'trade': 'Flooring'})
    assert r.status_code == 200, r.text
    r = client.put('/api/library/costbook/items/floorprep01', json={'name': 'Floor prep compound', 'unit': 'bag', 'unit_cost': 38.5, 'trade': 'Doors'})
    assert r.status_code == 200 and r.json()['trade'] == 'doors'
    r = client.put('/api/library/costbook/items/floorprep01', json={'name': 'Floor prep compound', 'unit': 'bag', 'unit_cost': 38.5,
                                                                   'trade': 'doors', 'cost_code': 'ccflooring1'})
    assert r.status_code == 200 and r.json()['trade'] == trade_catalog.find('flooring').id      # they agree on save
    item = next(i for i in client.get('/api/library/costbook').json()['items'] if i['id'] == 'floorprep01')
    assert item['trade_label'] == 'Flooring'


def test_a_twin_with_hours_reads_as_the_material_lines_labor_and_takes_the_offered_rate_in_one_click(client, hosted):
    """Tester 2026-12-15: after a price-book drop, the door's estimate line still said "Add labor" at $0.00 beside the
    1.5 h/EA its labor twin holds. The twin is the line's labor (hours shown, unpriced, never $0), the company's setup
    rate is offered for it (never applied by itself), and taking the offer gives the twin that labor class: hours x rate."""
    import pricing
    import readiness
    from modules.estimator_guide.engines import takeoff
    from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel
    _labor_rate(client, 60.0)
    got = _dropped(client, 'door_window_price_book.csv', _book())
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    summary = client.get('/api/library/costbook').json()
    assert summary['setup_labor_rate'] == {'id': 'blendedrate1', 'name': readiness.BLENDED_LABOR, 'rate': 60.0}
    door = {i['category']: i for i in summary['items'] if i.get('code') == 'DR-HM-3070'}

    def priced():
        # a condition priced from the material item alone (made before the drop added its twin)
        m = WorksheetModel(project_id='twin-labor-p1', scope_items=[ScopeItem(
            id='d1', trade='doors', finish_tag='D-1', measure=Measure(count=4), buildup=[
                BuildupComponent(item=door['material']['name'], role='finish', unit='ea', basis='count',
                                 cost_item_ref=door['material']['id'])])])
        takeoff.run_takeoff(m)
        return m, pricing.price_model(m, {'source': 'fictional', 'items': {}})

    m, out = priced()
    labor = [ln for ln in out['lines'] if ln['role'] == 'labor']
    assert len(labor) == 1, out['lines']
    ln = labor[0]
    assert (ln['cost_item_ref'], ln['qty'], ln['hours_per_unit'], ln['hours']) == (door['labor']['id'], 4.0, 1.5, 6.0)
    assert ln['unit_price'] is None and ln['extended'] is None, "never $0.00: it waits for a rate"
    assert ln['labor_twin_of'] == next(x for x in out['lines'] if x['role'] == 'finish')['line_key']
    offer = readiness.labor_offer(m, out)
    assert offer['action']['labor_class_id'] == 'blendedrate1'
    assert [(e['item_id'], e['hours_per_unit'], e['rate']) for e in offer['action']['edits']] == [(door['labor']['id'], 1.5, 90.0)]
    assert not costbook.load()['items'][door['labor']['id']].get('labor_class_id'), "offered, never applied by itself"
    # the one click: the twin takes the setup labor class
    stored = costbook.load()['items'][door['labor']['id']]
    r = client.put(f'/api/library/costbook/items/{door["labor"]["id"]}', json={**stored, 'labor_class_id': 'blendedrate1'})
    assert r.status_code == 200, r.text
    _, out = priced()
    ln = next(x for x in out['lines'] if x['role'] == 'labor')
    assert (ln['unit_price'], ln['extended'], ln['hours']) == (90.0, 360.0, 6.0)


def test_with_no_setup_rate_the_library_says_there_is_none_to_offer(client, hosted):
    got = _dropped(client, 'door_window_price_book.csv', _book())
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    assert client.get('/api/library/costbook').json()['setup_labor_rate'] is None


def test_a_stranded_drop_never_holds_the_library_it_stops_and_can_be_cancelled(client, hosted):
    """Tester 2026-12-15: a pending price-list drop that never finished (its reader gone: the app closed mid-read) read
    "Reading your files…" for ever and the Library items list stayed hidden until it was cancelled. The items load on
    their own, a drop with no reader running says it stopped, and it can be cancelled so it never comes back."""
    got = _dropped(client, 'door_window_price_book.csv', _book())
    stranded = {**library_drop.load(got['id']), 'status': 'reading'}       # saved mid-read, then the app restarted
    library_drop.save(stranded)
    assert got['id'] not in library_drop._THREADS
    assert client.get('/api/library/costbook').status_code == 200           # the items list never waits for a drop
    assert client.get('/api/library/drops?open=1').json()['drops'] == []      # not offered as an open review
    again = client.get(f'/api/library/drop/{got["id"]}').json()
    assert again['status'] == 'failed' and again['error'] == library_drop.STRANDED
    r = client.post(f'/api/library/drop/{got["id"]}/cancel')
    assert r.status_code == 200 and r.json()['status'] == 'cancelled'
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 409   # nothing saved after a cancel


def test_a_drop_being_read_is_not_mistaken_for_a_stranded_one(client, hosted, monkeypatch):
    import threading
    gate = threading.Event()
    real = library_drop._read_job
    monkeypatch.setattr(library_drop, '_read_job', lambda drop_id: (gate.wait(10), real(drop_id)))
    r = client.post('/api/library/drop', json={'intake_ids': [_upload(client, 'door_window_price_book.csv', _book())]})
    assert r.status_code == 200, r.text
    drop_id = r.json()['id']
    assert client.get(f'/api/library/drop/{drop_id}').json()['status'] == 'reading'   # its reader is running
    assert [d['id'] for d in client.get('/api/library/drops?open=1').json()['drops']] == [drop_id]
    gate.set()
    deadline = time.monotonic() + 60
    while client.get(f'/api/library/drop/{drop_id}').json()['status'] == 'reading' and time.monotonic() < deadline:
        time.sleep(0.05)
    assert client.get(f'/api/library/drop/{drop_id}').json()['status'] == 'ready'


def test_a_csv_read_by_the_hosted_reader_has_no_no_prices_note(hosted):
    # 2026-12-15: "No prices were found in this file. 3 priced lines read by Kentucky AI from this workbook."
    out = library_drop.read_file(_book(), 'door_window_price_book.csv')
    assert len(out['rows']) == 3
    assert not [n for n in out['notes'] if n.startswith(('No prices', 'No text or prices'))], out['notes']
    assert '3 priced lines read by Kentucky AI from this file.' in out['notes']        # a CSV is a file, not a workbook


def test_a_csv_the_reader_cannot_reach_says_file(monkeypatch):
    def down(sheets, filename):
        raise library_docparse.Unreachable('Kentucky AI could not be reached')
    monkeypatch.setattr(library_docparse, 'SHEETS_EXTRACT', down)
    out = library_drop.read_file(_book(), 'door_window_price_book.csv')
    assert 'Kentucky AI could not be reached: this file was read on this computer only.' in out['notes']


def test_a_price_book_read_by_the_hosted_reader_is_labelled_by_its_name_not_as_a_quote(hosted):
    """Retest 2: a price book's rows read by the hosted reader said "Door window price book quote"."""
    out = library_drop.read_file(_book(), 'door_window_price_book.csv')
    labels = {r['source']['label'] for r in out['rows']}
    assert labels == {'Door window price book'}, labels
    assert {r['source']['kind'] for r in out['rows']} == {'list'}


def _xlsx(rows):
    import io
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Prices'
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize('layout', ['column', 'title'])
def test_an_xlsx_note_and_valid_through_date_reach_the_item(client, layout):
    """Retest 7: an XLSX's "Special order" note and its "valid through 2027-03-31" were dropped on import. Both are the
    price file's own words: the note is kept on the item, the date on the item's price source."""
    head = ['Item', 'Description', 'UOM', 'Price', 'Notes'] + (['Valid through'] if layout == 'column' else [])
    rows = [['Example Supply price list'] + ([] if layout == 'column' else ['Prices valid through 2027-03-31']), [], head,
            ['DR-WD-3070', 'Wood door 3070 flush birch', 'EA', 318.0, 'Special order'] + (['2027-03-31'] if layout == 'column' else []),
            ['DR-HM-3070', 'Hollow metal door 3070 18ga', 'EA', 412.0, ''] + (['2027-03-31'] if layout == 'column' else []),
            ['HW-HG-45', 'Hinge 4.5 x 4.5 steel', 'EA', 14.5, ''] + (['2027-03-31'] if layout == 'column' else [])]
    got = _dropped(client, 'example_supply_prices.xlsx', _xlsx(rows))
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    items = {i['name']: i for i in costbook.load()['items'].values()}
    wood = items['Wood door 3070 flush birch']
    assert wood.get('notes') == 'Special order'
    assert wood['source'].get('valid_until') == '2027-03-31'
    assert items['Hinge 4.5 x 4.5 steel']['source'].get('valid_until') == '2027-03-31'
    assert 'notes' not in items['Hinge 4.5 x 4.5 steel']
