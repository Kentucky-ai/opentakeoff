"""Library drop: a unit change on an item the Library already has was applied unseen (tester, 2026-12-16: grout saved
per LB, the same file again with SF; the review listed grout as "New", Accept said "updated 3 items" and the saved item
became 1.10 per SF. A price per pound became a price per square foot).

The review matched a row only to an item whose unit converts to the row's, while Accept saved the row onto the item of
the same name whatever its unit. The row now matches that item in the review, shows as an update from the old unit,
and waits for a look: the unit changes only when the person says so. Fictional price files only.
"""
import costbook
from test_library_drop import client  # noqa: F401  (fixture)
from test_library_drop_columns import _dropped

HEAD = 'Item,Description,Unit,Price,Vendor,Notes,SKU,Color\n'
A = HEAD + ('EX-1,Tile adhesive,BAG,24.50,Example Supply,Special order,SK1,White\n'
            'EX-2,Extra grout,LB,1.10,Example Supply,,SK2,Grey\n'
            'EX-3,Tile spacers,BOX,6.75,Example Supply,,SK3,Clear\n')
B = A.replace('EX-2,Extra grout,LB', 'EX-2,Extra grout,SF')


def _grout():
    found = [i for i in costbook.load()['items'].values() if i['name'].startswith('Extra grout')]
    assert len(found) == 1, found
    return found[0]


def _first_import(client):
    a = _dropped(client, 'tile_prices.csv', A.encode())
    assert client.post(f'/api/library/drop/{a["id"]}/accept').json()['added'] == 3
    return _grout()


def test_a_unit_change_is_shown_as_a_change_and_never_applied_unseen(client):
    before = _first_import(client)
    assert (before['unit'], before['unit_cost']) == ('lb', 1.1)
    b = _dropped(client, 'tile_prices_v2.csv', B.encode())
    row = next(r for r in b['rows'] if r['name'].startswith('Extra grout'))
    assert row['state'] == 'update', row['state']                     # not "New"
    assert row['match']['item_id'] == before['id']
    assert row['before']['unit'] == 'lb' and row['unit'] == 'sf'
    assert [l['why'] for l in row['look']] == ['unit_change'], row['look']
    look = row['look'][0]
    assert 'LB' in look['text'] and 'SF' in look['text'], look['text']
    assert {f['action'] for f in look['fixes']} == {'keep', 'skip'}
    others = [r for r in b['rows'] if r is not row]
    assert {r['state'] for r in others} == {'same'}
    res = client.post(f'/api/library/drop/{b["id"]}/accept').json()
    assert (res['added'], res['updated'], res['unchanged'], res['held']) == (0, 0, 2, 1), res
    assert (_grout()['unit'], _grout()['unit_cost']) == ('lb', 1.1), 'nothing changes until the person says so'


def test_a_unit_change_the_person_accepts_changes_the_same_item(client):
    before = _first_import(client)
    b = _dropped(client, 'tile_prices_v2.csv', B.encode())
    row = next(r for r in b['rows'] if r['name'].startswith('Extra grout'))
    r = client.post(f'/api/library/drop/{b["id"]}/rows', json={'changes': [{'key': row['key'], 'action': 'keep'}]})
    assert r.status_code == 200, r.text
    res = client.post(f'/api/library/drop/{b["id"]}/accept').json()
    assert (res['added'], res['updated'], res['held']) == (0, 1, 0), res
    after = _grout()
    assert after['id'] == before['id']
    assert (after['unit'], after['unit_cost']) == ('sf', 1.1)


def test_a_unit_change_left_out_changes_nothing(client):
    _first_import(client)
    b = _dropped(client, 'tile_prices_v2.csv', B.encode())
    row = next(r for r in b['rows'] if r['name'].startswith('Extra grout'))
    client.post(f'/api/library/drop/{b["id"]}/rows', json={'changes': [{'key': row['key'], 'action': 'skip'}]})
    res = client.post(f'/api/library/drop/{b["id"]}/accept').json()
    assert (res['added'], res['updated'], res['held']) == (0, 0, 0), res
    assert (_grout()['unit'], _grout()['unit_cost']) == ('lb', 1.1)
