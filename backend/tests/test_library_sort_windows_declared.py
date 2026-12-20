"""Retest 11: windows filed under Mechanical / HVAC in the Library review. A company that picked one trade (HVAC) had
every line its trade unless the line's words scored a "plain" trade word; "window" scored too low, so an HVAC company's
window price list went under Mechanical. A line that names a window or a door by its own word or code is that trade
whatever company drops it; a window AC unit or an access door for a duct stays HVAC. Fictional names."""
import library_drop
import library_sort as sort

NAMES = ['Aluminum window 3040 fixed', 'Vinyl window 3040 single hung', 'WN-AL-3040', 'Window louver',
         'Supply diffuser 24x24', 'Hollow metal door 3070', 'Window AC unit 12000 BTU', 'Access door 24x24 for duct']


def _sorted(declared):
    rows = [{'name': n, 'unit': 'ea', 'file': 0, 'trade': ''} for n in NAMES]
    library_drop._sort_into_declared(rows, declared)
    return {r['name']: r['trade'] for r in rows}


def test_an_hvac_company_files_its_windows_under_windows():
    got = _sorted(['mechanical'])
    for n in ('Aluminum window 3040 fixed', 'Vinyl window 3040 single hung', 'WN-AL-3040', 'Window louver'):
        assert got[n] == 'windows', (n, got)
    assert got['Hollow metal door 3070'] == 'doors'
    assert got['Supply diffuser 24x24'] == 'mechanical'
    assert got['Window AC unit 12000 BTU'] == 'mechanical', 'a window AC unit is HVAC'
    assert got['Access door 24x24 for duct'] == 'mechanical'


def test_several_trades_a_window_with_a_louver_is_a_window():
    got = _sorted(['mechanical', 'plumbing'])
    assert got['Window louver'] == 'windows' and got['WN-AL-3040'] == 'windows', got
    assert got['Supply diffuser 24x24'] == 'mechanical'


def test_opening_of_names_the_word_not_the_hvac_part():
    assert sort.opening_of('Aluminum window 3040 fixed') == 'windows'
    assert sort.opening_of('WIN-1 fixed 4050') == 'windows'
    assert sort.opening_of('Door with louver 3070') == 'doors'
    assert sort.opening_of('Window AC unit') == '' and sort.opening_of('Access door for duct') == ''
    assert sort.opening_of('Supply diffuser') == ''


def test_a_tie_is_not_settled_by_the_word():
    # "Window sill, solid surface" ties Windows with Casework: a casework company keeps it
    rows = [{'name': 'Window sill, solid surface', 'unit': 'ea', 'file': 0, 'trade': ''}]
    library_drop._sort_into_declared(rows, ['casework'])
    assert rows[0]['trade'] == 'casework'
