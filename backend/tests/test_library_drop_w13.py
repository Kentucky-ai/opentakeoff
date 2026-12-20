"""Library drop, tester round W13 (build 90d2dcfa9). Fictional price files only.

- Two rows of one file with one item code and two names came in as two items with no word: they are asked about.
- "1e9" in a price cell read as "$1.00 per E9": it is a number, never a unit.
- A real $1.00 price could only come in unpriced: the review offers "The price is right", the item keeps $1.00 with the
  Library's "price confirmed" mark, and the same price in the next drop is not asked again.
- A priced sheet nothing was read from (a second sheet headed SKU | Cost), and priced rows with no description, were
  skipped with no notice.
"""
import io

import openpyxl

import costbook
import costbook_review
import library_drop
from test_library_drop import client  # noqa: F401  (fixture)
from test_library_drop_columns import _dropped

HEAD = 'Item,Description,Unit,Price,Vendor\n'


def _row(got, name):
    return next(r for r in got['rows'] if r['name'] == name)


def test_one_code_on_two_items_is_asked(client):
    f = HEAD + ('EX-1,Tile adhesive,BAG,24.50,Example Supply\n'
                'EX-1,Tile adhesive rapid set,BAG,26.50,Example Supply\n'
                'EX-3,Tile spacers,BOX,6.75,Example Supply\n')
    got = _dropped(client, 'tile_prices.csv', f.encode())
    for name in ('Tile adhesive', 'Tile adhesive rapid set'):
        look = _row(got, name)['look']
        assert [l['why'] for l in look] == ['duplicate_code'], look
        assert [f['label'] for f in look[0]['fixes']] == ['Keep it as its own item', 'Leave it out']
    assert _row(got, 'Tile spacers')['look'] == []
    res = client.post(f'/api/library/drop/{got["id"]}/accept').json()
    assert (res['added'], res['held']) == (1, 2), res          # never two items under one code unseen


def test_a_price_in_powers_of_ten_is_never_a_unit(client):
    f = HEAD + 'EX-1,Tile adhesive,BAG,1e9,Example Supply\nEX-3,Tile spacers,BOX,6.75,Example Supply\n'
    got = _dropped(client, 'tile_prices.csv', f.encode())
    row = _row(got, 'Tile adhesive')
    assert row['unit'] == 'bag', row['unit']                   # not "E9"
    assert row['unit_cost'] != 1
    assert row['look'], 'a billion-dollar bag is asked about'


def _one_dollar(client):
    f = HEAD + 'EX-4,Grout sponge,EA,1.00,Example Supply\nEX-3,Tile spacers,BOX,6.75,Example Supply\n'
    return _dropped(client, 'tile_prices.csv', f.encode())


def test_a_real_one_dollar_price_can_be_kept_and_is_marked_confirmed(client):
    got = _one_dollar(client)
    row = _row(got, 'Grout sponge')
    look = next(l for l in row['look'] if l['why'] == 'placeholder')
    assert [f['action'] for f in look['fixes']] == ['keep', 'price', 'skip']
    assert dict((f['action'], f['label']) for f in look['fixes'])['price'] == 'The price is right'
    assert '$1.00' in look['text']
    r = client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': row['key'], 'action': 'price'}]})
    assert r.status_code == 200, r.text
    assert _row(r.json(), 'Grout sponge')['unit_cost'] == 1.0
    res = client.post(f'/api/library/drop/{got["id"]}/accept').json()
    assert (res['added'], res['held']) == (2, 0), res
    item = next(i for i in costbook.load()['items'].values() if i['name'] == 'Grout sponge')
    assert item['unit_cost'] == 1.0
    assert costbook_review.CONFIRMED_TAG in costbook_review.tags().get(item['id'], [])
    again = _one_dollar(client)
    row = _row(again, 'Grout sponge')
    assert (row['state'], row['unit_cost'], row['look']) == ('same', 1.0, []), row     # said once is enough


def test_add_without_a_price_still_comes_in_unpriced(client):
    got = _one_dollar(client)
    row = _row(got, 'Grout sponge')
    client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': row['key'], 'action': 'keep'}]})
    client.post(f'/api/library/drop/{got["id"]}/accept')
    item = next(i for i in costbook.load()['items'].values() if i['name'] == 'Grout sponge')
    assert item['unit_cost'] is None
    assert costbook_review.CONFIRMED_TAG not in costbook_review.tags().get(item['id'], [])


def _workbook(second_headers, second_rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Prices'
    ws.append(['Item', 'Description', 'Unit', 'Price'])
    ws.append(['EX-1', 'Tile adhesive', 'BAG', 24.5])
    ws.append(['EX-3', 'Tile spacers', 'BOX', 6.75])
    more = wb.create_sheet('Accessories')
    more.append(second_headers)
    for r in second_rows:
        more.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_a_sheet_nothing_was_read_from_is_said():
    data = _workbook(['SKU', 'Cost'], [['SK-9', 32.0], ['SK-10', 12.0]])
    out = library_drop.read_file(data, 'tile_prices.xlsx')
    assert [r['name'] for r in out['rows']] == ['Tile adhesive', 'Tile spacers']
    note = next(n for n in out['notes'] if 'Accessories' in n)
    assert '2 rows were not read' in note and 'SKU, Cost' in note, note


def test_priced_rows_with_no_description_are_said():
    f = 'Item,Description,Unit,Price\nEX-3,Tile spacers,BOX,6.75\nPT-2,,GAL,30\nCT-4,,SF,3.10\n'
    out = library_drop.read_file(f.encode(), 'prices.csv')
    assert [r['name'] for r in out['rows']] == ['Tile spacers']
    assert any('2 priced rows have no description and were not read' in n for n in out['notes']), out['notes']
