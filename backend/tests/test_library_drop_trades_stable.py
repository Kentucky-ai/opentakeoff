"""The same file always sorts into the same trades (QA re-check of the Library drop, 2026-12-15: identical drops put
"Stair tread rubber" under Mechanical / HVAC one time and Other the next, and a "Programmable thermostat" under Doors).

The rules settle what their words name; the company's model is asked only about the lines they leave open, its answer
is taken only among the trades a line's words point to, and each answer is kept so the next drop reads the same one.
The model here answers at random, as an unstable one would. Fictional price list only."""
import json
import random

import library_sort as sort
from test_library_drop import _drop, client  # noqa: F401  (fixture)

LIST = ('Item,Unit,Price\n'
        'Example stair tread rubber,EA,48.00\n'
        'Example rubber stair tread 36in,EA,52.00\n'
        'Example stair nosing aluminum,LF,9.80\n'
        'Example programmable thermostat,EA,145.00\n'
        'Example carpet tile 24x24,SF,2.95\n'
        'Example widget bracket galv,EA,3.10\n'
        'Example lay-in tile 2x2,CTN,64.00\n'
        'Example misc anchor kit,EA,7.25\n').encode()


def test_the_rules_name_stair_treads_and_thermostats():
    for name in ('Stair tread rubber', 'Rubber stair tread', 'Rubber tread 12in', 'Stair nosing', 'Vinyl stair nosing'):
        assert sort.trade_for(name, 'EA') == 'flooring', name
    assert sort.trade_for('Programmable thermostat', 'EA') == 'mechanical'
    assert sort.trade_for('Oak stair tread 1x12', 'EA') == 'carpentry'          # a wood tread is not a floor finish


def _random_model(monkeypatch, seed, asked):
    import library_build_ai as ai
    import trade_catalog
    rnd = random.Random(seed)
    choices = [t.id for t in trade_catalog.TRADES if not t.legacy]

    def fake(system, user, **kw):
        lines = [l.split('. ', 1)[1] for l in user.split('Lines:\n', 1)[1].split('\n\n', 1)[0].splitlines()]
        asked.extend(lines)
        return json.dumps({'trades': [rnd.choice(choices + ['doors', 'mechanical', '']) for _ in lines]})
    monkeypatch.setattr(ai, 'COMPLETE', fake)


def test_the_same_file_sorts_the_same_every_time(client, monkeypatch):
    seen = []
    asked = []
    for n in range(4):
        _random_model(monkeypatch, n, asked)
        got = _drop(client, [], extra=[('Example misc prices.csv', LIST)])
        r = client.post(f'/api/library/drop/{got["id"]}/sort')
        assert r.status_code == 200, r.text
        seen.append({x['name']: x['trade'] for x in r.json()['rows']})
        again = client.get(f'/api/library/drop/{got["id"]}').json()
        assert {x['name']: x['trade'] for x in again['rows']} == seen[-1]
    assert all(s == seen[0] for s in seen), seen
    trades = seen[0]
    assert trades['Example stair tread rubber'] == 'flooring'
    assert trades['Example rubber stair tread 36in'] == 'flooring'
    assert trades['Example stair nosing aluminum'] == 'flooring'
    assert trades['Example programmable thermostat'] == 'mechanical'
    assert trades['Example lay-in tile 2x2'] in ('acoustical ceiling', 'flooring')     # never a trade its words do not name
    # the rules' lines are never asked; an open line is asked once, and later drops read the kept answer
    assert not {'Example stair tread rubber', 'Example programmable thermostat', 'Example carpet tile 24x24'} & set(asked)
    assert len(asked) == len(set(asked)), asked


def test_a_kept_answer_stands_signed_out(client, monkeypatch):
    asked = []
    _random_model(monkeypatch, 7, asked)
    got = _drop(client, [], extra=[('Example misc prices.csv', LIST)])
    first = {x['name']: x['trade'] for x in client.post(f'/api/library/drop/{got["id"]}/sort').json()['rows']}
    import library_build_ai as ai

    def signed_out(*a, **kw):
        raise RuntimeError('Sign in to Kentucky AI')
    monkeypatch.setattr(ai, 'COMPLETE', signed_out)
    got = _drop(client, [], extra=[('Example misc prices.csv', LIST)])
    r = client.post(f'/api/library/drop/{got["id"]}/sort').json()
    assert {x['name']: x['trade'] for x in r['rows']} == first
