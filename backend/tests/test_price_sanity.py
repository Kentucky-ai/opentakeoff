"""A price that cannot be right asks for a look on the Library drop, as it asks on the Estimate (final walk 2026-12-15:
$1,234.50 Schluter trim and stair tread rubber imported without a word). Fictional price books only."""
import re
from pathlib import Path

import costbook_review
import price_sanity as ps
from test_library_drop import _upload, client  # noqa: F401  (fixture)
from test_library_drop_columns import _dropped

GRID = (Path(__file__).resolve().parents[2] / 'frontend' / 'src' / 'lib' / 'estimateGrid.js').read_text()


def _js_object(name):
    body = re.search(r'export const ' + name + r' = \{([^}]*)\}', GRID).group(1)
    return {k: float(v.replace('_', '')) for k, v in re.findall(r'(\w+):\s*([\d_]+)', body)}


def test_the_bounds_are_the_estimates():
    assert _js_object('OUTLIER_CEILING') == ps.OUTLIER_CEILING
    assert _js_object('PLAUSIBLE_RATE') == ps.PLAUSIBLE_RATE
    units = re.search(r'export const UNIT_KIND = \{([^}]*)\}', GRID).group(1)
    assert {k: (kind, float(f)) for k, kind, f in re.findall(r'(\w+):\s*\["(\w+)",\s*(\d+)\]', units)} == ps.UNIT_KIND
    assert 'ratio > 10 || ratio < 0.1' in GRID and ps.RATIO == 10                       # priceSanity
    assert 'p > 100 * median(peers)' in GRID and ps.PEER_TIMES == 100                   # outlierLines
    assert costbook_review.outliers.__defaults__ == (ps.LIST_TIMES, ps.LIST_FLOOR)      # the importer's bar


def test_check():
    assert ps.check(1234.5, 'LF')['kind'] == 'ceiling'                                  # no one pays that per foot
    assert ps.check(12.5, 'LF') is None
    assert ps.check(1234.5, 'EA', peers=[18.0, 42.0, 24.5, 9.75])['kind'] == 'peers'
    assert ps.check(1234.5, 'EA') is None                                               # alone, a count is just expensive
    assert ps.check(380.0, 'EA', peers=[18.0, 42.0, 24.5, 9.75]) is None                # under the $500 bar
    assert ps.check(125.0, 'SF', library=1.25)['kind'] == 'ratio'                       # 100x the Library's price
    assert ps.check(1.4, 'SF', library=1.25) is None
    assert ps.check(0, 'SF') is None and ps.check(None, 'SF') is None
    assert ps.check(99_999, 'SF')['kind'] == 'rate'


BOOK = ('Description,Unit,Price\n'
        'Example LVT plank 7x48,SF,3.85\n'
        'Example carpet tile 24x24,SF,2.95\n'
        'Example rubber base 4in,LF,1.65\n'
        'Example Schluter trim aluminum,LF,1234.50\n'
        'Example vinyl reducer,LF,4.10\n'
        'Example stair nosing,LF,9.80\n'
        'Example stair tread rubber,EA,1234.50\n'
        'Example transition strip,EA,18.00\n'
        'Example floor patch bag,EA,24.50\n'
        'Example adhesive pail,EA,42.00\n'
        'Example seam tape roll,EA,9.75\n').encode()


def test_implausible_prices_wait_for_a_look_on_the_drop(client):
    got = _dropped(client, 'example_flooring_prices.csv', BOOK)
    rows = {r['name']: r for r in got['rows']}
    flagged = {n for n, r in rows.items() if any(l['why'] == 'implausible_price' for l in r['look'])}
    assert flagged == {'Example Schluter trim aluminum', 'Example stair tread rubber'}, flagged
    look = next(l for l in rows['Example stair tread rubber']['look'] if l['why'] == 'implausible_price')
    assert look['title'] == 'Price looks wrong' and '$1,234.50/EA' in look['text']
    assert [f['action'] for f in look['fixes']] == ['keep', 'skip']
    # held by Accept, never imported unseen; "The price is right" then brings it in
    r = client.post(f'/api/library/drop/{got["id"]}/accept').json()
    assert r['held'] == 2
    trim = rows['Example Schluter trim aluminum']['key']
    assert client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [{'key': trim, 'action': 'keep'}]}).status_code == 200
    more = client.post(f'/api/library/drop/{got["id"]}/accept').json()
    assert more['added'] >= 1 and more['held'] == 1


def _flagged(got):
    return {r['name']: r['state'] for r in got['rows'] if any(l['why'] == 'implausible_price' for l in r['look'])}


def test_a_redrop_over_the_library_still_asks(client):
    """QA re-check: the Library already held the trim and the treads, so a re-drop showed them as "Same" without a
    word. A price that cannot be right asks whatever the Library holds, and a jump of more than 10x (or under a
    tenth) from the stored price asks too, as the estimate's library-price check does."""
    first = _dropped(client, 'example_flooring_prices.csv', BOOK)
    keys = [r['key'] for r in first['rows'] if r['look']]
    client.post(f'/api/library/drop/{first["id"]}/rows', json={'changes': [{'key': k, 'action': 'keep'} for k in keys]})
    assert client.post(f'/api/library/drop/{first["id"]}/accept').json()['held'] == 0
    seed = _dropped(client, 'example_misc_prices.csv', b'Description,Unit,Price\nExample cove base corner,EA,12.00\n')
    assert client.post(f'/api/library/drop/{seed["id"]}/accept').json()['held'] == 0
    again = _dropped(client, 'example_flooring_prices.csv', BOOK)
    flagged = _flagged(again)
    assert flagged == {'Example Schluter trim aluminum': 'same', 'Example stair tread rubber': 'same'}, flagged
    jump = _dropped(client, 'example_misc_prices.csv', b'Description,Unit,Price\nExample cove base corner,EA,1200.00\n'
                    b'Example cove base end cap,EA,9.50\n')
    assert _flagged(jump) == {'Example cove base corner': 'update'}, _flagged(jump)
    look = next(l for l in next(r for r in jump['rows'] if r['name'] == 'Example cove base corner')['look']
                if l['why'] == 'implausible_price')
    assert '$12.00/EA your Library has' in look['text'], look['text']
    low = _dropped(client, 'example_misc_prices.csv', b'Description,Unit,Price\nExample cove base corner,EA,1.10\n')
    assert _flagged(low) == {'Example cove base corner': 'update'}, _flagged(low)


def test_choosing_same_item_weighs_the_price_against_it(client):
    """"Same item" on a close match settles the match, not the price: 100x the chosen item's price still asks."""
    seed = _dropped(client, 'example_misc_prices.csv', b'Description,Unit,Price\nExample cove base outside corner,EA,12.00\n')
    assert client.post(f'/api/library/drop/{seed["id"]}/accept').json()['held'] == 0
    got = _dropped(client, 'example_other_prices.csv', b'Description,Unit,Price\nExample cove base outside corner piece,EA,1200.00\n'
                   b'Example cove base end cap,EA,9.50\n')
    row = next(r for r in got['rows'] if r['name'] == 'Example cove base outside corner piece')
    match = next(l for l in row['look'] if l['why'] == 'match')
    after = client.post(f'/api/library/drop/{got["id"]}/rows', json={'changes': [
        {'key': row['key'], 'action': 'use', 'item_id': match['item_id']}]}).json()
    row = next(r for r in after['rows'] if r['key'] == row['key'])
    assert row['state'] == 'update' and not row['looked']
    assert [l['why'] for l in row['look']] == ['implausible_price'], row['look']
    assert client.post(f'/api/library/drop/{got["id"]}/accept').json()['held'] == 1
