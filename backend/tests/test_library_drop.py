"""The Library drop box: every price file sorted, read, reviewed on one page and written as one batch.

Every file is fictional (tests/fixtures/library_import, README.md there). A wrong price is worse than a missing one, so
most tests here pin what is NOT imported unseen.
"""
import io
import json
import random
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import costbook
import labor_sentence
import library_docs as docs
import library_drop
import library_match as match
import library_sort as sort
import library_units as units
import main

FIX = Path(__file__).parent / 'fixtures' / 'library_import'


@pytest.fixture
def client(monkeypatch):
    import deps
    monkeypatch.setattr(deps, '_reload_roster', lambda **kwargs: None)
    return TestClient(main.app)


def _upload(client, name, data):
    uid = uuid.uuid4().hex
    r = client.post('/api/library/intake/chunks', data={'upload_id': uid, 'offset': '0', 'total': str(len(data)),
                                                        'filename': name}, files={'chunk': (name, data)})
    assert r.status_code == 200, r.text
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if client.get(f'/api/library/intake/{uid}').json()['status'] in ('ready', 'failed'):
            return uid
        time.sleep(0.05)
    raise AssertionError('upload did not settle')


def _drop(client, names, extra=()):
    ids = [_upload(client, n, (FIX / n).read_bytes()) for n in names] + [_upload(client, n, d) for n, d in extra]
    r = client.post('/api/library/drop', json={'intake_ids': ids})
    assert r.status_code == 200, r.text
    drop_id = r.json()['id']
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        got = client.get(f'/api/library/drop/{drop_id}').json()
        if got['status'] != 'reading':
            assert got['status'] == 'ready', got
            return got
        time.sleep(0.1)
    raise AssertionError('drop did not finish')


# ── units ─────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('text,unit,divisor', [
    ('SF', 'sf', 1), ('S.F.', 'sf', 1), ('sq ft', 'sf', 1), ('SQ. FT.', 'sf', 1), ('LF', 'lf', 1), ('L.F.', 'lf', 1),
    ('lin ft', 'lf', 1), ('EA', 'ea', 1), ('ea.', 'ea', 1), ('EACH', 'ea', 1), ('C', 'ea', 100), ('/C', 'ea', 100),
    ('per M', 'ea', 1000), ('MLF', 'lf', 1000), ('CLF', 'lf', 100), ('CWT', 'lb', 100), ('MSF', 'msf', 1),
    ('MBF', 'mbf', 1), ('SHT', 'sheet', 1), ('BX', 'box', 1), ('RL', 'roll', 1), ('GAL', 'gal', 1), ('LS', 'ls', 1),
    ('C.Y.', 'cy', 1), ('SY', 'sy', 1), ('S.Y.', 'sy', 1), ('TON', 'ton', 1), ('PR', 'pair', 1)])
def test_supplier_units(text, unit, divisor):
    assert units.read_unit(text) == (unit, divisor)


def test_per_hundred_wire_is_per_foot_and_a_box_stays_each():
    assert units.per_one(42, 'C', '12 AWG THHN copper')[:2] == (0.42, 'lf')
    assert units.per_one(31, 'C', 'EMT 1/2 set screw connector')[:2] == (0.31, 'ea')
    assert units.per_one(395, 'M', 'Drywall screws 1-1/4')[:2] == (0.395, 'ea')


def test_conversions_are_exact_or_refused():
    assert units.convert_price(14.40, 'sheet', 'sf', '5/8 Type X GWB 4x12') == pytest.approx(0.30)
    assert units.convert_price(27, 'sy', 'sf') == pytest.approx(3.0)
    assert units.convert_price(250, 'sq', 'sf') == pytest.approx(2.5)
    assert units.convert_price(10, 'box', 'sf') is None          # no coverage: never assumed
    assert units.convert_price(10, 'day', 'hr') is None          # no day-to-hour assumption
    assert units.convert_price(10, 'sheet', 'sf', 'drywall') is None   # no sheet size named


# ── matching ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_names_match_through_abbreviations():
    assert match.score('5/8" TYPE X GWB 4x12', 'Gypsum board 5/8″ Type X')[0] >= 0.93
    assert match.score('3-5/8" 20ga MTL STUD', 'Metal stud 3 5/8 20 ga')[0] >= 0.93
    assert match.score('1/2 EMT', 'EMT conduit 1/2"')[0] >= 0.93


@pytest.mark.parametrize('a,b', [('5/8 Type X GWB', '1/2" gypsum board'), ('3-5/8 20ga stud', '3-5/8 25ga metal stud'),
                                 ('#4 rebar', 'Rebar #5'), ('R-13 batt', 'R-19 batt'), ('4000 psi concrete', '3000 psi concrete')])
def test_different_sizes_never_match(a, b):
    assert match.score(a, b)[0] == 0.0


# ── sorting ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_tables_are_sorted_by_their_headers():
    assert sort.sort_table(['Product/Service Name', 'SKU', 'Type', 'Sales Price / Rate', 'Purchase Cost'])[0] == 'qb_items'
    assert sort.sort_table(['Subject', 'Page Label', 'Measurement', 'Length', 'Area', 'Count'])[0] == 'takeoff'
    assert sort.sort_table(['Subject', 'Page Label', 'Measurement', 'Length', 'Unit Price'])[0] == 'prices'
    assert sort.sort_table(['Classification', 'Base wage', 'Burden %', 'Fringe'])[0] == 'labor'
    assert sort.sort_table(['Name', 'Cost Code', 'Cost Type', 'Unit', 'Unit Cost'])[0] == 'catalog'
    assert sort.sort_table(['Date', 'Transaction Type', 'Num', 'Memo/Description', 'Rate', 'Amount'])[0] == 'qb_purchases'


@pytest.mark.parametrize('text,trade', [('5/8 Type X GWB 4x12', 'drywall'), ('THHN #12 solid black', 'electrical'),
                                        ('Rooftop unit 5 ton', 'mechanical'), ('Curb & gutter', 'sitework'),
                                        ('LVT 20mil plank', 'flooring'), ('Lever lockset grade 2', 'doors'),
                                        ('PEX-A tubing 1/2"', 'plumbing'), ('8" CMU', 'masonry'),
                                        ('Paint HM door and frame', 'paint'), ('Welded wire fabric 6x6', 'concrete')])
def test_trades(text, trade):
    assert sort.trade_for(text) == trade


# ── documents ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_quote_header_and_math_check():
    head = docs.header(['Northfork Lumber', 'QUOTE #Q-48213', 'Quote date: 11/09/2026', 'Valid through: 12/09/2026'])
    assert head == {'vendor': 'Northfork Lumber', 'ref': 'Q-48213', 'date': '2026-11-09', 'valid_until': '2026-12-09',
                    'valid_days': None}
    rows = docs.table_items(['Item #', 'Description', 'Qty', 'UOM', 'Unit Price', 'Ext'], [
        (2, ['W-12', '12 AWG THHN wire', '5,000', 'M', '$148.00', '$740.00']),     # per thousand, total agrees
        (3, ['S-1', 'Strut channel 10 ft', '20', 'EA', '$18.00', '$360.00']),
        (4, ['B-2', 'Box 4 sq', '10', 'EA', '$1.45', '$145.00']),                 # total disagrees: a look
        (5, ['', 'Sales tax 6%', '', '', '', '$80.00'])])
    assert [(r['name'], r['unit'], r['unit_cost'], r.get('math')) for r in rows] == [
        ('12 AWG THHN wire', 'lf', 0.148, 'ok'), ('Strut channel 10 ft', 'ea', 18.0, 'ok'),
        ('Box 4 sq', 'ea', 1.45, 'mismatch')]


def test_a_price_per_hundred_with_no_unit_written_is_found_by_the_total():
    rows = docs.table_items(['Description', 'Qty', 'Price', 'Amount'], [(2, ['EMT conduit 1/2', '1000', '78.50', '785.00'])])
    assert rows[0]['unit_cost'] == 0.785 and rows[0]['math'] == 'fixed'


@pytest.mark.parametrize('text,value', [('$1,234.56', 1234.56), ('(1,234.56)', -1234.56), ('1234.5600', 1234.56),
                                        ('-$5.00', -5.0), ('142.00/C', 142.0), ('N/C', None), ('TBD', None), ('', None)])
def test_money(text, value):
    assert docs.money(text) == value


@pytest.mark.parametrize('text,iso', [('11/09/2026', '2026-11-09'), ('Nov 9, 2026', '2026-11-09'),
                                      ('December 3, 2026', '2026-12-03'), ('3 Dec 2026', '2026-12-03'),
                                      ('2026-01-31', '2026-01-31'), ('13/45/2026', ''), ('no date', '')])
def test_dates(text, iso):
    assert docs.parse_date(text) == iso


def test_markups_and_sections():
    lines = ['Overhead 10%', 'Profit .......... 8%', 'Bond 1.5%', 'Sales tax 7% on material', 'Contingency not included',
             'Exclusions', '• Painting and wall coverings', '• Permits and fees', 'Terms', 'This proposal is valid for 30 days.']
    marks = {m['key']: m['value'] for m in docs.markups(lines)}
    assert marks == {'overhead': 10.0, 'profit': 8.0, 'bond': 1.5, 'tax': 7.0}
    found = docs.sections(lines)
    assert found['exclusions'] == ['Painting and wall coverings', 'Permits and fees']
    assert docs.markups(['Our pricing carries 15% overhead and profit.'])[0]['key'] == 'overhead_profit'


# ── labor in a sentence ───────────────────────────────────────────────────────────────────────────────────────────
def test_labor_sentence_shows_its_math():
    r = labor_sentence.read('My crew hangs 1,200 SF of board a day, 3 guys, $85 an hour loaded')
    assert r['ok'] and r['per_unit'] == 1.7 and r['unit'] == 'sf' and r['hours_per_unit'] == 0.02
    assert r['math'][0] == '3 people x 8 hours x $85.00 = $2,040.00 a day'
    r = labor_sentence.read('each guy hangs 400 sf a day, crew of 4, $70/hr')
    assert r['per_unit'] == 1.4
    r = labor_sentence.read('two tapers do 900 sf a day at $62/hr plus 30% burden, 10 hour days')
    assert r['per_unit'] == pytest.approx(1.7911, abs=1e-4)


def test_labor_sentence_names_what_is_missing_and_never_guesses():
    r = labor_sentence.read('crew of 3 lays 2000 sf of carpet tile per day')
    assert not r['ok'] and r['per_unit'] is None and r['missing'] == ['the hourly rate (for example "$85 an hour loaded")']


# ── a whole drop over HTTP ────────────────────────────────────────────────────────────────────────────────────────
ALL = ['drywall_framing_prices.xlsx', 'multi_trade_master.xlsx', 'plumbing_hvac.csv', 'past_bid_interiors_A.pdf',
       'past_bid_mechanical_B.docx', 'supplier_quote_lumber.pdf', 'invoice_electrical_supply.pdf', 'quickbooks_items.csv',
       'bluebeam_quantities_only.csv', 'labor_rates.xlsx']


def test_drop_reads_sorts_and_accepts_as_one_batch(client):
    got = _drop(client, ALL)
    kinds = {f['name']: f['kind'] for f in got['files']}
    assert kinds == {'drywall_framing_prices.xlsx': 'prices', 'multi_trade_master.xlsx': 'prices', 'plumbing_hvac.csv': 'prices',
                     'past_bid_interiors_A.pdf': 'bid', 'past_bid_mechanical_B.docx': 'bid',
                     'supplier_quote_lumber.pdf': 'quote', 'invoice_electrical_supply.pdf': 'invoice',
                     'quickbooks_items.csv': 'qb_items', 'bluebeam_quantities_only.csv': 'takeoff', 'labor_rates.xlsx': 'labor'}
    assert costbook.load()['items'] == {}                      # nothing written before Accept
    t = got['totals']
    # 2026-12-10: 180, as "Duplex Receptacle 20A" / "Receptacle 20A duplex SG" and the two "HM frame 3070" lines (same
    # item, same price, one file without a unit) are one item each now
    assert t['items'] >= 180 and t['trades'] >= 8 and t['labor'] >= 13
    names = [r['name'] for r in got['rows'] if r.get('state') != 'skip']
    assert sum(1 for n in names if 'receptacle 20a' in n.lower() and 'duplex' in n.lower()) == 1
    marks = {m['key']: m['value'] for m in got['learned']['markups']}
    assert marks['overhead'] == 10.0 and marks['profit'] == 8.0
    quote_rows = [r for r in got['rows'] if r['file'] == 5]
    assert all(r['source']['kind'] == 'quote' and r['source']['as_of'] == '2026-11-09' for r in quote_rows)
    held = [r for r in got['rows'] if r['look'] and r['state'] != 'skip']
    r = client.post(f'/api/library/drop/{got["id"]}/accept')
    assert r.status_code == 200, r.text
    res = r.json()
    assert res['held'] == len(held) and res['added'] + res['updated'] == t['items'] - len(held)
    book = costbook.load()
    names = {i['name']: i for i in book['items'].values()}
    hanger = names['LUS28 joist hanger']
    assert hanger['unit_cost'] == 1.42 and hanger['source']['label'].startswith('Northfork Lumber')   # "142.00/C"
    assert hanger['trade'] == 'carpentry'
    assert names['MC cable 12/2 solid']['unit'] == 'lf' and names['MC cable 12/2 solid']['unit_cost'] == 1.89
    for r in held:                                               # nothing that needed a look came in unseen
        assert not any(i['name'] == r['name'] and i.get('unit_cost') == r.get('unit_cost') and
                       (i.get('source') or {}).get('doc') == (r.get('source') or {}).get('doc') for i in book['items'].values())
    import settings
    assert settings.get_settings()['default_overhead_pct'] == 10.0     # the company had none: the bid's became its own
    # undo restores the Library and the settings
    r = client.post(f'/api/library/drop/{got["id"]}/undo')
    assert r.status_code == 200, r.text
    assert costbook.load()['items'] == {} and settings.get_settings()['default_overhead_pct'] == 0.0


def test_the_same_file_twice_is_read_once_and_a_second_drop_changes_nothing(client):
    data = (FIX / 'plumbing_hvac.csv').read_bytes()
    got = _drop(client, [], extra=[('plumbing_hvac.csv', data), ('copy of plumbing.csv', data)])
    assert got['files'][1]['kind'] == 'duplicate'
    client.post(f'/api/library/drop/{got["id"]}/accept')
    before = costbook.load()['items']
    again = _drop(client, ['plumbing_hvac.csv'])
    assert all(r['state'] == 'same' for r in again['rows'] if not r['look'])
    client.post(f'/api/library/drop/{again["id"]}/accept')
    assert {k: v.get('unit_cost') for k, v in costbook.load()['items'].items()} == {k: v.get('unit_cost') for k, v in before.items()}


def test_a_close_match_is_asked_never_merged_unseen(client):
    costbook.put('items', 'aaaaaaaaaaaa', {'name': 'PEX tubing 1/2 inch coil', 'unit': 'lf', 'unit_cost': 0.30}, by='t')
    got = _drop(client, ['plumbing_hvac.csv'])
    asked = [r for r in got['rows'] if any(l['why'] == 'match' for l in r['look'])]
    assert asked and asked[0]['match']['item_id'] == 'aaaaaaaaaaaa'
    key = asked[0]['key']
    r = client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': key, 'action': 'use'}]})
    assert r.status_code == 200
    client.post(f'/api/library/drop/{got["id"]}/accept')
    item = costbook.load()['items']['aaaaaaaaaaaa']
    assert item['name'] == 'PEX tubing 1/2 inch coil' and item['unit_cost'] == asked[0]['unit_cost']
    assert asked[0]['name'] in item['aliases']                 # the next file matches it exactly


def test_bid_prices_that_carry_markup_ask_before_import(client):
    got = _drop(client, ['past_bid_mechanical_B.docx'])
    vav = next(r for r in got['rows'] if r['name'].startswith('VAV box'))
    assert vav['look'][0]['why'] == 'sell_price' and vav['unit_cost'] == 1850.0
    r = client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': vav['key'], 'action': 'cost'}]})
    vav = next(x for x in r.json()['rows'] if x['key'] == vav['key'])
    assert vav['unit_cost'] == pytest.approx(1850 / 1.15, abs=0.01)


def test_quantities_only_export_is_explained_not_imported(client):
    got = _drop(client, ['bluebeam_quantities_only.csv'])
    assert got['totals']['items'] == 0 and 'quantities' in got['files'][0]['note'].lower()


def test_a_colleagues_price_pack_round_trips_with_sources(client):
    got = _drop(client, ['supplier_quote_lumber.pdf'])
    client.post(f'/api/library/drop/{got["id"]}/accept')
    pack = client.get('/api/library/price-pack')
    assert pack.status_code == 200 and pack.json()['format'] == library_drop.PACK_FORMAT
    data = pack.content
    for item_id in list(costbook.load()['items']):
        costbook.delete('items', item_id, by='t')
    got = _drop(client, [], extra=[('Company-prices.otprices', data)])
    assert got['files'][0]['kind'] == 'pack'
    assert {r['source']['label'] for r in got['rows']} == {'Northfork Lumber & Building Supply quote Q-48213'}


def test_ai_reads_only_on_request_and_signed_out_gets_the_sign_in_prompt(client, monkeypatch):
    import kentucky_ai
    import library_ai
    text = b'Hi Pat - per our call, 5/8 type X board is $16.40 a sheet and 20ga 3-5/8 studs are $5.05 each. Thanks, Rob'
    got = _drop(client, [], extra=[('email from supplier.txt', text)])
    assert got['ai']['files_needing'] == 1 and got['totals']['items'] == 0

    def locked(feature):
        raise kentucky_ai.PaidFeatureLocked(feature, 'Sign in to Kentucky AI to read this with AI.', signed_in=False)
    monkeypatch.setattr(kentucky_ai, 'require', locked)
    r = client.post(f'/api/library/drop/{got["id"]}/read-with-ai', json={})
    assert r.status_code == 402 and r.json()['detail']['code'] == 'paid_feature_locked'

    calls = []
    monkeypatch.setattr(kentucky_ai, 'require', lambda feature: None)
    def fake_call(text, user):
        calls.append(text)
        return ({'kind': 'quote', 'vendor': 'Ridgeline', 'items': [
            {'name': '5/8 Type X gypsum board 4x12', 'unit': 'SHT', 'unit_price': 16.40},
            {'name': '3-5/8 20ga metal stud', 'unit': 'EA', 'unit_price': 5.05}]}, {'input': 900, 'output': 120})
    monkeypatch.setattr(library_ai, '_call', fake_call)
    r = client.post(f'/api/library/drop/{got["id"]}/read-with-ai', json={})
    assert r.status_code == 200, r.text
    after = r.json()
    assert len(calls) == 1 and after['totals']['items'] == 2 and after['ai']['calls'] == 1
    assert all(any(l['why'] == 'ai_read' for l in row['look']) for row in after['rows'])   # a model's read is checked
    again = _drop(client, [], extra=[('email from supplier.txt', text)])
    client.post(f'/api/library/drop/{again["id"]}/read-with-ai', json={})
    assert len(calls) == 1                                       # cached: the same text never pays twice


def test_labor_sentence_and_remember_price_endpoints(client):
    r = client.post('/api/library/labor-sentence', json={'text': 'We set 12 doors a day with a 2-man crew at $78 an hour'})
    assert r.json()['per_unit'] == 104.0
    r = client.post('/api/library/remember-price', json={'name': 'Door install', 'unit': 'EA', 'unit_cost': 104,
                                                         'category': 'labor', 'crew': True, 'label': 'Crew math'})
    assert r.status_code == 200
    item = r.json()['item']
    assert item['source']['kind'] == 'crew' and item['unit_cost'] == 104
    r = client.get('/api/library/similar', params={'name': 'door installation', 'unit': 'ea', 'category': 'labor'})
    assert r.json()['items'][0]['name'] == 'Door install'


def test_remember_price_converts_to_the_library_unit(client):
    costbook.put('items', 'bbbbbbbbbbbb', {'name': 'Carpet broadloom 26oz', 'unit': 'sy', 'unit_cost': 24.0}, by='t')
    r = client.post('/api/library/remember-price', json={'name': 'Carpet broadloom 26oz', 'unit': 'SF', 'unit_cost': 3.0,
                                                         'category': 'material'})
    assert r.json()['item']['unit'] == 'sy' and r.json()['item']['unit_cost'] == 27.0
    r = client.post('/api/library/remember-price', json={'name': 'Carpet broadloom 26oz', 'unit': 'EA', 'unit_cost': 3.0})
    assert r.status_code == 409


def test_a_price_typed_on_an_unnamed_part_saves_the_part_not_the_note(client):
    for price in (4.25, 5.0):
        r = client.post('/api/library/remember-price', json={'name': 'Adhesive — not named in reviewed condition evidence',
                                                             'unit': 'GAL', 'unit_cost': price, 'category': 'material'})
        assert r.json()['item']['name'] == 'Adhesive'
    assert [i['unit_cost'] for i in costbook.load()['items'].values() if i['name'].startswith('Adhesive')] == [5.0]


def test_price_age():
    from datetime import date
    item = {'unit_cost': 1, 'source': {'kind': 'quote', 'label': 'Ridgeline quote', 'as_of': '2026-01-05',
                                       'valid_until': '2026-02-04'}}
    age = library_drop.price_age(item, today=date(2026, 3, 1))
    assert age['old'] and age['label'].startswith('Ridgeline quote, Jan 5')
    assert not library_drop.price_age({'unit_cost': 1, 'source': {'kind': 'list', 'as_of': '2026-02-20'}},
                                      today=date(2026, 3, 1))['old']


# ── never crash ───────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('name', ['x.xlsx', 'x.xls', 'x.csv', 'x.pdf', 'x.docx', 'x.otprices', 'x.txt', 'x.png'])
def test_garbage_bytes_are_refused_plainly(name):
    import company_library as lib
    rnd = random.Random(name)
    for size in (0, 1, 17, 4096):
        data = bytes(rnd.getrandbits(8) for _ in range(size))
        try:
            out = library_drop.read_file(data, name)
            assert out['rows'] == [] or all(r.get('name') for r in out['rows'])
        except lib.LibraryError as exc:
            assert exc.message and 'Traceback' not in exc.message


@pytest.mark.parametrize('name', ['drywall_framing_prices.xlsx', 'supplier_quote_lumber.pdf', 'past_bid_mechanical_B.docx',
                                  'plumbing_hvac.csv'])
def test_mutated_real_files_never_crash(name):
    import company_library as lib
    data = bytearray((FIX / name).read_bytes())
    rnd = random.Random(name)
    for _ in range(12):
        mutated = bytearray(data)
        for _ in range(rnd.randint(1, 40)):
            mutated[rnd.randrange(len(mutated))] = rnd.getrandbits(8)
        if rnd.random() < 0.3:
            mutated = mutated[:rnd.randrange(1, len(mutated))]
        try:
            library_drop.read_file(bytes(mutated), name)
        except lib.LibraryError:
            pass


def test_rows_held_for_a_look_come_in_with_a_second_accept(client):
    got = _drop(client, ['past_bid_mechanical_B.docx'])
    first = client.post(f'/api/library/drop/{got["id"]}/accept').json()
    assert first['held'] == 5 and first['added'] == 0
    keys = [r['key'] for r in got['rows'] if any(l['why'] == 'sell_price' for l in r['look'])]
    client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': k, 'action': 'cost'} for k in keys]})
    second = client.post(f'/api/library/drop/{got["id"]}/accept').json()
    assert second['added'] == 5 and second['held'] == 0
    vav = next(i for i in costbook.load()['items'].values() if i['name'].startswith('VAV box'))
    assert vav['unit_cost'] == pytest.approx(1608.6957, abs=1e-3)
    client.post(f'/api/library/drop/{got["id"]}/undo')
    assert costbook.load()['items'] == {}


def test_unchecked_wording_is_not_saved(client):
    import settings
    got = _drop(client, ['past_bid_interiors_A.pdf'])
    client.post(f'/api/library/drop/{got["id"]}/learned', json={'use': {'wording': True},
                                                                'drop_wording': ['Overtime or night work']})
    client.post(f'/api/library/drop/{got["id"]}/accept')
    saved = settings.get_settings()['standard_exclusions']
    assert 'Permits, fees and special inspections' in saved and 'Overtime or night work' not in saved


# ── assemblies and conditions from the company's own prices ──────────────────────────────────────────────────────
def _library_from(client, names):
    got = _drop(client, names)
    keys = [r['key'] for r in got['rows'] if r['look']]
    if keys:
        client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': k, 'action': 'keep'} for k in keys]})
    client.post(f'/api/library/drop/{got["id"]}/accept')
    return got


def test_partitions_are_built_from_the_companys_own_studs_board_and_labor(client):
    got = _library_from(client, ['drywall_framing_prices.xlsx', 'planswift_export.xlsx'])
    r = client.get('/api/library/build', params={'drop_id': got['id']})
    assert r.status_code == 200, r.text
    props = r.json()['assemblies']
    part = next(p for p in props if p['recipe'] == 'partition' and p['name'].startswith('Partition: 3-5/8" 20ga MTL STUD 10'))
    roles = {c['key'] for c in part['components'] if c['bound']}
    assert {'stud', 'stud_labor', 'track', 'board', 'board_labor', 'finish'} <= roles
    board = next(c for c in part['components'] if c['key'] == 'board')
    assert '5/8' in board['item'] and 'TYPE X' in board['item'].upper()
    assert board['qty_per'] == pytest.approx(2 * 10 * 1.08 / 32, rel=1e-3)  # 2 sides x 10 ft, 4x8 sheet, 8 % cuts, per LF
    assert board['waste'] == 0                                             # the company's 10 % is not added on top
    assert part['params']['spacing']['value'] == 16 and not part['params']['spacing']['read']   # assumed, and said so
    assert part['cost_per_unit'] > 0
    bid = next(p for p in props if p.get('from_bid') and p['name'].startswith('Partition Type A'))
    assert bid['params']['spacing']['read'] and bid['from_bid']['unit_cost'] == 21.4
    assert all('1/2' not in (c.get('item') or '') for c in bid['components'] if c['key'] == 'board')   # the bid's 5/8


def test_a_component_with_no_matching_item_is_missing_never_priced(client):
    _library_from(client, ['multi_trade_master.xlsx'])
    props = client.get('/api/library/build').json()['assemblies']
    door = next(p for p in props if p['recipe'] == 'door')
    ids = [c['item_id'] for c in door['components'] if c['bound']]
    assert len(ids) == len(set(ids))                               # one item never fills two parts
    for p in props:
        for c in p['components']:
            assert c['bound'] or ('item_id' not in c and c.get('cost_per') is None)


def test_saving_assemblies_makes_priced_conditions(client):
    import company_library as lib
    import condition_library
    got = _library_from(client, ['drywall_framing_prices.xlsx', 'concrete_masonry_sitework.csv'])
    props = client.get('/api/library/build').json()['assemblies']
    picks = [next(p for p in props if p['recipe'] == rid and p['complete']) for rid in ('partition', 'slab', 'cmu')]
    item = next(i for i in costbook.load()['items'].values() if i['name'].startswith('Ready-mix'))
    r = client.post('/api/library/build', json={'picks': [{'assembly_id': p['id']} for p in picks] + [{'item_id': item['id']}]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert not out['errors'], out['errors']
    assert len(out['saved']) == 3 and out['conditions']['created'] == 4
    saved = {t['name']: t for t in lib.list_templates('assembly') if not t.get('builtin')}
    part = next(t for n, t in saved.items() if n.startswith('Partition'))
    assert part['measure_kind'] == 'linear' and part['params']['height_ft'] == 10.0
    assert all(c['cost_item_ref'] in costbook.load()['items'] for c in part['components'])
    conds = condition_library._load()
    assert sum(c['pricing']['kind'] == 'assembly' for c in conds) == 3


def test_saving_the_same_assemblies_twice_updates_them(client):
    import company_library as lib
    _library_from(client, ['drywall_framing_prices.xlsx'])
    props = client.get('/api/library/build').json()['assemblies']
    picks = [{'assembly_id': p['id']} for p in props if p['complete']][:2]
    client.post('/api/library/build', json={'picks': picks})
    before = len([t for t in lib.list_templates('assembly') if not t.get('builtin')])
    props = client.get('/api/library/build').json()['assemblies']
    client.post('/api/library/build', json={'picks': [{'assembly_id': p['id']} for p in props if p['complete']][:2]})
    assert len([t for t in lib.list_templates('assembly') if not t.get('builtin')]) == before


def test_one_product_written_two_ways_in_two_files_is_one_item(client):
    inv = (FIX / 'invoice_electrical_supply.pdf').read_bytes()
    sheet = 'Item,Description,UOM,Price\nE1,EMT conduit 1/2" 10\' stick,C,70.00\n'.encode()
    got = _drop(client, [], extra=[('invoice.pdf', inv), ('old list.csv', sheet)])
    emt = [r for r in got['rows'] if 'EMT' in r['name'].upper() and '10' in r['name'] and 'CONN' not in r['name'].upper()]
    assert len(emt) == 1 and emt[0]['unit_cost'] == 0.785 and emt[0]['dupes']     # the dated invoice wins over the undated list


def test_every_recipe_part_runs_with_its_own_parameters():
    """Each recipe part works out its quantity from the recipe's own parameters, for any unit and name."""
    import re as _re
    import assembly_recipes as R
    for recipe in R.RECIPES:
        params = {k: float(v['default']) for k, v in recipe['params'].items()}
        for part in recipe['components']:
            for unit in ('ea', 'lf', 'sf', 'sy', 'cy', 'ton', 'gal', 'roll', 'box', 'bag', 'pail', 'tube', 'pallet', 'lb', ''):
                for name in ('plain item', '2x4x16 stud 10 gal 50 lb 28 oz', '#4 rebar 20 ft', "0'x0' roll 0 SF 0 gal 0 ft",
                             "#4 rebar 0' stick", '2x6x0 lumber 0x0'):
                    part['cover'](params, unit, name)
            for key in _re.findall(r'\{(\w+)\}', part.get('rule', '')):
                assert key in params, (recipe['id'], part['key'], key)


def test_a_subs_system_price_becomes_a_one_part_assembly(tmp_path, monkeypatch):
    """A GC's sub quote line "Partition Type A ... $92/LF" is offered as an assembly of one part, and a material line of
    the same name in an estimate merges with it."""
    import library_assemblies as A
    import library_drop as d
    rows = [
        {'name': 'Partition Type A', 'unit': 'lf', 'unit_cost': 92.0, 'category': 'subcontract', 'file': 0,
         'source': {'kind': 'bid', 'label': 'Drywall sub quote'}},
        {'name': 'Partition Type A', 'unit': 'lf', 'unit_cost': 92.0, 'category': 'material', 'file': 1,
         'source': {'kind': 'list', 'label': 'Estimate'}},
    ]
    assert d._key(rows[0]) == d._key(rows[1])
    by_norm = {A.match.normalize('Partition Type A'): {'id': 'i1', 'name': 'Partition Type A', 'unit': 'lf', 'unit_cost': 92.0,
                                                      'category': 'subcontract', 'trade': 'drywall'}}
    prop = A._sub_price_proposal(rows[0], by_norm)
    assert prop and prop['recipe'] == 'sub_price' and prop['measure'] == 'linear'
    assert prop['components'][0]['qty_per'] == 1.0 and prop['cost_per_unit'] == 92.0
    sy = A._sub_price_proposal({**rows[0], 'name': 'Asphalt paving 2 inch over base', 'unit': 'sy', 'unit_cost': 27.0},
                               {A.match.normalize('Asphalt paving 2 inch over base'): {'id': 'i2', 'name': 'Asphalt paving 2 inch over base',
                                                                                       'unit': 'sy', 'unit_cost': 27.0}})
    assert sy['unit'] == 'sf' and abs(sy['cost_per_unit'] - 3.0) < 1e-9
    assert A._sub_price_proposal({**rows[0], 'name': 'Drywall screws'}, by_norm) is None


def test_a_line_with_no_unit_takes_its_twins_unit_or_is_asked():
    """QuickBooks keeps no unit: "Rebar #4" at $0.87 takes LB from a quote's "Rebar #4 ... lb $0.88"; ready-mix with no
    twin is asked about instead of coming in as each; a product sold each stays each."""
    import library_drop as d
    rows = [
        {'name': 'Rebar #4 Stock Lengths', 'unit': '', 'unit_cost': 0.87, 'file': 0, 'category': 'material'},
        {'name': 'Rebar #4 stock lengths', 'unit': 'lb', 'unit_cost': 0.88, 'file': 1, 'category': 'material'},
        {'name': 'Ready-Mix Concrete 4000 Psi', 'unit': '', 'unit_cost': 179.26, 'file': 0, 'category': 'material'},
        {'name': 'Wall stop', 'unit': '', 'unit_cost': 9.5, 'file': 0, 'category': 'material'},
        {'name': 'Thinset mortar 50 lb bag', 'unit': '', 'unit_cost': 20.0, 'file': 0, 'category': 'material'},
        {'name': 'Black steel pipe 1 inch', 'unit': '', 'unit_cost': 45.0, 'file': 0, 'category': 'material'},
        {'name': 'Black steel pipe 1 inch', 'unit': 'lf', 'unit_cost': 4.4, 'file': 1, 'category': 'material'},
    ]
    d._units_from_twins(rows)
    assert rows[0]['unit'] == 'lb'
    assert 'missing_unit' in rows[2].get('look_types', [])
    assert not rows[3]['unit'] and 'missing_unit' not in rows[3].get('look_types', [])
    assert 'missing_unit' not in rows[4].get('look_types', [])
    assert not rows[5]['unit'] and 'missing_unit' in rows[5].get('look_types', [])   # ten times the LF price: not that twin


def test_money_never_eats_a_digit_and_units_beside_prices_are_read():
    import library_docs as docs
    assert docs.money('EA 1,480.00') == 1480.0
    assert docs.money('SHT 14.85') == 14.85
    assert docs.money('1 480.00') == 1480.0
    assert docs.money('1,23') is None
    rows = docs.table_items(['Description', 'Unit', 'Price'], [(4, ['5/8" Type X gypsum board 4x8', '', 'SHT 14.85']),
                                                              (5, ['Fan coil unit 2 ton', '', 'EA 1,480.00']),
                                                              (6, ['FICTIONAL SUPPLY CO PRICE LIST - page', '', '2'])])
    assert [(r['name'], r['unit'], r['unit_cost']) for r in rows] == [('5/8" Type X gypsum board 4x8', 'sheet', 14.85),
                                                                      ('Fan coil unit 2 ton', 'ea', 1480.0)]


def test_a_quantity_counted_in_hundreds_keeps_the_price_per_one():
    import library_docs as docs
    rows = docs.table_items(['Description', 'Qty', 'UOM', 'Price', 'Ext'],
                            [(3, ['3/4" EMT Conduit 10ft', '12', 'C', '285.00/C', '3,420.00'])])
    assert rows[0]['unit'] == 'lf' and rows[0]['unit_cost'] == 2.85 and rows[0]['math'] == 'ok'


def test_quickbooks_desktop_iif_and_a_parts_priced_cost_database(tmp_path):
    import library_drop as d
    iif = ('!INVITEM\tNAME\tINVITEMTYPE\tDESC\tPURCHASEDESC\tPRICE\tCOST\n'
           'INVITEM\tLBR-2408\tINVENTORY PART\t2x4x8 SPF Stud #2\t2x4x8 SPF Stud #2 per EA\t4.45\t3.42\n'
           'INVITEM\tEMT-075\tINVENTORY PART\t3/4" EMT Conduit 10ft\t3/4" EMT Conduit 10ft per C\t3.7\t2.85\n').encode()
    res = d.read_file(iif, 'items.iif')
    rows = {r['name']: r for r in res['rows']}
    assert res['kind'] == 'qb_items' and rows['2x4x8 SPF Stud #2']['unit'] == 'ea' and rows['2x4x8 SPF Stud #2']['unit_cost'] == 3.42
    assert 'per_hundred' in rows['3/4" EMT Conduit 10ft']['look_types']
    parts = d._cost_db(['Item', 'Description', 'Unit', 'Mat Cost', 'Lab Hrs', 'Lab Rate', 'Equip', 'Sub'],
                       [(2, ['09 21 16', 'GWB Type X hung and taped', 'SF', 0.62, 0.022, 48, 0.02, 0])])
    assert [(p['category'], p['unit_cost']) for p in parts] == [('material', 0.62), ('labor', 1.056), ('equipment', 0.02)]


def test_bid_tab_low_bidder_blocks_layouts_and_averages():
    import library_docs as docs
    # the printed TOTAL line names the low bidder; an engineer's estimate column (typo and all) is skipped
    tab = ["BID TAB - FICTIONAL ROAD", "Pay Item Description Unit Quantity Engneer's Estimate Able Paving Baker Civil",
           "201-30 Clearing & Grubbing Acre 1 $16,000.00 $16,000.00 $6,500.00 $6,500.00 $7,020.00 $7,020.00",
           "203-50 Unclassified Excavation Cu. Yard 1027 $15.00 $15,405.00 $3.50 $3,594.50 $3.78 $3,882.06",
           "TOTAL $31,405.00 $10,094.50 $10,902.06"]
    rows = docs.bid_tab_items(tab)
    assert [(r['name'], r['unit'], r['unit_cost'], r['math']) for r in rows] == [
        ('Clearing & Grubbing', 'acre', 6500.0, 'ok'), ('Unclassified Excavation', 'cy', 3.5, 'ok')]
    # unit before the description, and a +/- estimate column after each bidder
    tab = ["BID TABULATION", "ITEM QUANTITY UNIT DESCRIPTION EST. UNIT EST. COST ABLE UNIT $ COST +/- EST BAKER UNIT $ COST +/- EST",
           "202 2625 SY PAVEMENT REMOVED $11.11 $29,163.75 $12.00 $31,500.00 $2,336.25 $14.00 $36,750.00 $7,586.25",
           "203 5616 CY EXCAVATION $23.00 $129,168.00 $23.00 $129,168.00 $0.00 $38.00 $213,408.00 $84,240.00"]
    rows = docs.bid_tab_items(tab)
    assert [(r['name'], r['unit'], r['unit_cost']) for r in rows] == [('PAVEMENT REMOVED', 'sy', 12.0), ('EXCAVATION', 'cy', 23.0)]
    # bidders printed in two blocks are joined per item before the low bidder is chosen
    tab = ["Bid Results", "1. ABLE INC. 2. BAKER CO.",
           "203.15 COMMON EXCAVATION CY 100.000 $15.500 $1,550.00 $15.000 $1,500.00",
           "203.32 GRANULAR BORROW CY 10.000 $37.000 $370.00 $26.000 $260.00",
           "3. CARTER LLC", "203.15 COMMON EXCAVATION CY 100.000 $9.000 $900.00",
           "203.32 GRANULAR BORROW CY 10.000 $20.000 $200.00"]
    rows = docs.bid_tab_items(tab)
    assert [(r['unit_cost'], r['bidders']) for r in rows] == [(9.0, 3), (20.0, 3)]
    # an average unit price report takes the average, not a bidder
    tab = ["MoDOT 2012 UNIT BID PRICES", "PAY ITEM DESCRIPTION UNIT QUANTITY # OF BIDS AVERAGE PRICE HIGH BID LOW BID",
           "2031000 CLASS A EXCAVATION CUYD 43571.00 4 $7.16 $8.38 $6.75"]
    rows = docs.bid_tab_items(tab)
    assert [(r['name'], r['unit'], r['unit_cost']) for r in rows] == [('CLASS A EXCAVATION', 'cy', 7.16)]
    # money split by letter spacing is closed up
    assert docs._tab_line('$3,750.0 0 $31 ,500.00 $17, 600.00 $25,00 0.00 L S $24,310. 00') == \
        '$3,750.00 $31,500.00 $17,600.00 $25,000.00 LS $24,310.00'


def test_price_is_per_hundred_divides_once():
    import library_drop as d
    drop = {'rows': [{'key': 'k1', 'name': '3/4" EMT Conduit 10ft', 'unit': 'c', 'unit_cost': 285.0, 'state': 'new',
                      'look': [{'why': 'per_hundred'}]}], 'labor': []}
    ch = d.Change(key='k1', action='divide')
    d.apply_changes(drop, [ch])
    d.apply_changes(drop, [ch])      # a second click never divides again
    r = drop['rows'][0]
    assert r['unit_cost'] == 2.85 and r['unit'] == 'lf' and r['looked']


def test_word_merged_cells_give_each_row_its_own_line():
    import io
    import docx
    import library_docs as docs
    document = docx.Document()
    table = document.add_table(rows=3, cols=3)
    for i, (a, b, c) in enumerate([('Item', 'Unit', 'Unit Price'), ('', 'EA', '$18.40'), ('', 'SF', '$2.35')]):
        table.cell(i, 1).text, table.cell(i, 2).text = b, c
        if i == 0:
            table.cell(0, 0).text = a
    merged = table.cell(1, 0).merge(table.cell(2, 0))
    merged.text = 'Joint compound 4.5 gal pail\nDrywall hang and finish L4'
    buf = io.BytesIO()
    document.save(buf)
    headers, rows = docs.docx_table(buf.getvalue())[0]
    assert [r[0] for _, r in rows] == ['Joint compound 4.5 gal pail', 'Drywall hang and finish L4']


def test_site_utility_prices_become_assemblies_and_priced_conditions(client):
    """A utility contractor's price list (fictional) gives a water main per LF and a hydrant assembly per EA, and saving
    them makes priced conditions a takeoff can use."""
    import company_library as lib
    csv = ('Item,Unit,Price\n'
           'PVC C900 8 inch DR18 20 ft,EA,198.00\n'
           'PVC C900 6 inch DR18 20 ft,EA,121.00\n'
           'Sand bedding ASTM C33,TON,24.50\n'
           'Tracer wire 12 ga,LF,0.21\n'
           'Fire hydrant 5-1/4 inch 3 way,EA,3150.00\n'
           'Hydrant tee 8x6 MJ,EA,385.00\n'
           'Gate valve 6 inch MJ resilient seat,EA,1240.00\n'
           'Valve box 5-1/4 inch adjustable,EA,118.00\n').encode()
    got = _drop(client, [], extra=[('Utility prices 2026.csv', csv)])
    keys = [r['key'] for r in got['rows'] if r['look']]
    if keys:
        client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': k, 'action': 'keep'} for k in keys]})
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    props = client.get('/api/library/build').json()['assemblies']
    main = next(p for p in props if p['recipe'] == 'water_main' and '8' in p['name'])
    qty = {c['key']: c['qty_per'] for c in main['components'] if c['bound']}
    assert abs(qty['pipe'] - 1.02 / 20) < 1e-6       # 20 ft joints, 2% for cuts: 0.051 per LF
    assert abs(qty['sand'] - 0.28) < 1e-6 and abs(qty['tracer'] - 1.05) < 1e-6  # tracer + 5% for splices
    hyd = next(p for p in props if p['recipe'] == 'hydrant')
    hq = {c['key']: c['qty_per'] for c in hyd['components'] if c['bound']}
    assert hq['hydrant'] == 1 and hq['tee'] == 1 and hq['valve'] == 1 and hq['box'] == 1 and abs(hq['lead'] - 0.5) < 1e-6
    assert hyd['complete'] and hyd['cost_per_unit'] and abs(hyd['cost_per_unit'] - (3150 + 385 + 1240 + 118 + 121 * 0.5)) < 0.01
    r = client.post('/api/library/build', json={'picks': [{'assembly_id': main['id']}, {'assembly_id': hyd['id']}]})
    assert r.status_code == 200 and not r.json()['errors'], r.text
    assert r.json()['conditions']['created'] >= 2
    saved = {t['name']: t for t in lib.list_templates('assembly') if not t.get('builtin')}
    assert any(n.startswith('Water main') for n in saved) and any(n.startswith('Fire hydrant') for n in saved)
    import condition_library
    conds = condition_library._load()
    hyd_cond = next(c for c in conds if 'hydrant' in str(c.get('name', '')).lower())
    assert hyd_cond['pricing']['kind'] == 'assembly' and hyd_cond['measure_kind'] in ('count', 'each')


def test_reviewer_findings_small_ones():
    import labor_sentence
    import library_docs as docs
    assert docs.money('1.234,56') == 1234.56 and docs.money('1.234.567') is None
    got = docs.sections(['Exclusions: power wiring, roofing curbs, permits.', 'Terms: Net 30.'])
    assert got['exclusions'] == ['Power wiring', 'Roofing curbs', 'Permits'] and got['terms'] == ['Net 30.']
    r = labor_sentence.read('a plumber sets 6 water closets a day at $52/hr')
    assert r['unit'] == 'ea' and abs(r['per_unit'] - 69.3333) < 0.01
    r = labor_sentence.read('2 fitters hang 12 VAV boxes per week at $60 an hour')
    assert abs(r['units_per_day'] - 2.4) < 1e-9 and abs(r['per_unit'] - 400.0) < 0.01


def test_spreadsheet_bid_tab_takes_the_low_bidder_never_the_first_column():
    """A bid tab kept as a workbook (one Unit Price / Total Price pair per bidder, fictional bidders): the tab's TOTAL
    row decides the low bidder; without it every line asks, and the first bidder's column is never taken silently."""
    import openpyxl
    import library_drop as d

    def book(with_total):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(['BID TABULATION', None, None, None, None, None, None, None])
        ws.append([None, None, None, None, 'Alder Paving', None, 'Birch Civil', None])
        ws.append(['Item', 'Qty', 'Unit', 'Description', 'Unit Price', 'Total Price', 'Unit Price', 'Total Price'])
        lines = [('Sawcut pavement', 1000, 'LIN. FT.', 3.0, 2.0), ('Remove concrete walk', 500, 'SQ. FT.', 4.0, 3.5),
                 ('Aggregate base 6 in', 300, 'SQ. YD.', 12.0, 11.0), ('Flowable fill', 40, 'CU. YD.', 150.0, 140.0)]
        for i, (name, qty, unit, a, b) in enumerate(lines, 1):
            ws.append([i, qty, unit, name, a, qty * a, b, qty * b])
        if with_total:
            ws.append([None, None, None, 'TOTAL', None, sum(q * a for _, q, _, a, _ in lines), None, sum(q * b for _, q, _, _, b in lines)])
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()

    # columns: Item, Qty, Unit, Description: the item column is the number, the description is the name
    got = d.read_file(book(True), 'Bid tab 2026.xlsx')
    assert got['kind'] == 'bid_tab'
    by = {r['name']: r for r in got['rows']}
    assert by['Sawcut pavement']['unit_cost'] == 2.0 and by['Sawcut pavement']['unit'] == 'lf'
    assert by['Flowable fill']['unit'] == 'cy' and by['Flowable fill']['unit_cost'] == 140.0
    assert not any('bidder' in r['look_types'] for r in got['rows'])          # the printed TOTAL row settles it
    unsure = d.read_file(book(False), 'Bid tab 2026.xlsx')
    assert unsure['rows'] and all('bidder' in r['look_types'] for r in unsure['rows'])


def test_bid_tab_low_bidder_from_the_base_bid_total_not_an_alternate():
    """A tab printing a TOTAL for the base bid and one per alternate (fictional): the base bid's total names the low
    bidder; the engineer's estimate printed first is never a bidder."""
    import library_docs as docs
    lines = ['Bid Tabulation', "Item Description Quantity Unit Engineer's Estimate Alder Paving Birch Civil",
             'Unit Price Total Unit Price Total Unit Price Total',
             '1 Sawcut pavement 1,000 LF $2.00 $2,000.00 $3.00 $3,000.00 $3.50 $3,500.00',
             '2 Aggregate base 300 SY $10.00 $3,000.00 $12.00 $3,600.00 $13.00 $3,900.00',
             '3 Flowable fill 40 CY $120.00 $4,800.00 $150.00 $6,000.00 $140.00 $5,600.00',
             'TOTAL: Items 1 thru 3 $9,800.00 $12,600.00 $13,000.00',
             '1A Striping 500 LF $1.00 $500.00 $2.00 $1,000.00 $0.50 $250.00',
             'TOTAL: Alternate items 1A $500.00 $1,000.00 $250.00']
    got = {r['name']: r for r in docs.bid_tab_items(lines)}
    assert got['Sawcut pavement']['unit_cost'] == 3.0 and got['Flowable fill']['unit_cost'] == 150.0   # Alder: lowest base bid
    assert not got['Sawcut pavement']['bidder_unsure']


def test_engineers_estimate_split_over_two_heading_lines_is_not_a_bidder():
    """"BID Engineer's <bidder names>" over "SCHEDULE: Estimate ...": the first priced column is the estimate (fictional)."""
    import library_docs as docs
    lines = ['Jackson Way Water Main', "BID Engineer's Alder Pipeline Birch Utility", 'SCHEDULE: Estimate Co. Inc.',
             'ITEM DESCRIPTION QUANTITY UNIT Unit Price Extended Price Unit Price Extended Price Unit Price Extended Price',
             '1 8" Ductile Iron Water Main 400 LF $ 300.00 $ 120,000.00 $ 263.00 $ 105,200.00 $ 280.00 $ 112,000.00',
             '2 8" Gate Valve and Box 6 EA $ 750.00 $ 4,500.00 $ 2,800.00 $ 16,800.00 $ 3,000.00 $ 18,000.00',
             '3 Hydrant Assembly 3 EA $ 6,000.00 $ 18,000.00 $ 7,100.00 $ 21,300.00 $ 7,500.00 $ 22,500.00',
             'Total Base Bid: $ 142,500.00 $ 143,300.00 $ 152,500.00']
    got = {r['name']: r['unit_cost'] for r in docs.bid_tab_items(lines)}
    assert got['8" Ductile Iron Water Main'] == 263.0 and got['8" Gate Valve and Box'] == 2800.0


def test_abbreviation_table_has_no_key_twice():
    """A second entry for the same word silently drops the first one's aliases (Python keeps the last)."""
    import collections
    import re as _re
    from pathlib import Path as _P
    src = (_P(__file__).resolve().parents[1] / 'library_match.py').read_text()
    block = src[src.index('ABBREVIATIONS = {'):src.index('STOP = ')]
    keys = _re.findall(r"^\s{4}'([^']+)':", block, _re.M)
    assert [k for k, n in collections.Counter(keys).items() if n > 1] == []


def test_supplier_shorthand_reads_as_words():
    import library_match as m
    assert m.Name('362S125-33 STUD 10FT').norm.startswith('3-5/8 stud 33 mil 20ga')
    assert 'track' in m.Name('362T125-33 TRK 10FT').norm
    assert m.Name('1-1/4 FINE THD DW SCR 8M CTN').norm.startswith('1-1/4 fine thread drywall screw')
    assert 'sealant' in m.Name('URETHANE SLNT 20OZ SAUSAGE').norm and 'sealant' in m.Name('painters caulk').norm
    assert 'panelboard' not in m.Name('Fabric Wrapped Fiberglass Panel').norm


def test_trades_picked_in_setup_sort_the_drop(client):
    """A fire sprinkler sub that picked its trade in setup (fictional prices): its pipe, rod, clamps and couplings are
    sprinkler parts, though their words alone name plumbing, electrical or nothing."""
    import settings
    settings.update_settings(trades_in_scope=['fire sprinkler'])
    try:
        csv = ('Item,Unit,Price\n'
               '1IN SCH40 BLK THRD PIPE 21FT,EA,61.50\n'
               'ALL THRD ROD 3/8 X 10FT,EA,6.20\n'
               'BEAM CLAMP 3/8 ROD,EA,2.10\n'
               '4 GROOVED COUPLING RIGID,EA,18.75\n'
               'PNDT SPKR QR 1/2 K5.6 155F CHR,EA,7.40\n').encode()
        got = _drop(client, [], extra=[('Halyard pricing.csv', csv)])
        assert {r['trade'] for r in got['rows']} == {'fire sprinkler'}
    finally:
        settings.update_settings(trades_in_scope=[])


def test_one_trade_company_keeps_another_trades_file(client):
    """An electrician who drops a drywall supplier's sheet (fictional prices): studs, track and ceiling grid keep their
    own trades instead of being filed under Electrical."""
    import settings
    settings.update_settings(trades_in_scope=['electrical'])
    try:
        csv = ('Item,Unit,Price\n'
               '3-5/8" 20ga MTL STUD 10FT,EA,5.12\n'
               '6" 20ga MTL TRK 10FT,EA,6.42\n'
               '3-5/8" 20ga MTL STUD 12FT,EA,6.15\n'
               '7/8" HAT CHANNEL 25ga 12FT,EA,4.10\n'
               '5/8" TYPE X GWB 4x12,EA,21.60\n'
               'DRYWALL SCREW 1-1/4 IN 1000 CT,BOX,24.00\n'
               'GRID MAIN TEE 15/16" 12FT,EA,7.90\n').encode()
        got = _drop(client, [], extra=[('Ridgeline price list.csv', csv)])
        assert 'electrical' not in {r['trade'] for r in got['rows']}
        got = _drop(client, ['past_bid_interiors_A.pdf'])       # an old interiors bid: no line names electrical work
        assert 'electrical' not in {r['trade'] for r in got['rows']}
    finally:
        settings.update_settings(trades_in_scope=[])


def test_one_dollar_among_like_prices_is_real_and_flags_stay_on_their_line(client):
    """A supplier sheet's $1.00 labor price among 0.85, 0.95 and 1.05 is a price, not a stand-in, and a labor flag
    never lands on the material price read from the same line; a labor price is compared with labor, not material."""
    got = _drop(client, ['drywall_framing_prices.xlsx', 'labor_rates.xlsx', 'past_bid_interiors_A.pdf'])
    six = [r for r in got['rows'] if r['name'].startswith('6" 20ga MTL STUD')]
    assert {r['category']: r['unit_cost'] for r in six} == {'material': 6.88, 'labor': 1.0}
    assert not any(r.get('look') for r in six), [r.get('look') for r in six]
    l5 = [r for r in got['rows'] if r['name'] == 'TAPE & FINISH L5' and r['category'] == 'labor']
    assert l5 and not any(l['why'] == 'out_of_line' for l in l5[0].get('look') or [])


# ── company setup: trades, assemblies it prices, AI-built parts, confirm and remember ────────────────────────────────
_SETUP_CSV = ('Item,Unit,Price\n'
              '3-5/8 IN 20 GA STUD 10 FT,EA,6.10\n'
              '3-5/8 IN 20 GA TRACK 10 FT,EA,5.40\n'
              '5/8 IN TYPE X GYPSUM BOARD 4 X 12,EA,21.60\n'
              'ALL PURPOSE JOINT COMPOUND 4.5 GAL PAIL,PAIL,18.90\n'
              'PAPER TAPE 500 FT ROLL,ROLL,6.25\n'
              'DRYWALL SCREW 1-1/4 IN 1000 CT,BOX,24.00\n'
              'ACOUSTICAL SEALANT 28 OZ TUBE,EA,9.80\n').encode()


def _setup_library(client):
    got = _drop(client, [], extra=[('Wallboard prices 2026.csv', _SETUP_CSV)])
    keys = [r['key'] for r in got['rows'] if r['look']]
    if keys:
        client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': k, 'action': 'keep'} for k in keys]})
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200


def _fake_ai(monkeypatch, answer):
    import library_build_ai as ai
    seen = []

    def fake(system, user, **kw):
        seen.append(user)
        return answer(user)
    monkeypatch.setattr(ai, 'COMPLETE', fake)
    return seen


def _index_of(prompt, name):
    import re as _re
    m = _re.search(r'^(\d+)\. ' + _re.escape(name) + r' \|', prompt, _re.M)
    return int(m.group(1)) if m else None


def test_setup_checklist_offers_the_picked_trades_assemblies(client):
    r = client.put('/api/library/setup', json={'trades': ['drywall'], 'assemblies': ['partition', 'no-such-recipe']})
    assert r.status_code == 200, r.text
    view = r.json()
    assert view['trades'] == ['drywall'] and view['picked'] == ['partition']
    assert view['assemblies'] and all(a['trade'] == 'drywall' for a in view['assemblies'])
    first = view['assemblies'][0]
    assert first['id'] == 'partition' and first['picked'] and first['name'] == 'Partition' and first['per'] == 'LF'
    assert any(p['key'] == 'spacing' for p in first['params'])
    client.put('/api/library/setup', json={'trades': []})


def test_setup_offers_the_trades_the_price_book_holds_beside_the_picked_ones(client):
    """A company that picked Electrical and then dropped a drywall price list sees drywall's assemblies too."""
    client.put('/api/library/setup', json={'trades': ['electrical']})
    try:
        _setup_library(client)
        view = client.get('/api/library/setup').json()
        assert view['trades'][0] == 'electrical' and 'drywall' in view['trades']
        assert any(a['trade'] == 'drywall' for a in view['assemblies'])
    finally:
        client.put('/api/library/setup', json={'trades': []})


def test_setup_build_uses_ai_picks_rule_quantities_and_remembers_confirmed_parts(client, monkeypatch):
    _setup_library(client)
    client.put('/api/library/setup', json={'trades': ['drywall'], 'assemblies': ['partition'], 'defaults': {'height': 10}})

    def answer(prompt):
        pick = lambda n: _index_of(prompt, n)
        return json.dumps({'parts': {'stud': {'index': pick('3-5/8 IN 20 GA STUD 10 FT'), 'qty_per_unit': 0.9},
                                     'track': {'index': pick('3-5/8 IN 20 GA TRACK 10 FT'), 'qty_per_unit': 0.21},
                                     'board': {'index': pick('5/8 IN TYPE X GYPSUM BOARD 4 X 12'), 'qty_per_unit': 0.45},
                                     'mud': {'index': 999, 'qty_per_unit': 1}},             # not on the list: dropped
                           'extra': [{'index': pick('ACOUSTICAL SEALANT 28 OZ TUBE'), 'qty_per_unit': 0.05, 'why': 'top and bottom'}]})
    seen = _fake_ai(monkeypatch, answer)
    r = client.post('/api/library/setup/build', json={})
    assert r.status_code == 200, r.text
    built = r.json()['assemblies'][0]
    assert len(seen) == 1 and 'measured per 1 LF' in seen[0]
    parts = {c['key']: c for c in built['components'] if c.get('bound')}
    # the only stud on the list answers the part word for word: locked before the AI (stage A), the rule's quantity
    assert parts['stud']['stage'] == 'rule' and parts['stud']['item'].startswith('3-5/8 IN 20 GA STUD')
    assert parts['stud']['qty_source'] == 'rule' and parts['stud']['qty_per'] != 0.9            # the recipe's rule, not the model's
    assert parts['board']['item'].startswith('5/8 IN TYPE X')
    assert 'mud' not in parts or parts['mud']['source'] != 'ai'                                 # an invented index never binds
    # stage C graded every part: high, or check with one plain reason; the AI's extra part is one to check
    assert all(c['confidence'] in ('high', 'check') for c in parts.values())
    assert all(bool(c['check_reason']) == (c['confidence'] == 'check') for c in parts.values())
    assert built['checks_failed'] == built['needs_check']
    assert '- stud:' not in seen[0]                                     # a locked part is not asked about
    # confirm the stud once: remembered, and every later build and proposal uses it without asking
    stud_id = parts['stud']['item_id']
    r = client.post('/api/library/setup/parts', json={'choices': [{'recipe': 'partition', 'part': 'stud', 'item_id': stud_id},
                                                                  {'recipe': 'partition', 'part': 'board', 'item_id': parts['board']['item_id']}]})
    assert r.status_code == 200 and r.json()['remembered'] >= 1
    again = client.post('/api/library/setup/build', json={}).json()['assemblies'][0]
    stud = next(c for c in again['components'] if c['key'] == 'stud')
    assert stud['source'] == 'remembered' and stud['item_id'] == stud_id
    assert all('- stud:' not in p for p in seen[1:])        # a remembered part is not asked about again
    props = client.get('/api/library/build').json()['assemblies']
    assert any(p['recipe'] == 'partition' and any(c.get('source') == 'remembered' for c in p['components']) for p in props)
    # saved as an assembly with a condition
    r = client.post('/api/library/setup/save', json={'assemblies': [{'recipe': 'partition', 'name': 'Partition Type A 10 ft'}]})
    assert r.status_code == 200, r.text
    assert r.json()['saved'] and r.json()['saved'][0]['name'] == 'Partition Type A 10 ft'
    client.put('/api/library/setup', json={'trades': [], 'assemblies': []})


def test_setup_build_is_locked_without_kentucky_ai(client):
    import library_build_ai as ai
    assert ai.COMPLETE is ai.complete
    _setup_library(client)
    client.put('/api/library/setup', json={'assemblies': ['partition']})
    r = client.post('/api/library/setup/build', json={})
    assert r.status_code == 402 and r.json()['detail']['code'] == 'paid_feature_locked'
    client.put('/api/library/setup', json={'assemblies': []})


def test_ai_sort_settles_open_lines_free_and_keeps_the_persons_choice(client, monkeypatch):
    import library_build_ai as ai
    csv = ('Item,Unit,Price\n'
           'Fine Fissure Lay-in Tile Square Edge 2x2x5/8 Ctn of 16,CTN,64.00\n'
           'Main Runner 15/16 12 ft,EA,9.10\n'
           'Wall Molding Hemmed 7/8 x 7/8 x 12 ft,EA,4.20\n'
           'Gypsum board 5/8 type x 4x12,EA,21.60\n').encode()
    got = _drop(client, [], extra=[('Ceiling prices.csv', csv)])
    by = {r['name']: r for r in got['rows']}
    molding = by['Wall Molding Hemmed 7/8 x 7/8 x 12 ft']
    client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': by['Main Runner 15/16 12 ft']['key'], 'trade': 'carpentry'}]})
    asked = []

    def fake(system, user, **kw):
        lines = [l.split('. ', 1)[1] for l in user.split('Lines:\n', 1)[1].split('\n\n', 1)[0].splitlines()]
        asked.extend(lines)
        return json.dumps({'trades': ['acoustical ceiling' for _ in lines]})
    monkeypatch.setattr(ai, 'COMPLETE', fake)
    r = client.post(f'/api/library/drop/{got["id"]}/sort')
    assert r.status_code == 200, r.text
    rows = {x['name']: x for x in r.json()['rows']}
    assert 'Main Runner 15/16 12 ft' not in asked and rows['Main Runner 15/16 12 ft']['trade'] == 'carpentry'   # the person's
    assert molding['name'] in asked and rows[molding['name']]['trade'] == 'acoustical ceiling'
    assert 'Gypsum board 5/8 type x 4x12' not in asked                                                     # the rules settle it
    assert r.json()['ai_sort']['asked'] == len(asked)
    counted = {t['trade']: t['items'] for t in r.json()['totals']['by_trade']}
    assert counted.get('acoustical ceiling') == sum(x['trade'] == 'acoustical ceiling' for x in rows.values())   # counts follow the sort


def test_ai_sort_without_a_sign_in_leaves_the_rules_sorting(client):
    got = _drop(client, [], extra=[('Odd list.csv', b'Item,Unit,Price\nWidget bracket galv,EA,3.10\n')])
    r = client.post(f'/api/library/drop/{got["id"]}/sort')
    assert r.status_code == 200 and r.json()['ai_sort'].get('skipped')


def test_setup_saves_an_assembly_the_company_named_itself(client):
    _setup_library(client)
    items = {i['name']: i['id'] for i in costbook.load()['items'].values()}
    r = client.post('/api/library/setup/save', json={'assemblies': [{'name': 'Chase wall 8 ft one side', 'measure': 'linear',
        'components': [{'item_id': items['3-5/8 IN 20 GA STUD 10 FT'], 'qty_per': 0.8},
                       {'item_id': items['5/8 IN TYPE X GYPSUM BOARD 4 X 12'], 'qty_per': 0.18},
                       {'item_id': 'not-an-item', 'qty_per': 1}]}]})
    assert r.status_code == 200, r.text
    assert r.json()['saved'][0]['name'] == 'Chase wall 8 ft one side' and r.json()['conditions']['created'] == 1


def test_setup_build_takes_the_companys_own_assembly_from_an_old_estimate(client, monkeypatch):
    import library_history as H
    import openpyxl
    _setup_library(client)
    # an old estimate (fictional): the assembly's job quantity, then what went into it, each with its job quantity
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in [('Estimate detail - Fernhill Clinic TI', None, None, None),
                ('Item', 'Qty', 'Unit', 'Total'),
                ('Partition type A, 5/8 X both sides', 1200, 'LF', 61250),
                (None, '3-5/8 stud 20ga 10ft', 1032, 'EA'),
                (None, '3-5/8 track 20ga 10ft', 252, 'EA'),
                (None, '5/8 type X gyp board 4x12', 540, 'EA'),
                (None, 'Drywall screw 1-1/4 1000ct', 26, 'BOX'),
                ('Subtotal', None, None, 61250)]:
        ws.append(list(row))
    buf = io.BytesIO()
    wb.save(buf)
    lines = H.lines(buf.getvalue(), 'Fernhill estimate.xlsx')
    assert lines[0]['name'].startswith('Partition type A') and lines[0]['qty'] == 1200 and lines[0]['unit'] == 'lf'
    assert lines[1]['indent'] > lines[0]['indent'] and lines[1]['qty'] == 1032
    H.save_doc('Fernhill estimate.xlsx', lines)
    seen = _fake_ai(monkeypatch, lambda prompt: '{"components": []}')
    client.put('/api/library/setup', json={'trades': ['drywall'], 'assemblies': ['partition']})
    built = client.post('/api/library/setup/build', json={}).json()['assemblies'][0]
    assert built['from_history']['file'] == 'Fernhill estimate.xlsx' and not seen        # no AI call: their own assembly
    parts = {c['item']: c for c in built['components']}
    stud = parts['3-5/8 IN 20 GA STUD 10 FT']
    assert stud['stage'] == 'history' and stud['qty_source'] == 'history' and abs(stud['qty_per'] - 0.86) < 1e-6
    assert abs(parts['DRYWALL SCREW 1-1/4 IN 1000 CT']['qty_per'] - 26 / 1200) < 1e-6
    assert all(c['confidence'] == 'high' for c in parts.values())
    client.put('/api/library/setup', json={'trades': [], 'assemblies': []})
    H.lib._write_json(H._path(), {'docs': []})


def test_setup_save_remembers_the_checked_assembly_and_its_choices_everywhere(client, monkeypatch):
    import library_setup as setup
    _setup_library(client)
    client.put('/api/library/setup', json={'trades': ['drywall'], 'assemblies': ['partition']})
    seen = _fake_ai(monkeypatch, lambda prompt: '{"components": []}')
    first = client.post('/api/library/setup/build', json={}).json()['assemblies'][0]
    asked = len(seen)
    # the person checks it: keeps the parts, sets the board quantity to their own figure, and saves
    comps = [{'key': c['key'], 'wants': c.get('wants') or '', 'item_id': c['item_id'], 'qty_per': c['qty_per']}
             for c in first['components'] if c.get('bound')]
    board = next(c for c in comps if c['key'] == 'board')
    board['qty_per'] = 0.75
    r = client.post('/api/library/setup/save', json={'assemblies': [{'recipe': 'partition', 'components': comps}]})
    assert r.status_code == 200 and r.json()['saved'], r.text
    again = client.post('/api/library/setup/build', json={}).json()['assemblies'][0]
    assert again['remembered'] and len(seen) == asked                      # no model call: it is theirs now
    parts = {c['key']: c for c in again['components']}
    assert parts['board']['qty_per'] == 0.75 and parts['board']['stage'] == 'remembered'
    assert all(c['confidence'] == 'high' for c in parts.values())
    # the board they chose is their board for every assembly that asks for gypsum board
    assert setup.preferred([next(c for c in setup.R.RECIPES if c['id'] == 'partition')['components'][2]['find'][0]],
                           {i['id']: i for i in setup._items()}) is not None
    data = setup.load()
    data.update(confirmed={}, prefer={}, parts={})
    setup.save(data)
    client.put('/api/library/setup', json={'trades': [], 'assemblies': []})


def test_setup_asks_only_what_is_missing(client):
    import library_setup as setup
    csv = (_SETUP_CSV.decode() + '3-5/8 IN 25 GA STUD 10 FT,EA,4.90\n').encode()
    got = _drop(client, [], extra=[('Wallboard prices 2026.csv', csv)])
    keys = [r['key'] for r in got['rows'] if r['look']]
    if keys:
        client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': k, 'action': 'keep'} for k in keys]})
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    qs = client.post('/api/library/setup/questions', json={'assemblies': [{'recipe': 'partition'}]}).json()['questions']
    stud = next(q for q in qs if q['kind'] == 'item' and 'stud' in q['wants'])      # two studs fit: ask, don't guess
    assert len(stud['options']) == 2 and stud['question'].startswith('Which')
    rate = next(q for q in qs if q['kind'] == 'rate')
    assert rate['parts'] >= 1 and rate['source'] == 'default'
    # answered once: neither question comes back
    r = client.post('/api/library/setup/answers', json={'params': {rate['key']: rate['default']},
                                                        'choices': [{'wants': stud['wants'], 'item_id': stud['options'][1]['item_id']}]})
    assert r.status_code == 200 and r.json()['choices'] == 1
    again = client.post('/api/library/setup/questions', json={'assemblies': [{'recipe': 'partition'}]}).json()['questions']
    assert not any(q.get('wants') == stud['wants'] for q in again) and not any(q.get('key') == rate['key'] for q in again)
    data = setup.load()
    data.update(prefer={}, defaults={})
    setup.save(data)


def test_history_rate_replaces_a_guessed_quantity_for_the_same_item_and_measure():
    import library_setup as setup
    rates = {'it1': [{'qty_per': 0.05, 'measure': 'linear', 'name': 'Partition type A', 'file': 'old estimate.xlsx'},
                     {'qty_per': 0.9, 'measure': 'area', 'name': 'Ceiling', 'file': 'old estimate.xlsx'}]}
    comps = [{'key': 'screw', 'item_id': 'it1', 'bound': True, 'stage': 'ai', 'qty_source': 'ai_amount', 'qty_per': 0.2,
              'unit_cost': 10.0, 'per_measure': 1.0},
             {'key': 'board', 'item_id': 'it2', 'bound': True, 'stage': 'rule', 'qty_source': 'rule', 'qty_per': 0.4}]
    setup._history_rates(comps, rates, 'linear', 'Partition type B')
    assert comps[0]['qty_per'] == 0.05 and comps[0]['qty_source'] == 'history_rate' and 'old estimate' in comps[0]['rule']
    assert comps[1]['qty_per'] == 0.4                                    # no rate for this item: unchanged


def test_setup_chat_finishes_an_assembly_in_the_persons_words(client, monkeypatch):
    _setup_library(client)
    client.put('/api/library/setup', json={'trades': ['drywall'], 'assemblies': ['partition']})
    _fake_ai(monkeypatch, lambda prompt: '{"components": []}')
    built = client.post('/api/library/setup/build', json={}).json()['assemblies'][0]
    parts = [c for c in built['components'] if c.get('bound')]
    board = next(n for n, c in enumerate(parts) if c['key'] == 'board')
    tape = next(n for n, c in enumerate(parts) if c['key'] == 'tape')

    def answer(prompt):
        assert 'Estimator: we hang 2 layers' in prompt and f'P{board}.' in prompt
        return json.dumps({'reply': 'Two layers of board, no tape, and sealant added.', 'changes': [
            {'action': 'set', 'part': board, 'amount': 44, 'of': 'SF'},            # 2 layers x 2 sides x 10 ft x 1.1
            {'action': 'remove', 'part': tape},
            {'action': 'add', 'index': _index_of(prompt, 'ACOUSTICAL SEALANT 28 OZ TUBE'), 'amount': 0.1, 'of': 'each'},
            {'action': 'add', 'index': 999, 'amount': 1, 'of': 'each'},           # not on the list: dropped
            {'action': 'remove', 'part': 99}]})                                    # not in the assembly: dropped
    _fake_ai(monkeypatch, answer)
    r = client.post('/api/library/setup/chat', json={'assembly': built, 'message': 'we hang 2 layers each side, no tape, add sealant'})
    assert r.status_code == 200, r.text
    got = r.json()
    asm = {c['key']: c for c in got['assembly']['components']}
    assert 'tape' not in asm and got['reply'].startswith('Two layers')
    b = asm['board']
    # 44 SF of 4x12 board per LF of wall, as the item is kept (each sheet), worked out by code
    assert b['stage'] == 'person' and b['included'] and abs(b['qty_per'] * b['per_measure'] - 44 / 48) < 1e-3
    sealant = next(c for c in asm.values() if c['item'] == 'ACOUSTICAL SEALANT 28 OZ TUBE')
    assert sealant['included'] and abs(sealant['qty_per'] * (sealant.get('per_measure') or 1) - 0.1) < 1e-6
    assert len([c for c in got['changes'] if c['action'] in ('add', 'set')]) == 2       # the invented item never lands
    client.put('/api/library/setup', json={'trades': [], 'assemblies': []})


def test_a_package_whose_size_is_unknown_is_asked_not_priced_and_another_files_name_can_give_it():
    import library_build_ai as ai
    import library_drop as d
    import library_setup as S
    tile = {'id': 't1', 'name': 'ACT 2X2 FISSURED SQ EDGE 5/8', 'unit': 'carton', 'unit_cost': 70.99}
    assert ai.choose_qty(0.2625, 'each', tile, 'area') == (0.2625, 'ai_draft')            # cartons cannot be worked out
    asm = {'measure': 'area', 'cost_per_unit': 18.63, 'components': [
        {'key': 'tile', 'bound': True, 'stage': 'ai', 'qty_source': 'ai_draft', 'item_id': 't1', 'item': tile['name'],
         'unit': 'carton', 'unit_cost': 70.99, 'qty_per': 0.2625, 'cost_per': 18.63, 'per_measure': 1.0}]}
    got = S._graded(asm, {'t1': tile}, set())
    assert got['components'] == [] and got['cost_per_unit'] == 0                        # never priced as one tile a carton
    assert 'how many are in one carton' in got['suggestions'][0]['why']
    # the same item named with its count in another file: kept as an alias, and the count then converts
    row = d._item_row({'name': tile['name'], 'unit': 'carton', 'unit_cost': 70.99, 'category': 'material',
                       'dupes': [{'file': 1, 'name': 'ACT 2X2 FISSURED SQ EDGE 5/8 CTN 16', 'unit_cost': 69.36}]})
    assert row['aliases'] == ['ACT 2X2 FISSURED SQ EDGE 5/8 CTN 16']
    qty, src = ai.choose_qty(0.2625, 'each', {**tile, 'aliases': row['aliases']}, 'area')
    assert src == 'ai_amount' and abs(qty - 0.2625 / 16) < 1e-9                           # 16 tiles a carton


def test_setup_chat_naming_another_board_swaps_the_assemblys_board(client, monkeypatch):
    _setup_library(client)
    client.put('/api/library/setup', json={'trades': ['drywall'], 'assemblies': ['partition']})
    _fake_ai(monkeypatch, lambda prompt: '{"components": []}')
    built = client.post('/api/library/setup/build', json={}).json()['assemblies'][0]
    parts = [c for c in built['components'] if c.get('bound')]
    board = next(c for c in parts if c['key'] == 'board')
    got = _drop(client, [], extra=[('Board prices.csv', b'Item,Unit,Price\n1/2 IN REGULAR GYPSUM BOARD 4 X 8,EA,14.20\n')])
    client.post(f'/api/library/drop/{got["id"]}/accept')
    other = next(i for i in client.get('/api/library/costbook').json()['items'] if i['name'] == '1/2 IN REGULAR GYPSUM BOARD 4 X 8')
    _fake_ai(monkeypatch, lambda prompt: json.dumps({'reply': 'Board changed.', 'changes': [
        {'action': 'add', 'index': _index_of(prompt, other['name']), 'amount': 22, 'of': 'SF'}]}))
    got = client.post('/api/library/setup/chat', json={'assembly': built, 'message': f"we use {other['name']}"}).json()
    boards = [c for c in got['assembly']['components'] if c['item_id'] in (board['item_id'], other['id'])]
    assert [c['item_id'] for c in boards] == [other['id']]                  # swapped, never two boards
    assert got['changes'][0]['action'] == 'swap'
    assert board['item'] not in got['assembly']['name'] or board['item'] not in built['name']   # the name follows the board
    screw = next(c for c in parts if c['key'] == 'screw')                  # a fastener never takes the board's place
    _fake_ai(monkeypatch, lambda prompt: json.dumps({'reply': 'Added.', 'changes': [
        {'action': 'add', 'index': _index_of(prompt, 'DRYWALL SCREW 1-1/4 IN 1000 CT'), 'amount': 1, 'of': 'each'}]}))
    again = client.post('/api/library/setup/chat', json={'assembly': got['assembly'], 'message': 'more screws'}).json()
    assert other['id'] in [c['item_id'] for c in again['assembly']['components']] and screw
    client.put('/api/library/setup', json={'trades': [], 'assemblies': []})


def test_a_hard_document_is_read_by_the_hosted_reader_and_still_goes_through_the_apps_own_logic(monkeypatch):
    import library_docparse as dp
    text = ('CHANGE ORDER No. 4\nOwner: City of Example\nItem Qty Price Ext\n'
            + ''.join(f'Line {n} something 2 10.00 20.00\n' for n in range(10)))
    read = {'kind': 'bid', 'rows': [], 'labor': [], 'learned': {}, 'notes': [], 'head': {'date': '2026-11-02'}, 'text': text}
    assert dp.needs_reader('Change Order 4.pdf', read)
    assert not dp.needs_reader('prices.xlsx', read)                       # spreadsheets never leave the computer
    asked = []

    def answer(data, filename):
        asked.append(filename)
        return {'items': [{'name': '3/4" EMT Conduit', 'unit': 'C', 'unit_price': 116.09, 'quantity': 30},
                          {'name': 'Duplex receptacle 20A', 'unit': 'E', 'unit_price': 2.85, 'quantity': 4},
                          {'name': 'Total', 'unit': '', 'unit_price': 1000.0}],
                'labor_rates': [{'role': 'Journeyman ST', 'rate': 85.75}],
                'percentages': [{'name': 'Overhead & profit', 'percent': 10}, {'name': 'Bond', 'percent': 1.1}]}
    monkeypatch.setattr(dp, 'EXTRACT', answer)
    dp.improve(b'%PDF', 'Change Order 4.pdf', read)
    assert asked == ['Change Order 4.pdf']
    rows = {r['name']: r for r in read['rows']}
    assert set(rows) == {'3/4" EMT Conduit', 'Duplex receptacle 20A'}      # a total is never an item
    emt = rows['3/4" EMT Conduit']
    assert abs(emt['unit_cost'] - 1.1609) < 1e-6 and emt['unit'] == 'lf'   # per hundred feet, kept per foot
    assert emt['source']['as_of'] == '2026-11-02' and emt['read_by'] == 'document_reader'
    assert read['labor'][0]['base_wage'] == 85.75
    assert {m['key']: m['value'] for m in read['learned']['markups']} == {'overhead': 10, 'bond': 1.1}

    # signed out or over the day's limit: the computer's read stands, and the drop says so
    def down(data, filename):
        raise dp.Unreachable('Sign in to Kentucky AI to read this document better')
    monkeypatch.setattr(dp, 'EXTRACT', down)
    again = {**read, 'rows': [], 'notes': [], 'labor': [], 'learned': {}}
    dp.improve(b'%PDF', 'Change Order 4.pdf', again)
    assert again['rows'] == [] and 'read on this computer only' in again['notes'][-1]


def test_an_estimate_line_with_material_and_labor_per_unit_gives_a_material_item_and_a_labor_item():
    import library_docparse as dp
    rows, _, _ = dp.rows_from({'items': [
        {'name': '3/4" Example coated conduit', 'unit': 'FT', 'unit_price': 53.32, 'material_price': 17.69, 'labor_price': 35.63},
        {'name': 'Demo example box', 'unit': 'EA', 'unit_price': 320.76, 'material_price': 0, 'labor_price': 320.76},
        {'name': 'Example breaker 20A', 'unit': 'EA', 'unit_price': 12.5}]}, {})
    assert [(r['name'], r['category'], r['unit_cost']) for r in rows] == [
        ('3/4" Example coated conduit', 'material', 17.69), ('3/4" Example coated conduit', 'labor', 35.63),
        ('Demo example box', 'labor', 320.76), ('Example breaker 20A', 'material', 12.5)]


def test_a_bid_tabulation_asks_which_company_is_yours_and_keeps_only_those_rates(monkeypatch):
    import library_docparse as dp
    import library_drop as d
    import settings
    tab = [{'role': 'Plumber, Journeyman', 'rate': 80.0, 'column': 'Northwind Mechanical'},
           {'role': 'Plumber, Journeyman', 'rate': 72.5, 'column': 'Bluebird Heating Inc'},
           {'role': 'Pipefitter, Apprentice', 'rate': 51.0, 'column': 'Northwind Mechanical'},
           {'role': 'Pipefitter, Apprentice', 'rate': 47.0, 'column': 'Bluebird Heating Inc'}]
    _, labor, _ = dp.rows_from({'labor_rates': tab}, {})
    drop = {'files': [{'index': 0, 'name': 'Rate comparison.pdf', 'labor': labor}]}
    monkeypatch.setattr(settings, 'get_settings', lambda: {'company_name': ''})
    assert d._merge_labor(drop) == []                                # nobody's rates until the person says whose
    assert drop['rate_questions'][0]['companies'] == ['Northwind Mechanical', 'Bluebird Heating Inc']
    assert 'Which one is yours?' in drop['rate_questions'][0]['question']
    drop['rate_company'] = {'0': 'Bluebird Heating Inc'}
    assert {(x['name'], x['base_wage']) for x in d._merge_labor(drop)} == {('Plumber, Journeyman', 72.5),
                                                                          ('Pipefitter, Apprentice', 47.0)}
    assert drop['rate_questions'] == []
    # the company name in Settings answers it without asking
    monkeypatch.setattr(settings, 'get_settings', lambda: {'company_name': 'Northwind Mechanical, LLC'})
    drop.pop('rate_company')
    assert {x['base_wage'] for x in d._merge_labor(drop)} == {80.0, 51.0} and drop['rate_questions'] == []
    # "none of these": nobody's rates, and not asked again
    drop['rate_company'] = {'0': ''}
    assert d._merge_labor(drop) == [] and drop['rate_questions'] == []


def test_every_document_goes_to_the_hosted_reader_and_a_scan_is_read_once(monkeypatch):
    import costbook_imports as ci
    import library_docparse as dp
    import library_drop as d
    import pdf_fixtures

    def pdf(text):
        doc = pdf_fixtures.Document()
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
        return doc.tobytes()
    clean = pdf('Price list\n' + 'Example item each 12.00\n' * 30)
    for name in ('photo of a quote.png', 'scanned invoice.pdf', 'list.pdf', 'quote.docx'):
        assert dp.looks_hard(b'', name)                                         # every document goes to the reader
    assert not dp.looks_hard(b'PK', 'prices.xlsx') and not dp.looks_hard(b'', 'prices.csv')   # spreadsheets stay here
    assert dp.is_scan(pdf(''), 'scan.pdf') and not dp.is_scan(clean, 'list.pdf')
    assert dp.needs_reader('list.pdf', {'kind': 'quote', 'rows': [{}] * 30}) and not dp.needs_reader('a.xlsx', {})

    calls = []
    monkeypatch.setattr(dp, 'EXTRACT', lambda data, name: calls.append(name) or {
        'items': [{'name': 'Example gravel base', 'unit': 'CY', 'unit_price': 31.5}],
        'text': 'Example Supply Co\nQuote date 11/02/2026\nExample gravel base CY $ 31.50'})
    monkeypatch.setattr(ci, 'document_read', lambda *a, **k: (_ for _ in ()).throw(AssertionError('read twice')))
    out = d.read_file(pdf(''), 'scan.pdf')
    assert calls == ['scan.pdf']                                                # one trip, no OCR on this computer
    assert [(r['name'], r['unit'], r['unit_cost']) for r in out['rows']] == [('Example gravel base', 'cy', 31.5)]
    assert out['counts']['items'] == 1                                         # the file list counts the reader's lines


def test_a_unitless_accounting_price_takes_the_per_hundred_unit_its_twin_was_printed_in():
    import library_drop as d
    rows = [{'file': 0, 'name': 'HANGER WIRE 12GA 12FT', 'unit': 'ea', 'unit_cost': 0.4266, 'unit_text': 'C', 'price_text': '42.66 C',
             'category': 'material', 'source': {'label': 'Example Supply invoice'}},
            {'file': 1, 'name': 'HANGER WIRE 12GA 12FT', 'unit': '', 'unit_cost': 45.15, 'category': 'material',
             'source': {'label': 'QuickBooks item list', 'kind': 'accounting'}},
            {'file': 0, 'name': 'GWB 5/8 TYPE X 4X10', 'unit': 'sf', 'unit_cost': 0.48159, 'unit_text': 'MSF', 'price_text': '481.59 MSF',
             'category': 'material', 'source': {'label': 'Example Supply invoice'}},
            {'file': 1, 'name': 'GWB 5/8 TYPE X 4X10', 'unit': '', 'unit_cost': 464.78, 'category': 'material',
             'source': {'label': 'QuickBooks item list', 'kind': 'accounting'}},
            {'file': 1, 'name': 'Example anchor kit', 'unit': '', 'unit_cost': 12.0, 'category': 'material', 'source': {}}]
    d._units_from_twins(rows)
    assert (rows[1]['unit'], rows[1]['unit_cost']) == ('ea', 0.4515)          # $45.15 per hundred, never $45.15 each
    assert 'per hundred' in rows[1]['note']
    assert (rows[3]['unit'], rows[3]['unit_cost']) == ('sf', 0.46478)         # board per thousand square feet
    assert rows[4]['unit'] == ''                                              # no twin: left as it was


def test_setup_offers_the_trades_the_price_book_holds_when_none_were_picked(monkeypatch):
    import costbook
    import library_setup as setup
    monkeypatch.setattr(costbook, 'company_trade_ids', lambda: [])
    items = [{'_trade': 'drywall'}] * 18 + [{'_trade': 'acoustical ceiling'}] * 12 + [{'_trade': 'doors'}] * 1
    monkeypatch.setattr(setup, '_items', lambda: items)
    assert setup._trades() == ['drywall', 'acoustical ceiling']          # one door is not a trade the company works in
    monkeypatch.setattr(costbook, 'company_trade_ids', lambda: ['paint'])
    # what the company picked comes first; the trades its own prices hold follow (a painter who dropped a drywall list)
    assert setup._trades() == ['paint', 'drywall', 'acoustical ceiling']


def test_setup_offers_the_old_estimates_assemblies_first(client, monkeypatch):
    import library_history as H
    import library_setup as setup
    monkeypatch.setattr(H, 'assemblies', lambda items: [
        {'name': '2X6 EXAMPLE WALL 16 IN OC', 'measure': 'linear', 'parts': [{'item': {'name': 'Example 2x6 stud'}, 'qty_per': 0.9}], 'file': 'old.pdf'},
        {'name': '2X6 EXAMPLE WALL 16 IN OC', 'measure': 'linear', 'parts': [{'item': {'name': 'Example 2x6 stud'}, 'qty_per': 0.9}], 'file': 'older.pdf'},
        {'name': 'No parts', 'measure': 'count', 'parts': [], 'file': 'x.pdf'}])
    got = client.get('/api/library/setup').json()['from_estimates']
    assert got == [{'name': '2X6 EXAMPLE WALL 16 IN OC', 'measure': 'linear', 'per': 'LF', 'parts': ['Example 2x6 stud'], 'file': 'old.pdf'}]


def test_the_document_reader_is_told_the_companys_name(monkeypatch):
    import library_docparse as dp
    import settings
    monkeypatch.setattr(settings, 'get_settings', lambda: {'company_name': 'Example Drywall Co'})
    assert dp.company_name() == 'Example Drywall Co'
    import kentucky_ai
    monkeypatch.setattr(settings, 'get_settings', lambda: {})
    monkeypatch.setattr(kentucky_ai, 'me', lambda force=False: {'account': {'company': 'Example Account Co'}})
    assert dp.company_name() == 'Example Account Co'


def test_a_workbook_is_read_by_the_hosted_reader_from_its_rows(monkeypatch):
    import io
    import openpyxl
    import library_docparse as dp
    import library_drop as d
    wb = openpyxl.Workbook()
    wb.active.title = 'Bidder Information'
    wb.active.append(['Company', 'Example Flooring Co'])
    ws = wb.create_sheet('Category 7')
    ws.append(['Category 7 - Other Services'])
    ws.append([])
    ws.append(['Catalog Information and Pricing'])
    ws.append(['Service Description', 'Unit of Measurement', 'Installation Price', 'Hourly Rate'])
    ws.append(['Example carpet install - tile', 'Sq Yd', 25.850340136, None])
    ws.append(['Example installer', 'Hour', None, 68.0])
    buf = io.BytesIO(); wb.save(buf); data = buf.getvalue()
    sheets = dp.sheets_of(data, 'bid.xlsx')
    assert [s['title'] for s in sheets] == ['Bidder Information', 'Category 7']
    assert sheets[1]['rows'][3] == 'Example carpet install - tile | Sq Yd | 25.8503'        # formula decimals kept short
    sent = []

    def answer(sh, filename):
        sent.append((len(sh), filename))
        return {'items': [{'name': 'Example carpet install - tile', 'unit': 'SY', 'unit_price': 25.85}],
                'labor_rates': [{'role': 'Example installer', 'rate': 68.0}]}
    monkeypatch.setattr(dp, 'SHEETS_EXTRACT', answer)
    out = d.read_file(data, 'bid.xlsx')
    assert sent == [(2, 'bid.xlsx')]                                    # the rows go, not the file
    assert [(r['name'], r['unit_cost']) for r in out['rows']] == [('Example carpet install - tile', 25.85)]
    assert out['labor'][0]['base_wage'] == 68.0
    # an accounting export stays as the computer reads it
    assert dp.improve_sheet(b'', 'QB items.csv', {'kind': 'accounting', 'rows': []}) is None and len(sent) == 1


def test_every_recipe_has_a_readable_name_on_the_checklist():
    import assembly_recipes as R
    import library_setup as S
    names = {r['id']: S.label(r) for r in R.RECIPES}
    assert not [n for n in names.values() if '{' in n or '@ "' in n or n[:1] in '@" ,']   # no value left out
    assert names['rh_stud_wall_both'] == 'Metal stud @ 16" o.c., 1 layer gypsum board both sides'
    assert names['partition'] == 'Partition'
    wall = next(r for r in R.RECIPES if r['id'] == 'rh_stud_wall_both')
    assert S.label(wall, {'spacing': 24}).startswith('Metal stud @ 24" o.c.')                 # the company's own setting


def test_drywall_list_makes_board_conditions_by_the_sf_and_leaves_compound_to_the_estimator(client):
    """TTV walk 2026-12-10: Make conditions on the drywall list made 26 of 41 — no gypsum board (priced by the SHT), and joint
    compound (a 4.5 GAL pail, EA) became a Count with stud labor offered. Board now measures SF and orders whole sheets."""
    got = _drop(client, ['drywall_framing_prices.xlsx'])
    assert client.post(f'/api/library/drop/{got["id"]}/accept').status_code == 200
    ids = list(costbook.load()['items'])
    sugg = {s['name']: s for s in client.post('/api/library/conditions/from-items/preview', json={'item_ids': ids}).json()['suggestions']}
    by = lambda word: next(s for n, s in sugg.items() if word in n.upper())
    x412, x48, bulk = by('TYPE X GWB 4X12'), by('TYPE X GWB 4X8'), by('BULK/MSF')
    assert (x412['measure_kind'], x412['coverage'], x412['needs_measure']) == ('area', 48.0, False)
    assert (x48['coverage'], bulk['coverage'], bulk['measure_kind']) == (32.0, 1000.0, 'area')
    jc = by('JOINT COMPOUND')
    assert jc['needs_measure'] and jc['labor_choices'] == [] and not jc['labor_item_id']
    assert by('MTL STUD 10')['measure_kind'] == 'count' and by('TAPE & FINISH L4')['measure_kind'] == 'area'   # unchanged
    r = client.post('/api/library/conditions/from-items', json={'items': [{'item_id': x412['item_id'], 'trade': 'drywall'}]}).json()
    assert r['created'] == 1, r
    rows = r['conditions'][0]['pricing']['rows']
    assert [(x['role'], x['basis'], x['coverage']) for x in rows][0] == ('finish', 'area_sf', 48.0)
    assert any(x['role'] == 'labor' and x['coverage'] == 48.0 for x in rows) or len(rows) == 1
    # measured as a count instead, the rows convert nothing
    r = client.post('/api/library/conditions/from-items', json={'items': [{'item_id': x48['item_id'], 'trade': 'drywall', 'measure_kind': 'count'}]}).json()
    assert not r['conditions'][0]['pricing'].get('rows')


def test_a_typed_price_keeps_its_decimals_in_the_library(client):
    """Retest 12: a price typed as 12.345 on a line stays 12.345 there; the Library keeps the same number (the grid
    shows it with its own decimals), never a silent 12.35."""
    r = client.post('/api/library/remember-price', json={'name': 'Fictional trim screw', 'unit': 'ea', 'unit_cost': 12.345})
    assert r.status_code == 200, r.text
    assert r.json()['item']['unit_cost'] == 12.345
    item = next(i for i in costbook.load()['items'].values() if i['name'] == 'Fictional trim screw')
    assert item['unit_cost'] == 12.345
