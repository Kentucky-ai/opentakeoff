"""Library drop: doors and windows listed under Mechanical / HVAC in the review (live test 2026-12-15, fictional price
book). A window's code (WN-AL-3040) said no trade, so in an HVAC file it took the file's trade; a door with a louver or a
transfer grille tied Doors with Mechanical, the tie was left open, and the model's "mechanical" was taken. A door or
window says what it is: its code and its own word settle the trade by the rules, and the model is not asked."""
import json

import library_sort as sort
from test_library_drop import _drop, client  # noqa: F401  (fixture)


def test_doors_and_windows_win_over_their_louvers_and_grilles():
    for name in ('Door with louver 3070', 'Louvered door 3068', 'Door undercut louver', 'Transfer grille door',
                 'Door 3070 balanced', 'DR-HM-3070'):
        assert sort.trade_for(name, 'ea') == 'doors', name
        sc = sort.trade_scores(name, 'ea')
        assert max(sc, key=sc.get) == 'doors' and sc['doors'] >= 5 and sorted(sc.values())[-2:].count(sc['doors']) == 1, (name, sc)
    for name in ('WN-AL-3040', 'WN-VY-3050 single hung', 'WIN-1 fixed 4050', 'Window louver'):
        assert sort.trade_for(name, 'ea') == 'windows', name
    # HVAC stays HVAC
    assert sort.trade_for('Supply diffuser 24x24', 'ea') == 'mechanical'
    assert sort.trade_for('Return grille 24x12', 'ea') == 'mechanical'
    assert sort.trade_for('Access door 24x24 for duct', 'ea') != 'windows'


def test_an_hvac_file_files_its_doors_and_windows_under_their_trades(client, monkeypatch):
    import library_build_ai as ai
    csv = ('Item,Description,Unit,Price\n'
           'RTU-1,Fictional rooftop unit 5 ton,EA,11250.00\n'
           'SD-24,Fictional supply diffuser 24x24,EA,58.00\n'
           'RG-24,Fictional return grille 24x24,EA,41.00\n'
           'SPD-8,Fictional round spiral duct 8in,LF,6.40\n'
           'WN-AL-3040,WN-AL-3040,EA,520.00\n'
           'DR-LV-3070,Fictional door with louver 3070,EA,640.00\n'
           'TG-1,Fictional transfer grille door,EA,95.00\n').encode()
    got = _drop(client, [], extra=[('Fictional HVAC prices.csv', csv)])
    asked = []

    def fake(system, user, **kw):
        lines = [l.split('. ', 1)[1] for l in user.split('Lines:\n', 1)[1].split('\n\n', 1)[0].splitlines()]
        asked.extend(lines)
        return json.dumps({'trades': ['mechanical' for _ in lines]})
    monkeypatch.setattr(ai, 'COMPLETE', fake)
    r = client.post(f'/api/library/drop/{got["id"]}/sort')
    assert r.status_code == 200, r.text
    trades = {x['code'] or x['name']: x['trade'] for x in r.json()['rows']}
    assert trades['WN-AL-3040'] == 'windows', trades
    assert trades['DR-LV-3070'] == 'doors' and trades['TG-1'] == 'doors', trades
    assert trades['SD-24'] == 'mechanical' and trades['RTU-1'] == 'mechanical'
    assert not any('door' in a.lower() or 'WN-' in a for a in asked), asked
