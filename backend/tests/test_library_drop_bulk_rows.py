"""Library drop: a 500-row price file saved 499 and said nothing (tester, 2026-12-16: BG-359 "Bulk item number 359", SF,
49.14 vanished; the progress card read "504 prices", the review "Found 499").

The hosted reader reads a workbook's rows page by page. Its pages overlap by a line (four page edges in a 500-row file:
504 lines), and a line at a page edge can be missed. Its read replaced the computer's whenever it had more lines, so 504
lines with four repeats and one miss (499 distinct) beat the computer's exact 500, and the missed row was gone unseen.
A row the computer read from the same table is never lost to the hosted read. Fictional price files only.
"""
import csv
import io
import random

import pytest

import costbook
import library_docparse
import library_drop
from test_library_drop import client  # noqa: F401  (fixture)
from test_library_drop_columns import _dropped

NEIGHBOURS = {358: ('EA', 8.64), 359: ('SF', 49.14), 360: ('EA', 44.69)}


def _bulk(seed, n=500):
    """`Item,Description,Unit,Price`, BG-001..BG-n, a random unit and a random 1-99 price; the reported neighbours exact."""
    rnd = random.Random(seed)
    lines = ['Item,Description,Unit,Price']
    for i in range(1, n + 1):
        unit, price = rnd.choice(['SF', 'LF', 'EA']), round(rnd.uniform(1, 99), 2)
        unit, price = NEIGHBOURS.get(i, (unit, price))
        lines.append(f'BG-{i:03d},Bulk item number {i},{unit},{price:.2f}')
    return ('\n'.join(lines) + '\n').encode()


def _paged(data, page=120, lost=359):
    """The hosted reader's lines: pages of `page` lines (the header is line 0) that overlap by one line, and the line
    `lost` missed at its page edge."""
    lines = list(csv.reader(io.StringIO(data.decode())))
    items, start = [], 0
    while start < len(lines):
        for cells in lines[max(1, start):start + page]:
            if cells[0] != f'BG-{lost:03d}':
                items.append({'name': cells[1], 'unit': cells[2], 'unit_price': float(cells[3])})
        start += page - 1
    return {'items': items}


def _bulk_items():
    return {i['name']: i for i in costbook.load()['items'].values() if i['name'].startswith('Bulk item number')}


@pytest.mark.parametrize('seed', [0, 1, 7, 359, 2026])
def test_the_computer_reads_every_row(seed):
    out = library_drop.read_file(_bulk(seed), 'bulk_prices.csv')
    names = {r['name'] for r in out['rows']}
    assert names == {f'Bulk item number {i}' for i in range(1, 501)}


@pytest.mark.parametrize('seed,lost', [(0, 359), (1, 359), (7, 120), (2026, 1), (359, 500)])
def test_a_row_the_hosted_reader_missed_is_not_lost(client, monkeypatch, seed, lost):
    data = _bulk(seed)
    answer = _paged(data, lost=lost)
    assert len(answer['items']) > 500 - 1, 'the overlapping pages give more lines than the file has rows'
    monkeypatch.setattr(library_docparse, 'SHEETS_EXTRACT', lambda sheets, filename: answer)
    got = _dropped(client, 'bulk_prices.csv', data)
    assert len(got['rows']) == 500
    assert got['files'][0]['counts']['items'] == 500, 'the file\'s count is the rows the review shows'
    res = client.post(f'/api/library/drop/{got["id"]}/accept').json()
    assert res['added'] == 500, res
    items = _bulk_items()
    assert len(items) == 500
    if lost == 359:
        one = items['Bulk item number 359']
        assert (one['unit'], round(one['unit_cost'], 2)) == ('sf', 49.14)
        assert (items['Bulk item number 358']['unit'], items['Bulk item number 360']['unit']) == ('ea', 'ea')
    # the same file again: every row the same, none new
    again = _dropped(client, 'bulk_prices.csv', data)
    assert len(again['rows']) == 500
    assert {r.get('state') for r in again['rows']} == {'same'}


def test_a_hosted_read_that_finds_more_rows_still_stands(monkeypatch):
    """The computer's column rules missed rows (no price column it knows): the hosted read's lines are the read."""
    data = b'Item,Description,Unit,Cost each\nBG-001,Bulk item number 1,EA,4.00\nBG-002,Bulk item number 2,SF,5.50\n'
    answer = {'items': [{'name': 'Bulk item number 1', 'unit': 'EA', 'unit_price': 4},
                        {'name': 'Bulk item number 2', 'unit': 'SF', 'unit_price': 5.5},
                        {'name': 'Bulk item number 3', 'unit': 'LF', 'unit_price': 6.25}]}
    monkeypatch.setattr(library_docparse, 'SHEETS_EXTRACT', lambda sheets, filename: answer)
    out = library_drop.read_file(data, 'bulk_prices.csv')
    assert sorted(r['name'] for r in out['rows']) == ['Bulk item number 1', 'Bulk item number 2', 'Bulk item number 3']


def test_a_row_missed_by_a_hosted_read_that_found_more_is_kept(monkeypatch):
    """The hosted read finds lines the computer could not (a total-less sub-table) and misses one at a page edge: the
    read is the hosted one, with the computer's missed row in it."""
    data = _bulk(0)
    answer = _paged(data, lost=359)
    answer['items'] += [{'name': f'Bulk extra line {i}', 'unit': 'EA', 'unit_price': 3 + i} for i in range(5)]
    monkeypatch.setattr(library_docparse, 'SHEETS_EXTRACT', lambda sheets, filename: answer)
    out = library_drop.read_file(data, 'bulk_prices.csv')
    names = [r['name'] for r in out['rows']]
    assert len(names) == len(set(names)) == 505
    one = next(r for r in out['rows'] if r['name'] == 'Bulk item number 359')
    assert (one['unit'], one['unit_cost'], one.get('code')) == ('sf', 49.14, 'BG-359')
    assert out['counts']['items'] == 505
