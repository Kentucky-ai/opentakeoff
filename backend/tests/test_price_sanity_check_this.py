"""A price the drop's review must ask about that it let through (live test 2026-12-15, fictional price books): $1,234.50 an
each, alone or among dearer lines, and a $4,850 lockset in a short hardware list. A count has no ceiling of its own and a
short file has no peers to weigh a price against, so price_sanity.check found nothing. It now knows keys typed in a row
and what one of a common item ever costs, and the review says "Check this price"."""
import price_sanity as ps
from test_library_drop import _upload, client  # noqa: F401  (fixture)
from test_library_drop_columns import _dropped


def test_keys_typed_in_a_row_and_item_ceilings():
    assert ps.check_alone(1234.5, 'EA')['kind'] == 'keyed'
    assert ps.check_alone(123.45, 'EA')['kind'] == 'keyed'
    assert ps.check_alone(5432.10, 'each')['kind'] == 'keyed'
    assert ps.check_alone(12.34, 'LF') is None, '$12.34 is a price'
    assert ps.check_alone(1250.0, 'EA') is None and ps.check_alone(2468.0, 'EA') is None
    assert ps.check_alone(4850, 'EA', 'Fictional lever lockset, grade 1') == {'kind': 'item', 'what': 'a lockset', 'limit': 2000.0}
    assert ps.check_alone(485, 'EA', 'Fictional lever lockset, grade 1') is None
    assert ps.check_alone(4850, 'EA', 'Fictional hollow metal door 3070') is None, 'a door can cost that'
    assert ps.check_alone(4850, 'BOX', 'Fictional hinges, box of 50') is None, 'sold by the box, not each'
    assert ps.unit_key('Each') == ps.unit_key('EA') == 'ea'


# a short list whose other each prices are dear: no peer bar catches the lockset or the stop
HARDWARE = ('Item,Description,Unit,Price\n'
            'HW-1,Fictional exit device rim,EA,890.00\n'
            'HW-2,Fictional lever lockset grade 1,EA,4850.00\n'
            'HW-3,Fictional surface door closer,EA,610.00\n'
            'HW-4,Fictional wall stop,Each,1234.50\n'
            'HW-5,Fictional electric strike,EA,420.00\n').encode()


def test_the_review_asks_check_this_price(client):
    got = _dropped(client, 'fictional_hardware_prices.csv', HARDWARE)
    looks = {r['name']: next((l for l in r['look'] if l['why'] == 'implausible_price'), None) for r in got['rows']}
    flagged = {n for n, l in looks.items() if l}
    assert flagged == {'Fictional lever lockset grade 1', 'Fictional wall stop'}, flagged
    assert 'Check this price' in looks['Fictional lever lockset grade 1']['text'] and 'a lockset' in looks['Fictional lever lockset grade 1']['text']
    assert 'Check this price' in looks['Fictional wall stop']['text'] and '$1,234.50/EA' in looks['Fictional wall stop']['text']
    # never imported unseen
    assert client.post(f'/api/library/drop/{got["id"]}/accept').json()['held'] == 2
