"""Library drop: Accept counted each row twice (tester 2026-12-15: "Added 52 new items" for 26 rows). A row with install
hours comes in as its material and that material's labor twin (with_labor_twins, bug 38); the count was the Library's
item records, so every such row read as two. The review's rows are what Accept counts. Fictional price book.
"""
import costbook
from test_library_drop import client  # noqa: F401  (fixture)
from test_library_drop_columns import _book, _dropped, hosted  # noqa: F401  (fixture)


def test_accept_counts_rows_not_their_labor_twins(client, hosted):
    got = _dropped(client, 'door_window_price_book.csv', _book())
    rows = [r for r in got['rows'] if r.get('state') == 'new']
    assert len(rows) == 3
    r = client.post(f'/api/library/drop/{got["id"]}/accept')
    assert r.status_code == 200, r.text
    res = r.json()
    assert (res['added'], res['updated']) == (3, 0), res
    items = costbook.load()['items'].values()
    assert sum(1 for i in items if i['category'] == 'labor') == 3, 'the twins still come in: they are just not rows'
    # the same book again: three rows updated or unchanged, never six
    again = _dropped(client, 'door_window_price_book_v2.csv', _book().replace(b'412.00', b'415.00'))
    r = client.post(f'/api/library/drop/{again["id"]}/accept')
    assert r.status_code == 200, r.text
    assert r.json()['added'] == 0 and r.json()['updated'] <= 3, r.json()


def test_accept_says_how_many_rows_were_already_the_same(client, hosted):
    """Retest 9: an all-Same accept read "Added 0 new items, updated 0 items. It is in your Library now." The answer
    counts the rows that matched the Library at the same price, so the banner can say nothing changed."""
    first = _dropped(client, 'door_window_price_book.csv', _book())
    assert client.post(f'/api/library/drop/{first["id"]}/accept').status_code == 200
    again = _dropped(client, 'door_window_price_book.csv', _book())
    assert {r.get('state') for r in again['rows']} == {'same'}, [r.get('state') for r in again['rows']]
    res = client.post(f'/api/library/drop/{again["id"]}/accept').json()
    assert (res['added'], res['updated'], res['unchanged']) == (0, 0, 3), res
