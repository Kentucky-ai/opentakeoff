"""Library drop: a price file with both an Item column and a SKU column kept the SKU as the item's code and lost the
Item code; its Notes column was lost too (tester, 2026-12-16: "EX-1" came in as "SK1", "Special order" nowhere).

The Item column beside a Description column is the company's own item code, so it is the code; the SKU is the supplier's
number, which the Library has no field for, and it still finds the items an older import saved under it. Notes are kept
on the item (its `notes` field). Fictional price files only.
"""
import costbook
import library_docparse
import library_drop
from test_library_drop import client  # noqa: F401  (fixture)
from test_library_drop_columns import _dropped

HEAD = 'Item,Description,Unit,Price,Vendor,Notes,SKU,Color\n'
A = HEAD + ('EX-1,Tile adhesive,BAG,24.50,Example Supply,Special order,SK1,White\n'
            'EX-2,Extra grout,LB,1.10,Example Supply,,SK2,Grey\n'
            'EX-3,Tile spacers,BOX,6.75,Example Supply,,SK3,Clear\n')
B = A.replace('EX-2,Extra grout,LB', 'EX-2,Extra grout,SF')


def _items():
    return {i['name'].split()[1]: i for i in costbook.load()['items'].values()}     # adhesive, grout, spacers


def test_the_item_column_is_the_code_and_notes_are_kept(client):
    out = library_drop.read_file(A.encode(), 'tile_prices.csv')
    assert {r['code'] for r in out['rows']} == {'EX-1', 'EX-2', 'EX-3'}
    got = _dropped(client, 'tile_prices.csv', A.encode())
    assert client.post(f'/api/library/drop/{got["id"]}/accept').json()['added'] == 3
    items = _items()
    assert {k: i.get('code') for k, i in items.items()} == {'adhesive': 'EX-1', 'grout': 'EX-2', 'spacers': 'EX-3'}
    assert items['adhesive'].get('notes') == 'Special order'
    assert items['adhesive'].get('vendor') == 'Example Supply'
    assert 'sku' not in items['adhesive'], 'no field the Library does not have'


def test_the_same_file_again_matches_by_item_code(client):
    got = _dropped(client, 'tile_prices.csv', A.encode())
    client.post(f'/api/library/drop/{got["id"]}/accept')
    again = _dropped(client, 'tile_prices.csv', A.encode())
    assert {r['state'] for r in again['rows']} == {'same'}
    b = _dropped(client, 'tile_prices_v2.csv', B.encode())
    grout = next(r for r in b['rows'] if r['name'].startswith('Extra grout'))
    assert grout['state'] == 'update' and [l['why'] for l in grout['look']] == ['unit_change']


def test_items_an_older_import_saved_under_the_sku_are_still_the_same_items(client):
    """An older build saved these items with the SKU as their code: the file's rows still find them (never a second
    item of the same name), and Accept gives them their Item code."""
    rows = [{'name': n, 'code': sku, 'unit': u, 'unit_cost': p, 'category': 'material'} for n, sku, u, p in
            (('Tile adhesive White', 'SK1', 'bag', 24.5), ('Extra grout Grey', 'SK2', 'lb', 1.1), ('Tile spacers Clear', 'SK3', 'box', 6.75))]
    staged = costbook.stage_rows('items', rows, filename='older import')
    costbook.commit(staged['preview_id'], name='older import')
    ids = {k: i['id'] for k, i in _items().items()}
    b = _dropped(client, 'tile_prices_v2.csv', B.encode())
    by = {r['name'].split()[1]: r for r in b['rows']}
    assert (by['adhesive']['state'], by['spacers']['state']) == ('same', 'same')
    assert by['grout']['state'] == 'update' and by['grout']['match']['item_id'] == ids['grout']
    client.post(f'/api/library/drop/{b["id"]}/rows', json={'changes': [{'key': by['grout']['key'], 'action': 'keep'}]})
    client.post(f'/api/library/drop/{b["id"]}/accept')
    items = _items()
    assert len(costbook.load()['items']) == 3
    assert {k: i['id'] for k, i in items.items()} == ids
    assert {k: i.get('code') for k, i in items.items()} == {'adhesive': 'EX-1', 'grout': 'EX-2', 'spacers': 'EX-3'}
    assert (items['grout']['unit'], items['grout']['unit_cost']) == ('sf', 1.1)


def test_the_files_item_code_wins_over_a_hosted_reader_that_read_the_sku(monkeypatch):
    answer = {'items': [{'name': 'Tile adhesive', 'unit': 'BAG', 'unit_price': 24.5, 'code': 'SK1'},
                        {'name': 'Extra grout', 'unit': 'LB', 'unit_price': 1.1, 'code': 'SK2'},
                        {'name': 'Tile spacers', 'unit': 'BOX', 'unit_price': 6.75, 'code': 'SK3'},
                        {'name': 'Tile edge trim', 'unit': 'LF', 'unit_price': 3.2, 'code': 'SK4'}]}
    monkeypatch.setattr(library_docparse, 'SHEETS_EXTRACT', lambda sheets, filename: answer)
    data = (A + 'EX-4,Tile edge trim,LF,3.20,Example Supply,,SK4,\n').encode()
    out = library_drop.read_file(data, 'tile_prices.csv')
    assert {r['name']: r['code'] for r in out['rows'] if r['name'].startswith('Tile ') or r['name'].startswith('Extra')} \
        .get('Tile edge trim') == 'EX-4'
    assert all(r['code'].startswith('EX-') for r in out['rows']), [(r['name'], r['code']) for r in out['rows']]
    assert next(r for r in out['rows'] if r['name'].startswith('Tile adhesive')).get('notes') == 'Special order'
